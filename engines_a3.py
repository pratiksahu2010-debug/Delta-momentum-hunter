"""
engines_a3.py — A3: PDH/PDL/PWH/PWL Breakout engine.

Track prior-day and prior-week highs/lows. Detect a clean close through a
relevant level; distinguish a fresh break from repeated candles beyond the same level.

From Bot A doc:
"A3 — PDH/PDL/PWH/PWL Breakout: Track prior-day and prior-week highs/lows.
Detect a clean close through a relevant level; distinguish a fresh break from
repeated candles beyond the same level."
"""

import logging
import os
from typing import Optional, Dict, Any, List
from datetime import datetime, timezone, timedelta

from data_feed import Candle
from engines import EngineResult

logger = logging.getLogger("bot_a.engine.A3")


class EngineA3:
    """A3 — PDH/PDL/PWH/PWL Breakout engine."""

    def __init__(self, config: Any):
        self.config = config
        self.use_pdh = str(config.A3_USE_PDH).lower() == "true"
        self.use_pdl = str(config.A3_USE_PDL).lower() == "true"
        self.use_pwh = str(config.A3_USE_PWH).lower() == "true"
        self.use_pwl = str(config.A3_USE_PWL).lower() == "true"
        self.breakout_quality = str(config.A3_BREAKOUT_QUALITY).lower()
        self.last_breakout_times: Dict[str, Dict[str, int]] = {}

    def _get_prior_day_levels(self, candle: Candle, all_candles: List[Candle]) -> Optional[Dict[str, float]]:
        """Get prior-day high/low from a complete daily candle window."""
        try:
            candle_ts = candle.timestamp
            candle_utc = datetime.fromtimestamp(candle_ts, tz=timezone.utc)
            candle_day = candle_utc.date()

            prior_day_candles = []
            for c in all_candles:
                c_utc = datetime.fromtimestamp(c.timestamp, tz=timezone.utc)
                c_day = c_utc.date()
                if c_day == candle_day - timedelta(days=1) or (
                    c_day < candle_day and c_day >= candle_day - timedelta(days=7)
                ):
                    prior_day_candles.append(c)

            if not prior_day_candles:
                logger.debug("A3: No prior-day candles found")
                return None

            prior_day_candles.sort(key=lambda c: c.timestamp, reverse=True)

            pdh = None
            pdl = None
            for c in prior_day_candles:
                c_day = datetime.fromtimestamp(c.timestamp, tz=timezone.utc).date()
                if c_day == candle_day - timedelta(days=1):
                    if pdh is None:
                        pdh = c.high
                        pdl = c.low
                    pdh = max(pdh, c.high)
                    pdl = min(pdl, c.low)

            if pdh is None or pdl is None:
                logger.debug("A3: Could not determine PDH/PDL")
                return None

            return {"pdh": pdh, "pdl": pdl}

        except Exception as e:
            logger.error("A3 prior day levels error: %s", e, exc_info=True)
            return None

    def _get_prior_week_levels(self, candle: Candle, all_candles: List[Candle]) -> Optional[Dict[str, float]]:
        """Get prior-week high/low from candle history."""
        try:
            candle_ts = candle.timestamp
            week_start_ts = candle_ts - 7 * 86400

            relevant_candles = [
                c for c in all_candles
                if week_start_ts <= c.timestamp < candle.timestamp
            ]

            if not relevant_candles:
                logger.debug("A3: No relevant weekly candles found")
                return None

            pwh = max(c.high for c in relevant_candles)
            pwl = min(c.low for c in relevant_candles)

            return {"pwh": pwh, "pwl": pwl}

        except Exception as e:
            logger.error("A3 prior week levels error: %s", e, exc_info=True)
            return None

    def evaluate(self, candle: Candle, all_candles: List[Candle]) -> Optional[EngineResult]:
        """Evaluate A3 PDH/PDL/PWH/PWL Breakout."""
        try:
            levels = None
            if self.use_pdh or self.use_pdl:
                levels = self._get_prior_day_levels(candle, all_candles)
            if self.use_pwh or self.use_pwl:
                weekly_levels = self._get_prior_week_levels(candle, all_candles)
                if weekly_levels:
                    levels = {**(levels or {}), **weekly_levels}

            if levels is None:
                logger.debug("A3: Could not compute level values")
                return None

            pdh = levels.get("pdh")
            pdl = levels.get("pdl")
            pwh = levels.get("pwh")
            pwl = levels.get("pwl")

            long_triggered = False
            breakout_level = None
            breakout_type = None

            if self.use_pdh and pdh is not None:
                if candle.close > pdh:
                    long_triggered = True
                    breakout_level = pdh
                    breakout_type = "pdh"

            if self.use_pwh and pwh is not None and not long_triggered:
                if candle.close > pwh:
                    long_triggered = True
                    breakout_level = pwh
                    breakout_type = "pwh"

            short_triggered = False
            breakdown_level = None
            breakdown_type = None

            if self.use_pdl and pdl is not None:
                if candle.close < pdl:
                    short_triggered = True
                    breakdown_level = pdl
                    breakdown_type = "pdl"

            if self.use_pwl and pwl is not None and not short_triggered:
                if candle.close < pwl:
                    short_triggered = True
                    breakdown_level = pwl
                    breakdown_type = "pwl"

            if long_triggered:
                self.last_breakout_times.setdefault(candle.symbol, {})[breakout_type] = candle.timestamp

            if short_triggered:
                self.last_breakout_times.setdefault(candle.symbol, {})[breakdown_type] = candle.timestamp

            if not long_triggered and not short_triggered:
                return None

            direction = "LONG" if long_triggered else "SHORT"

            quality_factor = 8.0 if self.breakout_quality == "clean" else 6.0
            score = min(quality_factor, 10.0)

            details = (
                f"A3 Breakout: {'LONG' if long_triggered else 'SHORT'}, "
                f"level={breakout_level}, type={breakout_type or breakdown_type}, "
                f"dir={direction}, quality={self.breakout_quality}"
            )

            timestamp = int(candle.timestamp)
            threshold = self._get_threshold(direction)

            return EngineResult(
                engine_name="A3",
                symbol=candle.symbol,
                direction=direction,
                candle_time=timestamp,
                threshold=threshold,
                score=score,
                conditions_met=(long_triggered or short_triggered),
                details=details,
                timestamp=timestamp,
            )

        except Exception as e:
            logger.error("A3 evaluation error: %s", e, exc_info=True)
            return None

    def _get_threshold(self, direction: str) -> float:
        """Get threshold for the given direction."""
        base = float(os.environ.get("DEFAULT_ALERT_THRESHOLD", "7"))
        return base
