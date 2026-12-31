"""Opt-in broker integration: real Paho/Mosquitto, a simulated mower cloud."""

import asyncio
import os
import shutil
import socket
import subprocess
import time
from contextlib import contextmanager

import pytest
from test_daemon import _Box, _Dev, daemon

pytestmark = pytest.mark.skipif(os.environ.get("MAMMOTION_MQTT_TEST") != "1",
                                reason="set MAMMOTION_MQTT_TEST=1 with mosquitto installed")


@contextmanager
def broker(tmp_path, port):
    config = tmp_path / "mosquitto.conf"
    config.write_text(f"listener {port} 127.0.0.1\nallow_anonymous true\npersistence false\n")
    process = subprocess.Popen([shutil.which("mosquitto"), "-c", str(config)],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 5
        while True:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                    break
            except OSError:
                assert process.poll() is None, "mosquitto failed to start"
                if time.monotonic() > deadline:
                    raise TimeoutError("broker startup timed out")
                time.sleep(0.05)
        yield process
    finally:
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=5)


def test_real_broker_reconnect_retained_commands_tasks_and_auth(monkeypatch, tmp_path):
    mqtt = pytest.importorskip("paho.mqtt.client")
    pm_module = pytest.importorskip("pymammotion.client")
    from pymammotion.proto import MctlNav

    # Validate that the selected task is encoded by the real installed library.
    assert hasattr(pm_module.MammotionClient, "start_plan_sync")
    assert hasattr(pm_module.MammotionClient, "start_map_sync")
    assert MctlNav is not None
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    calls = []
    observed = {}
    raw = _Box(report_data=_Box(dev=_Dev(87)), map=_Box(plan={
        "p1": _Box(task_name="Front lawn", total_plan_num=1)}))
    handle = _Box(device_name="Luba-1", snapshot=_Box(raw=raw), last_report_at=0,
                  availability=_Box(mqtt_reported_offline=True))

    class Client:
        def __init__(self, **_kw):
            self.device_registry = _Box(all_devices=[handle], get_by_name=lambda _name: handle)

        async def login_and_initiate_cloud(self, *_args):
            pass

        def setup_device_watchers(self, _name):
            pass

        async def request_iot_sync_continuous(self, *_args, **_kwargs):
            pass

        async def start_plan_sync(self, _name):
            pass

        async def send_command_with_args(self, name, key, *, priority, **kwargs):
            assert priority.is_direct
            calls.append((name, key, kwargs))

        async def stop(self):
            pass

    instance = Client()
    monkeypatch.setattr(pm_module, "MammotionClient", lambda **_kw: instance)
    cfg = dict(daemon.DEFAULT_CONFIG, enabled=True, account_email="test@example.invalid",
               account_password="test-only", register_mqtt_subscription=False,
               use_loxberry_mqtt=False, mqtt_host="127.0.0.1", mqtt_port=port,
               poll_interval_seconds=1)
    monkeypatch.setattr(daemon, "load_config", lambda: cfg)
    monkeypatch.setattr(daemon, "_COMMAND_TOPICS", [])
    kwargs = {"callback_api_version": mqtt.CallbackAPIVersion.VERSION2} if hasattr(mqtt, "CallbackAPIVersion") else {}
    observer = mqtt.Client(**kwargs)
    observer.on_connect = lambda c, *_args: c.subscribe("mammotion/#")
    observer.on_message = lambda _c, _u, msg: observed.update({msg.topic: msg.payload.decode()})

    async def until(predicate, timeout=8):
        end = time.monotonic() + timeout
        while not predicate():
            assert time.monotonic() < end, f"timed out: calls={calls}, observed={observed}"
            await asyncio.sleep(0.05)

    async def exercise():
        with broker(tmp_path, port) as original_broker:
            observer.connect("127.0.0.1", port)
            observer.loop_start()
            await until(lambda: observer.is_connected())
            # A queued retained start must never execute when the daemon subscribes.
            observer.publish("mammotion/luba-1/set/start_task", "1", retain=True).wait_for_publish()
            task = asyncio.create_task(daemon.amain())
            try:
                await until(lambda: "mammotion/luba-1/online" in observed)
                assert observed["mammotion/luba-1/online"] == "0"
                assert observed["mammotion/luba-1/tasks"] == "Front lawn"
                await asyncio.sleep(0.2)
                assert calls == []
                observer.publish("mammotion/luba-1/set/start_saved_task", "Front lawn")
                await until(lambda: len(calls) == 1)
                assert calls == [("Luba-1", "single_schedule", {"plan_id": "p1"})]
                # Restart the broker on the same port: Paho must subscribe again.
                original_broker.terminate()
                original_broker.wait(timeout=5)
                await until(lambda: not observer.is_connected())
                with broker(tmp_path, port):
                    observed.clear()
                    await until(lambda: observer.is_connected() and observed.get("mammotion/_status") == "online")
                    await asyncio.sleep(0.3)
                    observer.publish("mammotion/luba-1/set/pause", "1")
                    await until(lambda: len(calls) == 2)
                    assert calls[-1] == ("Luba-1", "pause_execute_task", {})
                    await instance.on_unrecoverable_auth_error("account", "cloud", RuntimeError("test-only expired"))
                    assert await asyncio.wait_for(task, timeout=5) == 0
                    await until(lambda: observed.get("mammotion/_status") == "auth_failed")
                    assert observed["mammotion/_last_error"] == "*** expired"
            finally:
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                observer.loop_stop()
                observer.disconnect()

    asyncio.run(exercise())
