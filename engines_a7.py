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
from typing import Optional, Dict, Any
from datetime import datetime, timezone

from indicators import IndicatorResult, Candle

logger = logging.getLogger("bot_a.engine.A7")


class EngineA7:
    """A7 — UTC Day-Open Drive engine."""

    def __init__(self, config: Any):
        self.config = config
        self.use_ema9 = str(config.A7_USE_EMA9).lower() == "true"
        self.use_ema21 = str(config.A7_USE_EMA21).lower() == "true"
        self.min_expansion_pct = float(config.A7_MIN_EXPANSION_PCT) / 100.0  # e.g., 0.5% = 0.005

    def _get_day_open(self, candles: list, target_ts: int) -> Optional[float]:
        """Get the UTC daily open price for the day of target_ts."""
        try:
            target_utc = datetime.fromtimestamp(target_ts, tz=timezone.utc)
            day_start = target_utc.replace(hour=0, minute=0, second=0, microsecond=0)
            day_start_ts = int(day_start.timestamp())
            day_end_ts = day_start_ts + 86400  # next day start

            # Find the first candle of the day (UTC daily open)
            day_candles = [
                c for c in candles
                if day_start_ts <= c.timestamp < day_end_ts
            ]

            if not day_candles:
                return None

            # Sort by timestamp ascending
            day_candles.sort(key=lambda c: c.timestamp)
            return day_candles[0].open

        except Exception as e:
            logger.error("A7 day open computation error: %s", e, exc_info=True)
            return None

    def evaluate(self, candle: Candle, all_candles: List[Candle],
                 indicators: IndicatorResult) -> Optional[EngineResult]:
        """Evaluate A7 UTC Day-Open Drive.

        Detect directional acceptance and expansion away from the UTC daily open.

        Returns EngineResult if conditions met, None otherwise.
        """
        try:
            # Get UTC daily open
            day_open = self._get_day_open(all_candles, candle.timestamp)

            if day_open is None or day_open <= 0:
                logger.debug("A7: Could not determine day open")
                return None

            # Current price relative to day open
            current_price = candle.close
            expansion_pct = abs(current_price - day_open) / day_open if day_open > 0 else 0

            # Minimum expansion required
            if expansion_pct < self.min_expansion_pct:
                logger.debug("A7: Insufficient expansion (%s%%, min %s%%)",
                             expansion_pct * 100, self.min_expansion_pct * 100)
                return None

            # Determine direction: expansion away from open
            if current_price > day_open:
                direction = "LONG"
            elif current_price < day_open:
                direction = "SHORT"
            else:
                return None  # exactly at open — no drive

            # "Directional acceptance" — price should be sustained away from open,
            # not just a quick spike back. Check recent candles:
            # Most recent candles should be on the same side of the open
            recent_candles = all_candles[-5:]  # last 5 candles
            same_side_count = sum(1 for c in recent_candles
                                  if (c.close > day_open and direction == "LONG") or
                                     (c.close < day_open and direction == "SHORT"))

            if same_side_count < 3:  # at least 3 of last 5 on same side
                logger.debug("A7: Insufficient directional acceptance (%d/5 candles on same side)",
                             same_side_count)
                return None

            # EMA confirmation (optional per config)
            ema_confirm = True
            if self.use_ema9 and not np.isnan(indicators.ema_9):
                if direction == "LONG" and candle.close < indicators.ema_9:
                    ema_confirm = False
                elif direction == "SHORT" and candle.close > indicators.ema_9:
                    ema_confirm = False

            if self.use_ema21 and not np.isnan(indicators.ema_21):
                if direction == "LONG" and candle.close < indicators.ema_21:
                    ema_confirm = False
                elif direction == "SHORT" and candle.close > indicators.ema_21:
                    ema_confirm = False

            # Compute score (1-10 scale)
            base_score = 6.0
            if ema_confirm:
                base_score += 1.0
            # Boost for stronger expansion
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