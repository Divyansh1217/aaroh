"use client";
import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import type {
  LiveResponse,
  Overview,
  PaperSummary,
  PaperPosition,
  Stats,
  WatchlistRow,
  Decision,
  SimulationRow,
  GatewayAuditEntry,
  Lesson,
} from "@/lib/types";
import { Card, Section, Badge, DirectionBadge, Kpi, ErrorBox, Loading, fmtInr, fmtPct, fmtNum, fmtScore, fmtDate, Bar } from "@/components/ui";
import { LineChart, Sparkline } from "@/components/Chart";

interface D {
  overview: Overview | null;
  live: LiveResponse | null;
  watchlist: WatchlistRow[] | null;
  decisions: Decision[] | null;
  paper: PaperSummary | null;
  positions: PaperPosition[] | null;
  simulation: SimulationRow[] | null;
  benchmark: Record<string, unknown>[] | null;
  audit: GatewayAuditEntry[] | null;
  lessons: Lesson[] | null;
  stats: Stats | null;
  error: string | null;
  loading: boolean;
}

const EMPTY: D = {
  overview: null, live: null, watchlist: null, decisions: null, paper: null,
  positions: null, simulation: null, benchmark: null, audit: null, lessons: null,
  stats: null, error: null, loading: true,
};

export default function OverviewPage() {
  const [d, setD] = useState<D>(EMPTY);
  const [updated, setUpdated] = useState<string | null>(null);

  const load = useCallback(async () => {
    setD((p) => ({ ...p, loading: true, error: null }));
    const results = await Promise.allSettled([
      api.overview(),
      api.live(),
      api.watchlist(),
      api.decisions(),
      api.paper(),
      api.paperPositions("OPEN"),
      api.simulation(),
      api.benchmark("3y"),
      api.gatewayAudit(100),
      api.lessons(),
      api.stats(),
    ]);
    const ok = <T,>(r: PromiseSettledResult<T>): T | null => (r.status === "fulfilled" ? r.value : null);
    setD({
      overview: ok(results[0]),
      live: ok(results[1]),
      watchlist: ok(results[2]),
      decisions: ok(results[3]),
      paper: ok(results[4]),
      positions: ok(results[5]),
      simulation: ok(results[6]),
      benchmark: ok(results[7]),
      audit: ok(results[8]),
      lessons: ok(results[9]),
      stats: ok(results[10]),
      error: results.some((r) => r.status === "rejected") ? "Some sections failed to load — see below." : null,
      loading: false,
    });
    setUpdated(new Date().toLocaleTimeString("en-IN"));
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const ov = d.overview;
  const paper = d.paper;
  const stats = d.stats;

  return (
    <div>
      <div className="row" style={{ marginBottom: 12 }}>
        <div>
          <h1 style={{ fontSize: 22, margin: 0, letterSpacing: -0.4 }}>Overview</h1>
          <div className="tiny muted">
            Live market reaction · watchlist · decisions · paper trading · simulation · gateway
            {updated ? <> · updated {updated}</> : null}
          </div>
        </div>
        <div className="spacer" />
        <button onClick={load} disabled={d.loading}>{d.loading ? "Refreshing…" : "Refresh"}</button>
      </div>

      {d.error ? <ErrorBox msg={d.error} /> : null}
      {d.loading && !d.overview ? <Loading label="Loading dashboard…" /> : null}

      {ov && (
        <div className="kpis" style={{ marginTop: 14 }}>
          <Kpi label="Capital" value={fmtInr(ov.capital)} sub={`exposure ${fmtNum(ov.portfolio.exposure_pct, 1)}%`} />
          <Kpi
            label="Paper P&L"
            value={<span className={paper && paper.total_pnl >= 0 ? "pos" : "neg"}>{paper ? fmtInr(paper.total_pnl, 2) : "—"}</span>}
            sub={paper ? `${fmtPct(paper.profit_pct, 2, true)} overall` : "—"}
          />
          <Kpi label="Open positions" value={paper ? paper.open_positions : "—"} sub={`notional ${fmtInr(ov.portfolio.notional)}`} />
          <Kpi label="Closed trades" value={stats ? stats.closed_trades : "—"} sub={stats?.win_rate != null ? `win rate ${fmtPct(stats.win_rate, 1)}` : "—"} />
          <Kpi label="Gateway calls" value={ov.gateway_calls ?? "—"} sub="audited model calls" />
          <Kpi label="Receipts / reports / lessons" value={`${ov.receipts ?? 0}/${ov.reports ?? 0}/${ov.lessons ?? 0}`} sub="artefacts" />
        </div>
      )}

      {/* Live reaction */}
      <Section title="Live reaction" hint="What the gate checks for each watchlist name and why it would or would not act. Refusals are deliberate, not a dead agent.">
        {d.live ? (
          <>
            <div className="row small" style={{ marginBottom: 8 }}>
              <span><span className="statusdot" /> as of {d.live.as_of ?? "—"}</span>
              <span className="spacer" />
              <span className="pos">would act: {d.live.acted}</span>
              <span className="neg">declined: {d.live.declined}</span>
            </div>
            <div className="card" style={{ padding: 0, overflow: "hidden" }}>
              <div className="tablewrap">
                <table>
                  <thead>
                    <tr>
                      <th>Symbol</th><th className="num">Price</th><th className="num">Chg</th>
                      <th>Signal</th><th className="num">Score</th><th className="num">Conf</th>
                      <th>Gate checks</th><th className="num">Plan</th>
                    </tr>
                  </thead>
                  <tbody>
                    {d.live.rows.map((r) => (
                      <tr key={r.symbol}>
                        <td><span className="mono">{r.symbol}</span>{r.error ? <div className="tiny neg">{r.error}</div> : null}</td>
                        <td className="num">{r.price != null ? r.price.toFixed(2) : "—"}</td>
                        <td className={`num ${(r.change_pct ?? 0) >= 0 ? "pos" : "neg"}`}>
                          {r.change_pct != null ? (r.change_pct >= 0 ? "+" : "") + r.change_pct.toFixed(2) + "%" : "—"}
                        </td>
                        <td><DirectionBadge direction={r.direction} /></td>
                        <td className="num">{fmtScore(r.composite)}</td>
                        <td className="num">{fmtNum(r.confidence, 0)}%</td>
                        <td className="small">
                          {r.checks.map((c) => (
                            <div key={c.rule} className={c.passed ? "pos tiny" : "neg tiny"}>
                              {c.passed ? "✓" : "✗"} {c.rule} <span className="muted">({c.seen})</span>
                            </div>
                          ))}
                          {r.declined_for.length > 0 ? (
                            <div className="tiny neg" style={{ marginTop: 4 }}>declined: {r.declined_for.join(", ")}</div>
                          ) : null}
                        </td>
                        <td className="small">
                          {r.plan ? (
                            <span>
                              E {r.plan.entry != null ? r.plan.entry.toFixed(2) : "—"}<br />
                              S {r.plan.stop != null ? r.plan.stop.toFixed(2) : "—"}<br />
                              T {r.plan.target != null ? r.plan.target.toFixed(2) : "—"}<br />
                              Q {fmtNum(r.plan.qty, 2)}
                            </span>
                          ) : <span className="muted tiny">no plan</span>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </>
        ) : <Loading label="Loading live reaction…" />}
      </Section>

      {/* Watchlist */}
      <Section title="Watchlist" hint="Deterministic score per name (math, no AI) plus flow/regime context.">
        <div className="card" style={{ padding: 0, overflow: "hidden" }}>
          <div className="tablewrap">
            <table>
              <thead>
                <tr>
                  <th>Symbol</th><th className="num">Price</th><th>Signal</th><th className="num">Score</th>
                  <th className="num">Conf</th><th className="num">RSI14</th><th className="num">Vol ratio</th>
                  <th>Regime</th><th>Data</th>
                </tr>
              </thead>
              <tbody>
                {(d.watchlist || []).map((r) => (
                  <tr key={r.symbol}>
                    <td><span className="mono">{r.symbol}</span></td>
                    <td className="num">{r.price != null ? r.price.toFixed(2) : "—"}</td>
                    <td><DirectionBadge direction={r.direction} /></td>
                    <td className="num">{r.composite != null ? fmtScore(r.composite) : "—"}</td>
                    <td className="num">{r.confidence != null ? fmtNum(r.confidence, 0) + "%" : "—"}</td>
                    <td className="num">{r.rsi14 != null ? fmtNum(r.rsi14, 1) : "—"}</td>
                    <td className="num">{r.vol_ratio != null ? fmtNum(r.vol_ratio, 2) : "—"}</td>
                    <td className="small">{r.regime ? String((r.regime as any).kind ?? "—") : "—"}</td>
                    <td>{r.data_ok == null ? "—" : r.data_ok ? <span className="pos tiny">ok</span> : <span className="neg tiny">bad</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </Section>

      {/* Recent decisions */}
      <Section title="Recent decisions" hint="The ledger: every thesis the agent produced. Outcomes appear once closed.">
        <div className="card" style={{ padding: 0, overflow: "hidden" }}>
          <div className="tablewrap">
            <table>
              <thead>
                <tr>
                  <th>#</th><th>Time</th><th>Symbol</th><th>Direction</th><th className="num">Score</th>
                  <th className="num">Conf</th><th className="num">Entry</th><th className="num">Stop</th>
                  <th className="num">Target</th><th className="num">Qty</th><th>Rationale</th>
                </tr>
              </thead>
              <tbody>
                {(d.decisions || []).slice(0, 25).map((x) => (
                  <tr key={x.id}>
                    <td className="num mono">{x.id}</td>
                    <td className="small">{fmtDate(x.ts)}</td>
                    <td className="mono">{x.symbol}</td>
                    <td><DirectionBadge direction={x.direction} /></td>
                    <td className="num">{x.composite != null ? fmtScore(x.composite) : "—"}</td>
                    <td className="num">{x.confidence != null ? fmtNum(x.confidence, 0) + "%" : "—"}</td>
                    <td className="num">{x.entry != null ? x.entry.toFixed(2) : "—"}</td>
                    <td className="num">{x.stop != null ? x.stop.toFixed(2) : "—"}</td>
                    <td className="num">{x.target != null ? x.target.toFixed(2) : "—"}</td>
                    <td className="num">{x.qty != null ? fmtNum(x.qty, 2) : "—"}</td>
                    <td className="small" style={{ maxWidth: 420, overflow: "hidden", textOverflow: "ellipsis" }}>{x.rationale}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </Section>

      {/* Paper trading */}
      <Section title="Paper trading" hint="Mark-to-market paper book. No order is ever placed.">
        {paper ? (
          <>
            <div className="kpis" style={{ marginBottom: 12 }}>
              <Kpi label="Realised P&L" value={<span className={paper.realised_pnl >= 0 ? "pos" : "neg"}>{fmtInr(paper.realised_pnl, 2)}</span>} sub={`${paper.wins}W / ${paper.losses}L`} />
              <Kpi label="Unrealised P&L" value={<span className={paper.unrealised_pnl >= 0 ? "pos" : "neg"}>{fmtInr(paper.unrealised_pnl, 2)}</span>} sub={`open: ${paper.open_positions}`} />
              <Kpi label="Total P&L" value={<span className={paper.total_pnl >= 0 ? "pos" : "neg"}>{fmtInr(paper.total_pnl, 2)}</span>} sub={fmtPct(paper.profit_pct, 2, true)} />
              <Kpi label="Profit factor" value={fmtNum(paper.profit_factor)} sub="wins / losses" />
              <Kpi label="Max drawdown" value={fmtInr(paper.max_drawdown)} sub="on closed equity" />
              <Kpi label="Win rate" value={paper.win_rate != null ? fmtPct(paper.win_rate, 1) : "—"} sub="closed trades" />
            </div>
            <div className="card grid2">
              <div>
                <div className="tiny muted" style={{ marginBottom: 6 }}>Paper equity (closed trades, marked to market)</div>
                <LineChart points={(paper.equity || []).map((v, i) => ({ t: String(i), v }))} height={180} format={(v) => "₹" + v.toLocaleString("en-IN")} />
              </div>
              <div>
                <div className="tiny muted" style={{ marginBottom: 6 }}>Open positions</div>
                <div className="tablewrap">
                  <table>
                    <thead><tr><th>Symbol</th><th>Dir</th><th className="num">Qty</th><th className="num">Entry</th><th className="num">Last</th><th className="num">P&L</th></tr></thead>
                    <tbody>
                      {(d.positions || []).map((p, i) => (
                        <tr key={p.id ?? i}>
                          <td className="mono">{p.symbol}</td>
                          <td><DirectionBadge direction={p.direction} /></td>
                          <td className="num">{fmtNum(p.qty, 2)}</td>
                          <td className="num">{p.entry_price != null ? p.entry_price.toFixed(2) : "—"}</td>
                          <td className="num">{p.last_price != null ? p.last_price.toFixed(2) : "—"}</td>
                          <td className={`num ${p.pnl_rupees != null && p.pnl_rupees >= 0 ? "pos" : "neg"}`}>
                            {p.pnl_rupees != null ? (p.pnl_rupees >= 0 ? "+" : "") + fmtInr(p.pnl_rupees, 2) : "—"}
                          </td>
                        </tr>
                      ))}
                      {(d.positions || []).length === 0 ? <tr><td colSpan={6} className="muted small">No open positions.</td></tr> : null}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          </>
        ) : <Loading label="Loading paper book…" />}
      </Section>

      {/* Simulation vs benchmark */}
      <Section title="Strategy simulation · 3y net of real costs" hint="A backtest (not a live portfolio). Compare against buy-and-hold the index.">
        <div className="card grid2">
          <div>
            <div className="tiny muted" style={{ marginBottom: 6 }}>Per-name simulation</div>
            <div className="tablewrap">
              <table>
                <thead><tr><th>Symbol</th><th className="num">Trades</th><th className="num">Return</th><th className="num">PF</th><th className="num">Win</th><th className="num">MaxDD</th></tr></thead>
                <tbody>
                  {(d.simulation || []).map((r) => (
                    <tr key={r.symbol}>
                      <td className="mono">{r.symbol}</td>
                      <td className="num">{r.trades ?? "—"}</td>
                      <td className="num">{r.return_pct != null ? fmtPct(r.return_pct, 2, true) : "—"}</td>
                      <td className="num">{r.profit_factor != null ? fmtNum(r.profit_factor) : "—"}</td>
                      <td className="num">{r.win_rate != null ? fmtPct(r.win_rate, 1) : "—"}</td>
                      <td className="num">{r.max_drawdown_pct != null ? fmtPct(r.max_drawdown_pct, 1) : "—"}</td>
                    </tr>
                  ))}
                  {(d.simulation || []).length === 0 ? <tr><td colSpan={6} className="muted small">No simulation data.</td></tr> : null}
                </tbody>
              </table>
            </div>
          </div>
          <div>
            <div className="tiny muted" style={{ marginBottom: 6 }}>Benchmark (buy-and-hold index)</div>
            <div className="tablewrap">
              <table>
                <thead><tr><th>Name</th><th className="num">Return</th><th className="num">Ann. vol</th></tr></thead>
                <tbody>
                  {(d.benchmark || []).map((r, i) => (
                    <tr key={i}>
                      <td className="mono">{String(r.name ?? r.symbol ?? r.index ?? r.label ?? `row ${i}`)}</td>
                      <td className="num">{r.return_pct != null ? fmtPct(Number(r.return_pct), 2, true) : "—"}</td>
                      <td className="num">{r.ann_vol_pct != null ? fmtPct(Number(r.ann_vol_pct), 1) : "—"}</td>
                    </tr>
                  ))}
                  {(d.benchmark || []).length === 0 ? <tr><td colSpan={3} className="muted small">No benchmark data.</td></tr> : null}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </Section>

      {/* AI gateway + config */}
      <Section title="AI gateway · model routing" hint="Every model call passes the injection guard, rate limiter, output screen and JSON validation, then is audited. Routing goes through OmniRoute.">
        <div className="card grid2">
          <div>
            <div className="tiny muted" style={{ marginBottom: 6 }}>Audit tail (last 100 calls)</div>
            <div className="tablewrap">
              <table>
                <thead><tr><th>Time</th><th>Task</th><th>Model</th><th>Status</th><th>Error</th></tr></thead>
                <tbody>
                  {(d.audit || []).slice().reverse().map((e, i) => (
                    <tr key={i}>
                      <td className="small">{e.ts ? new Date(e.ts).toLocaleTimeString("en-IN") : "—"}</td>
                      <td className="small">{e.task ?? "—"}</td>
                      <td className="small mono">{e.model ?? "—"}</td>
                      <td>{e.status ? <Badge tone={String(e.status).includes("ok") || String(e.status).includes("pass") ? "up" : "down"}>{e.status}</Badge> : "—"}</td>
                      <td className="small neg">{e.error ? String(e.error).slice(0, 60) : "—"}</td>
                    </tr>
                  ))}
                  {(d.audit || []).length === 0 ? <tr><td colSpan={5} className="muted small">No audit entries yet.</td></tr> : null}
                </tbody>
              </table>
            </div>
          </div>
          <div>
            <div className="tiny muted" style={{ marginBottom: 6 }}>Configuration (non-secret)</div>
            <div className="small">
              <div><span className="muted">router:</span> <span className="mono">{String(ov?.router?.default_model ?? "—")}</span></div>
              <div><span className="muted">base URL:</span> <span className="mono">{String(ov?.router?.base_url ?? "—")}</span></div>
              <div><span className="muted">OTPM budget:</span> {String(ov?.router?.otpm_budget ?? "—")}</div>
              <div><span className="muted">gateway req/min:</span> {String(ov?.gateway?.requests_per_minute ?? "—")}</div>
              <div className="tiny muted" style={{ marginTop: 8 }}>Tasks: {Object.entries((ov?.router?.tasks as Record<string, string>) || {}).map(([k, v]) => `${k}→${v}`).join(" · ")}</div>
            </div>
            <div className="tiny muted" style={{ marginTop: 10 }}>
              gateway_calls={ov?.gateway_calls ?? "—"} · receipts={ov?.receipts ?? "—"} · reports={ov?.reports ?? "—"} · lessons={ov?.lessons ?? "—"}
            </div>
          </div>
        </div>
      </Section>

      {/* Lessons */}
      <Section title="Lessons" hint="The checklist the agent consults after each decision.">
        <div className="card">
          {(d.lessons || []).length === 0 ? <div className="muted small">No lessons recorded.</div> : (
            <ul className="tight small">
              {(d.lessons || []).map((l, i) => (
                <li key={i}><span className="mono muted">{l.symbol ?? "—"}</span> — {l.lesson ?? String(l.kind ?? "")}</li>
              ))}
            </ul>
          )}
        </div>
      </Section>

      <div className="tiny muted" style={{ marginTop: 18 }}>
        Stats: {stats ? `${stats.closed_trades} closed · win rate ${stats.win_rate ?? "—"} · avg pnl ${stats.avg_pnl_pct != null ? stats.avg_pnl_pct + "%" : "—"}` : "—"}
      </div>
    </div>
  );
}
