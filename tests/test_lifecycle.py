"""Run lifecycle hooks against temporary plugin installations on Linux."""

import json
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="LoxBerry lifecycle runs on Linux")


def test_upgrade_preserves_settings_and_permissions(tmp_path):
    folder = "mammotion-mower_test"
    config = tmp_path / "config/plugins" / folder
    config.mkdir(parents=True)
    settings = {"enabled": True, "account_password": "test-only", "poll_interval_seconds": 75}
    (config / "default.json").write_text(json.dumps(settings))
    hook = tmp_path / "system/daemons/plugins" / folder
    hook.parent.mkdir(parents=True)
    events = tmp_path / "events"
    hook.write_text(f'#!/bin/bash\necho "$1" >> "{events}"\n')
    hook.chmod(0o755)
    args = [uuid.uuid4().hex, folder, folder, "1.1.0", str(tmp_path)]
    backup = Path("/tmp") / (args[0] + "_upgrade")
    subprocess.run(["bash", str(ROOT / "preupgrade.sh"), *args], check=True)
    assert backup.stat().st_mode & 0o777 == 0o700
    (config / "default.json").write_text('{"enabled": false, "new_option": 42}')
    subprocess.run(["bash", str(ROOT / "postupgrade.sh"), *args], check=True)
    restored = json.loads((config / "default.json").read_text())
    assert restored == dict(settings, new_option=42)
    assert (config / "default.json").stat().st_mode & 0o777 == 0o600
    assert events.read_text().splitlines() == ["stop", "start"]
    assert not backup.exists()


def test_uninstall_stops_only_this_instance_even_without_pidfile(tmp_path):
    processes = []
    try:
        for folder in ("mammotion-mower", "mammotion-mower_other"):
            script = tmp_path / "bin/plugins" / folder / "mammotion-mower.py"
            script.parent.mkdir(parents=True)
            script.write_text("import time\ntime.sleep(120)\n")
            processes.append(subprocess.Popen([sys.executable, str(script)]))
        subprocess.run(["bash", str(ROOT / "uninstall/uninstall"), "test", "mammotion-mower",
                        "mammotion-mower", "1.1.0", str(tmp_path)], check=True, timeout=20)
        assert processes[0].wait(timeout=2) != 0
        assert processes[1].poll() is None
    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=5)


@pytest.fixture
def installed(tmp_path):
    """The wrapper installed like LoxBerry does it, with a small daemon that only waits."""
    script = tmp_path / "bin/plugins/mammotion-mower/mammotion-mower.py"
    wrapper = tmp_path / "system/daemons/plugins/mammotion-mower"
    pidfile = tmp_path / "log/plugins/mammotion-mower/mammotion-mower.pid"
    for path in (script, wrapper, pidfile):
        path.parent.mkdir(parents=True)
    script.write_text("import time\ntime.sleep(60)\n")
    # Start the daemon as the current user, there is no user loxberry here
    user = subprocess.run(["id", "-un"], check=True, capture_output=True, text=True).stdout.strip()
    source = (ROOT / "daemon/daemon").read_text()
    assert 'DAEMON_USER="loxberry"' in source
    wrapper.write_text(source.replace('DAEMON_USER="loxberry"', f'DAEMON_USER="{user}"'))

    def run(action):
        return subprocess.run(["bash", str(wrapper), action], env={"PATH": "/usr/bin:/bin", "LBHOMEDIR": str(tmp_path)},
                              capture_output=True, text=True, timeout=20)

    yield run, pidfile
    run("stop")


def test_wrapper_starts_and_stops_the_daemon(installed):
    run, pidfile = installed
    assert run("start").returncode == 0
    pid = pidfile.read_text()
    assert run("status").returncode == 0
    assert "already running" in run("start").stdout
    assert pidfile.read_text() == pid
    assert run("stop").returncode == 0
    # A container's PID 1 may not immediately reap a terminated orphan.
    cmdline = Path("/proc", pid.strip(), "cmdline")
    assert not cmdline.exists() or cmdline.read_bytes() == b""
    assert run("status").returncode == 1


def test_left_over_pidfile_of_another_program(installed):
    """After a power failure the PID in the pidfile can belong to any program."""
    run, pidfile = installed
    other = subprocess.Popen(["sleep", "60"])
    try:
        pidfile.write_text(f"{other.pid}\n")
        assert run("status").returncode == 1
        started = run("start")
        assert started.returncode == 0
        assert "already running" not in started.stdout
        assert int(pidfile.read_text()) != other.pid
        assert run("stop").returncode == 0
        pidfile.write_text(f"{other.pid}\n")
        run("stop")
        assert other.poll() is None, "stopped another program"
        assert not pidfile.exists()
    finally:
        other.kill()
        other.wait()


def test_python_with_script_name_as_data_is_not_the_daemon(installed):
    run, pidfile = installed
    script = pidfile.parents[3] / "bin/plugins/mammotion-mower/mammotion-mower.py"
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", str(script)])
    try:
        pidfile.write_text(f"{other.pid}\n")
        assert run("status").returncode == 1
        assert run("stop").returncode == 0
        assert other.poll() is None
        assert not pidfile.exists()
    finally:
        other.terminate()
        other.wait(timeout=5)
