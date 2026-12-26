"""Unit tests for the pure helpers in bin/mammotion-mower.py.

The daemon module has a hyphenated filename and does import-time setup
(directory creation + a rotating log handler), so it is loaded via importlib
with the LoxBerry dirs pointed at a throwaway temp directory.
"""

import asyncio
import importlib.util
import math
import os
import sys
import tempfile
import types
from pathlib import Path

import pytest


def _stub_paho_if_missing():
    """The daemon imports ``paho.mqtt.client`` at module scope, but the helpers
    under test never touch it. Stub the package when it is not installed so the
    unit tests stay runtime-free; CI installs the real package."""
    try:
        import paho.mqtt.client  # noqa: F401
        return
    except ModuleNotFoundError:
        pass
    paho = types.ModuleType("paho")
    mqtt = types.ModuleType("paho.mqtt")
    client = types.ModuleType("paho.mqtt.client")
    client.Client = object
    mqtt.client = client
    paho.mqtt = mqtt
    sys.modules.update({"paho": paho, "paho.mqtt": mqtt, "paho.mqtt.client": client})


def _load_daemon():
    _stub_paho_if_missing()
    tmp = Path(tempfile.mkdtemp(prefix="mammotion-test-"))
    for var in ("LBPCONFIGDIR", "LBPLOGDIR", "LBPDATADIR"):
        os.environ[var] = str(tmp / var.lower())
    repo_root = Path(__file__).resolve().parent.parent
    module_path = repo_root / "bin" / "mammotion-mower.py"
    spec = importlib.util.spec_from_file_location("mammotion_daemon", module_path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["mammotion_daemon"] = module
    spec.loader.exec_module(module)
    return module


daemon = _load_daemon()


class _Box:
    """Minimal attribute bag emulating PyMammotion's nested report structs."""

    def __init__(self, **kw):
        self.__dict__.update(kw)


def test_safe_segment_basic():
    assert daemon.safe_segment("Luba-AWD 5000") == "luba-awd_5000"
    assert daemon.safe_segment("") == "device"
    assert daemon.safe_segment(None) == "device"
    assert daemon.safe_segment("a/b#c+d") == "a_b_c_d"


def test_redact_secret():
    assert daemon.redact_secret("pw=hunter2", "hunter2") == "pw=***"
    # an empty secret must never blank the whole string
    assert daemon.redact_secret("abc", "") == "abc"
    assert daemon.redact_secret(Exception("boom secret"), "secret") == "boom ***"


def test_extract_datapoints_core():
    rd = _Box(
        dev=_Box(battery_val=87, sys_status=13, charge_state=1),
        connect=_Box(ble_rssi=-40, wifi_rssi=-52, mnet_rssi=None, connect_type=2),
        rtk=_Box(gps_stars=12, status=4, co_view_stars=(3 << 8) | 5),
        work=_Box(
            area=(50 << 16) | 1200,
            progress=(30 << 16) | 90,
            man_run_speed=45,
            knife_height=30,
        ),
        maintenance=_Box(
            mileage=1000,
            work_time=3600,
            bat_cycles=12,
            blade_used_time=_Box(blade_used_time=7200, blade_used_warn_time=10000),
        ),
        vision_info=_Box(brightness=128, vio_state=1),
    )
    device = _Box(
        report_data=rd,
        location=_Box(RTK=_Box(latitude=0.5, longitude=0.1), position_type=3),
        device_firmwares=_Box(device_version="luba-123456"),
        name="luba",
        online=True,
    )

    out = daemon.extract_datapoints(device)

    assert out["battery_percent"] == 87
    assert out["activity_mode"] == 13
    assert out["charge_state"] == 1
    assert out["wifi_rssi"] == -52
    assert "mnet_rssi" not in out  # None is dropped
    assert out["connect_type"] == 2
    assert out["l1_satellites"] == 5
    assert out["l2_satellites"] == 3
    assert out["area_m2"] == 1200
    assert out["progress_percent"] == 50
    assert out["total_time_min"] == 90
    assert out["left_time_min"] == 30
    assert out["blade_height_mm"] == 30
    assert out["blade_used_time_s"] == 7200
    assert out["blade_used_warn_time_s"] == 10000
    assert out["device_name"] == "luba-123456"
    assert out["online"] == 1
    assert round(out["rtk_latitude_deg"], 3) == round(0.5 * 180.0 / math.pi, 3)


def test_extract_datapoints_handles_missing():
    out = daemon.extract_datapoints(_Box(report_data=None))
    assert isinstance(out, dict)


class _FakeClient:
    """Records the calls handle_command() makes on MammotionClient."""

    def __init__(self):
        self.calls = []

    async def send_command_with_args(self, name, key, /, **kwargs):
        self.calls.append(("send_command_with_args", name, key, kwargs))

    async def start_map_sync(self, device_name):
        self.calls.append(("start_map_sync", device_name))


def test_sync_maps_uses_client_method():
    client = _FakeClient()
    asyncio.run(daemon.handle_command(client, "Luba-1", "sync_maps", "1"))
    assert client.calls == [("start_map_sync", "Luba-1")]


def test_restart_mower_sends_remote_restart():
    client = _FakeClient()
    asyncio.run(daemon.handle_command(client, "Luba-1", "restart_mower", "1"))
    assert client.calls == [("send_command_with_args", "Luba-1", "remote_restart", {})]


@pytest.mark.parametrize("leading_args", [(), ("account-1", "cloud_aliyun")])
def test_unrecoverable_auth_error_is_reported(monkeypatch, leading_args):
    """PyMammotion up to 0.7.131 passes (exc), newer ones (account_id, transport, exc)."""
    published = {}

    class _Mqtt:
        def publish(self, topic, payload, retain=False):
            published[topic] = payload

        def loop_stop(self):
            pass

        def disconnect(self):
            pass

    class _Client:
        device_registry = types.SimpleNamespace(all_devices=[])

        def __init__(self, ha_version=None):
            pass

        async def login_and_initiate_cloud(self, _email, _password):
            async def _fail_later():
                await asyncio.sleep(0.1)
                await self.on_unrecoverable_auth_error(*leading_args, RuntimeError("login s3cret expired"))

            self._task = asyncio.create_task(_fail_later())

        async def stop(self):
            pass

    package = types.ModuleType("pymammotion")
    package.client = types.ModuleType("pymammotion.client")
    package.client.MammotionClient = _Client
    monkeypatch.setitem(sys.modules, "pymammotion", package)
    monkeypatch.setitem(sys.modules, "pymammotion.client", package.client)
    cfg = dict(
        daemon.DEFAULT_CONFIG,
        enabled=True,
        account_email="a@example.com",
        account_password="s3cret",
        register_mqtt_subscription=False,
    )
    monkeypatch.setattr(daemon, "load_config", lambda: cfg)
    monkeypatch.setattr(daemon, "build_mqtt_client", lambda _cfg: _Mqtt())

    assert asyncio.run(asyncio.wait_for(daemon.amain(), timeout=5)) == 0
    assert published["mammotion/_status"] == "auth_failed"
    assert published["mammotion/_last_error"] == "login *** expired"
