"""Aaroh command line interface.

  python run.py doctor                        router + data-source health check
  python run.py analyze RELIANCE.NS           deterministic thesis + receipt
  python run.py analyze RELIANCE.NS --reason  add the self-reasoning loop
  python run.py scan                          score the whole watchlist
  python run.py monitor                       watchlist scan + reasoning + receipts
  python run.py validate RELIANCE.NS          does the reasoning actually help?
  python run.py backtest RELIANCE.NS          walk-forward, net of costs
  python run.py receipt RELIANCE.NS           print/save an order summary
  python run.py quality RELIANCE.NS           data-integrity report
  python run.py report RELIANCE.NS            markdown research report
  python run.py open                          open decisions
  python run.py close 1 1400                  record an outcome
  python run.py stats                         realised performance
  python run.py learn                         turn closed trades into lessons
  python run.py news RELIANCE.NS              recent headlines
  python run.py gateway                       AI-gateway audit log

Every model call goes through the AI gateway (prompt-injection guard, rate
limiter, output screening, audit log). Paper research only — nothing here
places a real order.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from aaroh.core import backtest as bt
from aaroh.core import learning, ledger, paper, portfolio, quality, regime, signal
from aaroh.core.config import Settings
from aaroh.endpoints import alerts as alerts_mod
from aaroh.endpoints import market_data
from aaroh.endpoints.gateway import AIGateway, GatewayConfig
from aaroh.endpoints.llm import OmniRouteClient
from aaroh.models import build_receipt
from aaroh.service import report as report_mod
from aaroh.service import validation
from aaroh.service.agents import make_agents
from aaroh.service.analysis import analyse
from aaroh.service.cache import PromptCache
from aaroh.service.loop import run_loop


# --------------------------------------------------------------------------
# wiring
# --------------------------------------------------------------------------

def _settings() -> Settings:
    return Settings.load()


def _limits(s: Settings) -> signal.RiskLimits:
    return signal.RiskLimits.from_dict(s.risk)


def _gateway(s: Settings) -> tuple[AIGateway | None, dict]:
    """Build the AI gateway (client + guards) and probe it with one completion."""
    if not s.router.api_key:
        return None, {"ok": False, "error": "OMNIROUTE_API_KEY is not set in the environment"}
    client = OmniRouteClient.from_config(s.router)
    gwcfg = getattr(s, "gateway", None) or {}
    cfg = GatewayConfig(
        block_injection=True,
        block_profanity=bool(gwcfg.get("block_profanity", False)),
        block_pii=True,
        requests_per_minute=int(gwcfg.get("requests_per_minute", 20)),
        cache_ttl_seconds=int(gwcfg.get("cache_ttl_seconds", 0)),
        audit=True,
    )
    cache = PromptCache(default_ttl=cfg.cache_ttl_seconds) if cfg.cache_ttl_seconds else None
    gw = AIGateway(client, config=cfg, cache=cache)
    return gw, gw.probe()


def _agents(s: Settings, prefer_llm: bool = True):
    if not prefer_llm:
        return make_agents(None), {"ok": False, "note": "LLM disabled by flag"}
    gw, probe = _gateway(s)
    if gw is None or not probe.get("ok"):
        return make_agents(None), probe
    return make_agents(gw), probe


def _alert_sink(s: Settings) -> alerts_mod.AlertSink | None:
    cfg = getattr(s, "alerts", None) or {}
    if not cfg:
        return None
    return alerts_mod.AlertSink(webhook=cfg.get("webhook"))


def _print_probe_warning(probe: dict) -> None:
    err = probe.get("error") or (probe.get("detail") or {}).get("message")
    print(f"[warn] OmniRoute could not serve a completion: {err}")
    detail = probe.get("detail") or {}
    diag = detail.get("diagnostics") or {}
    if diag:
        print(f"[warn] pool={diag.get('poolSize')} attempted={diag.get('attempted')}")
        for x in (diag.get("excluded") or [])[:5]:
            print(f"[warn]   excluded: {x.get('provider')} — {x.get('reason')}")
    print("[warn] falling back to the rule-based reasoning backend")


def _print_warnings(warnings: list[str]) -> None:
    for w in warnings:
        print(f"[warn] {w}")


# --------------------------------------------------------------------------
# commands
# --------------------------------------------------------------------------

def cmd_doctor(args, s: Settings) -> int:
    print("Aaroh doctor")
    print()
    print(f"  config        {s.market.get('exchange','?')} / {s.market.get('suffix','?')} / {s.market.get('currency','?')}")
    print(f"  watchlist     {len(s.watchlist)} symbols")
    print(f"  router        {s.router.base_url}")
    print(f"  api key       {'set' if s.router.api_key else 'MISSING'}")
    gwcfg = getattr(s, "gateway", None) or {}
    print(f"  ai gateway    injection guard on · rate limit {gwcfg.get('requests_per_minute', 20)}/min")
    print("  task -> model")
    for task, model in s.router.tasks.items():
        print(f"    {task:12s} {model}")
    print()

    out = {"router": None, "data": None, "lessons": len(learning.checklist()),
           "gateway_calls": 0}
    gw, probe = _gateway(s)
    print("  router probe")
    print(f"    models listed : {probe.get('models', 0)}")
    print(f"    completion ok : {probe.get('ok')}")
    if probe.get("ok"):
        print(f"    reply         : {probe.get('reply')}")
        print(f"    provider model: {probe.get('provider_model')}")
        print(f"    latency       : {probe.get('latency_ms')} ms")
    else:
        print(f"    error         : {probe.get('error')}")
        diag = (probe.get("detail") or {}).get("diagnostics") or {}
        if diag:
            print(f"    pool          : {diag.get('poolSize')}   attempted: {diag.get('attempted')}")
            for x in (diag.get("excluded") or [])[:5]:
                print(f"    excluded      : {x.get('provider')} — {x.get('reason')}")
    out["router"] = probe
    out["gateway_calls"] = len(getattr(gw, "calls", []) or [])

    print()
    print("  data sources")
    symbol = args.symbol or (s.watchlist[0] if s.watchlist else "RELIANCE.NS")
    try:
        rows = market_data.history(symbol, period="1y", interval="1d")
        meta = market_data.quote_meta(symbol)
        df = market_data.to_frame(rows)
        rep = quality.validate_series(symbol, df)
        print(f"    OHLCV         ok  {len(rows)} rows for {symbol}")
        print(f"    quote meta    ok  {meta.get('longName', '?')} @ {meta.get('regularMarketPrice', '?')}")
        print(f"    data quality  {'ok' if rep.ok else 'FAIL'}  ({len(rep.checks)} checks)")
        out["data"] = {"ohlcv_rows": len(rows), "meta": meta, "quality": rep.as_dict()}
    except Exception as e:
        print(f"    OHLCV         FAIL {type(e).__name__}: {e}")
        out["data"] = {"error": str(e)}
    try:
        items = market_data.news(symbol)
        print(f"    news          ok  {len(items)} headlines")
        out.setdefault("data", {})["news"] = len(items)
    except Exception as e:
        print(f"    news          FAIL {type(e).__name__}: {e}")

    print()
    print(f"  lessons        {len(learning.checklist())} active")
    print()
    if args.json:
        print(json.dumps(out, indent=2, default=str))
        return 0
    if not probe.get("ok"):
        print("  NOTE: the router is serving /v1/models but no upstream can")
        print("        complete. Add credit to a provider connection (or add a")
        print("        new one) in the OmniRoute dashboard, then re-run doctor.")
    return 0


def cmd_analyze(args, s: Settings) -> int:
    symbol = args.symbol.upper()
    state = None
    if not args.no_portfolio:
        try:
            state = portfolio.state_from_ledger(float(s.risk.get("capital", 1_000_000)))
        except Exception:
            state = None

    agents = None
    if args.reason:
        agents, probe = _agents(s)
        if not probe.get("ok"):
            _print_probe_warning(probe)

    try:
        result = analyse(symbol, s, agents=agents, run_reasoning=args.reason,
                         include_news=args.news, portfolio_state=state)
    except market_data.DataUnavailable as e:
        print(f"ERROR: {e}")
        return 1
    except Exception as e:
        print(f"ERROR: {type(e).__name__}: {e}")
        return 1

    thesis = result.thesis
    _print_warnings(result.warnings)

    decision_id = None
    if not args.no_log and thesis.direction != "NEUTRAL":
        decision_id = ledger.log_decision(
            thesis,
            reasoning=result.loop.as_dict() if result.loop else None,
            evidence_score=signal.decision_score(thesis),
            backend=result.loop.backend if result.loop else "deterministic",
            models=result.loop.models if result.loop else [],
        )

    if args.json:
        out = thesis.as_dict()
        out["decision_id"] = decision_id
        out["quality"] = result.quality.as_dict()
        out["regime"] = result.regime.as_dict()
        out["warnings"] = result.warnings
        if result.loop:
            out["reasoning"] = result.loop.as_dict()
        print(json.dumps(out, indent=2, default=str))
        return 0

    loop_result = result.loop
    print(f"\n{'=' * 66}")
    print(
        f"  {thesis.symbol}  ·  {thesis.direction}  ·  confidence {thesis.confidence:.0f}%  ·  "
        f"score {thesis.composite:+.1f}  ·  decision {signal.decision_score(thesis):.2f}"
    )
    print(f"{'=' * 66}")
    print(f"  price {thesis.price:.2f}   regime {result.regime.kind}")
    if thesis.entry:
        print(f"  entry {thesis.entry:.2f}  stop {thesis.stop:.2f}  target {thesis.target:.2f}")
        print(f"  qty {thesis.qty:.0f}  risk {thesis.risk_rupees:,.0f}")
    if thesis.rationale:
        print(f"\n  investment rationale:")
        print(f"    {thesis.rationale}")
    print(f"\n  reasons:")
    for r in thesis.reasons or ["    (none)"]:
        print(f"    + {r}")
    print(f"\n  bear case:")
    for c in thesis.contrarian or ["    (none)"]:
        print(f"    - {c}")

    if loop_result:
        print(f"\n  reasoning loop: {loop_result.backend} · {len(loop_result.iterations)} iteration(s) · stopped: {loop_result.reason}")
        print(f"  score: {loop_result.starting_score:.2f} -> {loop_result.final_score:.2f}")
        if loop_result.models:
            print(f"  models: {', '.join(loop_result.models)}")
        for it in loop_result.iterations:
            print(f"\n    iteration {it.index} (score {it.score:.2f})")
            for v in it.verifications:
                print(f"      [{v.status:13s}] {v.claim}")
            print(f"      risk: {it.risk.verdict} — {it.risk.detail}")
            if it.revision.rationale:
                print(f"      revision: {it.revision.rationale}")
        if getattr(agents, "degraded", False):
            print(f"\n  [warn] degraded: " + "; ".join(agents.failures[:3]))

    if args.news:
        news_items = market_data.news(symbol)
        if news_items:
            print(f"\n  news:")
            for n in news_items[:5]:
                print(f"    · {n.get('title','')}")

    receipt = build_receipt(thesis, loop_result=loop_result, decision_id=decision_id,
                            regime=result.regime.as_dict())
    try:
        txt, _js = receipt.save()
        print(f"\n  receipt       {receipt.receipt_id}  ->  {txt.name}")
    except Exception as e:
        print(f"\n  [warn] receipt not saved: {e}")

    sink = _alert_sink(s)
    if sink:
        note = alerts_mod.notify(receipt.as_dict(), sink)
        if note:
            print(f"  alert         sent ({note.get('level')})")

    if decision_id:
        print(f"  logged as decision #{decision_id}")
    print()
    return 0


def cmd_receipt(args, s: Settings) -> int:
    symbol = args.symbol.upper()
    try:
        rows = market_data.history(symbol, period=s.market.get("period", "1y"), interval="1d")
        meta = market_data.quote_meta(symbol)
    except Exception as e:
        print(f"ERROR: {type(e).__name__}: {e}")
        return 1
    df = market_data.to_frame(rows)
    thesis = signal.build_thesis(symbol, df, _limits(s), meta)
    reg = regime.classify(thesis.indicators)
    receipt = build_receipt(thesis, regime=reg.as_dict())
    print(receipt.render())
    if args.save or args.json:
        txt, _js = receipt.save()
        print(f"\n  saved: {txt}")
    if args.json:
        print(json.dumps(receipt.as_dict(), indent=2, default=str))
    return 0


def cmd_quality(args, s: Settings) -> int:
    symbol = args.symbol.upper()
    try:
        rows = market_data.history(symbol, period=s.market.get("period", "1y"), interval="1d")
    except Exception as e:
        print(f"ERROR: {type(e).__name__}: {e}")
        return 1
    df = market_data.to_frame(rows)
    rep = quality.validate_series(symbol, df)
    if args.json:
        print(json.dumps(rep.as_dict(), indent=2))
        return 0 if rep.ok else 1
    print(f"\ndata quality — {symbol}  ({rep.rows} rows)  {'OK' if rep.ok else 'FAILED'}")
    print(f"{'check':28s} {'result':8s} detail")
    print("-" * 70)
    for c in rep.checks:
        print(f"{c.name:28s} {'ok' if c.ok else 'FAIL':8s} {c.detail}")
    print()
    return 0 if rep.ok else 1


def cmd_validate(args, s: Settings) -> int:
    symbol = args.symbol.upper()
    limits = _limits(s)
    try:
        rows = market_data.history(symbol, period=s.backtest.get("period", "3y"), interval="1d")
    except Exception as e:
        print(f"ERROR: {type(e).__name__}: {e}")
        return 1
    df = market_data.to_frame(rows)
    agents = None
    if args.reason:
        agents, probe = _agents(s)
        if not probe.get("ok"):
            _print_probe_warning(probe)
    print(f"\nvalidating {symbol}: deterministic vs reasoning-assisted, "
          f"{args.samples} sampled dates, {args.horizon}-bar horizon\n")
    res = validation.run_validation(
        symbol, df, limits, agents,
        samples=args.samples, horizon=args.horizon,
        cost_buy_pct=float(s.backtest.get("cost_buy_pct", 0.1366)),
        cost_sell_pct=float(s.backtest.get("cost_sell_pct", 0.1246)),
    )
    if args.json:
        print(json.dumps(res.as_dict(), indent=2, default=str))
        return 0
    print(f"{'arm':12s} {'n':>4s} {'win%':>7s} {'avg net%':>10s} {'PF':>6s}")
    print("-" * 45)
    d = res.as_dict()
    for label, key in (("baseline", "baseline"), ("assisted", "assisted")):
        m = d[key]
        if m:
            print(f"{label:12s} {m['n']:4d} {str(m['win_rate']):>7s} "
                  f"{str(m['avg_net_pct']):>10s} {str(m['profit_factor']):>6s}")
        else:
            print(f"{label:12s} {'-':>4s} {'-':>7s} {'-':>10s} {'-':>6s}")
    print(f"\nverdict: {res.verdict}")
    if res.verdict == "helps":
        print("the reasoning layer beats the deterministic baseline out-of-sample.")
    elif res.verdict == "hurts":
        print("the reasoning layer DESTROYS value here. Do not trust it yet.")
    elif res.verdict == "neutral":
        print("no measurable difference — the reasoning layer is not earning its cost.")
    else:
        print("not enough data to decide. Run with --reason to measure the assisted arm.")
    print()
    return 0


def cmd_scan(args, s: Settings) -> int:
    if not s.watchlist:
        print("watchlist is empty — edit config.yaml")
        return 1
    limits = _limits(s)
    print(f"\nscanning {len(s.watchlist)} symbols ...\n")
    print(f"{'symbol':16s} {'dir':7s} {'score':>6s} {'conf':>5s} {'price':>10s} {'rsi':>6s} {'vol':>6s} {'regime':>9s}")
    print("-" * 80)
    ranked = []
    for sym in s.watchlist:
        try:
            df = market_data.to_frame(
                market_data.history(sym, period=s.market.get("period", "1y"), interval="1d")
            )
            t = signal.build_thesis(sym, df, limits)
            rg = regime.classify(t.indicators)
            ranked.append((t, rg))
            print(
                f"{sym:16s} {t.direction:7s} {t.composite:+6.1f} {t.confidence:5.0f} {t.price:10.2f} "
                f"{t.indicators['rsi14']:6.1f} {t.indicators['vol_ratio']:6.2f} {rg.kind:>9s}"
            )
        except Exception as e:
            print(f"{sym:16s} ERROR {type(e).__name__}: {str(e)[:40]}")
    print()
    if ranked:
        ranked.sort(key=lambda x: x[0].composite, reverse=True)
        best, br = ranked[0]
        print(f"strongest: {best.symbol} {best.direction} {best.composite:+.1f} (regime {br.kind})")
    return 0


def cmd_monitor(args, s: Settings) -> int:
    """Watchlist scan with reasoning and a receipt for every non-neutral call."""
    if not s.watchlist:
        print("watchlist is empty — edit config.yaml")
        return 1
    agents = None
    if args.reason:
        agents, probe = _agents(s)
        if not probe.get("ok"):
            _print_probe_warning(probe)
    state = portfolio.state_from_ledger(float(s.risk.get("capital", 1_000_000)))
    sink = _alert_sink(s)
    print(f"\nmonitoring {len(s.watchlist)} symbols ...\n")
    for sym in s.watchlist:
        try:
            res = analyse(sym, s, agents=agents, run_reasoning=args.reason,
                          include_news=False, portfolio_state=state)
        except Exception as e:
            print(f"{sym:16s} ERROR {type(e).__name__}: {str(e)[:50]}")
            continue
        _print_warnings(res.warnings)
        t = res.thesis
        print(f"{sym:16s} {t.direction:7s} {t.composite:+5.1f}  {res.regime.kind:9s}  {t.rationale[:70]}")
        if t.direction != "NEUTRAL":
            did = ledger.log_decision(
                t, reasoning=res.loop.as_dict() if res.loop else None,
                evidence_score=signal.decision_score(t),
                backend=res.loop.backend if res.loop else "deterministic",
                models=res.loop.models if res.loop else [],
            )
            r = build_receipt(t, loop_result=res.loop, decision_id=did, regime=res.regime.as_dict())
            r.save()
            alerts_mod.notify(r.as_dict(), sink)
            print(f"{'':16s} receipt {r.receipt_id}  decision #{did}")
    print()
    return 0


def cmd_backtest(args, s: Settings) -> int:
    limits = _limits(s)
    try:
        res = bt.backtest(
            args.symbol.upper(), limits,
            period=s.backtest.get("period", "3y"),
            cost_buy_pct=float(s.backtest.get("cost_buy_pct", 0.1366)),
            cost_sell_pct=float(s.backtest.get("cost_sell_pct", 0.1246)),
            slippage_pct=float(s.backtest.get("slippage_pct", 0.10)),
            horizon=int(s.backtest.get("horizon", 20)),
        )
    except Exception as e:
        print(f"ERROR: {type(e).__name__}: {e}")
        return 1

    if args.json:
        print(json.dumps(res.summary(), indent=2))
        return 0

    summ = res.summary()
    print(f"\nwalk-forward backtest — {summ['symbol']}  (cost {summ['cost_pct']}% + slippage {summ['slippage_pct']}%)")
    print()
    print(f"{'split':16s} {'trades':>7s} {'win%':>7s} {'avg pnl':>9s} {'return':>9s} {'max DD':>9s} {'PF':>6s}")
    print("-" * 70)
    for split in ("all", "in_sample", "out_of_sample"):
        m = summ.get(split) or {}
        if not m:
            continue
        print(
            f"{split:16s} {m.get('trades',0):7d} {str(m.get('win_rate','-')):>7s} "
            f"{str(m.get('avg_pnl_pct','-')):>9s} {str(m.get('total_return_pct','-')):>9s} "
            f"{str(m.get('max_drawdown_pct','-')):>9s} {str(m.get('profit_factor','-')):>6s}"
        )
    print()
    return 0


def cmd_report(args, s: Settings) -> int:
    symbol = args.symbol.upper()
    limits = _limits(s)
    try:
        rows = market_data.history(symbol, period=s.market.get("period", "1y"), interval="1d")
        meta = market_data.quote_meta(symbol)
        news_items = market_data.news(symbol)
    except Exception as e:
        print(f"ERROR: {type(e).__name__}: {e}")
        return 1
    df = market_data.to_frame(rows)
    thesis = signal.build_thesis(symbol, df, limits, meta)

    loop_result = None
    if args.reason:
        agents, probe = _agents(s)
        if not probe.get("ok"):
            _print_probe_warning(probe)
        try:
            loop_result = run_loop(
                symbol, thesis, limits, agents,
                max_iterations=int(s.reasoning.get("max_iterations", 3)),
                improvement_threshold=float(s.reasoning.get("improvement_threshold", 0.05)),
            )
            thesis = loop_result.thesis
        except Exception as e:
            print(f"[warn] reasoning loop failed: {e}")

    bt_summary = None
    if args.backtest:
        try:
            bt_summary = bt.backtest(
                symbol, limits,
                period=s.backtest.get("period", "3y"),
                cost_buy_pct=float(s.backtest.get("cost_buy_pct", 0.1366)),
            cost_sell_pct=float(s.backtest.get("cost_sell_pct", 0.1246)),
                slippage_pct=float(s.backtest.get("slippage_pct", 0.10)),
                horizon=int(s.backtest.get("horizon", 20)),
            ).summary()
        except Exception as e:
            print(f"[warn] backtest failed: {e}")

    content = report_mod.build_report(
        thesis, loop_result=loop_result, news_items=news_items,
        lessons=learning.checklist(), backtest_summary=bt_summary,
    )
    path = report_mod.write_report(content, symbol)
    print(f"report written: {path}")
    return 0


def cmd_news(args, s: Settings) -> int:
    items = market_data.news(args.symbol.upper(), query=args.query)
    if not items:
        print("no headlines found")
        return 0
    for n in items:
        print(f"- {n['title']}")
        print(f"  {n['source']} · {n['published']}")
    return 0


def cmd_gateway_log(args, s: Settings) -> int:
    from aaroh.endpoints.gateway import AUDIT_DIR

    path = AUDIT_DIR / "audit.jsonl"
    if not path.exists():
        print("no gateway audit log yet — run an analysis first")
        return 0
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    tail = lines[-args.tail:]
    if args.json:
        for ln in tail:
            print(ln)
        return 0
    print(f"\nAI gateway audit — {len(lines)} call(s), showing last {len(tail)}\n")
    print(f"{'ts':20s} {'verdict':16s} {'task':12s} {'model':24s} {'ms':>7s}  detail")
    print("-" * 100)
    for ln in tail:
        try:
            r = json.loads(ln)
        except Exception:
            continue
        print(f"{str(r.get('ts',''))[:19]:20s} {str(r.get('verdict','')):16s} "
              f"{str(r.get('task','')):12s} {str(r.get('model','')):24s} "
              f"{str(r.get('latency_ms','')):>7s}  {r.get('detail') or r.get('output_flag') or ''}")
    print()
    return 0


def cmd_paper(args, s: Settings) -> int:
    """Live paper trading: mark to market as the market prints. No orders."""
    from aaroh.core import paper

    limits = signal.RiskLimits.from_dict(s.risk)
    cfg = paper.PaperConfig.from_settings(s)
    from aaroh.service import entry as entry_mod
    entry_ok = entry_mod.from_config(s)

    tr = paper.PaperTracker(limits, cfg)
    frames = {}
    for sym in s.watchlist:
        try:
            frames[sym] = market_data.to_frame(market_data.history(sym, interval="1d"))
        except Exception as e:
            print(f"  {sym:14s} data unavailable: {type(e).__name__}")
    if not frames:
        print("ERROR: no live data")
        return 1

    print("\nlive paper pass\n")
    for sym, df in frames.items():
        r = tr.sync(sym, df, entry_ok=entry_ok)
        if r["opened"]:
            o = r["opened"]
            print(f"  OPEN   {sym:14s} {o['qty']:>5d} @ {o['entry_price']:.2f}  "
                  f"stop {o['stop']:.2f}  target {o['target']:.2f}")
        for c in r["closed"]:
            print(f"  CLOSE  {sym:14s} {c['reason']:>8s} @ {c['exit_price']:.2f}  "
                  f"pnl {c['pnl_rupees']:+,.0f} ({c['pnl_pct']:+.2f}%)")
        if not r["opened"] and not r["closed"]:
            print(f"  --     {sym:14s} {r['skipped']}")

    summ = paper.summary(limits.capital, cfg.cost_sell_pct)
    print(f"\n{'symbol':14s} {'qty':>6s} {'entry':>10s} {'last':>10s} {'held':>5s} {'unrealised':>12s}")
    print("-" * 66)
    for p in paper.positions():
        u = paper.unrealised(p, cfg.cost_sell_pct)
        print(f"{p['symbol']:14s} {p['qty']:>6.0f} {p['entry_price']:>10.2f} "
              f"{p['last_price'] or 0:>10.2f} {p['bars_held']:>5d} {u:>+12,.0f}")
    print("-" * 66)
    print(f"  closed {summ['closed_trades']}  win% {summ['win_rate']}  "
          f"realised {summ['realised_pnl']:+,.0f}  unrealised {summ['unrealised_pnl']:+,.0f}")
    print(f"  profit: {summ['profit_pct']:+.2f}% of {summ['capital']:,.0f} capital "
          f"· PF {summ['profit_factor']} · max DD {summ['max_drawdown']:,.0f}")
    print(f"\n  database: {paper.PAPER_DB}   (paper only — nothing reaches a broker)\n")
    return 0


def cmd_paper_replay(args, s: Settings) -> int:
    from aaroh.core import paper

    limits = signal.RiskLimits.from_dict(s.risk)
    cfg = paper.PaperConfig.from_settings(s)
    symbols = [args.symbol] if args.symbol else s.watchlist
    from aaroh.service import entry as entry_mod
    entry_ok = entry_mod.from_config(s)
    gate_note = "flow accumulation + trending required" if entry_ok else "no entry refusal"
    print(f"\nlive-rules replay (stop checked before target, round trip "
          f"{cfg.round_trip_pct:.4f}%, {gate_note})\n")
    print(f"{'symbol':14s} {'bars':>5s} {'trades':>7s} {'win%':>6s} {'net pnl':>12s} "
          f"{'return':>9s} {'PF':>6s} {'max DD':>10s}  exits")
    print("-" * 92)
    total = 0.0
    for sym in symbols:
        try:
            df = market_data.to_frame(
                market_data.history(sym, period=s.backtest.get("period", "3y"), interval="1d"))
        except Exception as e:
            print(f"{sym:14s} data unavailable: {type(e).__name__}")
            continue
        r = paper.replay(sym, df, limits, cfg, entry_ok=entry_ok)
        total += r["net_pnl"]
        print(f"{sym:14s} {r['bars']:>5d} {r['trades']:>7d} {str(r['win_rate']):>6s} "
              f"{r['net_pnl']:>+12,.0f} {r['return_pct']:>+8.2f}% "
              f"{str(r['profit_factor']):>6s} {r['max_drawdown']:>+10,.0f}  {r['exit_reasons']}")
    print("-" * 92)
    # Each symbol above is replayed as its own book with the full capital, so the
    # P&L sum is not a return on one book — dividing it by a single capital
    # overstates the result by the number of symbols.
    books = max(len(symbols), 1)
    print(f"  combined net: {total:+,.0f} across {books} independent "
          f"{limits.capital:,.0f}-capital books "
          f"({total / (limits.capital * books) * 100:+.2f}% per book)")
    print("  for one book with shared capital, use: run.py scenario --start ... --end ...\n")
    return 0


def cmd_flows(args, s: Settings) -> int:
    """Who is buying and selling: volume participation, news tone, FII/DII."""
    from aaroh.core import flow_score
    from aaroh.endpoints import flows as flows_ep

    symbols = [args.symbol] if args.symbol else s.watchlist
    market = flows_ep.market_turnover()
    fii = flows_ep.fii_dii()
    print("\nparticipation and flow\n")
    if market.get("available"):
        eq = (market.get("segments") or {}).get("Equities") or {}
        print(f"  market turnover  yesterday ₹{(eq.get('yesterday_value') or 0)/1e8:,.1f} cr"
              f"   today ₹{(eq.get('today_value') or 0)/1e8:,.1f} cr")
    else:
        print(f"  market turnover  unavailable ({market.get('reason')})")
    print(f"  FII/DII daily    {'available' if fii.get('available') else 'unavailable — '
          'NSE does not expose it to a plain client'}\n")

    print(f"  {'symbol':14s} {'20d':>7s} {'up-vol%':>8s} {'vol tr':>7s} {'news':>7s} "
          f"{'verdict':>14s} {'delta':>7s}")
    print("  " + "-" * 76)
    for sym in symbols:
        try:
            df = market_data.to_frame(
                market_data.history(sym, period=s.market.get("period", "1y"), interval="1d"))
            prof = flows_ep.volume_profile(df)
            news = flows_ep.news_sentiment(market_data.news(sym))
            a = flow_score.assess(prof, news, market)
            print(f"  {sym:14s} {a.details.get('price_20d_pct', 0):>+6.1f}% "
                  f"{a.details.get('up_volume_pct', 0):>7.1f}% "
                  f"{a.details.get('vol_trend', 0):>7.2f} "
                  f"{news.get('score', 0):>+7.2f} {a.verdict:>14s} {a.delta:>+7.2f}")
        except Exception as e:
            print(f"  {sym:14s} unavailable ({type(e).__name__})")
    print("\n  read: 'accumulation' = price and volume agree, someone is buying.\n"
          "        'distribution' = price up but not being bought. 'capitulation' =\n"
          "        selling into strength. delta is applied to the composite, capped.\n")
    return 0


def cmd_walkforward(args, s: Settings) -> int:
    """Embargoed walk-forward + the acceptance gate."""
    from aaroh.service import walkforward
    from aaroh.service import entry as entry_mod

    limits = signal.RiskLimits.from_dict(s.risk)
    cfg = paper.PaperConfig.from_settings(s)
    entry_ok = entry_mod.from_config(s)
    symbols = [args.symbol] if args.symbol else s.watchlist
    print(f"\nembargoed walk-forward  (train {args.train} · test {args.test} · "
          f"step {args.step} · embargo {args.embargo})\n")
    print(f"  {'symbol':14s} {'blocks':>7s} {'trades':>7s} {'net pnl':>12s} "
          f"{'OOS IC':>8s} {'OOS PF':>7s}  gate")
    print("  " + "-" * 74)
    results = []
    for sym in symbols:
        try:
            df = market_data.to_frame(
                market_data.history(sym, period=s.backtest.get("period", "3y"), interval="1d"))
        except Exception as e:
            print(f"  {sym:14s} data unavailable ({type(e).__name__})")
            continue
        r = walkforward.run_walkforward(sym, df, limits, cfg, train_bars=args.train,
                                        test_bars=args.test, step=args.step,
                                        embargo=args.embargo, entry_ok=entry_ok)
        results.append(r)
        if "error" in r:
            print(f"  {sym:14s} {r['error']}")
            continue
        ok, msg = walkforward.acceptance(r)
        print(f"  {sym:14s} {r['blocks']:>7d} {r['oos_trades']:>7d} "
              f"{r['oos_net_pnl']:>+12,.0f} {str(r['oos_mean_ic']):>8s} "
              f"{str(r['oos_mean_pf']):>7s}  {'PASS' if ok else 'REJECT'}")
    if results:
        print(f"\n  gate: OOS IC > {walkforward.MIN_IC} and OOS PF > {walkforward.MIN_PF}")
        print("  a change is accepted only if it passes on blocks that were never\n"
              "  used to choose it. in-sample numbers do not count.\n")
    return 0


def cmd_fundamentals(args, s: Settings) -> int:
    """Fundamental selection score + the honest cross-sectional check."""
    from aaroh.core import fundamental
    from aaroh.endpoints import fundamentals as F

    symbols = [args.symbol] if args.symbol else s.watchlist
    funds, rows = {}, []
    print("\nfundamental selection score  (screener.in)\n")
    print(f"  {'symbol':14s} {'score':>6s} {'growth':>7s} {'profit':>7s} {'lever':>7s} "
          f"{'owner':>7s} {'value':>7s}")
    print("  " + "-" * 62)
    for sym in symbols:
        d = F.fetch(sym)
        sc = fundamental.score(d)
        funds[sym] = d
        if not sc.available:
            print(f"  {sym:14s} unavailable")
            continue
        c = sc.components
        print(f"  {sym:14s} {sc.composite:>+6.2f} {c.get('growth',0):>+7.2f} "
              f"{c.get('profitability',0):>+7.2f} {c.get('leverage',0):>+7.2f} "
              f"{c.get('ownership',0):>+7.2f} {c.get('valuation',0):>+7.2f}")

    print("\n  does it predict? (rank the 8 names, compare to forward return)\n")
    print(f"  {'symbol':14s} {'fund':>6s} {'20d':>8s} {'60d':>8s}")
    for sym in symbols:
        if sym not in funds:
            continue
        try:
            df = market_data.to_frame(
                market_data.history(sym, period="3y", interval="1d"))
        except Exception:
            continue
        if len(df) < 61:
            continue
        sc = fundamental.score(funds[sym]).composite
        f20 = float(df["close"].iloc[-1] / df["close"].iloc[-21] - 1) * 100
        f60 = float(df["close"].iloc[-1] / df["close"].iloc[-61] - 1) * 100
        rows.append((sc, f20, f60))
        print(f"  {sym:14s} {sc:>+6.2f} {f20:>+7.2f}% {f60:>+7.2f}%")
    if len(rows) >= 4:
        import pandas as pd
        xs = [r[0] for r in rows]
        for i, lbl in ((1, "20d"), (2, "60d")):
            sp = pd.Series(xs).corr(pd.Series([r[i] for r in rows]), method="spearman")
            print(f"\n  spearman(fundamental, {lbl} return) = {sp:+.3f}  (n={len(rows)})")
        print("  n=8 is far too small to conclude anything. treat this as a\n"
              "  sanity check, not evidence.\n")
    return 0


def cmd_fundamental_ic(args, s: Settings) -> int:
    """Point-in-time fundamental IC — the test that actually decides it."""
    from aaroh.service import fundamental_ic
    from aaroh.endpoints import fundamentals as fundamentals_mod

    if args.universe:
        symbols = list((s.universes or {}).get(args.universe) or [])
        if not symbols:
            print(f"  no universe '{args.universe}' in config.yaml")
            return 1
    else:
        symbols = [args.symbol] if args.symbol else s.watchlist
    print(f"\npoint-in-time fundamental IC  (horizon {args.horizon}d, no look-ahead, "
          f"universe {len(symbols)} names)\n")
    r = fundamental_ic.run(
        symbols, fundamentals_mod.history,
        lambda sym: market_data.to_frame(
            market_data.history(sym, period="12y", interval="1d")),
        horizon=args.horizon,
    )
    if not r.get("available"):
        print(f"  cannot evaluate: {r.get('reason')}")
        return 1
    print(f"  {'date':12s} {'n':>3s} {'rank IC':>8s}  {'highest score':>14s} {'lowest':>10s}")
    for d in r["per_date"]:
        print(f"  {d['date']:12s} {d['n']:>3d} {d['spearman']:>+8.4f}  "
              f"{d['best']:>14s} {d['worst']:>10s}")
    print(f"\n  mean rank IC   {r['mean_spearman']:+.4f}   over {r['dates']} dates")
    print(f"  median         {r['median_spearman']:+.4f}")
    print(f"  hit rate       {r['hit_rate']}% of dates positive")
    print(f"  verdict        {r['verdict'].upper()}")
    n_avg = sum(d["n"] for d in r["per_date"]) // max(len(r["per_date"]), 1)
    print("\n  read: a mean rank IC above +0.10 is the bar for putting fundamentals\n"
          f"  into the strategy. average n={n_avg} names per date.\n")
    return 0


def cmd_skip_analysis(args, s: Settings) -> int:
    """Which refusals would have been worth making?"""
    from aaroh.service import skip_analysis

    limits = signal.RiskLimits.from_dict(s.risk)
    cfg = paper.PaperConfig.from_settings(s)
    symbols = s.watchlist
    if args.universe:
        symbols = list((s.universes or {}).get(args.universe) or [])

    print(f"\nwhen NOT to buy  ({len(symbols)} names, paper history)\n")
    r = skip_analysis.analyse(
        symbols,
        lambda sym: market_data.to_frame(
            market_data.history(sym, period=s.backtest.get("period", "3y"), interval="1d")),
        limits, cfg,
    )
    if not r.get("available"):
        print(f"  cannot evaluate: {r.get('reason')}")
        return 1
    print(f"  baseline: {r['trades']} trades  net ₹{r['base_pnl']:+,.0f}  "
          f"return {r['base_return_pct']:+.2f}%  win {r['base_win_rate']}%\n")
    print(f"  {'refuse when':34s} {'skip':>5s} {'kept':>5s} {'skipped pnl':>12s} "
          f"{'kept pnl':>11s} {'win%':>6s} {'return':>8s}")
    print("  " + "-" * 88)
    for f in r["filters"]:
        print(f"  {f['filter']:34s} {f['skipped']:>5d} {f['kept']:>5d} "
              f"{f['skipped_pnl']:>+12,.0f} {f['kept_pnl']:>+11,.0f} "
              f"{str(f['kept_win_rate']):>6s} {f['kept_return_pct']:>+7.2f}%")
    print("\n  'skipped pnl' is what the refused trades would have made. A filter\n"
          "  that refuses losers and keeps winners moves the kept result toward\n"
          "  zero or positive. Nothing here creates an edge — it only stops\n"
          "  paying the friction on trades that were already losing.\n")
    return 0


def cmd_classify(args, s: Settings) -> int:
    """3-class neutral-band classifier, evaluated on an embargoed fold."""
    from aaroh.service import classifier

    limits = signal.RiskLimits.from_dict(s.risk)
    cfg = paper.PaperConfig.from_settings(s)
    symbols = [args.symbol] if args.symbol else s.watchlist
    print(f"\nneutral-band classifier  (5-day horizon, ±{args.band*100:.1f}% dead zone)\n")
    print(f"  {'symbol':14s} {'samples':>8s} {'cv_acc':>7s} {'cv_f1':>7s} "
          f"{'oos_acc':>7s} {'oos_f1':>7s} {'buyprobIC':>10s}  verdict")
    print("  " + "-" * 80)
    for sym in symbols:
        try:
            df = market_data.to_frame(
                market_data.history(sym, period="12y", interval="1d"))
        except Exception as e:
            print(f"  {sym:14s} data unavailable ({type(e).__name__})")
            continue
        r = classifier.evaluate(df, limits, cfg, horizon=args.horizon, band=args.band)
        if not r.get("available"):
            print(f"  {sym:14s} {r.get('reason')}")
            continue
        ic = r["oos_buy_probability_ic"]
        verdict = "no directional signal" if (ic is None or abs(ic) < 0.05) else "has signal"
        print(f"  {sym:14s} {r['samples']:>8d} {r['cv_accuracy']:>7.3f} "
              f"{r['cv_f1_macro']:>7.3f} {r['oos_accuracy']:>7.3f} "
              f"{r['oos_f1_macro']:>7.3f} {str(ic):>10s}  {verdict}")
    print("\n  read: cv_f1 measures how well the model separates BUY/HOLD/SELL\n"
          "  labels — a statement about fit. buyprobIC measures whether the BUY\n"
          "  probability actually points at the forward return. A model can\n"
          "  score well on the first and be useless on the second.\n")
    return 0


def cmd_mcp(args, s: Settings) -> int:
    """Expose aaroh's analysis as MCP tools."""
    from aaroh.app.mcp_server import TOOL_NAMES

    print("\nAaroh MCP server — tools:")
    for t in TOOL_NAMES:
        print(f"  · {t}")
    print("\n  transport: stdio. point your MCP client at:")
    print("    python -m aaroh.app.mcp_server\n")
    return 0


def cmd_research(args, s: Settings) -> int:
    """Read the news and the data, then rule — like an analyst would."""
    from aaroh.service import research
    from aaroh.service.agents import make_agents

    agents = None
    if not args.no_model:
        try:
            from aaroh.endpoints.gateway import AIGateway, GatewayConfig
            from aaroh.endpoints.llm import OmniRouteClient
            client = OmniRouteClient.from_config(s.router)
            gw = AIGateway(client, config=GatewayConfig())
            agents = make_agents(gw) if gw.probe().get("ok") else None
        except Exception:
            agents = None

    b = research.deliberate(args.symbol, agents=agents, settings=s)
    d = b.as_dict()
    print(f"\nresearch brief — {d['symbol']}   (model: {d['model']})\n")
    print(f"  verdict    {d['verdict']}   conviction {d['conviction']}/100")
    print(f"  news tone  {d['news_tone']}   flow {d['flow_verdict']}   "
          f"regime {d['regime']}   data {'ok' if d['quality_ok'] else 'FAILED'}")
    print(f"\n  {d['rationale'] or '(no rationale returned)'}")
    for e in d["evidence_for"]:
        print(f"    + {e}")
    for e in d["evidence_against"]:
        print(f"    − {e}")
    if d["what_would_change_mind"]:
        print(f"\n  what would change my mind: {d['what_would_change_mind']}")
    print(f"\n  sources: {d['sources']}\n")
    return 0


def cmd_benchmark(args, s: Settings) -> int:
    """Strategy vs doing nothing — the comparison that decides everything."""
    from aaroh.core import benchmark

    print(f"\nbuy-and-hold the index vs the agent   ({args.period})\n")
    rows = benchmark.run(period=args.period)
    print(f"  {'instrument':16s} {'bars':>5s} {'total':>8s} {'CAGR':>7s} "
          f"{'vol':>6s} {'sharpe':>7s} {'maxDD':>7s} {'1y':>7s}")
    print("  " + "-" * 74)
    for b in rows:
        if not b["available"]:
            print(f"  {b['symbol']:16s} unavailable ({b['error']})")
            continue
        print(f"  {b['symbol']:16s} {b['bars']:>5d} {b['total_return_pct']:>+7.2f}% "
              f"{str(b['cagr_pct']):>7s} {str(b['ann_vol_pct']):>6s} "
              f"{str(b['sharpe']):>7s} {b['max_drawdown_pct']:>+6.2f}% "
              f"{str(b['return_1y_pct']):>7s}")

    if args.strategy:
        from aaroh.core import paper
        from aaroh.core.signal import RiskLimits
        from aaroh.service import entry as entry_mod
        limits = signal.RiskLimits.from_dict(s.risk)
        cfg = paper.PaperConfig.from_settings(s)
        pred = entry_mod.from_config(s)
        frames = {sym: market_data.to_frame(
            market_data.history(sym, period=s.backtest.get("period", "3y"), interval="1d"))
            for sym in s.watchlist}
        net = sum(paper.replay(sym, df, limits, cfg, entry_ok=pred)["net_pnl"]
                  for sym, df in frames.items())
        years = 3.0
        strat_cagr = ((1 + net / limits.capital) ** (1 / years) - 1) * 100
        cmp_ = benchmark.compare(round(strat_cagr, 2), rows)
        print(f"\n  agent (paper, same window): CAGR {strat_cagr:+.2f}%")
        if cmp_["gap_pct_points"] is not None:
            print(f"  best benchmark: {cmp_['best_benchmark']} "
                  f"at {cmp_['best_cagr_pct']:+.2f}% CAGR")
            print(f"  gap: {cmp_['gap_pct_points']:+.2f} points a year — "
                  f"that is what the agent has to justify existing.")
    print()
    return 0


def cmd_export(args, s: Settings) -> int:
    """Dump every local table to one JSON file (cloud-ready)."""
    from aaroh.core import sync
    dest = sync.export_all(args.out)
    print(f"\nexported to {dest}")
    for t, n in sorted(sync.stats().items()):
        print(f"  {t:18s} {n}")
    print("\nMove it to the cloud box and run:  python run.py import <file>")
    return 0


def cmd_import(args, s: Settings) -> int:
    """Load an export into whatever database this process points at."""
    from aaroh.core import db, sync
    if not Path(args.file).exists():
        print(f"no such file: {args.file}")
        return 2
    target = db.url() or f"sqlite ({Path(args.db) if args.db else db.sqlite_path()})"
    print(f"\nimporting into {target}")
    counts = sync.import_all(args.file, clear=args.clear, path=args.db)
    for t, n in sorted(counts.items()):
        print(f"  {t:18s} {n} rows")
    print("\ndone.")
    return 0
def cmd_ml(args, s: Settings) -> int:
    """Train and evaluate the Random Forest, honestly, out of sample."""
    from aaroh.core import ml_model

    symbols = ([x.strip().upper() for x in args.symbols.split(",") if x.strip()]
               if args.symbols else list(s.watchlist))
    period = args.period or "5y"
    frames = {}
    for sym in symbols:
        try:
            frames[sym] = market_data.to_frame(
                market_data.history(sym, period=period, interval="1d"))
        except Exception as e:              # noqa: BLE001
            print(f"  {sym:14s} data unavailable: {type(e).__name__}")
    if not frames:
        print("ERROR: no data")
        return 1

    print(f"\nrandom forest — walk-forward, {period}, {len(frames)} names")
    print(f"  features {len(ml_model.FEATURE_NAMES)}  horizon {ml_model.features.HORIZON}d"
          f"  target: forward return > 0\n")
    res = ml_model.evaluate(frames, log=not args.no_mlflow)

    print(f"{'symbol':14s} {'scored':>7s} {'IC':>7s} {'acc':>7s} {'base':>7s} "
          f"{'long':>8s} {'model':>8s}")
    print("-" * 68)
    for r in res["symbols"]:
        if "error" in r:
            print(f"{r['symbol']:14s}  {r['error']}")
            continue
        print(f"{r['symbol']:14s} {r['scored']:7d} {r['ic']:7.3f} "
              f"{r['accuracy']:7.3f} {r['base_rate']:7.3f} "
              f"{r['long_only_mean_ret']*100:7.2f}% {r['model_call_mean_ret']*100:7.2f}%")
    print("-" * 68)
    print(f"  pooled IC {res['pooled_ic']:+.4f} over {res['n_scored']} scored bars")

    ic = res["pooled_ic"]
    if abs(ic) < 0.05:
        print("\n  verdict: no usable signal. IC near zero means the ranking is")
        print("  indistinguishable from noise; the model does not beat the base rate.")
    elif ic > 0:
        print("\n  verdict: positive rank correlation out of sample.")
    else:
        print("\n  verdict: negative rank correlation — the ranking is inverted.")
    print()
    return 0


def cmd_gate_attribution(args, s: Settings) -> int:
    """What each entry rule is worth, on one shared-capital book."""
    from aaroh.service import gate_attribution

    start = args.start or "2023-11-21"
    end = args.end or "2026-11-20"
    symbols = ([x.strip().upper() for x in args.symbols.split(",") if x.strip()]
               if args.symbols else list(s.watchlist))

    print(f"\ngate attribution  {start} -> {end}   {len(symbols)} names")
    print("             one shared-capital book, real costs\n")
    r = gate_attribution.run(s, start, end, symbols)
    print(gate_attribution.format_table(r))
    print("\n  slow on purpose: four portfolio replays\n")
    return 0


def cmd_scenario(args, s: Settings) -> int:
    """Run a point-in-time scenario over a historical window."""
    from aaroh.core import scenario, signal
    from aaroh.endpoints import market_data
    from aaroh.service import entry as entry_mod

    cfg = scenario.ScenarioConfig.from_settings(s)
    cfg.start, cfg.end = args.start, args.end
    if args.symbols:
        cfg.symbols = [x.strip().upper() for x in args.symbols.split(",") if x.strip()]
    else:
        cfg.symbols = list(s.watchlist)
    limits = signal.RiskLimits.from_dict(s.risk)
    pred = entry_mod.from_config(s)

    def data_fn(sym):
        return market_data.to_frame(market_data.history(sym, period="5y", interval="1d"))

    print(f"\nscenario  {cfg.start} → {cfg.end}   {len(cfg.symbols)} names")
    print("          decide at close, fill at next open, real costs\n")
    idx = market_data.to_frame(market_data.history("^NSEI", period="5y", interval="1d"))
    r = scenario.run(cfg.symbols, cfg, limits, pred, data_fn, index_df=idx)

    if r.get("error"):
        print(" ", r["error"])
        return 1
    print(f"  trades        {r['n_trades']}   ({r['wins']} won / {r['losses']} lost)")
    print(f"  win rate      {r['win_rate']}%")
    print(f"  profit factor {r['profit_factor']}")
    print(f"  max drawdown  {r['max_drawdown']:,.0f}")
    print(f"  final         {r['final']:,.0f} of {r['capital']:,.0f}")
    print(f"  return        {r['return_pct']:+.2f}%")
    if r.get("index"):
        gap = r["return_pct"] - r["index"]["return_pct"]
        print(f"  nifty 50      {r['index']['return_pct']:+.2f}%  over the same window")
        print(f"  vs index      {gap:+.2f} points")
    print(f"  cost model    {r['round_trip_cost_pct']:.4f}% per round trip")
    print()
    if args.show_trades and r["trades"]:
        print(f"  {'symbol':14s} {'opened':11s} {'closed':11s} {'reason':12s} {'pnl':>12s}")
        print("  " + "-" * 66)
        for tr in r["trades"]:
            print(f"  {tr['symbol']:14s} {tr['opened']:11s} {tr['closed']:11s} "
                  f"{tr['reason']:12s} {tr['pnl']:>+12,.0f}")
        print()
    return 0


def cmd_costs(args, s: Settings) -> int:
    """Itemised round-trip cost, and the same trade at 2x slippage."""
    from aaroh.core import execution

    notional = args.notional
    c = execution.DEFAULT
    stressed = execution.stress(2.0)
    print(f"\ncost of one round trip on ₹{notional:,.0f}\n")
    print(f"  {'component':12s} {'buy ₹':>12s} {'sell ₹':>12s}")
    print("  " + "-" * 40)
    b, sl = c.buy(notional), c.sell(notional)
    for k in ("stt", "exchange", "sebi", "gst", "stamp", "slippage"):
        print(f"  {k:12s} {b[k]:>12,.0f} {sl[k]:>12,.0f}")
    print("  " + "-" * 40)
    print(f"  {'total':12s} {b['total']:>12,.0f} {sl['total']:>12,.0f}")
    print(f"\n  round trip: ₹{c.round_trip_rupees(notional):,.0f} "
          f"({c.round_trip_pct():.4f}% of notional)")
    print(f"  old flat assumption: 0.2500%  →  model is "
          f"{'more' if c.round_trip_pct() > 0.25 else 'less'} conservative")
    print(f"\n  stress (2x slippage): {stressed.round_trip_pct():.4f}%  "
          f"= ₹{stressed.round_trip_rupees(notional):,.0f} per round trip")
    print(f"  at 111 trades/3y that is "
          f"₹{stressed.round_trip_rupees(notional) * 111:,.0f} — the difference "
          f"between a strategy that works and one that does not.\n")
    return 0


def cmd_diagnose(args, s: Settings) -> int:
    """Why are we winning or losing? IC, score composition, trade shape."""
    from aaroh.service import diagnose

    limits = signal.RiskLimits.from_dict(s.risk)
    cfg = paper.PaperConfig.from_settings(s)
    symbols = [args.symbol] if args.symbol else s.watchlist
    frames = {}
    for sym in symbols:
        try:
            frames[sym] = market_data.to_frame(
                market_data.history(sym, period=s.backtest.get("period", "3y"), interval="1d"))
        except Exception as e:
            print(f"  {sym}: data unavailable ({type(e).__name__})")

    rep = diagnose.report(symbols, lambda sym: frames[sym], limits, cfg)
    print("\n1. does the score predict the next 20 days?\n")
    print(f"  {'symbol':14s} {'IC':>8s} {'spearman':>9s} {'verdict'}")
    for r in rep["symbols"]:
        ic = r["ic"]
        print(f"  {r['symbol']:14s} {str(ic.get('pearson')):>8s} "
              f"{str(ic.get('spearman')):>9s} {ic.get('verdict')}")
    print(f"\n  mean spearman IC: {rep['mean_ic']}")

    print("\n2. what is the score made of? (correlation with trailing returns)\n")
    for r in rep["symbols"]:
        t = r["score_vs_trailing"]
        print(f"  {r['symbol']:14s} vs 20d {t['corr_composite_vs_20d']:+.2f}   "
              f"vs 60d {t['corr_composite_vs_60d']:+.2f}")
    print(f"  -> {rep['symbols'][0]['score_vs_trailing']['reading'] if rep['symbols'] else ''}")

    print("\n3. where does the money go?\n")
    print(f"  {'symbol':14s} {'tr':>4s} {'win%':>6s} {'avg win':>10s} {'avg loss':>10s} "
          f"{'payoff':>7s} {'net':>11s} {'stop':>6s} {'target':>7s}")
    for r in rep["symbols"]:
        t = r["trades"]
        g = r["geometry"]
        if not t.get("trades"):
            continue
        ex = t.get("exit_reasons") or {}
        print(f"  {r['symbol']:14s} {t['trades']:>4d} {t['win_rate']:>5.1f}% "
              f"{t['avg_win']:>+10,.0f} {t['avg_loss']:>+10,.0f} "
              f"{str(t['realised_payoff']):>7s} {r['net_pnl']:>+11,.0f} "
              f"{g.get('stop_distance_pct', 0):>5.2f}% {g.get('target_distance_pct', 0):>6.2f}%")
    print(f"\n  trades {rep['total_trades']}   net {rep['total_net_pnl']:+,.0f}   "
          f"on {limits.capital:,.0f} capital")
    print("\n  reading: a 2:1 nominal target needs >33% of trades to reach target; "
          "if the\n  realised payoff is ~1.0 the stops are inside the noise band and "
          "the edge\n  is negative. Costs are shown net — check gross vs net.\n")
    return 0


def cmd_serve(args, s: Settings) -> int:
    import uvicorn

    host = args.host
    port = args.port
    print(f"\nAaroh API → http://{host}:{port}   (docs at /docs)\n")
    uvicorn.run("aaroh.app.server:app", host=host, port=port,
                log_level="info", access_log=False)
    return 0


# --------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="run.py", description="Aaroh — autonomous financial intelligence")
    sub = p.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("doctor", help="router + data-source health check")
    d.add_argument("--json", action="store_true")
    d.add_argument("symbol", nargs="?", default=None)

    a = sub.add_parser("analyze")
    a.add_argument("symbol")
    a.add_argument("--reason", action="store_true", help="run the self-reasoning loop")
    a.add_argument("--json", action="store_true")
    a.add_argument("--no-log", action="store_true")
    a.add_argument("--news", action="store_true", help="fetch headlines too")
    a.add_argument("--no-portfolio", action="store_true", help="skip the portfolio gate")

    r = sub.add_parser("receipt", help="print/save an order summary")
    r.add_argument("symbol")
    r.add_argument("--save", action="store_true")
    r.add_argument("--json", action="store_true")

    q = sub.add_parser("quality", help="data-integrity report")
    q.add_argument("symbol")
    q.add_argument("--json", action="store_true")

    v = sub.add_parser("validate", help="does the reasoning actually help?")
    v.add_argument("symbol")
    v.add_argument("--reason", action="store_true", help="also measure the reasoning-assisted arm")
    v.add_argument("--samples", type=int, default=8)
    v.add_argument("--horizon", type=int, default=20)
    v.add_argument("--json", action="store_true")

    m = sub.add_parser("monitor", help="watchlist scan with reasoning and receipts")
    m.add_argument("--reason", action="store_true")

    sc = sub.add_parser("scan")
    sc.add_argument("--reason", action="store_true")

    b = sub.add_parser("backtest")
    b.add_argument("symbol")
    b.add_argument("--json", action="store_true")

    rp = sub.add_parser("report")
    rp.add_argument("symbol")
    rp.add_argument("--reason", action="store_true")
    rp.add_argument("--backtest", action="store_true")

    sub.add_parser("open")

    c = sub.add_parser("close")
    c.add_argument("decision_id", type=int)
    c.add_argument("price", type=float)

    sub.add_parser("stats")
    sub.add_parser("learn")

    gw = sub.add_parser("gateway", help="AI-gateway audit log")
    gw.add_argument("--tail", type=int, default=20)
    gw.add_argument("--json", action="store_true")

    n = sub.add_parser("news")
    n.add_argument("symbol")
    n.add_argument("--query", default=None)

    sv = sub.add_parser("serve", help="run the HTTP backend for the dashboard")
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=8765)

    pp = sub.add_parser("paper", help="live paper trading pass (no orders, marks to market)")
    pr = sub.add_parser("paper-replay", help="replay the paper rules over history")
    pr.add_argument("symbol", nargs="?")
    dg = sub.add_parser("diagnose", help="why are we winning or losing?")
    dg.add_argument("symbol", nargs="?")
    fl = sub.add_parser("flows", help="who is buying and selling (volume, news, FII/DII)")
    fl.add_argument("symbol", nargs="?")
    wf = sub.add_parser("walkforward", help="embargoed walk-forward + acceptance gate")
    wf.add_argument("symbol", nargs="?")
    wf.add_argument("--train", type=int, default=250)
    wf.add_argument("--test", type=int, default=60)
    wf.add_argument("--step", type=int, default=60)
    wf.add_argument("--embargo", type=int, default=5)
    fd = sub.add_parser("fundamentals", help="fundamental selection score + honest check")
    fd.add_argument("symbol", nargs="?")
    fi = sub.add_parser("fundamental-ic",
                        help="point-in-time fundamental IC (the real test)")
    fi.add_argument("symbol", nargs="?")
    fi.add_argument("--horizon", type=int, default=60)
    fi.add_argument("--universe", default=None,
                    help="named universe from config.yaml (e.g. nifty50)")
    cs = sub.add_parser("costs", help="itemised round-trip cost + slippage stress")
    cs.add_argument("--notional", type=float, default=250_000.0)
    sk = sub.add_parser("skip-analysis",
                        help="which 'do not buy' refusals would have paid off")
    sk.add_argument("--universe", default=None)
    cl = sub.add_parser("classify",
                        help="3-class neutral-band classifier (embargoed fold)")
    cl.add_argument("symbol", nargs="?")
    cl.add_argument("--horizon", type=int, default=5)
    cl.add_argument("--band", type=float, default=0.015)
    mc = sub.add_parser("mcp", help="list the MCP tools aaroh exposes")
    sc = sub.add_parser("scenario",
                        help="point-in-time simulation over a historical window")
    sc.add_argument("--start", default=None)
    sc.add_argument("--end", default=None)
    sc.add_argument("--symbols", default=None, help="comma separated, default watchlist")
    sc.add_argument("--show-trades", action="store_true")
    ga = sub.add_parser("gate-attribution",
                        help="what each entry rule is worth on one book")
    ga.add_argument("--start", default=None)
    ga.add_argument("--end", default=None)
    ga.add_argument("--symbols", default=None, help="comma separated, default watchlist")
    ml = sub.add_parser("ml", help="train and evaluate the random forest, out of sample")
    ml.add_argument("--symbols", default=None, help="comma separated, default watchlist")
    ml.add_argument("--period", default=None, help="default 5y")
    ml.add_argument("--no-mlflow", action="store_true", help="skip experiment tracking")
    ex = sub.add_parser("export", help="dump local history to one JSON file")
    ex.add_argument("--out", default=None)
    im = sub.add_parser("import", help="load an export into the current database")
    im.add_argument("file")
    im.add_argument("--clear", action="store_true", help="empty each table first")
    im.add_argument("--db", default=None,
                    help="target SQLite file (default: the configured database)")
    bm = sub.add_parser("benchmark",
                        help="strategy vs buy-and-hold the index")
    bm.add_argument("--period", default="3y")
    bm.add_argument("--strategy", action="store_true",
                    help="also run the paper strategy and show the gap")
    rs = sub.add_parser("research", help="read the news + data, then rule on it")
    rs.add_argument("symbol")
    rs.add_argument("--no-model", action="store_true",
                    help="show the evidence pack without asking the model")

    args = p.parse_args(argv)
    s = _settings()

    dispatch = {
        "doctor": cmd_doctor, "analyze": cmd_analyze, "receipt": cmd_receipt,
        "quality": cmd_quality, "validate": cmd_validate, "monitor": cmd_monitor,
        "scan": cmd_scan, "backtest": cmd_backtest, "report": cmd_report,
        "news": cmd_news, "gateway": cmd_gateway_log, "serve": cmd_serve,
        "paper": cmd_paper, "paper-replay": cmd_paper_replay, "diagnose": cmd_diagnose,
        "flows": cmd_flows, "walkforward": cmd_walkforward,
        "fundamentals": cmd_fundamentals, "fundamental-ic": cmd_fundamental_ic,
        "costs": cmd_costs, "skip-analysis": cmd_skip_analysis,
        "classify": cmd_classify, "mcp": cmd_mcp, "research": cmd_research,
        "benchmark": cmd_benchmark, "export": cmd_export, "import": cmd_import,
        "scenario": cmd_scenario,
        "gate-attribution": cmd_gate_attribution,
        "ml": cmd_ml,
    }
    if args.cmd in dispatch:
        return dispatch[args.cmd](args, s)
    if args.cmd == "open":
        rows = ledger.open_decisions()
        if not rows:
            print("no open decisions")
            return 0
        for r in rows:
            print(
                f"#{r['id']:>3} {r['ts'][:19]} {r['symbol']:12s} {r['direction']:6s} "
                f"entry {r['entry']} stop {r['stop']} target {r['target']}"
            )
        return 0
    if args.cmd == "close":
        print(ledger.close_decision(args.decision_id, args.price))
        return 0
    if args.cmd == "stats":
        print(json.dumps(ledger.stats(), indent=2))
        return 0
    if args.cmd == "learn":
        print(json.dumps(learning.run_learning_pass(), indent=2))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
