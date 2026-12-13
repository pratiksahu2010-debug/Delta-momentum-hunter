# Delta Exchange India — Two Independent Signal Bots

This repository deploys **two separate Render web services** from the same tested codebase. Each process loads only its assigned four engines. Both are signal-only: no order placement or exchange trading credentials are used.

## Engine assignment (fixed)

| Render service | `ENGINE_GROUP` | Enabled engines |
|---|---|---|
| Delta Momentum Hunter | `momentum` | **A1, A2, A5, A8** |
| Delta Breakout & Structure Hunter | `breakout` | **A3, A4, A6, A7** |

The engine suite fails closed for any unknown group and verifies the instantiated engine names at startup. Do not set `ENGINE_GROUP=all`.

## Runtime

- Delta Exchange India public REST market data.
- Primary timeframe: completed **5-minute** candles; no partial-candle evaluation.
- Dynamic live perpetual-futures catalogue; scan target is configured by `DELTA_MAX_SYMBOLS` (default 100).
- Each engine is evaluated independently; one engine exception is logged and does not stop its siblings.
- Qualified engine results are consolidated within that bot into a directional alert with engine attribution and structural entry/SL/TP levels. The current orchestrator can still reject a group-level alert for opposing-direction conflict, an invalid structural risk plan, or an extreme late-entry condition; these are second-stage safety gates, not engine thresholds, and must be monitored in logs.
- Exact event idempotency is namespaced by `BOT_ID`, so the two services can safely share the same Neon database without one bot reserving the other's event key. Startup fails closed if Neon, Telegram, HMAC, feedback URL or stats credentials are missing or invalid.
- No rolling same-setup cooldown is applied by notification reservation. Repeated delivery prevention is based on the exact bot, symbol, timeframe, direction and candle timestamp.
- Telegram is send-only. No getUpdates polling and no webhook setup/deletion.
- `GET /ping` and `HEAD /ping` return an empty HTTP 204. `GET /health` exposes worker status, selected group and last-cycle age.
- `/fb` accepts signed feedback links; `/stats?key=...` is protected by `STATS_SECRET_KEY`.

### Data-feed note

The active scanner uses REST candle-history requests on each scan cycle. A WebSocket client exists in `data_feed.py`, but the production scan loop does not currently start or depend on it. Do not describe the running service as WebSocket-driven. REST fetch failures, empty history, invalid candles, stale candles and warm-up failures are logged and skipped rather than fabricated.

## Render deployment

The root `render.yaml` defines both independent always-on services:

- `delta-momentum-hunter`
- `delta-breakout-structure-hunter`

Both use `python bot_a.py --web`, with distinct `ENGINE_GROUP`, `BOT_ID` and SQLite paths. Each service needs these Dashboard secrets:

- `NEON_DB_URL` — a Neon Postgres connection string with SSL enabled.
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`
- `TELEGRAM_HMAC_SECRET` — use a long random secret (32+ characters).
- `FEEDBACK_BASE_URL` — that service's own public URL followed by `/fb`.
- `STATS_SECRET_KEY` — a separate long random secret.

Use a different `FEEDBACK_BASE_URL` and `STATS_SECRET_KEY` for each service. The Telegram bot token and chat ID may be shared if both bots should post to the same chat. The Neon database may be shared; the event keys are bot-namespaced. Apply `schema.sql` to Neon before first deployment if you want the complete reporting schema; the application also creates its core tables on startup.

**Always-on compute is required for continuous scanning.** Render free web services can spin down while idle; use the paid `starter` plan configured in the Blueprint or choose another always-on plan. No persistent disk is configured: SQLite is a local fallback, while Neon is the durable store.

### Required deployment checks

1. Connect this GitHub repository to Render and create the Blueprint from `render.yaml`.
2. Add the secrets to both services. Set each service's own `FEEDBACK_BASE_URL`.
3. Confirm each service's environment shows the correct engine group and bot ID.
4. Confirm `GET /ping` returns 204 with an empty body and `GET /health` reports the correct group and a recent successful cycle.
5. Confirm logs show exactly four initialized engines for that service.
6. Verify a controlled Telegram test in a separate test chat before enabling the production chat.
7. Monitor REST API errors, candle freshness, symbol coverage, scan duration, Neon writes and Telegram retry backlog.

## Environment

Copy `.env.example` and set at minimum `ENGINE_GROUP`, `BOT_ID`, `NEON_DB_URL`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `TELEGRAM_HMAC_SECRET`, `FEEDBACK_BASE_URL` and `STATS_SECRET_KEY`.

For local testing:
```bash
pip install -r requirements.txt
ENGINE_GROUP=momentum BOT_ID=momentum python bot_a.py --once
ENGINE_GROUP=breakout BOT_ID=breakout python bot_a.py --once
```

## Tests and backtests

Run:
```bash
pytest -q
python run_backtest.py --days 30 --symbols BTCUSD,ETHUSD,SOLUSD --group momentum
python run_backtest.py --days 30 --symbols BTCUSD,ETHUSD,SOLUSD --group breakout
```

Backtests use completed candles, next-candle-open entries, fees/slippage and conservative stop-first ordering. Run identical dates and symbols for both groups and inspect trade count, net expectancy, profit factor, max drawdown, direction and per-engine attribution. Unit tests and successful deployment checks do **not** establish profitability. Use historical walk-forward/out-of-sample validation and paper-alert observation before relying on signals.

## Safety

- Signal-only; no order placement.
- No strategy guarantees profitable outcomes or eliminates false signals.
- Thresholds are configurable starting values, not proof of a validated edge.
- Never commit API tokens, database URLs, Telegram credentials or secret keys.
