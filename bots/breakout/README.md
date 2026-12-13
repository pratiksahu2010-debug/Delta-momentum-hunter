# Breakout & Structure Hunter — Delta Exchange India

Standalone, signal-only Python bot. This package runs **only A3, A4, A6, A7** and has no runtime dependency on the sibling bot.

## Included
- Independent Delta Exchange India REST/WebSocket data feed and 5-minute candle scanner.
- Merged P0/P1 engine corrections and common signal/risk/backtest pipeline.
- Its own engine suite, SQLite state, Telegram configuration and Render template.
- Historical replay runner, database schema and regression tests.

## Engines
- A3
- A4
- A6
- A7

## Local setup
1. Use Python 3.11.
2. `pip install -r requirements.txt`
3. Copy `.env.example` to `.env` and set Delta, Telegram, Neon and HMAC secrets.
4. Set `SQLITE_PATH=./data/breakout_state.sqlite`.
5. Run `python bot_a.py --web`; for one scan use `python bot_a.py --once`.

## Backtest
`python run_backtest.py --days 30 --symbols BTCUSD,ETHUSD,SOLUSD`

The package's EngineSuite is hard-limited to its engine group. Compare both bots on identical symbols and dates. Reports are written to `backtest-results/`.

## Render
Deploy this folder as its own service using `render.yaml`. Give each bot a separate Render service, disk, Neon database, Telegram bot/chat credentials, and HMAC secret. Do not point both bots at the same SQLite file or Neon database.

## Important
This bot sends alerts only and does not place orders. Passing tests does not establish profitability. Run walk-forward/out-of-sample backtests and paper-alert validation before considering live execution.
