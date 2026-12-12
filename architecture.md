## Step 2: Architecture Design Comparison

Three architectures were evaluated for the Delta Exchange India signal-only bot adapted from Bot A:

### Architecture A: Modular Monolith with Restart Resilience
**Structure**: Single-process Python application with all components (data feed, engines, orchestrator, alert dispatch) in one process. Uses signal handlers and checkpointing for restart resilience.

**Pros**:
- Simplest to implement and debug
- All state in memory during runtime; SQLite for persistence between restarts
- Easy to test all engines in isolation and together
- Fits within 512 MB RAM and 0.1 CPU headroom
- Straightforward Render free tier deployment
- All code in one place, simpler requirements.txt

**Cons**:
- Single point of failure if process crashes
- Memory pressure during long runs with large candle histories
- Must carefully manage restart recovery

**Best for**: This project's constraints (Render free tier, 512 MB RAM, restart resilience needed)

---

### Architecture B: Micro-service Split (Data Feed + Processing)
**Structure**: Separate processes: (1) Data feed service (REST/WebSocket subscriber), (2) Processing engine service (reads from queue, evaluates engines, sends alerts). Communicates via Redis queue or shared SQLite.

**Pros**:
- Can scale data feed independently
- Better fault isolation
- Could potentially run on different machines

**Cons**:
- Complexity overkill for 512 MB RAM / 0.1 CPU constraint
- Inter-process communication overhead
- Two services to deploy, monitor, and keep alive
- Risk of queue backlog causing delays or missed signals
- More components to fail; harder restart recovery (both services must restart coherently)

**Best for**: Much larger systems; not suitable for this constraint

---

### Architecture C: Serverless Event-Driven (Per-Candle Triggers)
**Structure**: AWS Lambda / Render scheduled triggers that pull candle data, evaluate all engines, send alerts. No long-running process.

**Pros**:
- No server management
- Automatic scaling
- Inherent restart resilience (each invocation is fresh)

**Cons**:
- Cold start latency could miss time-sensitive signals
- WebSocket connections can't persist between invocations
- Rate limiting on Delta India API per invocation
- Difficult to maintain state (candle history, open signals) across invocations
- Neon Postgres would need to store all state, but candle data in RAM per invocation
- Not compatible with WebSocket-based real-time feed requirement
- Too many API calls for 100 symbols × 8 engines × frequent checks

**Best for**: Batch analytics; not suitable for real-time signal generation

---

## Selected Architecture: **Architecture A — Modular Monolith with Restart Resilience**

**Why**: This is the only architecture that satisfies all constraints simultaneously:
- ✅ Runs within 512 MB RAM and 0.1 CPU
- ✅ Can be deployed as Render free web service
- ✅ Designed for restart resilience (recover state on startup)
- ✅ Single process simplifies WebSocket management
- ✅ SQLite + Neon Postgres state persistence pattern is well-understood
- ✅ All 8 engines share context naturally
- ✅ No inter-process communication overhead
- ✅ Straightforward Telegram send-only integration

**Key design decisions derived from Architecture A**:
1. **Single Python process** with all components
2. **Signal handlers** for graceful shutdown and state checkpointing
3. **SQLite** for event IDs, deduplication, alert history, and restart recovery (local, ephemeral)
4. **Neon Postgres** for persistent signal storage — candles kept in RAM, no polling, batch non-urgent writes, let the database sleep
5. **WebSocket connection** that auto-reconnects and resubscribe on stale feed
6. **Startup backfill**: fetch historical candles, evaluate all engines, recover open signals and unsent queue
7. **/ping endpoint** returning HTTP 204 for external pinger
8. **All secrets in environment variables** (.env file)

**Architecture diagram** (simplified):
```
bot_a.py (main process)
│
├── data_feed.py — Delta India REST + WebSocket adapter
│   ├── fetch_historical() — backfill at startup
│   ├── get_candle(symbol, timestamp) — get completed candle
│   ├── websocket_subscribe() — real-time feed with auto-reconnect
│   └── feed_status() — freshness, gaps, availability
│
├── indicators.py — deterministic indicators (ATR, ROC, VWAP, BB, etc.)
│   ├── all work on completed candles only
│   ├── enforce warm-up requirements
│   └── NaN/zero-range/malformed handling
│
├── engines.py — 8 engines (A1–A8), each with evaluate(ctx) -> EngineResult
│   ├── independent evaluation; one error does not stop others
│   ├── threshold comparison (configurable via .env)
│   └── deduplication key: symbol + engine + direction + candle time
│
├── orchestrator.py — engine scheduling, aggregation, scoring, conflict arbitration
│   ├── score aggregation (1–10 scale, default threshold 7)
│   ├── one vote per evidence family; log score components, vetoes, rejection reasons
│   ├── consolidation: same-event multi-engine → one alert, retain engine attribution
│   └── alert formatting for Telegram
│
├── state_store.py — SQLite setup states, event IDs, deduplication, alert history, restart recovery
│   ├── event IDs for deduplication
│   ├── alert history with timestamps and outcomes
│   ├── unsent priority queue (newest first) for failed Telegram delivers
│   └── restart recovery: recover candles, open signals, unsent queue
│
├── telegram_alerts.py — reliable alert formatting/delivery
│   ├── send_signal(signal) — with HMAC-signed feedback links
│   ├── retry safety: priority queue if rate-limited
│   └── never delete queued signals
│
├── backtest.py — next-open fills, fees/slippage, stop-first handling, metrics
│   ├── per-engine attribution
│   ├── statistics after 100+ closed signals
│   └── /stats and /report web pages (protected by secret key)
│
└── config.py — configurable thresholds/dependencies, .env.example
```

## Checklist: Architecture Selection

- [x] Meets 512 MB RAM and 0.1 CPU constraint
- [x] Compatible with Render free web service deployment
- [x] Restart resilience built into design
- [x] Single process simplifies WebSocket management
- [x] SQLite + Neon Postgres storage pattern works with constraints
- [x] All 8 engines can share context naturally
- [x] Telegram send-only (no polling/getUpdates/webhook) compatible
- [x] /ping endpoint for external pinger easily implemented
- [x] Code complexity manageable for single developer/timeline

**Selected: Architecture A — Modular Monolith with Restart Resilience**