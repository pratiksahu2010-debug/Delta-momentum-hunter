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

    def _get_prior_day_levels(self, candle: Candle, all_candles: List[Candle],
                              daily_candles: Optional[List[Candle]] = None) -> Optional[Dict[str, float]]:
        """Get prior-day high/low from separately fetched daily bars when available."""

        try:
            candle_ts = candle.timestamp
            candle_utc = datetime.fromtimestamp(candle_ts, tz=timezone.utc)
            candle_day = candle_utc.date()

            source_candles = daily_candles if daily_candles is not None else all_candles
            prior_day_candles = []
            for c in source_candles:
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

    def _get_prior_week_levels(self, candle: Candle, all_candles: List[Candle],
                               daily_candles: Optional[List[Candle]] = None) -> Optional[Dict[str, float]]:
        """Get prior-week high/low from a complete daily or 5m history window."""
        try:
            candle_utc = datetime.fromtimestamp(candle.timestamp, tz=timezone.utc)
            current_week_start = (
                candle_utc.replace(hour=0, minute=0, second=0, microsecond=0)
                - timedelta(days=candle_utc.weekday())
            )
            prior_week_start = current_week_start - timedelta(days=7)
            start_ts = int(prior_week_start.timestamp())
            end_ts = int(current_week_start.timestamp())

            # Only calculate a previous-calendar-week level when the input
            # actually covers that whole week. Partial rolling windows create
            # false highs/lows and must not be presented as weekly levels.
            source_candles = daily_candles if daily_candles is not None else all_candles
            relevant_candles = [
                c for c in source_candles if start_ts <= c.timestamp < end_ts
            ]
            if not relevant_candles:
                logger.debug("A3: No prior-calendar-week candles found")
                return None
            if daily_candles is not None:
                expected_bars = 7
                covered_days = {
                    datetime.fromtimestamp(c.timestamp, tz=timezone.utc).date()
                    for c in relevant_candles
                }
                coverage_ok = (
                    len(covered_days) == 7
                    and min(c.timestamp for c in relevant_candles) <= start_ts + 86400
                    and max(c.timestamp for c in relevant_candles) >= end_ts - 2 * 86400
                )
            else:
                expected_bars = 7 * 24 * 12
                coverage_ok = (
                    min(c.timestamp for c in relevant_candles) <= start_ts + 300
                    and max(c.timestamp for c in relevant_candles) >= end_ts - 600
                    and len(relevant_candles) >= int(expected_bars * 0.95)
                )
            if not coverage_ok:
                logger.debug(
                    "A3: Incomplete prior-week history; weekly level disabled "
                    "(bars=%d expected=%d)", len(relevant_candles), expected_bars
                )
                return None

            return {
                "pwh": max(c.high for c in relevant_candles),
                "pwl": min(c.low for c in relevant_candles),
            }

        except Exception as e:
            logger.error("A3 prior week levels error: %s", e, exc_info=True)
            return None

    def evaluate(self, candle: Candle, all_candles: List[Candle],
                 daily_candles: Optional[List[Candle]] = None) -> Optional[EngineResult]:
        """Emit only on a fresh close crossing of a prior-day/week level."""
        try:
            levels = {}
            if self.use_pdh or self.use_pdl:
                levels.update(self._get_prior_day_levels(candle, all_candles, daily_candles) or {})
            if self.use_pwh or self.use_pwl:
                levels.update(self._get_prior_week_levels(candle, all_candles, daily_candles) or {})
            if not levels:
                return None

            previous = next(
                (bar for bar in reversed(all_candles)
                 if int(bar.timestamp) < int(candle.timestamp)),
                None,
            )
            if previous is None:
                return None

            candidates = []
            if self.use_pdh and levels.get("pdh") is not None:
                candidates.append(("LONG", "pdh", float(levels["pdh"])))
            if self.use_pwh and levels.get("pwh") is not None:
                candidates.append(("LONG", "pwh", float(levels["pwh"])))
            if self.use_pdl and levels.get("pdl") is not None:
                candidates.append(("SHORT", "pdl", float(levels["pdl"])))
            if self.use_pwl and levels.get("pwl") is not None:
                candidates.append(("SHORT", "pwl", float(levels["pwl"])))

            crossed = []
            for direction, level_name, level in candidates:
                if direction == "LONG" and previous.close <= level < candle.close:
                    crossed.append((direction, level_name, level))
                elif direction == "SHORT" and previous.close >= level > candle.close:
                    crossed.append((direction, level_name, level))
            if not crossed:
                return None
            crossed_directions = {item[0] for item in crossed}
            if len(crossed_directions) > 1:
                logger.warning(
                    "A3: Conflicting level crossings for %s at %s; suppressing",
                    candle.symbol, candle.timestamp,
                )
                return None

            # If multiple levels cross on one candle, report the most significant
            # crossed level (the outermost level in the direction of travel).
            direction = crossed[0][0]
            same_direction = [item for item in crossed if item[0] == direction]
            selected = max(same_direction, key=lambda item: item[2]) if direction == "LONG" else min(same_direction, key=lambda item: item[2])
            _, level_name, level = selected
            score = 8.0 if self.breakout_quality == "clean" else 6.0
            timestamp = int(candle.timestamp)
            return EngineResult(
                engine_name="A3", symbol=candle.symbol, direction=direction,
                candle_time=timestamp, threshold=self._get_threshold(direction),
                score=score, conditions_met=True,
                details=f"A3 fresh {level_name.upper()} cross: level={level:.8g}, previous_close={previous.close:.8g}, close={candle.close:.8g}",
                timestamp=timestamp,
            )
        except Exception as e:
            logger.error("A3 evaluation error: %s", e, exc_info=True)
            return None

    def _get_threshold(self, direction: str) -> float:
        """Get threshold for the given direction."""
        base = float(os.environ.get("DEFAULT_ALERT_THRESHOLD", "7"))
        return base
