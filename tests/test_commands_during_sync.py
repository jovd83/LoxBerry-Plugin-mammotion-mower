"""Commands during a running sync: real PyMammotion queue, a simulated mower cloud."""

import asyncio
import os
import time

import pytest
from test_daemon import daemon

pytestmark = pytest.mark.skipif(os.environ.get("MAMMOTION_HEADLESS_TEST") != "1",
                                reason="requires the isolated headless client environment")


@pytest.mark.parametrize(("command", "payload", "expected"), [
    ("pause", "1", "todev_taskctrl"),
    ("start_saved_task", "p1", "plan_task_execute"),
])
def test_command_does_not_wait_for_a_running_sync(monkeypatch, command, payload, expected):
    from pymammotion.client import MammotionClient
    from pymammotion.data.model.device import MowerDevice
    from pymammotion.device.handle import DeviceHandle
    from pymammotion.proto import LubaMsg, NavPlanJobSet
    from pymammotion.transport.base import (
        Transport,
        TransportAvailability,
        TransportType,
    )

    sent = []

    class Cloud(Transport):
        """Takes everything and never answers, so the sync keeps running."""

        is_connected = True
        availability = TransportAvailability.CONNECTED
        transport_type = TransportType.CLOUD_ALIYUN

        async def connect(self):
            pass

        async def disconnect(self):
            pass

        async def send(self, payload, *_args, **_kwargs):
            nav = LubaMsg().parse(payload).nav
            sent.extend(k for k in ("todev_planjob_set", expected) if getattr(nav, k, None) is not None)

    async def until(predicate, timeout):
        end = time.monotonic() + timeout
        while not predicate() and time.monotonic() < end:
            await asyncio.sleep(0.02)
        return predicate()

    async def exercise():
        client = MammotionClient(ha_version="0.5.47")
        mower = MowerDevice(name="Luba-1")
        mower.map.plan["p1"] = NavPlanJobSet(plan_id="p1", task_name="Front lawn", total_plan_num=1)
        handle = DeviceHandle("dev1", "Luba-1", mower)
        await handle.add_transport(Cloud())
        handle.update_availability(TransportType.CLOUD_ALIYUN, TransportAvailability.CONNECTED)
        await client.device_registry.register(handle)
        await handle.start()
        try:
            await daemon.sync_tasks(client, "Luba-1")
            assert await until(lambda: "todev_planjob_set" in sent, 5), "the sync did not start"
            await daemon.handle_command(client, "Luba-1", command, payload)
            assert await until(lambda: expected in sent, 2), "the command waits for the sync"
            assert handle.queue.is_saga_active
        finally:
            await handle.stop()

    asyncio.run(exercise())
