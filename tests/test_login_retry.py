"""Login retries of the daemon: endless without a network, bounded otherwise."""

import asyncio
import socket

import pytest
from test_daemon import _Box, daemon


def run_daemon(monkeypatch, errors):
    """Run amain() with a cloud that fails with *errors*, then accepts the login.

    Returns (login attempts, published messages).
    """
    pm_module = pytest.importorskip("pymammotion.client")
    attempts = []
    published = []
    failures = iter(errors)

    class Client:
        def __init__(self, **_kw):
            self.device_registry = _Box(all_devices=[])

        async def login_and_initiate_cloud(self, *_args):
            attempts.append(1)
            error = next(failures, None)
            if error is not None:
                raise error
            asyncio.get_running_loop().call_later(0.05, daemon.signal.raise_signal, daemon.signal.SIGTERM)

        async def stop(self):
            pass

    mqtt = _Box(publish=lambda topic, payload, retain=False: published.append((topic, payload)),
                loop_stop=lambda: None, disconnect=lambda: None)
    config = dict(daemon.DEFAULT_CONFIG, enabled=True, account_email="a@example.com",
                  account_password="test-only", enable_commands=False, register_mqtt_subscription=False)
    real_wait_for = asyncio.wait_for

    async def no_waiting(awaitable, timeout):
        return await real_wait_for(awaitable, min(timeout, 0.01))

    monkeypatch.setattr(daemon, "load_config", lambda: config)
    monkeypatch.setattr(daemon, "build_mqtt_client", lambda _cfg: mqtt)
    monkeypatch.setattr(pm_module, "MammotionClient", Client)
    monkeypatch.setattr(daemon.asyncio, "wait_for", no_waiting)
    assert asyncio.run(daemon.amain()) == 0
    return len(attempts), published


def test_login_goes_on_until_the_network_is_back(monkeypatch):
    attempts, published = run_daemon(monkeypatch, [socket.gaierror(-3, "Temporary failure in name resolution")] * 40)
    assert attempts == 41
    # The outage is visible, and cleared after the login
    status = [payload for topic, payload in published if topic.endswith("/_status")]
    assert "error" in status and "online" in status[status.index("error"):]
    assert [payload for topic, payload in published if topic.endswith("/_last_error")][-1] == ""


def test_login_stays_bounded_if_the_server_refuses(monkeypatch):
    attempts, published = run_daemon(monkeypatch, [RuntimeError("Login failed")] * 40)
    assert attempts == 6
    assert published[-2:] == [("mammotion/_status", "error"), ("mammotion/_last_error", "Login failed")]


def test_outage_does_not_use_up_the_bounded_attempts(monkeypatch):
    errors = [ConnectionError("network is down")] * 20 + [RuntimeError("Login failed")] * 2
    attempts, _published = run_daemon(monkeypatch, errors)
    assert attempts == 23


def test_wrong_password_is_never_repeated(monkeypatch):
    attempts, published = run_daemon(monkeypatch, [RuntimeError("Account or password mismatch")] * 3)
    assert attempts == 1
    assert ("mammotion/_status", "auth_failed") in published
