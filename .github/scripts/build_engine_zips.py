from pathlib import Path
import shutil, zipfile, py_compile

ROOT = Path(".")
DIST = ROOT / "dist"
DIST.mkdir(exist_ok=True)
GROUPS = {
    "momentum-hunter-engine-only": ["A1", "A2", "A5", "A8"],
    "breakout-structure-hunter-engine-only": ["A3", "A4", "A6", "A7"],
}
CONTRACT = '''"""Minimal data contracts required by the selected signal engines."""
from dataclasses import dataclass
from typing import Any, Dict, Optional

@dataclass
class Candle:
    timestamp: int
    open: float
    high: float
    low: float
    close: float
    volume: float
    symbol: str
    @property
    def range(self) -> float:
        return float(self.high) - float(self.low)

class EngineResult:
    __slots__ = ("engine_name", "symbol", "direction", "candle_time",
                 "threshold", "score", "conditions_met", "details",
                 "timestamp", "should_send", "dedup_key", "indicators_ctx")
    def __init__(self, engine_name: str, symbol: str, direction: str,
                 candle_time: int, threshold: float, score: float,
                 conditions_met: bool, details: str, timestamp: int,
                 indicators_ctx: Optional[Dict[str, Any]] = None):
        self.engine_name = engine_name
        self.symbol = symbol
        self.direction = direction
        self.candle_time = candle_time
        self.threshold = threshold
        self.score = score
        self.conditions_met = bool(conditions_met)
        self.details = details
        self.timestamp = timestamp
        self.indicators_ctx = dict(indicators_ctx or {})
        self.dedup_key = (symbol, engine_name, direction, candle_time)
        self.should_send = bool(conditions_met) and float(score) >= float(threshold)
'''
CONFIG = '''"""Only tunables used by the selected engines."""
import os
def _bool(name, default):
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes", "on")
class Config:
    DEFAULT_ALERT_THRESHOLD = float(os.getenv("DEFAULT_ALERT_THRESHOLD", "7"))
    A1_ATR_MULTIPLIER = float(os.getenv("A1_ATR_MULTIPLIER", "2.0"))
    A1_ROC_WINDOW = int(os.getenv("A1_ROC_WINDOW", "5"))
    A1_VOL_EXPANSION = float(os.getenv("A1_VOL_EXPANSION", "1.5"))
    A2_REL_VOL = float(os.getenv("A2_REL_VOL", "1.8"))
    A2_MIN_BODY_PCT = float(os.getenv("A2_MIN_BODY_PCT", "0.5"))
    A3_USE_PDH = _bool("A3_USE_PDH", "true")
    A3_USE_PDL = _bool("A3_USE_PDL", "true")
    A3_USE_PWH = _bool("A3_USE_PWH", "true")
    A3_USE_PWL = _bool("A3_USE_PWL", "true")
    A3_BREAKOUT_QUALITY = os.getenv("A3_BREAKOUT_QUALITY", "clean")
    A4_VWAP_LOOKBACK = int(os.getenv("A4_VWAP_LOOKBACK", "20"))
    A4_RECLAM_THRESHOLD = float(os.getenv("A4_RECLAM_THRESHOLD", "0.001"))
    A5_SQUEEZE_WINDOW = int(os.getenv("A5_SQUEEZE_WINDOW", "20"))
    A5_VOL_BREAKOUT_MULT = float(os.getenv("A5_VOL_BREAKOUT_MULT", "2.0"))
    A6_ORB_HOURS = int(os.getenv("A6_ORB_HOURS", "2"))
    A6_RETEST_ENABLED = _bool("A6_RETEST_ENABLED", "false")
    A6_ONE_SHOT = _bool("A6_ONE_SHOT", "true")
    A7_USE_EMA9 = _bool("A7_USE_EMA9", "true")
    A7_USE_EMA21 = _bool("A7_USE_EMA21", "false")
    A7_MIN_EXPANSION_PCT = float(os.getenv("A7_MIN_EXPANSION_PCT", "0.5"))
    A8_COMPARE_LAST = int(os.getenv("A8_COMPARE_LAST", "20"))
    A8_FRESH_EXPANSION = _bool("A8_FRESH_EXPANSION", "true")
'''
README = '''# {title} — engine-only package

Included engines: {engines}

This archive contains only the selected engine implementations and the minimum
contracts, indicator calculations, configuration tunables, and selector needed
to evaluate them.

It deliberately excludes exchange REST/WebSocket clients, market-data polling,
Telegram, databases, persistence, signal orchestration, backtesting, Render
service configuration, and order execution. This is an engine library, not a
standalone deployable bot. A separate host application must provide completed
candles and indicator context, then decide how to store or deliver signals.

Install the dependencies in requirements.txt. Instantiate EngineSuite(Config())
and call evaluate_all(symbol, ctx). Context requires candle; indicator-based
engines also require indicators. history and daily_history are passed to the
engines that need them. Only completed candles should be supplied.
'''
SUITE = '''"""Engine-only suite: no market-data, alerting, persistence, or order code."""
from engine_contract import EngineResult
{imports}

class EngineSuite:
    def __init__(self, config):
        self.config = config
        self.engines = [{instances}]
    def evaluate_all(self, symbol, ctx):
        results = []
        candle = ctx.get("candle")
        indicators_result = ctx.get("indicators")
        if candle is None:
            return results
        for engine in self.engines:
            try:
                name = engine.__class__.__name__
                history = ctx.get("history") or [candle]
                previous = ctx.get("previous_indicators")
                if name in ("EngineA3", "EngineA8"):
                    result = engine.evaluate(candle, history, ctx.get("daily_history"))
                elif name in ("EngineA4", "EngineA6"):
                    result = engine.evaluate(candle, history)
                elif name == "EngineA7":
                    result = engine.evaluate(candle, history, indicators_result, ctx.get("daily_history"))
                elif name == "EngineA5":
                    result = engine.evaluate(candle, indicators_result, previous, history)
                else:
                    result = engine.evaluate(candle, indicators_result)
                if result is not None:
                    results.append(result)
            except Exception:
                import logging
                logging.getLogger("engine_suite").exception("Engine failed: %s", engine.engine_name)
        return results
'''
for package, engines in GROUPS.items():
    out = DIST / package
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    (out / "engine_contract.py").write_text(CONTRACT)
    (out / "engine_config.py").write_text(CONFIG)
    shutil.copy2(ROOT / "indicators.py", out / "indicators.py")
    for engine in engines:
        source = (ROOT / ("engines_" + engine.lower() + ".py")).read_text()
        source = source.replace("from data_feed import Candle", "from engine_contract import Candle")
        source = source.replace("from engines import EngineResult", "from engine_contract import EngineResult")
        (out / ("engines_" + engine.lower() + ".py")).write_text(source)
    imports = "\n".join("from engines_" + e.lower() + " import Engine" + e for e in engines)
    instances = ", ".join("Engine" + e + "(config)" for e in engines)
    (out / "engine_suite.py").write_text(SUITE.format(imports=imports, instances=instances))
    (out / "__init__.py").write_text("from engine_config import Config\nfrom engine_suite import EngineSuite\nfrom engine_contract import Candle, EngineResult\n")
    (out / "requirements.txt").write_text("numpy>=1.24.0\npandas>=2.1.0\n")
    (out / "README.md").write_text(README.format(title=package.replace("-", " ").title(), engines=", ".join(engines)))
    for py in out.glob("*.py"):
        py_compile.compile(str(py), doraise=True)
    archive = DIST / (package + ".zip")
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        for file in out.rglob("*"):
            if file.is_file() and "__pycache__" not in file.parts:
                zf.write(file, Path(package) / file.relative_to(out))
    print("Built", archive, archive.stat().st_size, "bytes")
