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
from typing import Optional, Dict, Any
from datetime import datetime, timezone

from indicators import IndicatorResult, Candle

logger = logging.getLogger("bot_a.engine.A4")


class EngineA4:
    """A4 — VWAP Reclaim/Rejection engine."""

    def __init__(self, config: Any):
        self.config = config
        self.vwap_lookback = int(config.A4_VWAP_LOOKBACK)  # e.g., 20 candles
        self.reclaim_threshold = float(config.A4_RECLAM_THRESHOLD)  # minimum % above VWAP

    def _compute_vwap(self, candles: list, target_candle: Candle) -> Optional[float]:
        """Compute UTC VWAP from candle history up to and including target candle.

        VWAP is calculated from the start of the current UTC day to the target candle.
        """
        try:
            # Find the start of the UTC day for the target candle
            target_utc = datetime.fromtimestamp(target_candle.timestamp, tz=timezone.utc)
            utc_day_start = target_utc.replace(hour=0, minute=0, second=0, microsecond=0)
            utc_day_start_ts = int(utc_day_start.timestamp())

            # Filter candles within the same UTC day (from history)
            relevant_candles = [
                c for c in candles
                if utc_day_start_ts <= c.timestamp <= target_candle.timestamp
            ]

            if not relevant_candles or len(relevant_candles) < self.vwap_lookback:
                # Not enough candles for meaningful VWAP; may still compute partial
                logger.debug("A4: Insufficient candles for VWAP (got %d, need %d)",
                             len(relevant_candles), self.vwap_lookback)

            # VWAP = sum(price * volume) / sum(cumulative volume)
            # Typical price = (high + low + close) / 3
            # For each candle: TP * volume
            total_tpv = 0.0  # typical price * volume sum
            total_vol = 0.0  # volume sum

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
        """Evaluate A4 VWAP Reclaim/Rejection.

        LONG: reclaim and close above UTC VWAP after trading below.
        SHORT: close below VWAP after trading above. Trigger once per event.

        Returns EngineResult if conditions met, None otherwise.
        """
        try:
            # Compute UTC VWAP from candle history
            vwap = self._compute_vwap(all_candles, candle)

            if vwap is None or np.isnan(vwap) or vwap <= 0:
                logger.debug("A4: Could not compute valid VWAP")
                return None

            # Determine direction and conditions
            # LONG: price traded below VWAP, then reclaim and close ABOVE VWAP
            # SHORT: price traded above VWAP, then rejection and close BELOW VWAP

            candle_close = candle.close
            price_below_vwap = candle_close < vwap
            price_above_vwap = candle_close > vwap

            long_triggered = False
            short_triggered = False

            # For LONG: we need to check if price was below VWAP previously
            # and now closes above it (reclaim)
            # We check the last few candles to see if there was a period below VWAP

            # Check previous candles for VWAP relationship
            vwap_below_count = 0  # how many recent candles closed below VWAP
            vwap_above_count = 0  # how many recent candles closed above VWAP

            for c in all_candles[-10:]:  # last 10 candles
                if c.close < vwap:
                    vwap_below_count += 1
                elif c.close > vwap:
                    vwap_above_count += 1

            # LONG condition: price was below VWAP (recent), now closes above
            # This is a "reclaim" after trading below
            if price_above_vwap and vwap_below_count > 0:
                # Additional check: the close should be meaningfully above VWAP
                # to avoid whipsaws: minimum threshold
                above_pct = (candle_close - vwap) / vwap if vwap > 0 else 0
                if above_pct > self.reclaim_threshold:
                    long_triggered = True
                    direction = "LONG"
                    breakout_level = vwap
                    quality = "reclaim"
                else:
                    # Close just barely above VWAP — not a strong reclaim
                    logger.debug("A4: LONG not triggered — barely above VWAP (%s%%)",
                                 above_pct * 100)
                    long_triggered = False

            # SHORT condition: price was above VWAP (recent), now closes below (rejection)
            if price_below_vwap and vwap_above_count > 0:
                below_pct = (vwap - candle_close) / vwap if vwap > 0 else 0
                if below_pct > self.reclaim_threshold:
                    short_triggered = True
                    direction = "SHORT"
                    breakdown_level = vwap
                    quality = "rejection"
                else:
                    # Close just barely below VWAP — not a strong rejection
                    logger.debug("A4: SHORT not triggered — barely below VWAP (%s%%)",
                                 below_pct * 100)
                    short_triggered = False

            # If neither triggered, return None
            if not long_triggered and not short_triggered:
                return None

            # Compute score (1-10 scale)
            # VWAP reclaim/rejection is a strong signal; base score is high
            score = 8.0  # strong default for VWAP-based signals
            if score > 10.0:
                score = 10.0

            details = (
                f"A4 VWAP {'Reclaim' if long_triggered else 'Rejection'}: "
                f"close={candle_close:.2f}, vwap={vwap:.2f}, dir={direction}, "
                f"quality={quality}"
            )

            timestamp = int(candle.timestamp)
            threshold = self._get_threshold(direction)

            return EngineResult(
                engine_name="A4",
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
            logger.error("A4 evaluation error: %s", e, exc_info=True)
            return None

    def _get_threshold(self, direction: str) -> float:
        """Get threshold for the given direction."""
        base = float(os.environ.get("DEFAULT_ALERT_THRESHOLD", "7"))
        return base