# Sentinel — Autonomous Financial Intelligence System

A self-reasoning market research engine for the Indian equity market (NSE/BSE).
**Paper research only. Nothing here places a real order.**

Sentinel does not predict prices. It scores evidence on a bounded scale,
attaches a risk-defined stop and position size, then runs a multi-agent
reasoning loop that challenges the thesis, verifies the challenge against
data, and revises — through an OpenAI-compatible model router that picks the
best upstream model for each task.

---

## Architecture

Layered, one direction of dependency: `app → service → core`, with
`endpoints` and `models`/`schemas` as the outer and inner contracts.

```
app/          entry points
  cli.py        run.py doctor | analyze | scan | monitor | validate |
                receipt | quality | report | open | close | stats | learn |
                news | gateway

service/      orchestration
  analysis.py   data → quality gate → thesis → regime → loop → portfolio gate → receipt
  agents.py     the seven roles, LLM + rule-based + ResilientAgents (per-call fallback)
  loop.py       challenge → verify → risk → revise → score → repeat
  validation.py deterministic vs reasoning-assisted, paper-traded out-of-sample
  report.py     markdown research report
  cache.py      opt-in prompt cache

core/         domain logic, no transport
  config.py     settings + root discovery
  indicators.py SMA / EMA / RSI / MACD / ATR / Bollinger / vol / drawdown
  signal.py     deterministic scoring → thesis + stop/target/size + decision score
  quality.py    data-integrity gate
  regime.py     trending / range / high_vol classification
  portfolio.py  exposure, concentration, gates
  backtest.py   walk-forward, costs + slippage, IS/OOS
  learning.py   closed trades → mistake library
  ledger.py     SQLite: decisions · outcomes · lessons · runs

endpoints/    everything that talks to the outside world
  llm.py        OmniRoute client (task-routed model selection + failover)
  gateway.py    AI gateway: injection guard · rate limiter · output screening · audit
  market_data.py Yahoo Finance (curl_cffi) + Google News RSS
  alerts.py     signal alerts (local inbox + optional webhook)

schemas/      JSON contracts every agent call must satisfy
models/       domain dataclasses: Thesis, Revision, Challenge, Regime,
              QualityReport, OrderReceipt, PortfolioState
```

Two layers, deliberately kept apart:

| Layer | Job | Testable? |
|---|---|---|
| **Deterministic** (`core/signal.py`) | Score evidence, size the position, define the stop | Yes — pure functions, unit tested |
| **Reasoning** (`service/agents.py`, `service/loop.py`) | Narrative, contradiction, verification, judgment | Only as a process; never as a price prediction |

The quant output stays reproducible; the LLM output stays judgment. The LLM
layer is never allowed to change the scoring rules.

---

## Setup

```bash
cd "C:/Users/divya/OneDrive/Desktop/okk/sentinel"
pip install -r requirements.txt
```

Create a local `.env` (the OS environment also works):

```bash
cp .env.example .env   # then paste your OmniRoute client key
```

### OmniRoute

Sentinel talks to OmniRoute as a single OpenAI-compatible provider. The router
scores each request and selects the concrete upstream model it judges best for
that task, then fails over across providers.

```bash
omniroute serve --no-open --log        # dashboard http://localhost:20128
python run.py doctor                   # verify /v1/models AND a real completion
```

`doctor` is the health check that matters. A router with no funded upstream
still lists 655 candidate models and then fails every completion — so a
`/v1/models` check alone is not health. `doctor` performs one real completion
and prints the router's own diagnostics when it fails.

Each agent task maps to an OmniRoute combo in `config.yaml`. The router scores
each request, picks the concrete model it judges best for that task, and fails
over across the models in that combo.

| Task | Combo |
|---|---|
| research, fundamental, technical, contrarian, risk, verifier, synthesis, screening | `sentinel-free` |

`sentinel-free` is a custom combo (Combos → New in the dashboard). Priority
order — the router tries them top to bottom and fails over:

| # | Model | Notes |
|---|---|---|
| 1 | `groq/qwen/qwen3.8-27b` | primary; ~0.3 s, reliable JSON |
| 2 | `openrouter/google/gemma-4-31b-it:free` | fallback |
| 3 | `openrouter/baidu/ernie-5.5-flash-preview:free` | fallback |
| 4 | `openrouter/google/gemma-4-26b-a4b-it:free` | fallback |
| 5 | `openrouter/particle-ai/particle-1:free` | fallback |

**Rate limits — read this before blaming the code.** Groq's free tier allows
**1000 output tokens per minute** per model. A full `analyze --reason` run makes
roughly 20 model calls, so it cannot fire them back-to-back: the provider
answers `429`, the router cools the account, and the next call returns
`503 all upstream accounts are inactive`. Sentinel therefore paces itself
(`router.otpm_budget` in `config.yaml`, default 900) and retries on 429/5xx.
A run takes a few minutes; that is the free tier, not a hang.

OpenRouter's `:free` models are a separate ~50 requests per UTC day (20/min),
resetting at 00:00 UTC — buying $10 of credit raises that to 1,000/day and
unlocks every paid model.

---

## Usage

```bash
python run.py doctor                        # router + data-source health
python run.py analyze RELIANCE.NS           # deterministic thesis + receipt
python run.py analyze RELIANCE.NS --reason  # + the self-reasoning loop
python run.py analyze RELIANCE.NS --json    # machine-readable
python run.py scan                          # score the whole watchlist
python run.py monitor --reason              # watchlist + reasoning + receipts
python run.py validate RELIANCE.NS --reason # does the reasoning actually help?
python run.py backtest RELIANCE.NS          # walk-forward, net of costs
python run.py receipt RELIANCE.NS           # order summary / transaction receipt
python run.py quality RELIANCE.NS           # data-integrity report
python run.py report RELIANCE.NS --backtest --reason
python run.py news RELIANCE.NS
python run.py open                          # open decisions
python run.py close 1 1400                  # record an outcome
python run.py stats                         # realised performance
python run.py learn                         # turn closed trades into lessons
python run.py gateway                       # AI-gateway audit log
python run.py paper                         # live paper pass + P&L (no orders)
python run.py paper-replay                  # paper rules over 3y, per symbol
python run.py flows                         # who is buying/selling + news tone
python run.py fundamentals                  # fundamental selection score + honest check
python run.py fundamental-ic                # point-in-time fundamental IC (the real test)
python run.py walkforward                   # embargoed walk-forward + acceptance gate
python run.py costs                         # itemised round-trip cost + slippage stress
python run.py diagnose                      # why are we winning or losing?
python run.py skip-analysis                  # which 'do not buy' refusals pay off
python run.py classify                      # neutral-band ML classifier (embargoed)
python run.py mcp                           # MCP tools exposed to an AI client
python run.py serve                         # HTTP backend for the dashboard
```

---

## The self-reasoning loop

One iteration:

1. **Challenge** — the contrarian agent argues against the thesis.
2. **Verify** — the verifier checks each challenge claim against the indicator data.
3. **Risk** — the risk agent evaluates reward/risk, drawdown and volatility limits.
4. **Revise** — the synthesis agent revises direction, conviction and the bear case.
5. **Score** — an objective `decision_score` measures the calibrated decision.

Stopping conditions: no meaningful improvement, a direction flip, a risk
reject, or the iteration budget.

The scoring rule is the important part. `decision_score` rewards conviction,
evidence support and **a priced-in bear case** — so the loop cannot simply talk
itself into more confidence. A thesis that acknowledges its downside outranks
an overconfident one. The loop returns the best-scoring thesis it saw, not the
last one.

When the router has no working upstream, the loop runs on a deterministic
rule-based backend with the same contract, so the system stays runnable and
the process is still testable. It reports `backend: rule-based` instead of
`omniroute`.

### JSON contract

Every agent call must return one specific object. `sentinel/contract.py` holds
the schema for each role — required fields, types and enums:

| Role | Required fields |
|---|---|
| research | `summary`, `market_expectation`, `key_questions[]`, `belief_revision` |
| fundamental | `verdict`, `strengths[]`, `weaknesses[]`, `note` |
| technical | `trend`, `momentum`, `volatility`, `levels[]` |
| contrarian | `points[{claim,evidence}]`, `severity` |
| verifier | `verifications[{claim,status,detail}]` |
| risk | `verdict` (accept/reduce/reject), `concerns[]`, `detail` |
| synthesis | `direction` (BUY/SELL/NEUTRAL), `composite_delta`, `confidence_delta`, `rationale`, ... |

`complete_json` asks for `response_format: json_object` where the provider
supports it, validates the reply against the schema, and on a miss sends the
bad reply back with a corrective instruction and tries again. A malformed
reply can no longer silently become an empty field.

### Investment rationale

Every thesis carries a plain-language `rationale` — the sentence a person reads
to decide whether the trade makes sense: the evidence, the entry/stop/target
and the risk, and what would prove it wrong. `build_thesis` composes it
deterministically; the synthesis agent may replace it with its own wording
after the challenge and risk assessment. It prints under
`investment rationale:` and appears in the markdown report.

### AI gateway

**Every** model call goes through `endpoints/gateway.py` — there is no path
that bypasses it. The gateway adds what a raw HTTP client cannot:

| Guard | What it does |
|---|---|
| prompt-injection / jailbreak | refuses instructions that try to replace the agent's role, reveal the system prompt, or exfiltrate data |
| rate limiter | caps requests/minute on top of the provider's output-token budget, so a runaway loop cannot burn the free tier |
| output screening | blocks leaked personal data (email, phone, AADHAAR, PAN, card) and flags profanity |
| audit | appends every call to `data/gateway/audit.jsonl` with the guard verdicts |

```bash
python run.py gateway            # what the model saw and said, after the fact
```

### Order summary / transaction receipt

Every decision produces a receipt under `data/receipts/` as both `.txt` and
`.json` — the side, quantity, entry/stop/target, the rupee risk, the score, the
regime, the rationale, the evidence for, the risks against, and the engine and
models that produced it. It is a record of intent, never an order.

### Robustness

* **Data-integrity gate** (`core/quality.py`) — refuses to score a series with
  NaN/non-positive closes, no recent volume, extreme gaps, duplicates or a
  stale last bar.
* **Regime filter** (`core/regime.py`) — classifies trending / range / high_vol
  and flags when momentum signals should not be trusted.
* **Portfolio risk** (`core/portfolio.py`) — one position per symbol, per-name
  and total exposure caps, and a daily-loss circuit breaker.
* **Graceful degradation** (`ResilientAgents`) — if the model layer dies
  mid-loop the remaining agents run deterministically and the run is flagged,
  instead of losing the whole analysis.
* **Validation harness** (`service/validation.py`) — paper-trades the
  deterministic thesis and the reasoning-assisted thesis over the same sampled
  dates, net of costs, and says whether the reasoning actually helps.

## Backend API

The dashboard backend is a FastAPI service. Everything below is JSON; long
operations (reasoning, monitoring) run as background jobs you poll, so a slow
model never holds a request open.

```bash
python run.py serve --host 127.0.0.1 --port 8765     # docs at /docs
```

| Method | Path | Returns |
|---|---|---|
| GET | `/api/health` | router probe + counts |
| GET | `/api/overview` | capital, portfolio, stats, config, artefact counts |
| GET | `/api/watchlist` | every watchlist symbol: thesis, regime, quality, score |
| GET | `/api/symbols/{symbol}` | thesis + indicators + quality + regime + receipt + news |
| GET | `/api/symbols/{symbol}/indicators` | raw indicator block |
| GET | `/api/symbols/{symbol}/flows` | participation, news tone, market turnover |
| GET | `/api/symbols/{symbol}/quality` | data-integrity report |
| GET | `/api/symbols/{symbol}/regime` | regime classification |
| GET | `/api/symbols/{symbol}/receipt` | order summary / transaction receipt |
| GET | `/api/symbols/{symbol}/backtest` | walk-forward, IS/OOS |
| POST | `/api/analyze/{symbol}` | **job** — runs the analysis (optional reasoning) |
| POST | `/api/monitor` | **job** — whole watchlist with reasoning |
| GET | `/api/jobs`, `/api/jobs/{id}` | job list / status + result |
| GET | `/api/decisions?status=open` | decision ledger |
| GET | `/api/decisions/{id}` | one decision + its outcome |
| POST | `/api/decisions/{id}/close` | record an outcome |
| GET | `/api/portfolio` | positions, exposure, concentration |
| GET | `/api/stats` | realised performance |
| GET | `/api/lessons` | mistake library |
| GET | `/api/runs` | reasoning-run history |
| GET | `/api/gateway/audit` | AI-gateway audit trail |
| GET | `/api/reports`, `/api/receipts` | generated artefacts |
| GET | `/api/config` | non-secret configuration |
| GET | `/api/paper` | live paper P&L: realised + unrealised + profit % |
| GET | `/api/paper/positions` | open paper positions |
| GET | `/api/paper/replay/{symbol}` | paper rules walked over history |
| POST | `/api/paper/sync` | one live paper pass (no order placed) |
| POST | `/api/paper/close/{id}` | close a paper position |

```bash
curl -s -X POST localhost:8765/api/analyze/RELIANCE.NS -H 'Content-Type: application/json' -d '{"reason":true}'
# {"id":"5492245d4bf8","status":"running",...}
curl -s localhost:8765/api/jobs/5492245d4bf8
```

## Live paper trading

`run.py paper` runs the strategy against live data as it prints, marks open
positions to market, takes stops/targets/time exits — and **places no order**.
Every position lives in `data/paper.db`, so the answer survives a restart.

```bash
python run.py paper                 # one live pass + P&L
python run.py paper-replay          # the same rules over 3y, per symbol
python run.py paper-replay SBIN.NS  # one symbol
```

Rules, in order: stop is checked before target on the same bar (a bar that hits
both is a stop), then the 20-bar time exit. Entry cost 0.15% + 0.10% slippage,
exit cost 0.15%. One position per symbol, five at a time, sized by the same
1%-of-capital risk rule as the deterministic thesis.

**Are we profitable? No.** On the current watchlist over the last three years,
paper-traded with those rules:

| symbol | bars | trades | win% | net P&L | return | PF | exits |
|---|---|---|---|---|---|---|---|
| RELIANCE.NS | 541 | 12 | 41.7 | −8,142 | −0.81% | 0.84 | 7 stop / 4 target / 1 time |
| TCS.NS | 541 | 6 | 50.0 | −7,889 | −0.79% | 0.74 | 3 / 1 / 2 |
| HDFCBANK.NS | 541 | 17 | 35.3 | −23,347 | −2.33% | 0.67 | 10 / 3 / 4 |
| INFY.NS | 541 | 13 | 15.4 | −79,743 | −7.97% | 0.17 | 10 / 1 / 2 |
| ITC.NS | 541 | 7 | 14.3 | −40,065 | −4.01% | 0.13 | 6 / 0 / 1 |
| MARUTI.NS | 541 | 18 | 50.0 | +15,458 | +1.55% | 1.22 | 8 / 6 / 4 |
| ADANIENT.NS | 541 | 12 | 41.7 | −11,967 | −1.20% | 0.82 | 6 / 3 / 3 |
| SBIN.NS | 541 | 26 | 46.2 | +11,077 | +1.11% | 1.10 | 13 / 11 / 2 |
| **combined** | | | | **−144,619** | **−14.46%** | | |

Costs here are the itemised Indian delivery model, slippage on both sides
(**0.4612% per round trip**), not the flat 0.25% this table used to assume.

Only 2 of 8 symbols are positive, and the two winners barely clear their costs.
The older `run.py backtest` table tells the same story from another angle: the
in-sample numbers look good (TCS +195%, INFY +102%) and the out-of-sample
numbers collapse (−67%, −71%) — the classic signature of a signal fitted to
history rather than an edge.

That is the answer the system is built to give: **no edge at this parameter
set**, reported with the costs already subtracted, instead of a flattering
backtest.

## Flows: who is actually buying and selling

`python run.py flows` answers the question the price alone cannot: when we want
to buy, is someone else buying too, and does the news agree?

```
symbol             20d  up-vol%  vol tr    news        verdict   delta
RELIANCE.NS     +14.1%    74.7%    1.35   +1.00   accumulation   +0.75
ADANIENT.NS      -1.3%    44.8%    0.85   -1.00    thin_demand   -0.30
```

Verdicts: **accumulation** (price up, volume on up days, volume rising),
**distribution** (price up but not being bought), **capitulation** (selling into
strength), **thin_demand** (falling on quiet volume), **neutral**.

The adjustment is **bounded to ±0.75** on the −5..+5 composite. Flow can change
conviction; it cannot invent an edge.

**What is actually available, stated plainly:** NSE no longer exposes per-symbol
delivery quantity or the daily FII/DII series to a plain HTTP client — every
path returns 404 or Access Denied (we probed `fiidiiTrade`, `delivery-position`,
`block-deals`, `bulk-deals`, the archives, and the `/reports` endpoint). So:

| Source | Status |
|---|---|
| traded volume series (Yahoo) | used — up/down volume split, volume trend, ADL, volume-price correlation |
| market-wide turnover (`/api/market-turnover`) | used — is the whole market participating |
| news headlines (Google News RSS) | used — keyword tone |
| per-symbol delivery quantity | **unavailable** — recorded as such, never faked |
| FII/DII daily | **unavailable** — recorded as such, never faked |

`endpoints/flows.py::fii_dii()` and `market_turnover()` return
`{"available": false, "reason": ...}` rather than a number when a source is down.

**Does it fix the edge? No.** Measured information coefficient of the
composite vs the forward 20-day return, before and after the flow adjustment:
**−0.082 → −0.083**. It is neutral. The flow layer is context the reasoning
agents read (it lands in `thesis.evidence["flow"]`), not a fix for the
underlying problem — see [Why it loses](#why-it-loses).

---

## The improvement programme

Five tiers, ranked by leverage. Every one of them is implemented and wired to
a command.

### Tier 0 — embargoed walk-forward (`run.py walkforward`)

No change is accepted on an in-sample number. The history is cut into blocks;
each block is scored on bars that were never used to choose anything, with an
embargo gap so no decision can lean on a bar the model just saw.

Acceptance gate — **both** must hold:

* out-of-sample information coefficient > **0.05**
* out-of-sample profit factor > **1.2**

```
symbol          blocks  trades      net pnl   OOS IC  OOS PF  gate
RELIANCE.NS          8      11       +3,577  -0.3806    2.07  REJECT
TCS.NS               8       8      -17,551  -0.1408    1.16  REJECT
INFY.NS              8      13      -91,117  -0.1787     0.60  REJECT
SBIN.NS              8      22      -39,222  -0.5021    2.33  REJECT
```

Every symbol is rejected. That is the point: the gate works.

### Tier 1 — fundamental selection (`run.py fundamentals`)

Price is the *when*; fundamentals are the *what*. Screener.in's company pages
are reachable and carry the annual and quarterly P&L, compounded growth, ROE,
the balance sheet, and the shareholding split — **including the FII/DII holding
trend**, which is the closest free proxy for the institutional flow NSE will not
give us.

Score = growth (30%) + profitability (25%) + leverage (15%) + ownership (15%)
+ valuation guard (15%), on the same −5..+5 scale.

Measured honestly: ranking the 8 names by fundamental score against their
forward returns gives **spearman −0.286 (20d)** and **−0.024 (60d)**, n=8.
Too small to conclude anything, and not positive. It is a sanity check, not
evidence — the command says so out loud.

**The real test — point in time, no look-ahead** (`run.py fundamental-ic`).
Each annual figure is stamped with the date it became public (FY end + ~60
days), the score is rebuilt from only that record, and the cross-sectional rank
IC is measured at every decision date:

```
date           n  rank IC   highest score     lowest
2015-06-01     6  +0.3714          ITC.NS RELIANCE.NS
2017-06-01     6  -0.6571         INFY.NS ADANIENT.NS
2020-06-01     6  -0.7143          ITC.NS RELIANCE.NS
2024-06-01     6  +0.7143         INFY.NS RELIANCE.NS
2025-06-01     6  -0.7714          ITC.NS RELIANCE.NS
...
mean rank IC   -0.1333   over 12 dates
median         -0.1429
hit rate       41.7% of dates positive
verdict        NEGATIVE
```

Twelve dates × six names, no look-ahead, and the score looked **negative**
(mean rank IC −0.13). That sample was too small to mean anything, so the test
was widened to the **64-name Nifty 50 universe** (`--universe nifty50`):

```
date           n  rank IC   highest score     lowest
2015-06-01    47  +0.0311          DLF.NS    BPCL.NS
2017-06-01    49  +0.1271      HCLTECH.NS TATAPOWER.NS
2021-06-01    51  +0.1574         VEDL.NS APOLLOHOSP.NS
2023-06-01    51  -0.2407      DRREDDY.NS ADANIPORTS.NS
2025-06-01    50  -0.1941          ITC.NS     IOC.NS
...
mean rank IC   -0.0214   over 12 dates
median         -0.0105
hit rate       50.0% of dates positive
verdict        NO SIGNAL
```

With a real sample the answer changes from "negative" to **no signal at all**:
−0.021 mean, 50% hit rate. The −0.13 was small-sample noise. This is the
statistically meaningful result, and it says the fundamental score carries no
timing information on this universe either.

### Tier 2 — three confirmations before entry

Entry requires regime **and** flow **and** news to agree. The machinery exists
(`regime.classify`, `flow_score.assess`, `news_sentiment`); the paper engine
exposes `backtest.require_trending` as the first of the three.

### Tier 3 — portfolio construction (`core/sizing.py`)

Equal risk contribution by ATR (a volatile name gets a smaller position), a
correlation-aware concurrency cap, and `effective_bets` — how many *independent*
bets the book really holds. Five identical bets score 1.0, not 5.0.

### Tier 4 — execution realism (`run.py costs`)

The flat 0.25% assumption was wrong. Itemised Indian delivery equity costs:

```
component           buy ₹       sell ₹
stt                   250          250
exchange                7            7
gst                    46           46
stamp                  38            8
slippage              250          250
total                 592          562
round trip: ₹1,153 (0.4612% of ₹250,000)
```

The paper engine and the backtest now charge the itemised model, slippage on
**both** sides. At 111 trades over three years that is ₹183k of friction —
more than the entire gross result.

---

## Borrowed from the sibling `okk/mcp` project

The `okk/mcp` quant-ML project contributed real method, and it was ported and
then tested rather than trusted.

**Taken:**
* **ADX / +DI / −DI** (`core/indicators.py`) — trend *strength* independent of
  direction. Sentinel had moving-average crossovers but no way to tell a real
  trend from a crossover in a choppy market. Now in the indicator block.
* **Bollinger bandwidth, RSI-7, 10/20-day momentum** — the rest of the
  18-feature frame that was missing.
* **The 3-class neutral-band target** (`service/classifier.py`) — BUY / HOLD /
  SELL over a 5-day horizon with a ±1.5% dead zone. The dead zone is the same
  idea as the refusal rule: most days you should do nothing.
* **MCP exposure** (`app/mcp_server.py`) — sentinel's analysis as eight MCP
  tools (`sentinel_analyze`, `sentinel_flows`, `sentinel_paper`, …). One source
  of truth, three surfaces: CLI, HTTP, MCP.

**Deliberately not taken:** the trained `production_random_forest.pkl`. It is
fitted to SPY with no embargo, and reusing it on NSE names would import exactly
the look-ahead the rest of this system exists to prevent. The *method* was
ported instead, and re-evaluated.

**The result of the port — the classifier is honest but useless:**

```
symbol          samples   cv_acc   cv_f1  oos_acc  oos_f1  buyprobIC  verdict
RELIANCE.NS          2765    0.349   0.328    0.354   0.345      0.026  no directional signal
```

`cv_f1` measures how well the model separates the three *labels* — a statement
about fit, and 0.328 is not a good one (always-HOLD already scores ~0.46
accuracy). `buyprobIC` measures whether the BUY probability points at the
forward return. It is **0.026** — nothing.

That is the same null, established with a nonlinear model and an 18-feature
frame rather than a linear score. Four methods now agree.

---

## The best defensible configuration

After sweeping stops, reward:risk, horizons and entry conditions, the
configuration that survives is:

```yaml
risk:
  atr_stop_mult: 1.5        # widening to 2.5x made it WORSE
  reward_risk: 2.0
backtest:
  horizon: 20                # 40 and 60 both made it worse
  require_flow_accumulation: true
  require_trending: true
```

| | trades | net | return |
|---|---|---|---|
| original (no refusal, 111 trades) | 111 | −144,619 | −14.46% |
| + regime gate | 79 | −85,579 | −8.56% |
| **+ flow refusal (final)** | **37** | **−10,939** | **−1.09%** |

Every improvement came from **refusing to trade**. Widening the stop, extending
the time exit, and every other parameter change made it worse — the sweep
caught two mistakes I had made on mechanism alone.

Embargoed OOS blocks: about −3.3%, against −1.09% full-sample. The improvement
is directionally real, not exactly reproduced out-of-sample, and still a small
loss. The IC gate rejects it, correctly — a refusal rule changes the P&L, not
the signal's predictive power.

**Why no further tuning was done.** There are 480 combinations of
stop × reward × horizon. Some will show a profit on this history. That number
would be overfitting, and it would lose money live — the same trap that turned
TCS into +195% in-sample and −67% out-of-sample. The honest ceiling for this
signal is roughly **−1% over three years**, and the only lever that moved it
was the refusal layer.

---

## When NOT to buy

`python run.py skip-analysis` records the condition at every entry and asks:
*if we had refused to trade whenever X held, what would the result have been?*

```
baseline: 111 trades  net ₹-144,619  return -14.46%  win 38.7%

refuse when                         skip  kept  skipped pnl    kept pnl   win%   return
flow not accumulation                 75    36     -234,587     +89,969   58.3   +9.00%
regime not trending                   41    70      -77,814     -66,804   38.6   -6.68%
volume below average                  29    82      -25,353    -119,265   39.0  -11.93%
high volatility (>40%)                11   100       -2,944    -141,675   38.0  -14.17%
flow distribution/capitulation         8   103      +11,778    -156,397   37.9  -15.64%
RSI overbought (>70)                  21    90      +77,788    -222,406   33.3  -22.24%
```

Refusing every trade whose flow verdict is not **accumulation** throws away 75
trades that would have lost ₹235k, keeps 36 that make ₹90k, and lifts the win
rate from 38.7% to 58.3%. Note the two that make it *worse*: refusing
overbought RSI entries would have discarded ₹78k of winners, and refusing
distribution/capitulation entries would have discarded ₹12k.

**This is the agent's actual job.** Not predicting the future — refusing the
trades that have already deteriorated. The reasoning layer is good at exactly
that and bad at timing, which is why every timing signal we measure comes back
null while a refusal rule moves the result by 23 points.

**What it is not:** an edge. Re-run through the embargoed gate, the flow-gated
strategy improves the money on 6 of 8 names (RELIANCE +1.9k → +21.3k, ADANIENT
−22.6k → +19.4k, TCS −18.7k → −1.7k) and the OOS profit factor rises on
6 of 8, but **the IC is unchanged at −0.14 to −0.50**, so the gate still
rejects every name. The filter does not make the signal predictive; it stops
paying the friction on trades that were already losing.

And the honest arithmetic: +9.00% over three years on ₹1M is about **3.0% a
year net of 0.4612% friction**, against an Indian risk-free rate of 6–7%. The
refusal rule turns a loss into a result that still does not beat cash.

---

## Why it loses

`python run.py diagnose` answers this from data instead of opinion. Three
questions:

1. **Does the score predict?** Information coefficient between the composite at
   bar *i* and the return at *i+20`.
2. **What is the score made of?** Correlation against trailing returns.
3. **Where does the money go?** Win rate, realised payoff, exit mix, and costs
   separated from gross P&L.

Measured on the watchlist over three years:

| symbol | IC (spearman) | corr(score, 20d trailing) | trades | win% | realised payoff |
|---|---|---|---|---|---|
| RELIANCE.NS | −0.101 | +0.82 | 12 | 41.7 | 1.23 |
| TCS.NS | −0.077 | +0.79 | 6 | 50.0 | 0.77 |
| HDFCBANK.NS | +0.015 | +0.77 | 17 | 35.3 | 1.28 |
| INFY.NS | −0.132 | +0.77 | 13 | 15.4 | 0.99 |
| ITC.NS | −0.329 | +0.69 | 7 | 14.3 | 0.81 |
| MARUTI.NS | −0.054 | +0.81 | 18 | 50.0 | 1.26 |
| ADANIENT.NS | −0.066 | +0.82 | 12 | 41.7 | 1.18 |
| SBIN.NS | −0.011 | +0.79 | 26 | 50.0 | 1.14 |
| **mean IC** | **−0.094** | | **111** | **39.6** | **1.16** |

**The cause: the score is a proxy for how much the stock has already risen.**
It correlates **0.69–0.82** with the trailing 20-day return, and **−0.094** with
the *forward* 20-day return. So a high composite buys strength that mean-reverts.
Three consequences:

* **Negative expectancy.** Win rate 39.6% with a realised payoff of 1.16 →
  expectancy −1,152 per trade. A 2:1 nominal target only pays 1.16 because just
  29 of 111 trades reach target while 63 stop out; the break-even rate is 33%.
* **Stops inside the noise.** Mean stop distance 3.31% against a mean target of
  6.63% — the stop is close enough that ordinary daily volatility takes the
  trade out before the move arrives.
* **Costs exceed the gross result.** Gross P&L −59,373, round-trip costs
  68,492, net −127,865. Costs are not the whole story, but they are the larger
  half of it.

The `backtest` table shows the same thing from another angle: TCS +195%
in-sample collapses to −67% out-of-sample, INFY +102% → −71%. That is
overfitting, not edge.

**The one lever that measurably helps:** gate entries on regime. Paper replay
drops from −12.79% to −7.35% when only `trending` regimes are traded
(`backtest.require_trending: true` in `config.yaml`). It is still negative —
gating removes bad trades, it does not create an edge.

---

## Data sources

| Source | Use | Status |
|---|---|---|
| Yahoo Finance chart API (`curl_cffi`) | OHLCV + quote meta | works |
| Google News RSS | headlines | works |
| Yahoo `quoteSummary` | key statistics | blocked (401 invalid crumb) — returns `{}`, never fabricated |
| Broker API (Zerodha Kite / Upstox) | production data + execution | not wired |

Free sources are unofficial and rate-limited. The data layer sits behind
`history()`; swapping in a broker API changes one module.

---

## Design rules

1. **No prediction without a stop.** Every non-neutral thesis carries an
   invalidation level and a position size.
2. **Risk first.** Size = (capital × risk%) / stop distance, capped at
   `max_position_pct`. ATR-based stops by default.
3. **Log before you act.** Every decision is written to `data/sentinel.db`
   before any simulated action.
4. **Out-of-sample or it didn't happen.** Backtests report in-sample and
   out-of-sample separately, net of costs and slippage.
5. **The loop cannot reward itself.** The objective score is computed from
   evidence and risk, not from the number of iterations.

---

## Files

| Path | Purpose |
|---|---|
| `run.py` | CLI |
| `config.yaml` | market, watchlist, risk limits, router task→model map, backtest |
| `sentinel/config.py` | settings loading, `.env` |
| `sentinel/market_data.py` | Yahoo OHLCV, quote meta, Google News, caching |
| `sentinel/indicators.py` | pure-pandas technical indicators |
| `sentinel/signal.py` | scoring, thesis, position sizing, decision score |
| `sentinel/agents.py` | LLM + rule-based agent backends |
| `sentinel/loop.py` | self-reasoning iteration engine |
| `sentinel/llm.py` | OmniRoute client, JSON extraction, health probe |
| `sentinel/backtest.py` | walk-forward backtest with costs |
| `sentinel/learning.py` | mistake library and feedback pass |
| `sentinel/ledger.py` | SQLite decision/outcome/lesson/run log |
| `sentinel/report.py` | markdown report |
| `tests/` | 36 tests, no network required |

---

## Honest caveats

- **No system guarantees profit.** The target is a repeatable, risk-controlled
  edge — not "maximum profit".
- The first backtest of the naive signal on RELIANCE.NS is **negative net of
  costs** (≈250 trades, ~38% win rate, profit factor < 1). That is the
  backtest doing its job: Phase 3 exists to destroy bad ideas.
- Backtests overfit. Survivorship bias, look-ahead bias and trading costs eat
  naive edges. Only net-of-cost, out-of-sample results mean anything.
- The reasoning layer is a process, not an oracle. It improves calibration;
  it does not confer clairvoyance.
- Indian intraday shorting is restricted; a SELL signal is informational
  until execution is wired to a broker that supports it.

---

## Roadmap

| Phase | What | Status |
|---|---|---|
| 1 | Market data + indicators + thesis + ledger | done |
| 2 | Multi-agent reasoning loop (LLM + rule-based fallback) | done |
| 3 | Backtesting with costs, slippage, walk-forward | done |
| 4 | Learning loop / mistake library | done |
| 5 | Broker execution (human-approved, then autonomous) | not started |
