"""
orchestrator.py — Engine scheduling, aggregation, and conflict arbitration.

From Bot A doc:
- Aggregate results from multiple independent engines.
- Consolidate multiple engines firing on the same event into one alert/trade.
- Retain engine attribution and prevent correlated score inflation.
- Log score components, vetoes and rejection reasons.
- Scores are configurable and normalized to 10. Default alert threshold 7.
- Count one vote per evidence family.
"""

import logging
from typing import List, Dict, Any, Optional
from dataclasses import dataclass, field

from engines import EngineResult

logger = logging.getLogger("bot_a.orchestrator")


@dataclass
class AggregatedResult:
    """Consolidated result from multiple engines firing on the same event."""
    symbol: str
    candle_time: int
    signals: List[EngineResult] = field(default_factory=list)
    combined_score: float = 0.0
    engine_attribution: List[str] = field(default_factory=list)
    rejection_reasons: List[str] = field(default_factory=list)


class Orchestrator:
    """Orchestrate engine evaluation and result aggregation."""

    def __init__(self, config: Any, engines: Any, indicators: Any):
        self.config = config
        self.engines = engines
        self.indicators = indicators
        # Configurable alert threshold (1-10 scale)
        self.threshold = float(config.DEFAULT_ALERT_THRESHOLD)

    def aggregate(self, engine_results: List[EngineResult], ctx: Dict[str, Any]) -> AggregatedResult:
        """Aggregate results from multiple engines firing on the same event.

        - Consolidation: same symbol + same direction + same candle time → one alert.
        - Prevent correlated score inflation: count one vote per evidence family.
        - Retain engine attribution.
        """
        symbol = ctx.get("symbol", "unknown")
        candle_time = ctx.get("timestamp", 0)

        agg = AggregatedResult(symbol=symbol, candle_time=candle_time)

        if not engine_results:
            return agg

        # Count one vote per evidence family when comparing opposite directions.
        families = {
            "Momentum": ["A1", "A7"],
            "VolumeImpulse": ["A2", "A8"],
            "LevelsBreakout": ["A3", "A6"],
            "VolatilityMeanRev": ["A4", "A5"],
        }

        long_results = [r for r in engine_results if r.direction == "LONG"]
        short_results = [r for r in engine_results if r.direction == "SHORT"]
        valid_long = [r for r in long_results if r.should_send]
        valid_short = [r for r in short_results if r.should_send]

        def directional_strength(results):
            if not results:
                return 0.0
            active_families = {
                family for family, engine_names in families.items()
                if any(result.engine_name in engine_names for result in results)
            }
            max_score = max(float(result.score) for result in results)
            return min(max_score + max(0, len(active_families) - 1), 10.0)

        if long_results and short_results:
            agg.rejection_reasons.append("Contradictory directions (LONG and SHORT) fired simultaneously")
            logger.warning(
                "Contradictory signals for %s at %s: LONG=%d (valid=%d) SHORT=%d (valid=%d)",
                symbol, candle_time, len(long_results), len(valid_long),
                len(short_results), len(valid_short),
            )

        # Resolve conflicts by threshold-qualified directional strength, not raw
        # engine counts. One weaker extra vote cannot overpower a stronger setup.
        if valid_long and valid_short:
            long_strength = directional_strength(valid_long)
            short_strength = directional_strength(valid_short)
            if abs(long_strength - short_strength) < 0.05:
                agg.rejection_reasons.append(
                    f"Directional strength tied (LONG={long_strength:.2f}, SHORT={short_strength:.2f}); rejected"
                )
                return agg
            direction_results = valid_long if long_strength > short_strength else valid_short
            logger.info(
                "Conflict resolved for %s: LONG strength=%.2f SHORT strength=%.2f winner=%s",
                symbol, long_strength, short_strength,
                "LONG" if long_strength > short_strength else "SHORT",
            )
        elif valid_long:
            direction_results = valid_long
        elif valid_short:
            direction_results = valid_short
        else:
            agg.rejection_reasons.append("No engine reached its individual threshold")
            return agg

        valid_results = direction_results

        # Consolidation: multiple engines → one consolidated signal
        agg.signals = valid_results
        agg.engine_attribution = [r.engine_name for r in valid_results]

        # Combined score calculation
        # Rule: Count one vote per evidence family to prevent correlated inflation.
        # Evidence families:
        # 1. Momentum (A1, A7)
        # 2. Volume/Impulse (A2, A8)
        # 3. Levels/Breakout (A3, A6)
        # 4. Volatility/Mean-Reversion (A4, A5)

        active_families = set()
        for r in valid_results:
            for family, engine_names in families.items():
                if r.engine_name in engine_names:
                    active_families.add(family)

        # Base score is the maximum score from any firing engine
        max_engine_score = max(r.score for r in valid_results)

        # Bonus for additional evidence families (not correlated)
        # +1.0 point per additional unique family, capped at score 10
        family_bonus = (len(active_families) - 1) * 1.0 if len(active_families) > 0 else 0
        agg.combined_score = min(max_engine_score + family_bonus, 10.0)

        logger.info(
            "Aggregated %d engines for %s: combined_score=%.1f, families=%s, engines=%s",
            len(valid_results), symbol, agg.combined_score,
            list(active_families), agg.engine_attribution
        )

        # Emit one consolidated notification, not one Telegram message per engine.
        # Keep the strongest engine as the representative and preserve attribution in its name/details.
        representative = max(valid_results, key=lambda result: result.score)
        representative.engine_name = "+".join(agg.engine_attribution)
        representative.score = agg.combined_score
        representative.details = (
            f"Consolidated evidence from {', '.join(agg.engine_attribution)}; "
            f"families={', '.join(sorted(active_families))}. "
            + " | ".join(str(result.details) for result in valid_results)
        )
        agg.signals = [representative]

        return agg

    def format_alert(self, aggregated: AggregatedResult) -> str:
        """Format a consolidated alert for Telegram dispatch."""
        if not aggregated.signals:
            return ""

        first_sig = aggregated.signals[0]
        direction_emoji = "🟢 LONG" if first_sig.direction == "LONG" else "🔴 SHORT"

        # TradingView link
        # DELTAIN:{SYMBOL}.P
        tv_symbol = f"DELTAIN:{aggregated.symbol}.P"
        tv_link = f"https://www.tradingview.com/chart/?symbol={tv_symbol}"

        lines = [
            f"{direction_emoji} Signal for {aggregated.symbol}",
            f"Score: {aggregated.combined_score:.1f}/10",
            f"Engines: {', '.join(aggregated.engine_attribution)}",
            f"Time (UTC): {datetime.fromtimestamp(aggregated.candle_time, tz=timezone.utc).strftime('%Y-%m-%d %H:%M:%S')}",
            "",
            f"🔗 [Open TradingView Chart]({tv_link})",
        ]

        # Add brief details from the primary (strongest) engine
        primary = max(aggregated.signals, key=lambda s: s.score)
        lines.append(f"\nDetails: {primary.details}")

        return "\n".join(lines)


# --- Factory ---

def create_orchestrator(config: Any, engines: Any, indicators: Any) -> Orchestrator:
    return Orchestrator(config, engines, indicators)