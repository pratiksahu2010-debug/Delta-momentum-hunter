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
        self._fired_events = set()
        self._pending_retests = {}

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

            expected_bars = self.orb_hours * 12  # configured range in 5-minute candles
            minimum_bars = max(2, int(expected_bars * 0.90))
            if len(orb_candles) < minimum_bars:
                logger.debug(
                    "A6: Incomplete opening range (%d/%d; minimum=%d)",
                    len(orb_candles), expected_bars, minimum_bars,
                )
                return None
            if min(c.timestamp for c in orb_candles) > day_start_ts + 300:
                logger.debug("A6: Opening-range history starts too late")
                return None
            if max(c.timestamp for c in orb_candles) < range_end_ts - 600:
                logger.debug("A6: Opening-range history ends too early")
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
        """Emit one clean ORB cross, or a confirmed retest when configured."""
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

            previous = next(
                (bar for bar in reversed(all_candles)
                 if int(bar.timestamp) < int(candle.timestamp)),
                None,
            )
            if previous is None:
                return None

            event_key = (candle.symbol, day_start_ts)
            if self.one_shot and event_key in self._fired_events:
                return None

            pending = self._pending_retests.get(event_key)
            direction = None
            level = None
            if pending is not None:
                # A retest must occur after the initial breakout and within six
                # hours. Touch the boundary, then close back outside the range.
                if candle.timestamp - pending["timestamp"] > 6 * 3600:
                    self._pending_retests.pop(event_key, None)
                elif candle.timestamp > pending["timestamp"]:
                    direction = pending["direction"]
                    level = pending["level"]
                    tolerance = 0.0015
                    if direction == "LONG":
                        confirmed = candle.low <= level * (1.0 + tolerance) and candle.close > level
                    else:
                        confirmed = candle.high >= level * (1.0 - tolerance) and candle.close < level
                    if not confirmed:
                        return None
                    self._pending_retests.pop(event_key, None)

            if direction is None:
                if previous.close <= orb_high and candle.close > orb_high:
                    direction, level = "LONG", orb_high
                elif previous.close >= orb_low and candle.close < orb_low:
                    direction, level = "SHORT", orb_low
                else:
                    return None
                if self.retest_enabled:
                    self._pending_retests[event_key] = {
                        "direction": direction,
                        "level": float(level),
                        "timestamp": int(candle.timestamp),
                    }
                    return None

            if self.one_shot:
                self._fired_events.add(event_key)

            extension = (
                (candle.close - level) / level
                if direction == "LONG" and level > 0
                else (level - candle.close) / level if level > 0 else 0.0
            )
            score = 8.0 if extension <= 0.05 else 7.0
            timestamp = int(candle.timestamp)
            mode = "retest" if pending is not None else "breakout"
            return EngineResult(
                engine_name="A6", symbol=candle.symbol, direction=direction,
                candle_time=timestamp, threshold=self._get_threshold(direction),
                score=score, conditions_met=True,
                details=(
                    f"A6 ORB {mode}: dir={direction}, orb_high={orb_high:.8g}, "
                    f"orb_low={orb_low:.8g}, close={candle.close:.8g}, "
                    f"extension={extension:.3%}"
                ),
                timestamp=timestamp,
            )
        except Exception as e:
            logger.error("A6 evaluation error: %s", e, exc_info=True)
            return None

    def _get_threshold(self, direction: str) -> float:
        """Get threshold for the given direction."""
        base = float(os.environ.get("DEFAULT_ALERT_THRESHOLD", "7"))
        return base
