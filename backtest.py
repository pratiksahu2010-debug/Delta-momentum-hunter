"""
backtest.py — Backtesting engine with next-open fills, fees/slippage, stop-first handling.

Per main requirements and Bot A doc:
- Backtests enter at next candle open (live reference entry may be signal close)
- Include fees and slippage
- If SL and target hit in one candle, use stop-first unless lower-timeframe evidence proves sequence
- Validate each engine LONG and SHORT, no-lookahead, event re-arming, ORB integrity, squeeze one-shot behaviour
- Report trade count, win rate, net expectancy, profit factor, max drawdown, average win/loss, per-symbol and per-engine results, consolidated portfolio results
"""

import logging
import numpy as np
import pandas as pd
from typing import List, Dict, Any, Optional
from dataclasses import dataclass
from datetime import datetime, timezone

logger = logging.getLogger("bot_a.backtest")


@dataclass
class BacktestConfig:
    """Configuration for backtesting."""
    # Fees and slippage
    fee_rate: float = 0.0004  # 0.04% per side (maker/taker average)
    slippage_bps: float = 2.0  # 2 basis points slippage per fill

    # Stop/target
    default_sl_atr_mult: float = 1.5  # max stop distance 1.5 ATR (per Bot A)
    default_target_r: float = 1.5  # T1 = 1.5R
    partial_exit_pct: float = 0.4  # 40% partial at T1
    trailing_ema: int = 9  # EMA9 trailing for remainder

    # Time stop
    time_stop_candles: int = 8  # 8 completed 5m candles if not progressed

    # Engine config
    min_warmup_candles: int = 100


@dataclass
class Trade:
    """Represents a completed trade from backtest."""
    symbol: str
    engine_name: str
    direction: str
    entry_time: int
    entry_price: float
    exit_time: int
    exit_price: float
    exit_reason: str  # 'sl', 'target', 'trailing', 'time_stop', 'partial'
    pnl_pct: float
    pnl_after_fees: float
    max_favorable_pct: float  # maximum favorable excursion
    max_adverse_pct: float    # maximum adverse excursion
    duration_candles: int
    fees_paid: float
    indicators_at_entry: Dict[str, Any]  # indicator values at signal time
    feedback: Optional[str] = None  # from Telegram feedback


class BacktestEngine:
    """Run backtests with proper event-driven logic."""

    def __init__(self, config: BacktestConfig, data_feed: Any, engines: Any, indicators: Any):
        self.config = config
        self.data_feed = data_feed
        self.engines = engines
        self.indicators = indicators

    def run(
        self,
        symbols: List[str],
        start_time: int,
        end_time: int,
    ) -> Dict[str, Any]:
        """Run backtest on historical data for given symbols and time range.

        Returns dict with trade list and portfolio metrics.
        """
        all_trades: List[Trade] = []

        for symbol in symbols:
            logger.info("Backtesting %s...", symbol)
            trades = self._backtest_symbol(symbol, start_time, end_time)
            all_trades.extend(trades)
            logger.info("  -> %d trades for %s", len(trades), symbol)

        # Compute portfolio metrics
        metrics = self._compute_metrics(all_trades)

        return {
            "trades": all_trades,
            "metrics": metrics,
            "config": self.config.__dict__,
        }

    def _backtest_symbol(
        self,
        symbol: str,
        start_time: int,
        end_time: int,
    ) -> List[Trade]:
        """Backtest a single symbol."""
        trades = []

        # Fetch historical candles
        candles = self.data_feed.fetch_candle_history(symbol, "5m", start_time, end_time)
        if not candles or len(candles) < self.config.min_warmup_candles:
            logger.warning("Insufficient candles for %s (%d)", symbol, len(candles) if candles else 0)
            return []

        # Convert to list for indexing
        candles_list = list(candles)

        # Walk through candles sequentially (no lookahead)
        for i in range(self.config.min_warmup_candles, len(candles_list) - 1):
            candle = candles_list[i]
            prior_candles = candles_list[:i+1]  # inclusive of current

            # Compute indicators at this point
            ind = self.indicators.compute_all(symbol, candle)
            if self._is_invalid_indicators(ind):
                continue

            # Evaluate all engines at this candle
            ctx = {
                "candle": candle,
                "indicators": ind,
                "timestamp": candle.timestamp,
                "symbol": symbol,
            }
            engine_results = self.engines.evaluate_all(symbol, ctx)

            # Aggregate through orchestrator
            aggregated = self.orchestrator.aggregate(engine_results, ctx)

            if not aggregated.signals:
                continue

            # Process each signal
            for signal in aggregated.signals:
                # Determine if we should enter (next candle open)
                if i + 1 >= len(candles_list):
                    break

                next_candle = candles_list[i + 1]
                entry_price = next_candle.open
                entry_time = next_candle.timestamp

                # Run the trade forward
                trade = self._simulate_trade(
                    signal, entry_price, entry_time, candles_list[i+1:], prior_candles
                )
                if trade:
                    trades.append(trade)

        return trades

    def _is_invalid_indicators(self, ind) -> bool:
        """Check if indicators have NaN values."""
        import math
        for attr in ['atr', 'roc_5', 'ema_9', 'ema_21', 'bb_upper', 'bb_lower', 'vwap']:
            val = getattr(ind, attr, None)
            if val is None or (isinstance(val, float) and math.isnan(val)):
                return True
        return False

    def _simulate_trade(
        self,
        signal: Any,
        entry_price: float,
        entry_time: int,
        future_candles: List[Any],
        prior_candles: List[Any],
    ) -> Optional[Trade]:
        """Simulate a trade forward from entry."""
        direction = signal.direction
        atr = signal.indicators.atr if hasattr(signal, 'indicators') else None

        # Get ATR from indicators if available
        if atr is None or np.isnan(atr):
            # Estimate from recent candles
            atr = self._estimate_atr(prior_candles[-20:])

        # Stop loss: structural ATR stop around breakout/trigger structure
        # Default maximum stop distance 1.5 ATR
        sl_distance = atr * self.config.default_sl_atr_mult
        if direction == "LONG":
            sl_price = entry_price - sl_distance
        else:
            sl_price = entry_price + sl_distance

        # Target: T1 = 1.5R
        target_distance = sl_distance * self.config.default_target_r
        if direction == "LONG":
            target_price = entry_price + target_distance
        else:
            target_price = entry_price - target_distance

        # Partial exit at T1
        partial_pct = self.config.partial_exit_pct

        # Track MFE/MAE
        max_favorable = 0.0
        max_adverse = 0.0

        remaining_position = 1.0
        partial_exit_done = False
        trailing_sl = sl_price

        for j, candle in enumerate(future_candles):
            # Update MFE/MAE
            if direction == "LONG":
                favorable = (candle.high - entry_price) / entry_price
                adverse = (entry_price - candle.low) / entry_price
            else:
                favorable = (entry_price - candle.low) / entry_price
                adverse = (candle.high - entry_price) / entry_price

            max_favorable = max(max_favorable, favorable)
            max_adverse = max(max_adverse, adverse)

            # Check stop loss hit (using candle low/high, stop-first if both hit)
            sl_hit = False
            target_hit = False

            if direction == "LONG":
                if candle.low <= trailing_sl:
                    sl_hit = True
                if candle.high >= target_price and not partial_exit_done:
                    target_hit = True
                if candle.high >= target_price and partial_exit_done:
                    # Full target for remainder
                    target_hit = True
            else:
                if candle.high >= trailing_sl:
                    sl_hit = True
                if candle.low <= target_price and not partial_exit_done:
                    target_hit = True
                if candle.low <= target_price and partial_exit_done:
                    target_hit = True

            # Stop-first rule: if both SL and target hit in same candle, use stop-first
            if sl_hit and target_hit:
                # Per Bot A doc: "If SL and target hit in one candle, use stop-first
                # unless lower-timeframe evidence proves sequence."
                # We don't have lower-TF evidence, so stop-first.
                exit_price = trailing_sl
                exit_reason = "sl_stop_first"
                exit_time = candle.timestamp
                break

            # Partial target hit
            if target_hit and not partial_exit_done:
                # Close partial position at target
                partial_exit_price = target_price
                # Update trailing stop for remainder: EMA9/Chandelier-style
                if direction == "LONG":
                    # Trail below recent low or EMA9
                    trailing_sl = max(trailing_sl, candle.low * 0.995)  # simple trail
                else:
                    trailing_sl = min(trailing_sl, candle.high * 1.005)

                remaining_position = 1.0 - partial_pct
                partial_exit_done = True
                continue

            # Full stop hit (or full target for remainder)
            if sl_hit or (target_hit and partial_exit_done):
                if sl_hit:
                    exit_price = trailing_sl
                    exit_reason = "sl"
                else:
                    exit_price = target_price
                    exit_reason = "target_full"

                exit_time = candle.timestamp
                break

            # Time stop: if trade hasn't progressed adequately after N candles
            if j >= self.config.time_stop_candles:
                # Check if price moved favorably by at least 0.5R
                min_progress = sl_distance * 0.5
                if direction == "LONG":
                    current_progress = candle.close - entry_price
                else:
                    current_progress = entry_price - candle.close

                if current_progress < min_progress:
                    # Exit at current close
                    exit_price = candle.close
                    exit_reason = "time_stop"
                    exit_time = candle.timestamp
                    break

        else:
            # Loop completed without exit — exit at last candle close
            if future_candles:
                exit_price = future_candles[-1].close
                exit_time = future_candles[-1].timestamp
                exit_reason = "backtest_end"
            else:
                return None

        # Calculate P&L
        if direction == "LONG":
            gross_pnl_pct = (exit_price - entry_price) / entry_price
        else:
            gross_pnl_pct = (entry_price - exit_price) / entry_price

        # Fees: entry + exit (or partial exits)
        num_fills = 1 + (1 if partial_exit_done else 0)
        fees_pct = self.config.fee_rate * num_fills
        slippage_pct = self.config.slippage_bps / 10000 * num_fills
        total_cost_pct = fees_pct + slippage_pct

        net_pnl_pct = gross_pnl_pct - total_cost_pct

        # Store indicator values at signal time
        indicators_at_entry = {
            "atr": signal.indicators.atr,
            "roc_5": signal.indicators.roc_5,
            "roc_10": signal.indicators.roc_10,
            "ema_9": signal.indicators.ema_9,
            "ema_21": signal.indicators.ema_21,
            "bb_upper": signal.indicators.bb_upper,
            "bb_middle": signal.indicators.bb_middle,
            "bb_lower": signal.indicators.bb_lower,
            "bb_width": signal.indicators.bb_width,
            "bb_percent": signal.indicators.bb_percent,
            "vwap": signal.indicators.vwap,
            "candle_body": signal.indicators.candle_body,
            "candle_range": signal.indicators.candle_range,
            "close_location": signal.indicators.close_location,
            "rel_volume": signal.indicators.rel_volume,
            "typical_price": signal.indicators.typical_price,
            "atr_pct": signal.indicators.atr_pct,
        }

        trade = Trade(
            symbol=signal.symbol,
            engine_name=signal.engine_name,
            direction=direction,
            entry_time=entry_time,
            entry_price=entry_price,
            exit_time=exit_time,
            exit_price=exit_price,
            exit_reason=exit_reason,
            pnl_pct=gross_pnl_pct,
            pnl_after_fees=net_pnl_pct,
            max_favorable_pct=max_favorable,
            max_adverse_pct=max_adverse,
            duration_candles=j + 1 if 'j' in locals() else 0,
            fees_paid=total_cost_pct,
            indicators_at_entry=indicators_at_entry,
        )

        return trade

    def _estimate_atr(self, candles: List[Any]) -> float:
        """Estimate ATR from a list of candles."""
        if not candles or len(candles) < 2:
            return 0.0

        trs = []
        prev_close = candles[0].close
        for c in candles:
            tr = max(
                c.high - c.low,
                abs(c.high - prev_close),
                abs(c.low - prev_close),
            )
            trs.append(tr)
            prev_close = c.close

        return float(np.mean(trs))

    def _compute_metrics(self, trades: List[Trade]) -> Dict[str, Any]:
        """Compute portfolio metrics from trade list."""
        if not trades:
            return {}

        total_trades = len(trades)
        winning = [t for t in trades if t.pnl_after_fees > 0]
        losing = [t for t in trades if t.pnl_after_fees <= 0]

        win_count = len(winning)
        loss_count = len(losing)
        win_rate = win_count / total_trades if total_trades > 0 else 0

        avg_win = np.mean([t.pnl_after_fees for t in winning]) if winning else 0
        avg_loss = np.mean([t.pnl_after_fees for t in losing]) if losing else 0

        gross_profit = sum(t.pnl_after_fees for t in winning)
        gross_loss = abs(sum(t.pnl_after_fees for t in losing))
        profit_factor = gross_profit / gross_loss if gross_loss > 0 else float('inf')

        net_expectancy = sum(t.pnl_after_fees for t in trades) / total_trades

        # Max drawdown
        equity_curve = []
        equity = 0.0
        peak = 0.0
        max_dd = 0.0
        for t in trades:
            equity += t.pnl_after_fees
            equity_curve.append(equity)
            peak = max(peak, equity)
            dd = peak - equity
            max_dd = max(max_dd, dd)

        max_drawdown_pct = max_dd

        # Per-engine metrics
        engine_metrics = {}
        for t in trades:
            e = t.engine_name
            if e not in engine_metrics:
                engine_metrics[e] = {"trades": [], "wins": 0, "losses": 0}
            engine_metrics[e]["trades"].append(t)
            if t.pnl_after_fees > 0:
                engine_metrics[e]["wins"] += 1
            else:
                engine_metrics[e]["losses"] += 1

        for e, m in engine_metrics.items():
            m["count"] = len(m["trades"])
            m["win_rate"] = m["wins"] / m["count"] if m["count"] > 0 else 0
            m["net_pnl"] = sum(t.pnl_after_fees for t in m["trades"])
            m["avg_win"] = np.mean([t.pnl_after_fees for t in m["trades"] if t.pnl_after_fees > 0]) if m["wins"] > 0 else 0
            m["avg_loss"] = np.mean([t.pnl_after_fees for t in m["trades"] if t.pnl_after_fees <= 0]) if m["losses"] > 0 else 0

        # Per-symbol metrics
        symbol_metrics = {}
        for t in trades:
            s = t.symbol
            if s not in symbol_metrics:
                symbol_metrics[s] = {"trades": [], "wins": 0, "losses": 0}
            symbol_metrics[s]["trades"].append(t)
            if t.pnl_after_fees > 0:
                symbol_metrics[s]["wins"] += 1
            else:
                symbol_metrics[s]["losses"] += 1

        for s, m in symbol_metrics.items():
            m["count"] = len(m["trades"])
            m["win_rate"] = m["wins"] / m["count"] if m["count"] > 0 else 0
            m["net_pnl"] = sum(t.pnl_after_fees for t in m["trades"])

        return {
            "total_trades": total_trades,
            "win_count": win_count,
            "loss_count": loss_count,
            "win_rate": win_rate,
            "avg_win_pct": avg_win,
            "avg_loss_pct": avg_loss,
            "profit_factor": profit_factor,
            "net_expectancy_pct": net_expectancy,
            "max_drawdown_pct": max_drawdown_pct,
            "engine_metrics": {
                e: {k: v for k, v in m.items() if k != "trades"}
                for e, m in engine_metrics.items()
            },
            "symbol_metrics": {
                s: {k: v for k, v in m.items() if k != "trades"}
                for s, m in symbol_metrics.items()
            },
        }


# --- Factory ---

def create_backtest_engine(config: Any, data_feed: Any, engines: Any, indicators: Any, orchestrator: Any):
    """Create backtest engine with all dependencies."""
    bc = BacktestConfig()
    return BacktestEngine(bc, data_feed, engines, indicators)