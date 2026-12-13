"""Regression tests for isolated Momentum and Breakout bot deployments."""
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from config import Config
from engines import EngineSuite
from state_store import StateStore


@pytest.mark.parametrize(
    ("group", "expected"),
    [
        ("momentum", ("A1", "A2", "A5", "A8")),
        ("breakout", ("A3", "A4", "A6", "A7")),
    ],
)
def test_engine_suite_loads_only_its_assigned_four_engines(group, expected):
    suite = EngineSuite(replace(Config(), ENGINE_GROUP=group))
    assert tuple(engine.engine_name for engine in suite.engines) == expected
    assert len(suite.engines) == 4


def test_unknown_engine_group_fails_closed():
    with pytest.raises(ValueError, match="ENGINE_GROUP"):
        EngineSuite(replace(Config(), ENGINE_GROUP="all"))


def test_notification_identity_is_namespaced_per_bot():
    signal = Mock()
    signal.symbol = "BTCUSD"
    signal.engine_name = "A1+A2"
    signal.direction = "LONG"
    signal.candle_time = 1_765_000_000
    signal.details = "qualified setup"

    momentum = StateStore.__new__(StateStore)
    momentum.config = SimpleNamespace(BOT_ID="momentum")
    breakout = StateStore.__new__(StateStore)
    breakout.config = SimpleNamespace(BOT_ID="breakout")

    momentum_key, _ = momentum.notification_identity(signal, "5m")
    breakout_key, _ = breakout.notification_identity(signal, "5m")
    same_bot_key, _ = momentum.notification_identity(signal, "5m")

    assert momentum_key != breakout_key
    assert momentum_key == same_bot_key


def test_notification_identity_changes_for_new_candle():
    signal = Mock()
    signal.symbol = "BTCUSD"
    signal.engine_name = "A1"
    signal.direction = "LONG"
    signal.candle_time = 1_765_000_000
    signal.details = "qualified setup"

    store = StateStore.__new__(StateStore)
    store.config = SimpleNamespace(BOT_ID="momentum")
    first, _ = store.notification_identity(signal, "5m")
    signal.candle_time += 300
    second, _ = store.notification_identity(signal, "5m")

    assert first != second
