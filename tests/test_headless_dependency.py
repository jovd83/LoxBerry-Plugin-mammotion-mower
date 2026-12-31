"""Normal serialization and dependency checks for the plugin's headless client."""

import importlib
import importlib.metadata
import importlib.util
import json
import os

import pytest
from packaging.requirements import Requirement

pytestmark = pytest.mark.skipif(os.environ.get("MAMMOTION_HEADLESS_TEST") != "1",
                                reason="requires the isolated headless client environment")


def test_vulnerable_backends_are_not_installed():
    assert importlib.util.find_spec("orjson") is None
    assert importlib.util.find_spec("PIL") is None
    assert importlib.util.find_spec("webrtc_models") is None


def test_headless_metadata_does_not_require_vulnerable_backends():
    assert importlib.metadata.version("pymammotion") == "0.12.0+loxberry.1"
    required = [Requirement(r) for r in importlib.metadata.requires("pymammotion")]
    active = {r.name.lower() for r in required if r.marker is None or r.marker.evaluate({"extra": ""})}
    assert "orjson" not in active
    assert "pillow" not in active
    assert "webrtc-models" not in active


def test_cloud_models_use_standard_json_and_keep_aliases():
    from pymammotion.http.model.http import MQTTConnection

    message = MQTTConnection.from_json(json.dumps({
        "host": "broker.example.invalid", "jwt": "test-only", "clientId": "mower-1", "username": "Gärten"}))
    assert message.client_id == "mower-1"
    assert message.username == "Gärten"
    assert MQTTConnection.from_json(message.to_json()) == message
    assert MQTTConnection.from_json(message.to_jsonb()) == message


def test_mower_json_keeps_integer_map_keys_and_round_trips():
    from pymammotion.data.model.device import MowerDevice
    from pymammotion.data.model.hash_list import FrameList

    mower = MowerDevice(name="Luba-1")
    mower.map.area[42] = FrameList()
    encoded = mower.to_jsonb()
    assert isinstance(encoded, bytes)
    restored = MowerDevice.from_json(encoded)
    assert restored.name == mower.name
    assert 42 in restored.map.area
    assert json.loads(restored.to_json()) == json.loads(encoded)


def test_partial_property_json_decodes_without_orjson():
    from pymammotion.data.mqtt.mammotion_properties import DeviceProperties

    props = DeviceProperties.from_json('{"batteryPercentage":87,"knifeHeight":30}')
    assert props.battery_percentage == 87
    assert props.knife_height == 30
    assert DeviceProperties.from_json(props.to_json()) == props


def test_all_migrated_json_models_import_without_native_backends():
    dist = importlib.metadata.distribution("pymammotion")
    manifest = json.loads(dist.read_text("LOXBERRY_BUILD.json"))
    assert manifest["upstream_version"] == "0.12.0"
    assert len(manifest["changed_model_modules"]) == 35
    for path in manifest["changed_model_modules"]:
        importlib.import_module(path.removesuffix(".py").replace("/", "."))
