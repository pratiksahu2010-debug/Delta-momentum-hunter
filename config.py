"""
config.py — Configurable thresholds and dependencies.

All thresholds and configuration values are read from environment variables
(.env file). Defaults are provided as starting defaults — they require validation
against actual data and testing, per the main requirements.

Never claim profitability or successful testing unless actual code, data and tests
establish it. Treat all thresholds as configurable starting defaults.
"""

import os
from datetime import datetime


class Config:
    """Configuration class — all values from environment variables."""

    # === Data Provider: Delta Exchange India ===
    DELTA_BASE_URL = os.environ.get("DELTA_BASE_URL", "https://api.india.delta.exchange/v2")
    DELTA_WS_URL = os.environ.get("DELTA_WS_URL", "wss://api.india.delta.exchange/ws")
    # Symbol universe: fixed and static, up to 100 crypto perpetual futures, no thin coins
    # Populated from API at startup; default list of common symbols
    DEFAULT_SYMBOLS = os.environ.get(
        "DELTA_SYMBOLS",
        "BTCUSD,ETHUSD,SOLUSD,ADAUSD,XRPUSD,AVAXUSD,DOTUSD,DOGEUSD,MATICUSD,LTCUSD,"
        "LINKUSD,UNIUSD,AAVEUSD,ATOMUSD,XLMUSD,EOSUSD,XMRUSD,XTZUSD,NEARUSD,FILUSD,"
        "TRXUSD,BCHUSD,BSVUSD,ETCUSD,ZECUSD,MIOTAUSD,ONTUSD,TFUELUSD,ALGOUSD,VETUSD,"
        "RUSLUSD,RUSDDUSD,QQQBUSD,SPYBUSD,GLDBUSD,XAUTUSD,SILVERUSD,SLVONUSD".split(","),
    )
    MAX_SYMBOLS = int(os.environ.get("DELTA_MAX_SYMBOLS", "100"))  # Cap at 100

    # === Timeframe ===
    PRIMARY_TIMEFRAME = os.environ.get("PRIMARY_TIMEFRAME", "5m")  # 5 minutes as per Bot A
    CANDLE_INTERVAL_SECONDS = {
        "1m": 60,
        "5m": 300,
        "15m": 900,
        "1h": 3600,
        "4h": 14400,
        "1D": 86400,
    }[PRIMARY_TIMEFRAME.split("m")[0] if "m" in PRIMARY_TIMEFRAME else "1D"]

    # === Engines: Thresholds (configurable starting defaults) ===
    # Default alert threshold: one vote per evidence family; log score components, vetoes, rejection reasons
    DEFAULT_ALERT_THRESHOLD = int(os.environ.get("DEFAULT_ALERT_THRESHOLD", "7"))  # 1-10 scale

    # Engine-specific thresholds — these are starting defaults requiring validation
    # A1: Momentum Explosion
    A1_ATR_MULTIPLIER = float(os.environ.get("A1_ATR_MULTIPLIER", "2.0"))  # ATR-normalized acceleration
    A1_ROC_WINDOW = int(os.environ.get("A1_ROC_WINDOW", "5"))  # short-term ROC lookback
    A1_VOL_EXPANSION = float(os.environ.get("A1_VOL_EXPANSION", "1.5"))  # volume expansion multiplier

    # A2: Volume Expansion + Price Impulse
    A2_REL_VOL = float(os.environ.get("A2_REL_VOL", "1.8"))  # relative volume expansion
    A2_MIN_BODY_PCT = float(os.environ.get("A2_MIN_BODY_PCT", "0.5"))  # minimum candle body %

    # A3: PDH/PDL/PWH/PWL Breakout
    A3_USE_PDH = os.environ.get("A3_USE_PDH", "true").lower() == "true"  # Prior-Day High
    A3_USE_PDL = os.environ.get("A3_USE_PDL", "true").lower() == "true"  # Prior-Day Low
    A3_USE_PWH = os.environ.get("A3_USE_PWH", "true").lower() == "true"  # Prior-Week High
    A3_USE_PWL = os.environ.get("A3_USE_PWL", "true").lower() == "true"  # Prior-Week Low
    A3_BREAKOUT_QUALITY = os.environ.get("A3_BREAKOUT_QUALITY", "clean")  # clean | any_close

    # A4: VWAP Reclaim/Rejection
    A4_VWAP_LOOKBACK = int(os.environ.get("A4_VWAP_LOOKBACK", "20"))  # candles for VWAP calculation
    A4_RECLAM_THRESHOLD = float(os.environ.get("A4_RECLAM_THRESHOLD", "0.001"))  # minimum % above VWAP for LONG reclaim

    # A5: Bollinger/Keltner Squeeze Release
    A5_SQUEEZE_WINDOW = int(os.environ.get("A5_SQUEEZE_WINDOW", "20"))  # lookback for volatility compression
    A5_VOL_BREAKOUT_MULT = float(os.environ.get("A5_VOL_BREAKOUT_MULT", "2.0"))  # volume multiplier for release

    # A6: UTC Opening Range Breakout
    A6_ORB_HOURS = int(os.environ.get("A6_ORB_HOURS", "2"))  # opening range build hours (UTC)
    A6_RETEST_ENABLED = os.environ.get("A6_RETEST_ENABLED", "false").lower() == "true"
    A6_ONE_SHOT = os.environ.get("A6_ONE_SHOT", "true").lower() == "true"  # one alert per range event

    # A7: UTC Day-Open Drive
    A7_USE_EMA9 = os.environ.get("A7_USE_EMA9", "true").lower() == "true"
    A7_USE_EMA21 = os.environ.get("A7_USE_EMA21", "false").lower() == "true"
    A7_MIN_EXPANSION_PCT = float(os.environ.get("A7_MIN_EXPANSION_PCT", "0.5"))  # minimum % away from open

    # A8: Daily Range Expansion
    A8_COMPARE_LAST = int(os.environ.get("A8_COMPARE_LAST", "20"))  # compare with prior N completed daily ranges
    A8_FRESH_EXPANSION = os.environ.get("A8_FRESH_EXPANSION", "true").lower() == "true"  # not every candle within expansion

    # === Scoring ===
    # Scores are configurable and normalized to 10. Default alert threshold 7.
    # Count one vote per evidence family; log score components, vetoes and rejection reasons
    SCORE_MAX = 10
    SCORE_DEFAULT = float(os.environ.get("SCORE_DEFAULT", "5"))  # base score per engine

    # Evidence families count as one vote each; prevent correlated score inflation
    MAX_VOTES_PER_ENGINE = int(os.environ.get("MAX_VOTES_PER_ENGINE", "3"))

    # === Database ===
    # Neon Postgres connection
    NEON_DB_URL = os.environ.get(
        "NEON_DB_URL",
        "postgresql://neondb_owner:neonpassword@ep-name.aws.neon.tech/neondb?sslmode=require",
    )

    # SQLite path (for event IDs, deduplication, alert history, restart recovery)
    SQLITE_PATH = os.environ.get("SQLITE_PATH", "bot_a_state.sqlite")

    # === Telegram ===
    TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
    # Feedback HMAC secret (for signed links)
    TELEGRAM_HMAC_SECRET = os.environ.get("TELEGRAM_HMAC_SECRET", "change-this-secret")

    # === Timing ===
    EVAL_INTERVAL = int(os.environ.get("EVAL_INTERVAL", "15"))  # seconds between evaluation cycles
    # How often to check for new candles/WebSocket updates

    # === Reliability ===
    # GET and HEAD /ping return HTTP 204, empty body, no per-request log
    # Auto-reconnect and resubscribe the WebSocket, detect a stale feed, and alert on Telegram

    # === Versioning ===
    APP_VERSION = os.environ.get("APP_VERSION", "1.0.0")


# Create a singleton instance
config = Config()

# Export for convenience (import as from config import *)
DEFAULT_ALERT_THRESHOLD = config.DEFAULT_ALERT_THRESHOLD
PRIMARY_TIMEFRAME = config.PRIMARY_TIMEFRAME
NEON_DB_URL = config.NEON_DB_URL
SQLITE_PATH = config.SQLITE_PATH
TELEGRAM_BOT_TOKEN = config.TELEGRAM_BOT_TOKEN
TELEGRAM_CHAT_ID = config.TELEGRAM_CHAT_ID
TELEGRAM_HMAC_SECRET = config.TELEGRAM_HMAC_SECRET
EVAL_INTERVAL = config.EVAL_INTERVAL
APP_VERSION = config.APP_VERSION