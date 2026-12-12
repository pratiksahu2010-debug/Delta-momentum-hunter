"""
engines_a8.py — A8: Daily Range Expansion engine.

Compare developing UTC daily range with prior 20 completed daily ranges by
default. Detect a fresh expansion event, not every candle within the same expansion.

From Bot A doc:
"A8 — Daily Range Expansion: Compare developing UTC daily range with prior 20
completed daily ranges by default. Detect a fresh expansion event, not every
candle within the same expansion."
"""

import logging
from typing import Optional, Dict, Any, List
from datetime import datetime, timezone, timedelta

from indicators import IndicatorResult, Candle

logger = logging.getLogger("bot_a.engine.A8")


class EngineA8:
    """A8 — Daily Range Expansion engine."""

    def __init__(self, config: Any):
        self.config = config
        self.compare_last = int(config.A8_COMPARE_LAST)  # e.g., 20 prior daily ranges
        self.fresh_expansion = str(config.A8_FRESH_EXPANSION).lower() == "true"

    def _get_daily_ranges(self, candles: list, target_ts: int) -> List[float]:
        """Get list of prior daily ranges (high - low) for the given symbol."""
        try:
            target_utc = datetime.fromtimestamp(target_ts, tz=timezone.utc)
            day_start = target_utc.replace(hour=0, minute=0, second=0, microsecond=0)

            # Collect completed UTC daily candles (simplified)
            ranges = []
            for i in range(1, self.compare_last + 1):
                prev_day_start = day_start - timedelta(days=i)
                prev_day_start_ts = int(prev_day_start.timestamp())
                prev_day_end_ts = prev_day_start_ts + 86400

                # Find all candles within this day
                day_candles = [
                    c for c in candles
                    if prev_day_start_ts <= c.timestamp < prev_day_end_ts
                ]

                if not day_candles:
                    continue

                # Range = daily high - daily low
                day_high = max(c.high for c in day_candles)
                day_low = min(c.low for c in day_candles)
                ranges.append(day_high - day_low)

            return ranges

        except Exception as e:
            logger.error("A8 daily range computation error: %s", e, exc_info=True)
            return []

    def evaluate(self, candle: Candle, all_candles: List[Candle]) -> Optional[EngineResult]:
        """Evaluate A8 Daily Range Expansion.

        Compare developing UTC daily range with prior N completed daily ranges.
        Detect a fresh expansion event.

        Returns EngineResult if conditions met, None otherwise.
        """
        try:
            # Get historical daily ranges
            hist_ranges = self._get_daily_ranges(all_candles, candle.timestamp)

            if not hist_ranges or len(hist_ranges) < 5:  # need at least 5 to compare
                logger.debug("A8: Insufficient historical ranges (%d)", len(hist_ranges))
                return None

            # Current developing range
            target_utc = datetime.fromtimestamp(candle.timestamp, tz=timezone.utc)
            day_start = target_utc.replace(hour=0, minute=0, second=0, microsecond=0)
            day_start_ts = int(day_start.timestamp())

            current_day_candles = [
                c for c in all_candles
                if day_start_ts <= c.timestamp <= candle.timestamp
            ]

            if not current_day_candles:
                return None

            current_high = max(c.high for c in current_day_candles)
            current_low = min(c.low for c in current_day_candles)
            current_range = current_high - current_low

            # Expansion detection: current range exceeds historical average/percentile
            avg_hist_range = sum(hist_ranges) / len(hist_ranges)
            max_hist_range = max(hist_ranges)

            # "Detect a fresh expansion event"
            # Expansion = current range > historical average * multiplier
            expansion_mult = 1.5  # configurable
            is_expanded = current_range > avg_hist_range * expansion_mult

            # Is it a "fresh" expansion?
            # Check previous candle's daily range; if it was already expanded,
            # this might just be a continuation, not "fresh"
            if self.fresh_expansion and len(current_day_candles) > 1:
                prev_candles = current_day_candles[:-1]
                prev_high = max(c.high for c in prev_candles)
                prev_low = min(c.low for c in prev_candles)
                prev_range = prev_high - prev_low

                if prev_range > avg_hist_range * expansion_mult:
                    # Already expanded in previous candle; not "fresh"
                    logger.debug("A8: Not fresh — previous candle range was already expanded")
                    return None

            if not is_expanded:
                return None

            # Determine direction: price move within the expansion
            # If price is near the high of the developing range → LONG expansion
            # If price is near the low → SHORT expansion
            mid_point = (current_high + current_low) / 2
            if candle.close > mid_point:
                direction = "LONG"
            elif candle.close < mid_point:
                direction = "SHORT"
            else:
                return None  # neutral expansion

            # Compute score (1-10 scale)
            # Expansion relative to max hist range gives a strong score
            if current_range > max_hist_range:
                score = 9.0  # new maximum daily range!
            else:
                # Relative to average
                score = 6.0 + (current_range / (avg_hist_range * expansion_mult) - 1.0) * 5.0
                score = min(score, 10.0)

            details = (
                f"A8 Daily Range Expansion: dir={direction}, current={current_range:.4f}, "
                f"avg_hist={avg_hist_range:.4f}, max_hist={max_hist_range:.4f}, "
                f"ratio={current_range/avg_hist_range:.2f}x"
            )

            timestamp = int(candle.timestamp)
            threshold = self._get_threshold(direction)

            return EngineResult(
                engine_name="A8",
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
            logger.error("A8 evaluation error: %s", e, exc_info=True)
            return None

    def _get_threshold(self, direction: str) -> float:
        """Get threshold for the given direction."""
        base = float(os.environ.get("DEFAULT_ALERT_THRESHOLD", "7"))
        return base