// Lightweight SVG charts (no chart library) — line/area + sparkline.

type Point = { t: string; v: number };

export function LineChart({
  points,
  height = 220,
  color = "#5e6ad2",
  fill = "rgba(94,106,210,0.18)",
  format,
}: {
  points: Point[];
  height?: number;
  color?: string;
  fill?: string;
  format?: (v: number) => string;
}) {
  if (!points || points.length < 2) {
    return <div className="loading">Not enough data to chart.</div>;
  }
  const w = 800;
  const h = height;
  const pad = 28;
  const vals = points.map((p) => p.v);
  const min = Math.min(...vals);
  const max = Math.max(...vals);
  const span = max - min || 1;
  const x = (i: number) => pad + (i / (points.length - 1)) * (w - pad * 2);
  const y = (v: number) => h - pad - ((v - min) / span) * (h - pad * 2);
  const line = points.map((p, i) => `${i === 0 ? "M" : "L"}${x(i).toFixed(1)},${y(p.v).toFixed(1)}`).join(" ");
  const area = `${line} L${x(points.length - 1).toFixed(1)},${h - pad} L${pad},${h - pad} Z`;
  const last = points[points.length - 1];
  const fmtFn = format || ((v: number) => v.toFixed(2));

  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="chart" role="img" aria-label="line chart">
      <defs>
        <linearGradient id="area-grad" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={color} stopOpacity="0.35" />
          <stop offset="100%" stopColor={color} stopOpacity="0" />
        </linearGradient>
      </defs>
      <path d={area} fill="url(#area-grad)" />
      <path d={line} fill="none" stroke={color} strokeWidth="2" strokeLinejoin="round" />
      <circle cx={x(points.length - 1)} cy={y(last.v)} r="4" fill={color} />
      <text x={pad} y={14} className="axis">{fmtFn(min)}</text>
      <text x={pad} y={h - 8} className="axis">{fmtFn(max)}</text>
      <text x={w - pad} y={h - 8} className="axis" textAnchor="end">
        {last.t}
      </text>
    </svg>
  );
}

export function Sparkline({
  points,
  color = "#3ecf8e",
  width = 120,
  height = 36,
}: {
  points: number[];
  color?: string;
  width?: number;
  height?: number;
}) {
  if (!points || points.length < 2) return <span className="muted">—</span>;
  const min = Math.min(...points);
  const max = Math.max(...points);
  const span = max - min || 1;
  const d = points
    .map((v, i) => `${(i / (points.length - 1)) * width},${(height - 4) - ((v - min) / span) * (height - 8)}`)
    .join(" ");
  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} style={{ display: "block" }}>
      <polyline points={d} fill="none" stroke={color} strokeWidth="1.8" />
    </svg>
  );
}
