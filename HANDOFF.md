# Sentinel — Handoff

*Autonomous financial intelligence for Indian equities. Paper only. Nothing here
places a real order.*

Written 2026-11-14. This document is the whole story: what was built, what was
measured, what the measurements say, and how to run it.

---

## 1. The honest headline

**The system has no edge, and it can prove it.**

Best defensible configuration, three years, real Indian costs:

| | |
|---|---|
| result | **−1.04%** over 3 years |
| per year | **≈ −0.35%** |
| trades | 38 |
| buy-and-hold Nifty 50, same window | **+29.32%** (+9.15% a year) |

The only thing that ever improved it was **refusing to trade**
(−14.46% → −1.04%). Every other change made it worse or did nothing.

Recommendation: hold the index for return. Use this system as a **risk layer**
that keeps you out of bad trades.

---

## 2. What was built

Layered package at `sentinel/`:

```
app/        cli.py (17 commands) · server.py (FastAPI, 31 endpoints) · mcp_server.py (8 MCP tools)
service/    analysis · agents · loop · validation · report · walkforward ·
            diagnose · skip_analysis · fundamental_ic · exit_policy · research · entry
core/       config · indicators · signal · quality · regime · portfolio · paper ·
            backtest · learning · ledger · flow_score · fundamental · execution ·
            sizing · metrics · benchmark
endpoints/  llm (OmniRoute) · gateway (AI safety) · market_data · flows · fundamentals
schemas/    contract.py — JSON contract per agent call
models/     thesis · agent · quality · regime · receipt · portfolio
```

Supporting: `config.yaml`, `run.py` (CLI shim), `README.md`, `HANDOFF.md`,
`tests/` (173 passing), `data/` (SQLite ledger, paper.db, receipts, reports, cache).

### Commands

```
doctor scan analyze analyze --reason monitor validate backtest
receipt quality report open close stats learn news gateway
paper paper-replay flows fundamentals fundamental-ic
walkforward costs skip-analysis diagnose classify mcp research benchmark serve
```

---

## 3. How a decision is made

**Score** (every bar, no judgment): a points system over 26 indicators —
trend (±2), momentum (±2), volume (±1), volatility (−1), flow (±0.75).
Clamped to −5…+5.

**Direction**: composite ≥ +3 → BUY · ≤ −3 → SELL · else NEUTRAL.

**Refusal gate** (before anything is committed):
- flow verdict must be `accumulation` — price up *and* most volume on up days
  *and* volume rising
- regime must be `trending`

**Sizing**: entry = last close · stop = entry − 1.5×ATR(14) ·
target = entry + 2×(entry−stop) · qty = (1% of capital) ÷ risk per share,
capped at 25% of capital.

**Exit** (`time_profit` default): stop · target · or sold if it has not reached
+0.5R within 10 bars · or 20 bars.

**Cost**: itemised Indian delivery equity, slippage both sides — **0.4612%**
per round trip.

---

## 4. The measurements

Every claim below was produced by a command in this repo.

### Signal quality

| test | universe | result |
|---|---|---|
| price composite vs forward 20d | 8 names | IC **−0.094** |
| flow-adjusted composite | 8 names | IC **−0.083** |
| fundamental score, point-in-time, no look-ahead | 64 names × 12 dates | rank IC **−0.021** |
| fundamental score, broad universe | 98 names × 12 dates (n≈70) | rank IC **+0.001** |
| random forest, 18 features, embargoed fold | 1 name | buy-prob IC **0.026** |
| contrarian inversion | 8 names | **−14.60%** |
| embargoed walk-forward gate (IC>0.05 and PF>1.2) | 8 names | **8/8 REJECT** |

As the universe grows the number converges on **zero** — the signature of no
effect, not of an undersized sample.

### Execution

| exit policy | return |
|---|---|
| **time_profit** (cut non-progressing trades) | **−0.89%** |
| fixed stop/target/time | −1.03% |
| trailing 2.5× ATR | −1.27% |
| partial at 1R | −3.47% |
| chandelier 3× | −6.95% |
| trailing 1.5× | −7.69% |
| breakeven stop | −9.78% |

**"Hold for a bigger jump" is the expensive mistake.** Cutting trades that
are not working is the only exit behaviour that helps.

### Costs

Itemised round trip: STT 0.10% + 0.10%, stamp 0.015% / 0.003%,
exchange ~0.003%, GST 18%, slippage 0.10% both sides = **0.4612%**.
At 111 trades that is ₹183,000 on ₹1,000,000 — more than the gross result.

### Refusals (the one thing that works)

| refuse when | skipped | kept | kept return |
|---|---|---|---|
| flow not accumulation | 75 | 36 | **+9.00%** |
| regime not trending | 41 | 70 | −6.68% |
| volume below average | 29 | 82 | −11.93% |
| RSI overbought | 21 | 90 | −22.24% |

---

## 5. Data sources — what is actually reachable

| source | status |
|---|---|
| Yahoo chart (curl_cffi), 300s cache | works |
| Google News RSS | works |
| NSE market-wide turnover | works |
| Screener.in company pages (P&L, growth, ROE, balance sheet, **FII/DII holding trend**) | works, cached 24h |
| NSE per-symbol delivery quantity | **unavailable** (all paths 404) |
| NSE FII/DII daily series | **unavailable** |
| Options OI (NSE `/api/option-chain-equities` → `{}`; Yahoo rate-limited) | **unavailable** |

Unavailable sources return `{"available": false, "reason": ...}` — never a
fabricated number.

LLM: OmniRoute at `http://localhost:20128/v1`, combo `sentinel-free`
(Groq `qwen/qwen3.8-27b` primary + OpenRouter `:free` fallbacks). All calls go
through the AI gateway (injection guard, rate limiter, PII/profanity screen,
audit log).

---

## 6. What did NOT work

Listed so the next person does not repeat it:

- Tuning stop distance, reward:risk, time exit — every widening made it worse.
- More indicators (ADX, +DI/−DI, Bollinger bandwidth, RSI-7, momentum).
- A random forest on 18 features — separates labels, predicts nothing.
- Point-in-time fundamentals, at 8, 64 and 98 names.
- Trading the inversion of the signal.
- Maximising historical profit: best found +5.69%, same setup out-of-sample
  **+0.68%** — an eight-fold decay from one step of selection.

---

## 7. The one rule that matters

Before changing any parameter, ask: **does this pass the embargoed gate?**

```
python run.py walkforward
```

OOS IC > 0.05 **and** OOS PF > 1.2, on blocks never used to choose anything.
Everything built so far fails it. That gate is the project's real output.

---

## 8. Getting started

```bash
cd C:\Users\divya\OneDrive\Desktop\okk\sentinel
pip install -r requirements.txt
python run.py doctor                 # health
python run.py benchmark --strategy   # the honest scoreboard
python run.py research RELIANCE.NS   # read news + data, then rule
python run.py paper                  # live paper pass, no orders
python run.py serve                  # HTTP API on :8765
python -m pytest tests -q            # 173 tests
```
