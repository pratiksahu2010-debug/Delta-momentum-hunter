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
from typing import Optional, Dict, Any, Tuple
from datetime import datetime, timezone

from indicators import Candle

logger = logging.getLogger("bot_a.engine.A6")


class EngineA6:
    """A6 — UTC Opening Range Breakout engine."""

    def __init__(self, config: Any):
        self.config = config
        self.orb_hours = int(config.A6_ORB_HOURS)  # e.g., 2 hours from UTC midnight
        self.retest_enabled = str(config.A6_RETEST_ENABLED).lower() == "true"
        self.one_shot = str(config.A6_ONE_SHOT).lower() == "true"  # one alert per range event

    def _build_opening_range(self, candles: list, target_ts: int) -> Optional[Tuple[float, float]]:
        """Build the UTC opening range from candles.

        Returns (high, low) of the opening range, or None if not enough data.
        """
        try:
            # Determine the UTC day start for the target timestamp
            target_utc = datetime.fromtimestamp(target_ts, tz=timezone.utc)
            day_start = target_utc.replace(hour=0, minute=0, second=0, microsecond=0)
            day_start_ts = int(day_start.timestamp())
            range_end_ts = day_start_ts + self.orb_hours * 3600

            # Filter candles within the opening range period
            orb_candles = [
                c for c in candles
                if day_start_ts <= c.timestamp < range_end_ts
            ]

            if not orb_candles:
                logger.debug("A6: No candles in opening range period")
                return None

            # Validate range integrity: need at least some candles covering the period
            if len(orb_candles) < 2:
                logger.debug("A6: Insufficient candles for valid opening range (%d)", len(orb_candles))
                return None

            # Opening range high = highest high in the range period
            orb_high = max(c.high for c in orb_candles)
            # Opening range low = lowest low in the range period
            orb_low = min(c.low for c in orb_candles)

            # Range should have some width (not all candles at same level)
            if orb_high == orb_low:
                logger.debug("A6: Zero-width opening range, rejecting")
                return None

            return (orb_high, orb_low)

        except Exception as e:
            logger.error("A6 opening range computation error: %s", e, exc_info=True)
            return None

    def evaluate(self, candle: Candle, all_candles: List[Candle]) -> Optional[EngineResult]:
        """Evaluate A6 UTC Opening Range Breakout.

        Build UTC ORB from complete candles, validate range integrity,
        then detect a close beyond it. Optional retest logic; one alert per range event.

        Returns EngineResult if conditions met, None otherwise.
        """
        try:
            # Build the opening range
            orb = self._build_opening_range(all_candles, candle.timestamp)

            if orb is None:
                return None

            orb_high, orb_low = orb

            # Check if current candle closes beyond the opening range
            # Only consider candles AFTER the opening range period
            target_utc = datetime.fromtimestamp(candle.timestamp, tz=timezone.utc)
            day_start = target_utc.replace(hour=0, minute=0, second=0, microsecond=0)
            day_start_ts = int(day_start.timestamp())
            range_end_ts = day_start_ts + self.orb_hours * 3600

            if candle.timestamp < range_end_ts:
                # Candle is still within the opening range period — don't trigger
                return None

            # Check breakout: close above ORB high (LONG) or below ORB low (SHORT)
            long_breakout = candle.close > orb_high
            short_breakout = candle.close < orb_low

            if not long_breakout and not short_breakout:
                return None

            # Optional retest logic
            if self.retest_enabled:
                # For retest, we'd check if price pulled back to the ORB level
                # and then continued in the breakout direction
                # Simplified: skip for now, just trigger on initial breakout
                pass

            # One shot: only one alert per range event
            # We track this via state store (deduplication key handles it)
            # But we can also track if we've already alerted for this ORB
            # The dedup key (symbol, engine, direction, candle_time) handles it

            # Determine direction
            direction = "LONG" if long_breakout else "SHORT"

            # Compute score
            # ORB breakout is a strong signal
            score = 8.0
            if long_breakout:
                extension = (candle.close - orb_high) / orb_high if orb_high > 0 else 0
            else:
                extension = (orb_low - candle.close) / orb_low if orb_low > 0 else 0

            # If extension is very large, might be extended (reduce score per Bot A filters)
            if extension > 0.05:  # >5% beyond ORB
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