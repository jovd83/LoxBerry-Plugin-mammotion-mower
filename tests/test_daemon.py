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


def _stub_priority_if_missing():
    """Same for the one thing the command helpers need from PyMammotion."""
    try:
        import pymammotion.messaging.command_queue  # noqa: F401
        return
    except ModuleNotFoundError:
        pass
    queue = types.ModuleType("pymammotion.messaging.command_queue")
    queue.Priority = types.SimpleNamespace(USER=types.SimpleNamespace(is_direct=True))
    sys.modules.update({"pymammotion": types.ModuleType("pymammotion"),
                        "pymammotion.messaging": types.ModuleType("pymammotion.messaging"),
                        "pymammotion.messaging.command_queue": queue})


def _load_daemon():
    _stub_paho_if_missing()
    _stub_priority_if_missing()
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
    assert round(out["rtk_latitude_deg"], 3) == round(0.5 * 180.0 / math.pi, 3)


def test_extract_datapoints_handles_missing():
    out = daemon.extract_datapoints(_Box(report_data=None))
    assert isinstance(out, dict)




class _FakeClient:
    """Records the calls handle_command() makes on MammotionClient."""

    def __init__(self):
        self.calls = []

    async def send_command_with_args(self, name, key, /, *, priority, **kwargs):
        assert priority.is_direct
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
    transport_base = types.ModuleType("pymammotion.transport.base")
    transport_base.is_transient_network_error = lambda _error: False
    monkeypatch.setitem(sys.modules, "pymammotion", package)
    monkeypatch.setitem(sys.modules, "pymammotion.client", package.client)
    monkeypatch.setitem(sys.modules, "pymammotion.transport.base", transport_base)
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

def test_command_topics_are_subscribed_after_every_connect(monkeypatch):
    subscribed = []

    class _Mqtt:
        def __init__(self, **_kw):
            pass

        def subscribe(self, topic, qos=0):
            subscribed.append(topic)
            return 0, 1

        def __getattr__(self, _name):
            return lambda *_a, **_kw: None

    monkeypatch.setattr(daemon.mqtt_client_mod, "Client", _Mqtt)
    monkeypatch.setattr(daemon, "_COMMAND_TOPICS", [])
    client = daemon.build_mqtt_client(dict(daemon.DEFAULT_CONFIG, use_loxberry_mqtt=False))

    client.on_connect(client, None, {}, 0)
    assert subscribed == []  # the mowers are not known yet

    daemon._COMMAND_TOPICS.append("mammotion/luba/set/+")
    client.on_connect(client, None, {}, 0)
    client.on_connect(client, None, {}, 0)
    assert subscribed == ["mammotion/luba/set/+"] * 2

    client.on_connect(client, None, {}, 5)  # login refused by the broker
    assert len(subscribed) == 2



class _Dev:
    """Like PyMammotion's DeviceData: a new object holds zeros."""

    def __init__(self, battery_val=0):
        self.battery_val = battery_val

    def __eq__(self, other):
        return self.battery_val == other.battery_val

    __hash__ = None


def _handle(offline=False, ble="unknown", report_at=0.0):
    availability = _Box(mqtt_reported_offline=offline, ble=_Box(value=ble))
    return _Box(availability=availability, last_report_at=report_at)


def test_has_reported():
    assert not daemon.has_reported(_Box(report_data=_Box(dev=_Dev())))
    assert daemon.has_reported(_Box(report_data=_Box(dev=_Dev(87))))
    # RTK base stations have no report_data, their values are never withheld
    assert daemon.has_reported(_Box())


def test_is_online_uses_what_the_cloud_says():
    assert daemon.is_online(_handle())
    assert not daemon.is_online(_handle(offline=True))
    assert daemon.is_online(_handle(offline=True, ble="connected"))
    assert daemon.is_online(_Box())  # older PyMammotion without availability


def test_update_times_only_move_with_new_data(monkeypatch):
    clock = _Box(wall=1_800_000_000.0, mono=500.0)
    monkeypatch.setattr(daemon.time, "time", lambda: clock.wall)
    monkeypatch.setattr(daemon.time, "monotonic", lambda: clock.mono)

    def later(seconds):
        clock.wall += seconds
        clock.mono += seconds

    times = daemon.UpdateTimes()
    empty = _Box(report_data=_Box(dev=_Dev()), mqtt_properties=None)
    assert times.epoch("luba", _handle(), empty) is None
    later(60)
    assert times.epoch("luba", _handle(), empty) is None
    # a report came in 10 seconds before this poll
    full = _Box(report_data=_Box(dev=_Dev(87)), mqtt_properties=None)
    assert times.epoch("luba", _handle(report_at=clock.mono - 10), full) == clock.wall - 10
    seen = clock.wall - 10
    later(60)
    assert times.epoch("luba", _handle(report_at=550.0), full) == seen
    # a property push replaces the objects, but does not touch last_report_at
    pushed = _Box(report_data=_Box(dev=_Dev(86)), mqtt_properties=None)
    assert times.epoch("luba", _handle(report_at=550.0), pushed) == clock.wall



class _Client:
    """Stands in for MammotionClient: one mower, tasks arrive with the sync."""

    def __init__(self, known=(), after_sync=()):
        self.device = _Box(map=_Box(plan=_plans(*known)))
        self.after_sync = after_sync
        self.syncs = 0
        self.sent = []
        handle = _Box(snapshot=_Box(raw=self.device))
        self.device_registry = _Box(get_by_name=lambda _name: handle)

    async def start_plan_sync(self, _name):
        self.syncs += 1
        self.device.map.plan.update(_plans(*self.after_sync))

    async def send_command_with_args(self, _name, key, /, *, priority, **kwargs):
        assert priority.is_direct
        self.sent.append((key, kwargs))


def _plans(*names):
    return {f"id-{i}-{n}": _Box(task_name=n) for i, n in enumerate(names)}


def _start(client, payload, monkeypatch):
    monkeypatch.setattr(daemon, "TASK_LIST_TIMEOUT_S", 0.0)
    asyncio.run(daemon.handle_command(client, "Luba", "start_saved_task", payload))
    return client.sent


def test_saved_task_is_started_by_name_or_id(monkeypatch):
    sent = [("single_schedule", {"plan_id": "id-1-Front lawn"})]
    for payload in ("Front lawn", " front LAWN ", "id-1-Front lawn"):
        client = _Client(known=("Back", "Front lawn"))
        assert _start(client, payload, monkeypatch) == sent
        assert client.syncs == 0


def test_saved_task_is_not_started_when_unclear(monkeypatch):
    assert _start(_Client(known=("Front", "front")), "front", monkeypatch) == []
    assert _start(_Client(known=("Front", "Back")), "Side", monkeypatch) == []
    assert _start(_Client(known=("",)), "", monkeypatch) == []


def test_unknown_task_is_looked_up_on_the_mower(monkeypatch):
    client = _Client(after_sync=("New",))
    monkeypatch.setattr(daemon, "TASK_LIST_TIMEOUT_S", 5.0)
    asyncio.run(daemon.handle_command(client, "Luba", "start_saved_task", "New"))
    assert client.syncs == 1
    assert client.sent == [("single_schedule", {"plan_id": "id-0-New"})]


def test_newer_command_wins_while_waiting(monkeypatch):
    client = _Client(after_sync=("New",))
    monkeypatch.setattr(daemon, "TASK_LIST_TIMEOUT_S", 5.0)

    async def both():
        start = asyncio.create_task(daemon.handle_command(client, "Luba", "start_saved_task", "New"))
        await asyncio.sleep(0.1)
        await daemon.handle_command(client, "Luba", "return_to_dock", "1")
        await start

    asyncio.run(both())
    assert client.sent == [("return_to_dock", {})]


def test_task_names_are_published():
    out = daemon.extract_datapoints(_Box(map=_Box(plan=_plans("Front", "Back"))))
    assert out["tasks"] == "Back, Front"
    assert "tasks" not in daemon.extract_datapoints(_Box(map=_Box(plan={})))


def test_incomplete_task_list_never_starts(monkeypatch):
    client = _Client(known=("Front",))
    next(iter(client.device.map.plan.values())).total_plan_num = 2
    assert _start(client, "Front", monkeypatch) == []


def test_wait_stops_promptly_when_superseded(monkeypatch):
    client = _Client()
    monkeypatch.setattr(daemon, "TASK_LIST_TIMEOUT_S", 15.0)

    async def both():
        start = asyncio.create_task(daemon.handle_command(client, "Luba", "start_saved_task", "Missing"))
        await asyncio.sleep(0.1)
        await daemon.handle_command(client, "Luba", "pause", "1")
        await asyncio.wait_for(start, timeout=1.0)

    asyncio.run(both())
    assert client.sent == [("pause_execute_task", {})]


@pytest.mark.parametrize("command", ["move_forward", "move_back", "move_left", "move_right"])
def test_nudges_require_explicit_speed(command):
    client = _FakeClient()
    for payload in ("1", "", '{}', '{"speed":true}', '{"speed":-0.1}', '{"speed":0.5}', '{"speed":NaN}'):
        asyncio.run(daemon.handle_command(client, "Luba", command, payload))
    assert client.calls == []
    asyncio.run(daemon.handle_command(client, "Luba", command, '{"speed":0.2}'))
    axis = "angular" if command in ("move_left", "move_right") else "linear"
    assert client.calls == [("send_command_with_args", "Luba", command, {axis: 0.2})]
