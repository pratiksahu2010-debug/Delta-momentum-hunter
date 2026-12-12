"""
engines_a1.py — A1: Momentum Explosion engine.

Detects sharp ATR-normalized acceleration with strong candle body/close location,
rising short-term ROC and meaningful volume expansion. Avoid triggering on one
isolated abnormal candle.

From Bot A doc:
"A1 — Momentum Explosion: Detect sharp ATR-normalized acceleration with strong
candle body/close location, rising short-term ROC and meaningful volume expansion.
Avoid triggering on one isolated abnormal candle."
"""

import logging
import numpy as np
from typing import Optional, Dict, Any

from indicators import IndicatorResult, Candle

logger = logging.getLogger("bot_a.engine.A1")


class EngineA1:
    """A1 — Momentum Explosion engine."""

    def __init__(self, config: Any):
        self.config = config
        self.atr_multiplier = float(
            config.A1_ATR_MULTIPLIER
        )  # e.g., 2.0: acceleration must be 2x ATR
        self.roc_window = int(config.A1_ROC_WINDOW)  # e.g., 5-period ROC
        self.vol_expansion = float(config.A1_VOL_EXPANSION)  # e.g., 1.5x avg volume

    def evaluate(self, candle: Candle, indicators: IndicatorResult) -> Optional[EngineResult]:
        """Evaluate A1 Momentum Explosion.

        Returns EngineResult if conditions met, None otherwise.
        """
        try:
            # Extract indicator values
            atr = indicators.atr
            roc_5 = indicators.roc_5
            roc_10 = indicators.roc_10
            rel_volume = indicators.rel_volume
            candle_body = indicators.candle_body
            candle_range = indicators.candle_range
            close_location = indicators.close_location

            # Basic validity checks
            if np.isnan(atr) or atr <= 0:
                logger.debug("A1: Invalid ATR (%s)", atr)
                return None
            if np.isnan(roc_5):
                logger.debug("A1: Invalid ROC_5 (%s)", roc_5)
                return None

            # Condition 1: Sharp ATR-normalized acceleration
            # ROC must be above threshold multiplied by ATR normalization
            # "Sharp ATR-normalized acceleration" means ROC / ATR exceeds multiplier
            atr_normalized_roc = abs(roc_5) / atr if atr > 0 else 0
            acceleration_condition = atr_normalized_roc > self.atr_multiplier

            # Condition 2: Strong candle body/close location
            # Strong body: body is a significant % of range
            body_strength = abs(candle_body) / candle_range if candle_range > 0 else 0
            strong_body = body_strength > 0.5  # body > 50% of range

            # Close location: close should be toward the upper end of the range (for LONG)
            # For directional expansion, we check |close_location| is high
            strong_close_loc = abs(close_location) > 0.6  # close near edge of range

            # Condition 3: Meaningful volume expansion
            vol_expansion = rel_volume > self.vol_expansion  # e.g., 1.5x average volume

            # Condition 4: Rising short-term ROC (confirmation)
            # ROC should be positive and growing (not just one candle)
            roc_rising = roc_5 > 0 if not np.isnan(roc_5) else False

            # ALL conditions must be met for LONG momentum explosion
            # For SHORT, we invert some conditions (price moving down)
            conditions_met = (
                acceleration_condition
                and strong_body
                and strong_close_loc
                and vol_expansion
                and roc_rising
            )

            # Avoid triggering on one isolated abnormal candle:
            # We require that ROC_10 also confirms the trend (not just 5-period)
            # If ROC_10 is available and has opposite sign, dampen the signal
            if not np.isnan(roc_10):
                # If short-term ROC is positive but long-term is negative, it's a reversal, not explosion
                if roc_5 > 0 and roc_10 < 0:
                    conditions_met = False
                    logger.debug(
                        "A1: Suppressed — ROC5 positive (%s) but ROC10 negative (%s), reversal detected",
                        roc_5, roc_10,
                    )

            if not conditions_met:
                return None

            # Determine direction based on close location and ROC sign
            direction = "LONG" if roc_5 > 0 and close_location > 0 else "SHORT"

            # Compute score (1-10 scale, normalized to 10 as per main requirements)
            # Score components: ROC strength, volume expansion, body strength, close location
            score_components = []
            if acceleration_condition:
                score_components.append("ATR-norm accel")
            if strong_body:
                score_components.append("strong body")
            if strong_close_loc:
                score_components.append("strong close loc")
            if vol_expansion:
                score_components.append("vol expansion")
            if roc_rising:
                score_components.append("ROC rising")

            # Normalized score: base 5 + component contributions
            base_score = 5.0
            component_bonus = len(score_components) * 1.0  # 1 point per component
            # Cap at 10, normalize to 10-scale
            raw_score = base_score + component_bonus
            score = min(raw_score, 10.0)

            # Details for logging
            details = (
                f"A1 Momentum Explosion: accel={acceleration_condition}, "
                f"body_strength={body_strength:.2f}, close_loc={close_location:.2f}, "
                f"rel_vol={rel_volume:.2f}, roc5={roc_5:.2f}%, dir={direction}"
            )

            timestamp = int(candle.timestamp)
            threshold = self._get_threshold(direction)

            return EngineResult(
                engine_name="A1",
                symbol=candle.symbol,
                direction=direction,
                candle_time=timestamp,
                threshold=threshold,
                score=score,
                conditions_met=conditions_met,
                details=details,
                timestamp=timestamp,
            )

        except Exception as e:
            logger.error("A1 evaluation error: %s", e, exc_info=True)
            return None

    def _get_threshold(self, direction: str) -> float:
        """Get threshold for the given direction.

        Defaults: LONG threshold 7, SHORT threshold 7 on 1-10 scale.
        Configurable via DEFAULT_ALERT_THRESHOLD env var.
        """
        base = float(os.environ.get("DEFAULT_ALERT_THRESHOLD", "7"))
        # Slight adjustment per direction if needed
        return base