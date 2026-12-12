"""
bot_a.py — Main entry point for the Delta Exchange India signal-only bot.

Adapted from Bot A — Early Momentum, Ignition & Breakout Hunter
for Delta Exchange India REST + WebSocket API.

Usage:
    python bot_a.py

    Or deploy as Render free web service with:
    - GET /ping — returns HTTP 204, empty body
    - POST /run — trigger one cycle of evaluation (for cron-style triggering)
"""

import sys
import os
import signal
import logging
import argparse
from pathlib import Path

# Add the project root to the path so we can import sibling modules
sys.path.insert(0, str(Path(__file__).parent))

from data_feed import DataFeed
from indicators import IndicatorSuite
from engines import EngineSuite
from orchestrator import Orchestrator
from state_store import StateStore
from telegram_alerts import TelegramAlerts
from config import get_config

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("bot_a.log") if os.environ.get("BOT_A_LOGGING") else logging.NullHandler(),
    ],
)
logger = logging.getLogger("bot_a")

# Global instances (initialized at startup)
data_feed = None
indicators = None
engines = None
orchestrator = None
state_store = None
telegram = None
config = None


def handle_sigterm(signum, frame):
    """Handle SIGTERM/SIGINT for graceful shutdown."""
    logger.info("Received shutdown signal. Performing graceful shutdown...")
    if state_store:
        state_store.save_state()
    logger.info("State saved. Exiting.")
    sys.exit(0)


def initialize():
    """Initialize all components."""
    global data_feed, indicators, engines, orchestrator, state_store, telegram, config

    config = get_config()

    # Initialize data feed (Delta India REST + WebSocket)
    data_feed = DataFeed(config)
    logger.info("Data feed initialized")

    # Initialize indicators
    indicators = IndicatorSuite(config)
    logger.info("Indicator suite initialized")

    # Initialize engine suite (8 engines A1–A8)
    engines = EngineSuite(config)
    logger.info("Engine suite initialized (%d engines)", len(engines.engines))

    # Initialize orchestrator
    orchestrator = Orchestrator(config, engines, indicators)
    logger.info("Orchestrator initialized")

    # Initialize state store (SQLite for local state + Neon Postgres for persistent)
    state_store = StateStore(config)
    logger.info("State store initialized")

    # Initialize Telegram alerts
    telegram = TelegramAlerts(config)
    logger.info("Telegram alerts initialized")

    # Set up signal handlers for graceful shutdown
    signal.signal(signal.SIGTERM, handle_sigterm)
    signal.signal(signal.SIGINT, handle_sigterm)

    logger.info("All components initialized successfully")


def run_cycle():
    """Run one evaluation cycle: fetch new candles, evaluate all engines, send signals."""
    global data_feed, indicators, engines, orchestrator, state_store, telegram, config

    try:
        # Step 1: Check WebSocket feed freshness
        feed_status = data_feed.check_feed_freshness()
        if feed_status.get("stale"):
            logger.warning("Feed stale: %s", feed_status.get("message"))
            # Don't block all engines — only those dependent on this feed are affected
            # (per main requirements: "Required stale or invalid feeds block only engines that depend on them")

        # Step 2: Fetch any new completed candles since last check
        new_candles = data_feed.fetch_new_candles()
        logger.debug("Fetched %d new candles", len(new_candles))

        # Step 3: For each symbol with new candles, evaluate all engines
        for candle in new_candles:
            symbol = candle["symbol"]
            ctx = {
                "candle": candle,
                "indicators": indicators.compute_all(symbol, candle),
                "timestamp": candle["timestamp"],
                "symbol": symbol,
                "direction": None,  # Will be set by engines that fire
            }

            # Evaluate each engine independently
            engine_results = engines.evaluate_all(symbol, ctx)

            # Aggregate results through orchestrator
            aggregated = orchestrator.aggregate(engine_results, ctx)

            if aggregated.signals:
                # Step 4: Deduplicate before sending
                for signal in aggregated.signals:
                    # Deduplication: same symbol + engine + direction + candle time
                    dedup_key = (
                        signal.symbol,
                        signal.engine_name,
                        signal.direction,
                        signal.candle_time,
                    )
                    if not state_store.is_duplicate(dedup_key):
                        # Save to Neon before sending
                        try:
                            state_store.save_signal(signal)
                        except Exception as e:
                            logger.error("Failed to save signal to Neon: %s", e)
                            # If Neon is down, still send; save later
                            # Queue for later save

                        # Step 5: Send via Telegram
                        try:
                            telegram.send(signal)
                            logger.info(
                                "Signal sent for %s %s %s engine=%s",
                                signal.symbol,
                                signal.direction,
                                signal.engine_name,
                                signal.threshold,
                            )
                        except Exception as e:
                            logger.error("Failed to send signal via Telegram: %s", e)
                            # Keep in priority queue (newest first) until delivered. Never delete.
                            state_store.queue_unsent(signal)

        # Step 6: Clean up any processed state, check unsent queue
        state_store.process_unsent_queue(telegram)

        # Step 7: Save state periodically
        state_store.save_state()

    except Exception as e:
        logger.error("Error in evaluation cycle: %s", e, exc_info=True)


def main():
    """Main entry point."""
    global config

    parser = argparse.ArgumentParser(
        description="Delta Exchange India Signal-Only Bot (Bot A Adaptation)"
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run a single evaluation cycle and exit (useful for cron/Scheduler)",
    )
    parser.add_argument(
        "--web",
        action="store_true",
        help="Run in web mode with /ping endpoint (for Render deployment)",
    )
    args = parser.parse_args()

    if args.web:
        run_web_mode()
        return

    initialize()
    if args.once:
        run_cycle()
        return

    logger.info("Starting continuous mode; interval=%s seconds", config.EVAL_INTERVAL)
    import time
    while True:
        try:
            run_cycle()
            time.sleep(config.EVAL_INTERVAL)
        except KeyboardInterrupt:
            handle_sigterm(signal.SIGINT, None)
        except Exception:
            logger.exception("Unexpected error in main loop")


def run_web_mode():
    """Run in web mode with /ping endpoint for Render deployment."""
    import flask

    app = flask.Flask(__name__)

    @app.route("/ping", methods=["GET", "HEAD"])
    def ping():
        """Return HTTP 204, empty body. Used by external pingers every 5-10 minutes."""
        return "", 204

    @app.route("/run", methods=["POST"])
    def run_manual():
        """Trigger one evaluation cycle manually."""
        run_cycle()
        return {"status": "cycle complete"}, 200

    # Bind the HTTP port immediately; initialize the trading worker in the background.
    import threading
    import time

    def worker():
        try:
            initialize()
            logger.info("Background signal worker initialized")
            while True:
                run_cycle()
                time.sleep(config.EVAL_INTERVAL)
        except Exception:
            logger.exception("Background worker stopped during initialization")

    threading.Thread(target=worker, name="signal-worker", daemon=True).start()
    port = int(os.environ.get("PORT", 8080))
    logger.info("Starting web mode on 0.0.0.0:%s", port)
    app.run(host="0.0.0.0", port=port, threaded=True)


if __name__ == "__main__":
    main()