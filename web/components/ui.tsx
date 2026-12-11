// Presentational UI primitives (no hooks — safe in server or client components).

export function Card({
  children,
  className = "",
  style,
}: {
  children: React.ReactNode;
  className?: string;
  style?: React.CSSProperties;
}) {
  return <div className={`card ${className}`} style={style}>{children}</div>;
}

export function Section({ title, hint, children }: { title: string; hint?: string; children: React.ReactNode }) {
  return (
    <div className="section">
      <h2>{title}</h2>
      {hint ? <div className="hint">{hint}</div> : null}
      {children}
    </div>
  );
}

export function Badge({ tone, children }: { tone: "up" | "down" | "neutral" | "accent"; children: React.ReactNode }) {
  return <span className={`badge ${tone}`}>{children}</span>;
}

export function DirectionBadge({ direction }: { direction?: string | null }) {
  const d = (direction || "NEUTRAL").toUpperCase();
  const tone = d === "BUY" ? "up" : d === "SELL" ? "down" : "neutral";
  return <Badge tone={tone}>{d}</Badge>;
}

export function Kpi({ label, value, sub, valueClass }: { label: string; value: React.ReactNode; sub?: React.ReactNode; valueClass?: string }) {
  return (
    <div className="kpi">
      <div className="label">{label}</div>
      <div className={`value ${valueClass || ""}`}>{value}</div>
      {sub ? <div className="sub">{sub}</div> : null}
    </div>
  );
}

export function fmtInr(n: number | null | undefined, dp = 0): string {
  if (n == null || Number.isNaN(n)) return "—";
  return "₹" + n.toLocaleString("en-IN", { minimumFractionDigits: dp, maximumFractionDigits: dp });
}

export function fmtPct(n: number | null | undefined, dp = 1, sign = false): string {
  if (n == null || Number.isNaN(n)) return "—";
  return (sign && n > 0 ? "+" : "") + n.toFixed(dp) + "%";
}

export function fmtNum(n: number | null | undefined, dp = 2): string {
  if (n == null || Number.isNaN(n)) return "—";
  return n.toFixed(dp);
}

export function fmtScore(n: number | null | undefined): string {
  if (n == null) return "—";
  return (n > 0 ? "+" : "") + n.toFixed(1);
}

export function fmtDate(ts?: string | null): string {
  if (!ts) return "—";
  const d = new Date(ts);
  return Number.isNaN(d.getTime()) ? ts : d.toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "2-digit" });
}

export function ErrorBox({ msg }: { msg?: string | null }) {
  if (!msg) return null;
  return <div className="err">{msg}</div>;
}

export function Loading({ label = "Loading…" }: { label?: string }) {
  return <div className="loading">{label}</div>;
}

export function Bar({ pct, tone }: { pct: number | null | undefined; tone?: "up" | "down" }) {
  const v = Math.max(0, Math.min(100, pct ?? 0));
  return (
    <div className={`bar ${tone || ""}`}>
      <span style={{ width: `${v}%` }} />
    </div>
  );
}
