"""Validate command adapters against the installed PyMammotion implementation."""

import inspect

import pytest
from test_daemon import daemon


def test_all_command_adapters_match_real_library():
    module = pytest.importorskip("pymammotion.mammotion.commands.mammotion_command")
    client_module = pytest.importorskip("pymammotion.client")
    builder = module.MammotionCommand("Luba-1", 1)
    for name, (method, adapter) in daemon.COMMAND_MAP.items():
        kwargs = adapter('{"speed":0.2}' if name.startswith("move_") else "1")
        if method in daemon.CLIENT_METHODS:
            inspect.signature(getattr(client_module.MammotionClient, method)).bind(None, "Luba-1", **kwargs)
        else:
            encoded = getattr(builder, method)(**kwargs)
            assert isinstance(encoded, bytes) and encoded, name
    assert builder.single_schedule(plan_id="saved-plan-id")
