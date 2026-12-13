"""
engines_a4.py — A4: VWAP Reclaim/Rejection engine.

LONG: reclaim and close above UTC VWAP after trading below. SHORT: reject/rejection
failure and close below VWAP after trading above. Trigger once per event.

From Bot A doc:
"A4 — VWAP Reclaim/Rejection: LONG: reclaim and close above UTC VWAP after trading
below. SHORT: reject/reclaim failure and close below VWAP after trading above. Trigger
once per event."
"""

import logging
import numpy as np
import os
from typing import Optional, Dict, Any, List
from datetime import datetime, timezone

from indicators import IndicatorResult
from data_feed import Candle
from engines import EngineResult

logger = logging.getLogger("bot_a.engine.A4")


class EngineA4:
    """A4 — VWAP Reclaim/Rejection engine."""

    def __init__(self, config: Any):
        self.config = config
        self.vwap_lookback = int(config.A4_VWAP_LOOKBACK)
        self.reclaim_threshold = float(config.A4_RECLAM_THRESHOLD)

    def _compute_vwap(self, candles: List[Candle], target_candle: Candle) -> Optional[float]:
        """Compute UTC VWAP from candle history up to and including target candle."""
        try:
            target_utc = datetime.fromtimestamp(target_candle.timestamp, tz=timezone.utc)
            utc_day_start = target_utc.replace(hour=0, minute=0, second=0, microsecond=0)
            utc_day_start_ts = int(utc_day_start.timestamp())

            relevant_candles = [
                c for c in candles
                if utc_day_start_ts <= c.timestamp <= target_candle.timestamp
            ]

            if len(relevant_candles) < self.vwap_lookback:
                logger.debug("A4: Insufficient candles for VWAP (got %d, need %d)",
                             len(relevant_candles), self.vwap_lookback)
                return None

            total_tpv = 0.0
            total_vol = 0.0

            for c in relevant_candles:
                typical_price = (c.high + c.low + c.close) / 3.0
                total_tpv += typical_price * c.volume
                total_vol += c.volume

            if total_vol > 0:
                vwap = total_tpv / total_vol
                return vwap
            else:
                return None

        except Exception as e:
            logger.error("A4 VWAP computation error: %s", e, exc_info=True)
            return None

    def evaluate(self, candle: Candle, all_candles: List[Candle]) -> Optional[EngineResult]:
        """Detect a true close-to-close VWAP cross using each candle's own VWAP."""
        try:
            ordered = sorted(
                [bar for bar in all_candles if int(bar.timestamp) <= int(candle.timestamp)],
                key=lambda bar: bar.timestamp,
            )
            if not ordered or ordered[-1].timestamp != candle.timestamp:
                return None
            current_vwap = self._compute_vwap(ordered, candle)
            if current_vwap is None or not np.isfinite(current_vwap) or current_vwap <= 0:
                return None

            target_day = datetime.fromtimestamp(candle.timestamp, tz=timezone.utc).date()
            day_bars = [
                bar for bar in ordered
                if datetime.fromtimestamp(bar.timestamp, tz=timezone.utc).date() == target_day
            ]
            day_start_ts = int(datetime(
                target_day.year, target_day.month, target_day.day,
                tzinfo=timezone.utc,
            ).timestamp())
            if (
                len(day_bars) < max(2, self.vwap_lookback)
                or day_bars[0].timestamp > day_start_ts + 300
            ):
                logger.debug("A4: Full UTC-day VWAP history unavailable")
                return None
            previous = day_bars[-2]
            previous_vwap = self._compute_vwap(day_bars[:-1], previous)
            if previous_vwap is None or not np.isfinite(previous_vwap) or previous_vwap <= 0:
                return None

            long_cross = previous.close <= previous_vwap and candle.close > current_vwap
            short_cross = previous.close >= previous_vwap and candle.close < current_vwap
            if long_cross:
                extension = (candle.close - current_vwap) / current_vwap
                direction, quality = "LONG", "reclaim"
            elif short_cross:
                extension = (current_vwap - candle.close) / current_vwap
                direction, quality = "SHORT", "rejection"
            else:
                return None
            if extension < self.reclaim_threshold:
                return None

            timestamp = int(candle.timestamp)
            return EngineResult(
                engine_name="A4", symbol=candle.symbol, direction=direction,
                candle_time=timestamp, threshold=self._get_threshold(direction),
                score=8.0, conditions_met=True,
                details=(
                    f"A4 VWAP {quality}: previous_close={previous.close:.8g}, "
                    f"previous_vwap={previous_vwap:.8g}, close={candle.close:.8g}, "
                    f"vwap={current_vwap:.8g}, extension={extension:.4%}"
                ),
                timestamp=timestamp,
            )
        except Exception as e:
            logger.error("A4 evaluation error: %s", e, exc_info=True)
            return None

    def _get_threshold(self, direction: str) -> float:
        """Get threshold for the given direction."""
        base = float(os.environ.get("DEFAULT_ALERT_THRESHOLD", "7"))
        return base
