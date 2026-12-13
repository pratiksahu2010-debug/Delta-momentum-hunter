"""
engines_a7.py — A7: UTC Day-Open Drive engine.

Crypto trades continuously; use UTC daily open as reference, not conventional
overnight gap logic. Detect directional acceptance and expansion away from the
open.

From Bot A doc:
"A7 — UTC Day-Open Drive: Crypto trades continuously; use UTC daily open as
reference, not conventional overnight gap logic. Detect directional acceptance
and expansion away from the open."
"""

import logging
import numpy as np
import os
from typing import Optional, Dict, Any, List
from datetime import datetime, timezone

from indicators import IndicatorResult
from data_feed import Candle
from engines import EngineResult

logger = logging.getLogger("bot_a.engine.A7")


class EngineA7:
    """A7 — UTC Day-Open Drive engine."""

    def __init__(self, config: Any):
        self.config = config
        self.use_ema9 = str(config.A7_USE_EMA9).lower() == "true"
        self.use_ema21 = str(config.A7_USE_EMA21).lower() == "true"
        self.min_expansion_pct = float(config.A7_MIN_EXPANSION_PCT) / 100.0

    def _get_day_open(self, candles: List[Candle], target_ts: int,
                      daily_candles: Optional[List[Candle]] = None) -> Optional[float]:
        """Get the UTC daily open price for the day of target_ts."""
        try:
            target_utc = datetime.fromtimestamp(target_ts, tz=timezone.utc)
            day_start = target_utc.replace(hour=0, minute=0, second=0, microsecond=0)
            day_start_ts = int(day_start.timestamp())
            day_end_ts = day_start_ts + 86400

            if daily_candles is not None:
                daily_bar = next(
                    (bar for bar in daily_candles
                     if int(bar.timestamp) == day_start_ts),
                    None,
                )
                if daily_bar is not None and daily_bar.open > 0:
                    return float(daily_bar.open)

            day_candles = sorted(
                [c for c in candles if day_start_ts <= c.timestamp < day_end_ts],
                key=lambda c: c.timestamp,
            )
            # Never mistake the first fetched intraday candle for the UTC
            # day open. If the true opening bar is missing, disable A7.
            if not day_candles or day_candles[0].timestamp > day_start_ts + 300:
                logger.debug("A7: UTC day-open candle is missing; refusing partial-day proxy")
                return None
            return day_candles[0].open

        except Exception as e:
            logger.error("A7 day open computation error: %s", e, exc_info=True)
            return None

    def evaluate(self, candle: Candle, all_candles: List[Candle],
                 indicators: IndicatorResult,
                 daily_candles: Optional[List[Candle]] = None) -> Optional[EngineResult]:
        """Evaluate A7 UTC Day-Open Drive."""
        try:
            day_open = self._get_day_open(all_candles, candle.timestamp, daily_candles)

            if day_open is None or day_open <= 0:
                logger.debug("A7: Could not determine day open")
                return None

            current_price = candle.close
            expansion_pct = abs(current_price - day_open) / day_open if day_open > 0 else 0

            if expansion_pct < self.min_expansion_pct:
                logger.debug("A7: Insufficient expansion (%s%%, min %s%%)",
                             expansion_pct * 100, self.min_expansion_pct * 100)
                return None

            if current_price > day_open:
                direction = "LONG"
            elif current_price < day_open:
                direction = "SHORT"
            else:
                return None

            target_day = datetime.fromtimestamp(candle.timestamp, tz=timezone.utc).date()
            recent_candles = [bar for bar in all_candles if datetime.fromtimestamp(bar.timestamp, tz=timezone.utc).date() == target_day][-5:]
            if len(recent_candles) < 5:
                return None
            same_side_count = sum(1 for c in recent_candles
                                  if (c.close > day_open and direction == "LONG") or
                                     (c.close < day_open and direction == "SHORT"))

            if same_side_count < 3:
                logger.debug("A7: Insufficient directional acceptance (%d/5 candles on same side)",
                             same_side_count)
                return None

            ema_confirm = True
            if self.use_ema9:
                if not np.isfinite(indicators.ema_9):
                    return None
                if direction == "LONG" and candle.close < indicators.ema_9:
                    ema_confirm = False
                elif direction == "SHORT" and candle.close > indicators.ema_9:
                    ema_confirm = False

            if self.use_ema21:
                if not np.isfinite(indicators.ema_21):
                    return None
                if direction == "LONG" and candle.close < indicators.ema_21:
                    ema_confirm = False
                elif direction == "SHORT" and candle.close > indicators.ema_21:
                    ema_confirm = False

            base_score = 6.0
            if ema_confirm:
                base_score += 1.0
            if expansion_pct > self.min_expansion_pct * 2:
                base_score += 0.5

            score = min(base_score, 10.0)

            details = (
                f"A7 Day-Open Drive: dir={direction}, day_open={day_open:.2f}, "
                f"current={current_price:.2f}, expansion={expansion_pct*100:.2f}%, "
                f"acceptance={same_side_count}/5, ema_confirm={ema_confirm}"
            )

            timestamp = int(candle.timestamp)
            threshold = self._get_threshold(direction)

            return EngineResult(
                engine_name="A7",
                symbol=candle.symbol,
                direction=direction,
                candle_time=timestamp,
                threshold=threshold,
                score=score,
                conditions_met=True,
                details=details,
                timestamp=timestamp,
            )

        except Exception as e:
            logger.error("A7 evaluation error: %s", e, exc_info=True)
            return None

    def _get_threshold(self, direction: str) -> float:
        """Get threshold for the given direction."""
        base = float(os.environ.get("DEFAULT_ALERT_THRESHOLD", "7"))
        return base
