"use client";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { Job, SymbolDetail } from "@/lib/types";
import { Card, Section, Badge, DirectionBadge, ErrorBox, Loading, fmtInr, fmtPct, fmtNum, fmtScore, Bar } from "@/components/ui";
import { LineChart } from "@/components/Chart";

interface Bars { t: string; o: number; h: number; l: number; c: number; v: number }

export default function AnalyzePage() {
  const params = useParams<{ symbol: string }>();
  const symbol = (params?.symbol || "").toUpperCase();
  const [data, setData] = useState<SymbolDetail | null>(null);
  const [bars, setBars] = useState<Bars[]>([]);
  const [backtest, setBacktest] = useState<Record<string, unknown> | null>(null);
  const [btLoading, setBtLoading] = useState(false);
  const [btErr, setBtErr] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [job, setJob] = useState<Job | null>(null);
  const [jobErr, setJobErr] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setErr(null);
    try {
      // Fast first paint: thesis + history only. The backtest is heavy (~70s
      // server-side) and is fetched separately so the page never blocks on it.
      const [d, h] = await Promise.all([
        api.symbol(symbol),
        api.symbolHistory(symbol, "1y").catch(() => null),
      ]);
      setData(d);
      setBars(h?.bars || []);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [symbol]);

  useEffect(() => {
    if (!symbol) return;
    let cancelled = false;
    setBtLoading(true);
    setBtErr(null);
    const timer = setTimeout(() => {
      if (!cancelled) {
        setBtLoading(false);
        setBtErr("Backtest timed out on the server (it can take ~70s).");
      }
    }, 120000);
    api.symbolBacktest(symbol)
      .then((bt) => { if (!cancelled) setBacktest(bt); })
      .catch((e) => { if (!cancelled) setBtErr(e instanceof Error ? e.message : String(e)); })
      .finally(() => { if (!cancelled) { clearTimeout(timer); setBtLoading(false); } });
    return () => { cancelled = true; clearTimeout(timer); };
  }, [symbol]);

  useEffect(() => {
    load();
  }, [load]);

  const runAnalyze = async () => {
    setJobErr(null);
    try {
      const j = await api.analyze(symbol, { reason: true, news: false });
      setJob(j);
      const poll = async (id: string, n = 0) => {
        if (n > 120) return;
        try {
          const j2 = await api.job(id);
          setJob(j2);
          if (j2.status === "done" || j2.status === "failed") return;
          setTimeout(() => poll(id, n + 1), 2000);
        } catch (e) {
          setJobErr(e instanceof Error ? e.message : String(e));
        }
      };
      if (j && j.id) poll(j.id);
    } catch (e) {
      setJobErr(e instanceof Error ? e.message : String(e));
    }
  };

  if (loading) return <Loading label="Loading analysis…" />;
  if (err) return <ErrorBox msg={err} />;
  if (!data) return <div className="loading">No data for {symbol}.</div>;

  const t = data.thesis;
  const meta = data.meta || {};
  const ind = data.indicators || {};
  const news = data.news || [];

  return (
    <div>
      <div className="row" style={{ marginBottom: 12 }}>
        <a href="/" className="small">← Overview</a>
        <div className="spacer" />
        <button onClick={runAnalyze} disabled={!!job && job.status === "running"}>
          {job && job.status === "running" ? "Reasoning…" : "Run analysis (with AI loop)"}
        </button>
      </div>

      <div className="card" style={{ marginBottom: 14 }}>
        <div className="row">
          <div>
            <div style={{ fontSize: 22, fontWeight: 700, letterSpacing: -0.4 }}>
              <span className="mono">{data.symbol}</span>
              {meta.longName ? <span className="small muted" style={{ marginLeft: 8, fontWeight: 400 }}>{String(meta.longName)}</span> : null}
            </div>
            <div className="tiny muted">
              {meta.currency ? `${String(meta.currency)}` : "INR"}
              {meta.regularMarketPrice != null ? <> · last {Number(meta.regularMarketPrice).toFixed(2)}</> : null}
              {meta.fiftyTwoWeekHigh != null ? <> · 52wH {Number(meta.fiftyTwoWeekHigh).toFixed(2)}</> : null}
              {meta.fiftyTwoWeekLow != null ? <> · 52wL {Number(meta.fiftyTwoWeekLow).toFixed(2)}</> : null}
              {meta.trailingPE != null ? <> · PE {Number(meta.trailingPE).toFixed(1)}</> : null}
            </div>
          </div>
          <div className="spacer" />
          <div className="row">
            {t ? <DirectionBadge direction={t.direction} /> : null}
            <span className="small">composite <b>{fmtScore(t?.composite)}</b></span>
            <span className="small">confidence <b>{fmtNum(t?.confidence, 0)}%</b></span>
          </div>
        </div>
        {t?.rationale ? <p className="small" style={{ margin: "10px 0 0" }}>{t.rationale}</p> : null}
      </div>

      {job ? (
        <Card className="small" style={{ marginBottom: 14 }}>
          <div>
            Analysis job <span className="mono">{job.id}</span> — status <b>{job.status}</b>
            {job.progress ? <> · {job.progress}</> : null}
            {job.error ? <div className="neg" style={{ marginTop: 4 }}>{job.error}</div> : null}
          </div>
          {jobErr ? <div className="neg" style={{ marginTop: 4 }}>{jobErr}</div> : null}
        </Card>
      ) : null}

      <div className="card grid2" style={{ marginBottom: 14 }}>
        <div>
          <div className="tiny muted" style={{ marginBottom: 6 }}>Thesis plan</div>
          {t ? (
            <table className="small">
              <tbody>
                <tr><td className="muted">Entry</td><td className="num">{t.entry != null ? t.entry.toFixed(2) : "—"}</td></tr>
                <tr><td className="muted">Stop</td><td className="num">{t.stop != null ? t.stop.toFixed(2) : "—"}</td></tr>
                <tr><td className="muted">Target</td><td className="num">{t.target != null ? t.target.toFixed(2) : "—"}</td></tr>
                <tr><td className="muted">Qty</td><td className="num">{fmtNum(t.qty, 2)}</td></tr>
                <tr><td className="muted">Risk (₹)</td><td className="num">{fmtInr(t.risk_rupees, 2)}</td></tr>
              </tbody>
            </table>
          ) : <div className="muted small">No thesis.</div>}
        </div>
        <div>
          <div className="tiny muted" style={{ marginBottom: 6 }}>Indicators</div>
          <table className="small">
            <tbody>
              {Object.entries(ind).slice(0, 14).map(([k, v]) => (
                <tr key={k}>
                  <td className="muted mono">{k}</td>
                  <td className="num">{typeof v === "number" ? fmtNum(v, v % 1 === 0 ? 0 : 4) : String(v)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {data.flows ? (
        <Card className="small" style={{ marginBottom: 14 }}>
          <div className="tiny muted" style={{ marginBottom: 6 }}>Flow alignment</div>
          <pre className="mono tiny" style={{ margin: 0, whiteSpace: "pre-wrap" }}>
            {JSON.stringify(data.flows, null, 2)}
          </pre>
        </Card>
      ) : null}

      <div className="card grid2" style={{ marginBottom: 14 }}>
        <div>
          <div className="tiny muted" style={{ marginBottom: 6 }}>Receipt</div>
          <pre className="mono tiny" style={{ margin: 0, whiteSpace: "pre-wrap" }}>
            {data.receipt ? JSON.stringify(data.receipt, null, 2).slice(0, 2000) : "—"}
          </pre>
        </div>
        <div>
          <div className="tiny muted" style={{ marginBottom: 6 }}>Regime / quality</div>
          <div className="small">
            <div><span className="muted">regime:</span> <span className="mono">{JSON.stringify(data.regime ?? {}).slice(0, 300)}</span></div>
            <div style={{ marginTop: 8 }}><span className="muted">quality:</span></div>
            <pre className="mono tiny" style={{ margin: "4px 0 0", whiteSpace: "pre-wrap" }}>
              {data.quality ? JSON.stringify(data.quality, null, 2).slice(0, 800) : "—"}
            </pre>
          </div>
        </div>
      </div>

      <Section title="Price history (1y)" hint="Daily closes from the backend.">
        <div className="card">
          {bars.length >= 2 ? (
            <LineChart
              points={bars.map((b) => ({ t: b.t, v: b.c }))}
              height={260}
              color="#5e6ad2"
              format={(v) => "₹" + v.toFixed(2)}
            />
          ) : <div className="muted small">No history available.</div>}
        </div>
      </Section>

      <Section title="Backtest (symbol)" hint="Strategy backtest net of costs — a backtest, not a live position. Heavy: computed on the server (~70s), so it loads after the thesis.">
        <div className="card">
          {btLoading ? (
            <div className="loading">Running backtest on the server (this can take ~70s)…</div>
          ) : btErr ? (
            <ErrorBox msg={btErr} />
          ) : backtest ? (
            <div className="small">
              <pre>{JSON.stringify(backtest, null, 2).slice(0, 2500)}</pre>
            </div>
          ) : (
            <div className="muted small">No backtest data.</div>
          )}
        </div>
      </Section>

      <Section title="News" hint="Recent headlines (context only).">
        <div className="card">
          {news.length === 0 ? <div className="muted small">No news.</div> : (
            <ul className="tight small">
              {news.slice(0, 8).map((n, i) => (
                <li key={i}>
                  {n.url ? <a href={n.url} target="_blank" rel="noreferrer">{n.title ?? "item"}</a> : n.title ?? "item"}
                  {n.summary ? <div className="tiny muted">{n.summary}</div> : null}
                </li>
              ))}
            </ul>
          )}
        </div>
      </Section>
    </div>
  );
}
