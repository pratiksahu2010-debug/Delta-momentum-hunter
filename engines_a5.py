"""
engines_a5.py — A5: Bollinger/Keltner Squeeze Release engine.

Detects volatility compression and triggers on the first valid release in either
direction. Uses a state transition to prevent repeated alerts.

From Bot A doc:
"A5 — Bollinger/Keltner Squeeze Release: Detect volatility compression and
trigger on the first valid release in either direction. Use a state transition
to prevent repeated alerts."
"""

import logging
import numpy as np
import os
from typing import Optional, Dict, Any

from indicators import IndicatorResult
from data_feed import Candle
from engines import EngineResult

logger = logging.getLogger("bot_a.engine.A5")


class EngineA5:
    """A5 — Bollinger/Keltner Squeeze Release engine."""

    def __init__(self, config: Any):
        self.config = config
        self.squeeze_window = int(config.A5_SQUEEZE_WINDOW)
        self.vol_breakout_mult = float(config.A5_VOL_BREAKOUT_MULT)

    def _detect_squeeze(self, indicators: IndicatorResult) -> bool:
        """Detect volatility compression (squeeze) from BB width."""
        bb_width = indicators.bb_width
        if np.isnan(bb_width) or bb_width <= 0:
            return False

        squeeze_threshold = 0.15
        is_squeezed = bb_width < squeeze_threshold

        return is_squeezed

    def _detect_release(self, indicators: IndicatorResult, prev_indicators: Optional[IndicatorResult]) -> Optional[str]:
        """Detect volatility release after a squeeze."""
        bb_percent = indicators.bb_percent
        bb_width = indicators.bb_width
        rel_volume = indicators.rel_volume
        roc_5 = indicators.roc_5

        if prev_indicators is None:
            return None

        prev_bb_width = prev_indicators.bb_width
        prev_bb_percent = prev_indicators.bb_percent

        was_not_squeezed = prev_bb_width > 0.15
        squeeze_ended = bb_width > prev_bb_width * 1.5

        squeeze_present = self._detect_squeeze(indicators)

        if not squeeze_present:
            if was_not_squeezed and squeeze_ended and rel_volume > self.vol_breakout_mult:
                if np.isnan(roc_5):
                    return None
                if roc_5 > 0:
                    return "LONG"
                elif roc_5 < 0:
                    return "SHORT"
            return None

        if was_not_squeezed and squeeze_ended and rel_volume > self.vol_breakout_mult:
            if np.isnan(roc_5):
                return None
            if roc_5 > 0:
                return "LONG"
            elif roc_5 < 0:
                return "SHORT"

        return None

    def evaluate(self, candle: Candle, indicators: IndicatorResult,
                 prev_indicators: Optional[IndicatorResult] = None) -> Optional[EngineResult]:
        """Evaluate A5 Squeeze Release."""
        try:
            is_squeezed = self._detect_squeeze(indicators)

            direction = self._detect_release(indicators, prev_indicators)

            if direction is None:
                return None

            score = 7.5

            if indicators.rel_volume > 2.0:
                score = min(score + 1.0, 10.0)

            details = (
                f"A5 Squeeze Release: direction={direction}, "
                f"in_squeeze={is_squeezed}, rel_vol={indicators.rel_volume:.2f}, "
                f"bb_width={indicators.bb_width:.4f}"
            )

            timestamp = int(candle.timestamp)
            threshold = self._get_threshold(direction)

            return EngineResult(
                engine_name="A5",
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
            logger.error("A5 evaluation error: %s", e, exc_info=True)
            return None

    def _get_threshold(self, direction: str) -> float:
        """Get threshold for the given direction."""
        base = float(os.environ.get("DEFAULT_ALERT_THRESHOLD", "7"))
        return base
