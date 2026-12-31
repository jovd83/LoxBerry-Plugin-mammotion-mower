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
