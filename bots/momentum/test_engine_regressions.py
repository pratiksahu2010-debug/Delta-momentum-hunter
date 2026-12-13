"""Regression tests for the P0/P1 signal-engine corrections."""
from datetime import datetime, timezone
from dataclasses import replace
import time

from config import Config
from data_feed import Candle
from indicators import IndicatorResult
from engines_a1 import EngineA1
from engines_a2 import EngineA2
from engines_a3 import EngineA3
from engines_a4 import EngineA4
from engines_a5 import EngineA5
from engines_a6 import EngineA6
from engines_a8 import EngineA8
from engines_a7 import EngineA7
from backtest import BacktestConfig, BacktestEngine
from engines import EngineSuite
from indicators import IndicatorSuite


def indicators(**overrides):
    values = dict(
        atr=10.0, roc_5=4.0, roc_10=5.0, ema_9=1000.0, ema_21=999.0,
        bb_upper=1010.0, bb_middle=1000.0, bb_lower=990.0,
        bb_width=0.04, bb_percent=0.8, vwap=999.0,
        candle_body=10.0, candle_range=16.0, close_location=0.7,
        rel_volume=2.0, typical_price=1000.0, atr_pct=0.01,
    )
    values.update(overrides)
    return IndicatorResult(**values)


def candle(ts, open_=1000.0, high=1005.0, low=995.0,
           close=1002.0, volume=100.0, symbol="BTCUSD"):
    return Candle(ts, open_, high, low, close, volume, symbol)


def test_a1_uses_price_displacement_over_atr():
    cfg = Config()
    engine = EngineA1(cfg)
    bar = candle(300, open_=990, high=1005, low=989, close=1000)
    result = engine.evaluate(bar, indicators())
    assert result is not None
    assert result.direction == "LONG"
    # 4% ROC at a 1,000 price is a ~38.5 price move, or ~3.85 ATR.
    assert "displacement_atr=3.85" in result.details


def test_a2_min_body_pct_is_percent_of_price():
    cfg = Config()
    engine = EngineA2(cfg)
    bar = candle(300, open_=1000, high=1008, low=999, close=1007)
    result = engine.evaluate(bar, indicators(
        candle_body=7.0, candle_range=9.0, close_location=7.0/9.0,
        rel_volume=2.1,
    ))
    assert result is not None and result.conditions_met
    # A small 0.1% price body must not pass a configured 0.5% price threshold.
    small = candle(300, open_=1000, high=1002, low=999, close=1001)
    assert engine.evaluate(small, indicators(
        candle_body=1.0, candle_range=2.0, close_location=0.5,
        rel_volume=2.1,
    )) is None


def test_a3_only_fires_on_a_fresh_level_cross():
    engine = EngineA3(Config())
    engine._get_prior_day_levels = lambda *args: {"pdh": 100.0, "pdl": 80.0}
    engine._get_prior_week_levels = lambda *args: None
    previous = candle(300, open_=100, high=102, low=100, close=101)
    current = candle(600, open_=101, high=103, low=100, close=102)
    assert engine.evaluate(current, [previous, current]) is None
    previous = candle(300, open_=99, high=100, low=98, close=99)
    current = candle(600, open_=99, high=102, low=99, close=101)
    result = engine.evaluate(current, [previous, current])
    assert result is not None and result.direction == "LONG"


def test_a4_compares_each_close_with_its_own_vwap():
    engine = EngineA4(Config())
    start = (int(time.time()) // 86400) * 86400
    bars = [candle(start + i * 300, 99, 100, 98, 99, 10) for i in range(20)]
    current = candle(start + 20 * 300, 101, 103, 100, 102, 10)
    result = engine.evaluate(current, bars + [current])
    assert result is not None and result.direction == "LONG"
    assert "previous_vwap=" in result.details


def test_a5_uses_configured_rolling_window_not_fixed_width():
    engine = EngineA5(Config())
    start = (int(time.time()) // 86400) * 86400
    history = []
    for i in range(80):
        close = 1000.0 + (i % 7) * 0.2 + i * 0.01
        history.append(candle(start + i * 300, close-0.1, close+0.2, close-0.2, close))
    threshold = engine._rolling_squeeze_threshold(history)
    assert threshold is not None and threshold > 0


def test_a6_one_shot_suppresses_second_breakout_same_utc_day():
    engine = EngineA6(Config())
    start = (int(time.time()) // 86400) * 86400
    history = [
        candle(start + i * 300, 100, 101, 99, 100, 10)
        for i in range(24)
    ]
    first = candle(start + 7200, 100, 103, 100, 102, 10)
    result = engine.evaluate(first, history + [first])
    assert result is not None and result.direction == "LONG"
    pullback = candle(start + 7500, 101, 102, 100, 100.5, 10)
    recross = candle(start + 7800, 100.5, 103, 100, 102, 10)
    assert engine.evaluate(pullback, history + [first, pullback]) is None
    assert engine.evaluate(recross, history + [first, pullback, recross]) is None


def test_a6_retest_mode_waits_for_boundary_retest():
    cfg = replace(Config(), A6_RETEST_ENABLED=True)
    engine = EngineA6(cfg)
    start = (int(time.time()) // 86400) * 86400
    history = [
        candle(start + i * 300, 100, 101, 99, 100, 10)
        for i in range(24)
    ]
    breakout = candle(start + 7200, 100, 103, 100, 102, 10)
    assert engine.evaluate(breakout, history + [breakout]) is None
    retest = candle(start + 7500, 101, 103, 100.9, 102, 10)
    result = engine.evaluate(retest, history + [breakout, retest])
    assert result is not None and result.direction == "LONG"
    assert "retest" in result.details


def test_a8_reads_daily_baseline_from_daily_candles_argument():
    engine = EngineA8(Config())
    current_day = (int(time.time()) // 86400) * 86400
    daily = [
        candle(current_day - i * 86400, 100, 110, 90, 100, 100)
        for i in range(1, 21)
    ]
    ranges = engine._get_daily_ranges([], current_day + 300, daily)
    assert len(ranges) == 20
    assert all(value == 20 for value in ranges)



def test_backtest_uses_next_open_and_counts_partial_exit_conservatively():
    cfg = Config()
    suite = EngineSuite(cfg)
    indicator_suite = IndicatorSuite(cfg)
    backtester = BacktestEngine(BacktestConfig(), None, suite, indicator_suite)
    signal = type("Signal", (), {
        "symbol": "BTCUSD",
        "engine_name": "A1",
        "direction": "LONG",
        "indicators_ctx": {
            "entry_price": 100.0,
            "entry_atr": 1.0,
            "risk_sl": 98.0,
            "risk_tp1": 102.0,
            "risk_tp2": 104.0,
        },
    })()
    future = [
        candle(600, 100, 102.5, 99.5, 102.0),
        candle(900, 102, 105.0, 101.0, 104.0),
    ]
    trade = backtester._simulate_trade(signal, 100.0, 600, future, [])
    assert trade is not None
    assert trade.entry_price > 100.0  # adverse entry slippage
    assert trade.exit_reason in ("tp2", "backtest_end_after_tp1", "sl_after_tp1")
    assert trade.fees_paid > 0
    assert trade.pnl_after_fees < trade.pnl_pct


def test_backtest_stop_first_when_stop_and_target_hit_same_bar():
    cfg = Config()
    suite = EngineSuite(cfg)
    indicator_suite = IndicatorSuite(cfg)
    backtester = BacktestEngine(BacktestConfig(), None, suite, indicator_suite)
    signal = type("Signal", (), {
        "symbol": "BTCUSD",
        "engine_name": "A3",
        "direction": "LONG",
        "indicators_ctx": {
            "entry_price": 100.0,
            "entry_atr": 1.0,
            "risk_sl": 98.0,
            "risk_tp1": 102.0,
            "risk_tp2": 104.0,
        },
    })()
    both_hit = candle(600, 100, 103, 97, 101)
    trade = backtester._simulate_trade(signal, 100.0, 600, [both_hit], [])
    assert trade is not None
    assert trade.exit_reason == "sl_stop_first"
    assert trade.pnl_after_fees < 0


def test_backtest_metrics_compound_equity_and_split_direction():
    cfg = Config()
    backtester = BacktestEngine(
        BacktestConfig(), None, EngineSuite(cfg), IndicatorSuite(cfg)
    )
    first = type("TradeRow", (), {
        "pnl_after_fees": 0.10, "exit_time": 1, "symbol": "BTCUSD",
        "entry_time": 0, "engine_name": "A1", "direction": "LONG",
    })()
    second = type("TradeRow", (), {
        "pnl_after_fees": -0.05, "exit_time": 2, "symbol": "BTCUSD",
        "entry_time": 1, "engine_name": "A3", "direction": "SHORT",
    })()
    metrics = backtester._compute_metrics([first, second])
    assert metrics["total_trades"] == 2
    assert metrics["direction_metrics"]["LONG"]["trades"] == 1
    assert metrics["direction_metrics"]["SHORT"]["trades"] == 1
    assert metrics["max_drawdown_pct"] > 0



def test_backtest_fetches_both_resolutions_in_one_async_session():
    class FakeFeed:
        def __init__(self):
            self.calls = []
            self.closed = False

        async def fetch_candle_history(self, symbol, interval, start, end):
            self.calls.append(interval)
            return [candle(start, 100, 101, 99, 100)]

        async def close(self):
            self.closed = True

    cfg = Config()
    feed = FakeFeed()
    backtester = BacktestEngine(
        BacktestConfig(), feed, EngineSuite(cfg), IndicatorSuite(cfg)
    )
    five, daily = backtester._await(
        backtester._fetch_pair_async("BTCUSD", 300, 86400, 172800)
    )
    assert len(five) == 1 and len(daily) == 1
    assert feed.calls == ["5m", "1d"]
    assert feed.closed



def test_a7_refuses_partial_day_proxy_for_utc_open():
    engine = EngineA7(Config())
    day_start = (int(time.time()) // 86400) * 86400
    partial_history = [candle(day_start + 3600, 100, 102, 99, 101)]
    assert engine._get_day_open(partial_history, day_start + 3600) is None
    daily_bar = candle(day_start, 98, 105, 97, 102)
    assert engine._get_day_open(
        partial_history, day_start + 3600, [daily_bar]
    ) == 98.0


def test_a4_refuses_partial_utc_day_vwap_history():
    engine = EngineA4(Config())
    day_start = (int(time.time()) // 86400) * 86400
    history = [
        candle(day_start + 3600 + i * 300, 99, 100, 98, 99, 10)
        for i in range(20)
    ]
    current = candle(day_start + 9600, 101, 103, 100, 102, 10)
    assert engine.evaluate(current, history + [current]) is None


def test_a8_refuses_partial_developing_utc_day_range():
    engine = EngineA8(Config())
    engine._get_daily_ranges = lambda *args: [20.0] * engine.compare_last
    day_start = (int(time.time()) // 86400) * 86400
    history = [
        candle(day_start + 3600 + i * 300, 100, 103, 99, 102)
        for i in range(20)
    ]
    current = candle(day_start + 9600, 102, 110, 101, 109)
    assert engine.evaluate(current, history + [current]) is None
