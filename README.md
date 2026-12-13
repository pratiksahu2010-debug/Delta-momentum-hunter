# Delta Exchange India Signal-Only Bot (Bot A Adaptation)

## Overview
This bot implements the "Bot A — Early Momentum, Ignition & Breakout Hunter" strategy, adapted for Delta Exchange India's REST + WebSocket API. It is a **signal-only** bot (no order placement) that detects early-phase directional expansion and fresh breakouts across a static universe of up to 100 crypto perpetual futures.

## Architecture
The system is designed as a **Render-free web service** with the following constraints:
- **512 MB RAM limit**, **0.1 CPU limit**
- **Temporary disk** — data persists only during runtime; restarts are expected
- **Neon Postgres (free plan)** for persistent signal storage — candles kept in RAM, no polling, batch non-urgent writes, let the database sleep
- **SQLite** for event IDs, deduplication, alert history, and restart recovery (local, ephemeral)
- **Telegram send-only** for alerts — no polling, no getUpdates, no webhook setting/deletion
- **Designed for restart resilience** — recover candles, open signals, and unsent queue without resending delivered signals

## Symbol Universe
**100 common Delta Exchange India perpetual futures** (no thin coins):
```
BTCUSD, ETHUSD, SOLUSD, ADAUSD, XRPUSD, AVAXUSD, DOTUSD, DOGEUSD, MATICUSD, LTCUSD,
LINKUSD, UNIUSD, AAVEUSD, ATOMUSD, XLMUSD, EOSUSD, XMRUSD, XTZUSD, NEARUSD, FILUSD,
TRXUSD, BCHUSD, BSVUSD, ETCUSD, ZECUSD, MIOTAUSD, ONTUSD, TFUELUSD, ALGOUSD, VETUSD,
RUSLUSD, RUSDDUSD, QQQBUSD, SPYBUSD, GLDBUSD, XAUTUSD, SILVERUSD, SLVONUSD
```

**TradingView chart links**: `https://www.tradingview.com/chart/?symbol=DELTAIN:{SYMBOL}.P`

## Data Provider: Delta Exchange India
- **REST API**: `https://api.india.delta.exchange/v2/`
- **Products endpoint**: `GET /v2/products?contract_types=perpetual_futures&state=live`
- **Candle history**: `GET /v2/chart/history?symbol={SYMBOL}&interval=5m&start_time={START}&end_time={END}`
- **WebSocket**: Real-time market data feed (L2 order books, recent trades, mark prices)
- **Symbol format**: `{UNDERLYING}` (e.g., `BTCUSD`, `ETHUSD`)

## Primary Timeframe
**5 minutes** (as specified in Bot A). All indicators and engines operate on completed 5m candles only. No lookahead.

## Engines (A1–A8, adapted from Bot A)
1. **A1 — Momentum Explosion**: ATR-normalized acceleration, ROC, volume expansion
2. **A2 — Volume Expansion + Price Impulse**: Relative volume, price displacement
3. **A3 — PDH/PDL/PWH/PWL Breakout**: Prior-day/week high/low close-through detection
4. **A4 — VWAP Reclaim/Rejection**: UTC VWAP reclaim (LONG) / rejection (SHORT)
5. **A5 — Bollinger/Keltner Squeeze Release**: Volatility compression breakout
6. **A6 — UTC Opening Range Breakout**: Configurable UTC ORB from complete candles
7. **A7 — UTC Day-Open Drive**: Directional acceptance away from UTC daily open
8. **A8 — Daily Range Expansion**: Compare developing daily range vs. prior 20 completed ranges

## Signal Guarantee (Step 3 — Mandatory)
- If an engine's conditions and threshold are met, the signal **MUST** be sent
- **Only deduplication**: same symbol + engine + direction + candle time
- **Save each signal to Neon before sending**. If Telegram fails or rate-limits, keep in priority queue (newest first) until delivered. **Never delete** it. Mark late ones with the original time.
- If Neon is down, still send, and save later
- **Backfill history at startup**. Report any symbol that cannot be evaluated, and why
- **Evaluate each engine and symbol independently**. One error must not stop the others

## Feedback System (Step 5 — NO POLLING)
- Telegram is **send-only**. Never use getUpdates/polling, never set or delete a webhook
- Each signal has URL buttons: `Good entry ／ Too early ／ Too late ／ Bad signal`
- Sign links with **HMAC** using a secret environment variable; reject invalid ones
- Save **one feedback per signal** (a later tap replaces it); show a short "Saved" page

## Entry Optimisation (Step 6)
- Track each signal: SL or target hit first, maximum favourable/adverse move, time taken, result after fees
- Store indicator values at signal time with outcome and feedback
- Per-engine statistics: **only after at least 100 closed signals**, propose entry improvements and test on unused data
- Provide `/stats` and `/report` web pages protected by a secret key (not Telegram commands)
- Show old vs new results. Apply only after approval with a POST button on `/report`. Version every change and allow rollback.
- **Feedback or statistics must never suppress a signal by themselves**

## Reliability (Step 7)
- GET and HEAD `/ping` return HTTP 204, empty body, no per-request log
- Tell user how to set an external pinger every 5–10 minutes
- **Auto-reconnect and resubscribe the WebSocket**, detect a stale feed, and alert on Telegram
- After restart, **recover candles**, open signals, and the unsent queue without resending delivered signals

## Deliverables (Step 8)
- ✅ Complete runnable code
- ✅ `requirements.txt`
- ✅ `render.yaml`
- ✅ `.env.example`
- ✅ Database schema (Neon Postgres)
- ✅ README with deployment steps
- ✅ Secrets only in environment variables
- ✅ Tests proving every rule
- ✅ Checklist mapping each rule to the code

## Installation & Deployment
See the full README for step-by-step instructions. Key setup:

1. Clone the repository
2. Install: `pip install -r requirements.txt`
3. Copy `.env.example` to `.env` and fill in your secrets
4. Set up Neon Postgres database
5. Deploy to Render or run locally
6. Configure Telegram bot token and chat ID
7. Run: `python bot_a.py`

## Testing
All engines are tested LONG and SHORT including symmetry and edge cases. Tests cover:
- Completed-candle-only and no-lookahead
- NaN, zero-range, malformed OHLCV, insufficient warm-up
- Feed freshness, alignment, and dependency isolation
- State transitions, expiry, invalidation, re-arming
- Restart do not create duplicate alerts
- Same-event multi-engine consolidation without score inflation
- Valid stop/target, reward-to-risk, stop-distance and time-stop checks
- Backtest next-candle-open entry, cost accounting and stop-first handling
- SQLite recovery, Telegram retry safety and full historical replay report

## Performance Reporting
Walk-forward validation or out-of-sample replay. Report per-engine and consolidated portfolio results after deduplication. Use paper-alert/shadow mode before considering execution integration.

**No strategy can guarantee that profitable trades will never be missed or that false signals will be eliminated**; thresholds are starting defaults requiring validation.

## Historical Backtesting (P0/P1 validation)

Run the repaired no-lookahead replay against public Delta Exchange candle history:

```bash
python run_backtest.py --days 30 --symbols BTCUSD,ETHUSD,SOLUSD --group momentum
python run_backtest.py --days 30 --symbols BTCUSD,ETHUSD,SOLUSD --group breakout
```

The two group runs use the proposed split:
- Momentum: A1 + A2 + A5 + A8
- Breakout & Structure: A3 + A4 + A6 + A7

For a single-engine diagnostic, use `--engines A1` (or another A1–A8 name).
Use the full configured symbol universe only when the API budget and runtime allow it:

```bash
python run_backtest.py --days 30 --all-configured
```

The runner writes `backtest-results/summary.json` and `backtest-results/trades.csv`.
It evaluates completed 5-minute candles, enters at the next candle open, uses
completed daily candles for the A8 baseline, applies configured fees and adverse
slippage, and uses stop-first ordering when intrabar sequence is unknown.

Review sample size, net expectancy, profit factor, maximum drawdown, direction
split, symbol split and engine-attribution groups. Treat results as exploratory
until walk-forward and out-of-sample periods have been checked. The replay does
not place orders and does not prove future profitability.


### Run group comparison in GitHub Actions

A manual workflow is available at **Actions → Historical engine-group backtest → Run workflow**.
Select branch `fix/engine-p0-p1`, choose the same lookback and symbols, then run once
for `momentum` and once for `breakout`. Download each run's `delta-backtest-...`
artifact and compare the reports on the same dates and symbols. The workflow is
manual and does not run on every push.
