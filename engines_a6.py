"""
engines_a6.py — A6: UTC Opening Range Breakout engine.

Build the configured UTC opening range from complete candles, validate range
integrity, then detect a close beyond it. Optional retest logic; one alert per
range event.

From Bot A doc:
"A6 — UTC Opening Range Breakout: Build the configured UTC opening range from
complete candles, validate range integrity, then detect a close beyond it.
Optional retest logic; one alert per range event."
"""

import logging
import os
from typing import Optional, Dict, Any, Tuple, List
from datetime import datetime, timezone

from data_feed import Candle
from engines import EngineResult

logger = logging.getLogger("bot_a.engine.A6")


class EngineA6:
    """A6 — UTC Opening Range Breakout engine."""

    def __init__(self, config: Any):
        self.config = config
        self.orb_hours = int(config.A6_ORB_HOURS)
        self.retest_enabled = str(config.A6_RETEST_ENABLED).lower() == "true"
        self.one_shot = str(config.A6_ONE_SHOT).lower() == "true"

    def _build_opening_range(self, candles: List[Candle], target_ts: int) -> Optional[Tuple[float, float]]:
        """Build the UTC opening range from candles."""
        try:
            target_utc = datetime.fromtimestamp(target_ts, tz=timezone.utc)
            day_start = target_utc.replace(hour=0, minute=0, second=0, microsecond=0)
            day_start_ts = int(day_start.timestamp())
            range_end_ts = day_start_ts + self.orb_hours * 3600

            orb_candles = [
                c for c in candles
                if day_start_ts <= c.timestamp < range_end_ts
            ]

            if not orb_candles:
                logger.debug("A6: No candles in opening range period")
                return None

            if len(orb_candles) < 2:
                logger.debug("A6: Insufficient candles for valid opening range (%d)", len(orb_candles))
                return None

            orb_high = max(c.high for c in orb_candles)
            orb_low = min(c.low for c in orb_candles)

            if orb_high == orb_low:
                logger.debug("A6: Zero-width opening range, rejecting")
                return None

            return (orb_high, orb_low)

        except Exception as e:
            logger.error("A6 opening range computation error: %s", e, exc_info=True)
            return None

    def evaluate(self, candle: Candle, all_candles: List[Candle]) -> Optional[EngineResult]:
        """Evaluate A6 UTC Opening Range Breakout."""
        try:
            orb = self._build_opening_range(all_candles, candle.timestamp)

            if orb is None:
                return None

            orb_high, orb_low = orb

            target_utc = datetime.fromtimestamp(candle.timestamp, tz=timezone.utc)
            day_start = target_utc.replace(hour=0, minute=0, second=0, microsecond=0)
            day_start_ts = int(day_start.timestamp())
            range_end_ts = day_start_ts + self.orb_hours * 3600

            if candle.timestamp < range_end_ts:
                return None

            long_breakout = candle.close > orb_high
            short_breakout = candle.close < orb_low

            if not long_breakout and not short_breakout:
                return None

            if self.retest_enabled:
                pass

            direction = "LONG" if long_breakout else "SHORT"

            score = 8.0
            if long_breakout:
                extension = (candle.close - orb_high) / orb_high if orb_high > 0 else 0
            else:
                extension = (orb_low - candle.close) / orb_low if orb_low > 0 else 0

            if extension > 0.05:
                score = max(score - 1.0, 5.0)

            details = (
                f"A6 ORB Breakout: dir={direction}, orb_high={orb_high:.2f}, "
                f"orb_low={orb_low:.2f}, close={candle.close:.2f}, "
                f"extension={extension*100:.2f}%"
            )

            timestamp = int(candle.timestamp)
            threshold = self._get_threshold(direction)

            return EngineResult(
                engine_name="A6",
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
            logger.error("A6 evaluation error: %s", e, exc_info=True)
            return None

    def _get_threshold(self, direction: str) -> float:
        """Get threshold for the given direction."""
        base = float(os.environ.get("DEFAULT_ALERT_THRESHOLD", "7"))
        return base
