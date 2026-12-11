// Types matching the Aaroh API (see aaroh/app/server.py + aaroh/app/api.py).

export interface Health {
  status: "ok" | "degraded" | string;
  router?: Record<string, unknown>;
  watchlist?: number;
  lessons?: number;
  receipts?: number;
  gateway_calls?: number;
  error?: string;
}

export interface Position {
  decision_id: number;
  symbol: string;
  direction: string;
  qty: number;
  entry: number;
  stop: number | null;
  target: number | null;
  risk_rupees: number | null;
  ts?: string;
}

export interface PortfolioState {
  capital: number;
  positions: Position[];
  notional: number;
  exposure_pct: number;
  concentration_pct: number;
}

export interface Stats {
  closed_trades: number;
  win_rate: number | null;
  avg_pnl_pct: number | null;
  by_direction: { direction: string; n: number; avg_pnl_pct: number | null }[];
}

export interface GateCheck {
  rule: string;
  on: boolean;
  passed: boolean;
  seen: string;
}

export interface LivePlan {
  entry?: number;
  stop?: number | null;
  target?: number | null;
  qty?: number | null;
  risk_rupees?: number | null;
}

export interface LiveRow {
  symbol: string;
  price: number | null;
  change_pct: number | null;
  direction: string;
  composite: number;
  confidence: number;
  rsi14?: number | null;
  vol_ratio?: number | null;
  regime?: Record<string, unknown>;
  flow?: string | null;
  checks: GateCheck[];
  would_trade: boolean;
  declined_for: string[];
  plan: LivePlan | null;
  as_of?: string | null;
  error?: string;
}

export interface LiveResponse {
  as_of: string | null;
  acted: number;
  declined: number;
  rows: LiveRow[];
}

export interface WatchlistRow {
  symbol: string;
  price?: number;
  direction?: string;
  composite?: number;
  confidence?: number;
  decision_score?: number;
  rsi14?: number;
  vol_ratio?: number;
  ann_vol_pct?: number;
  regime?: Record<string, unknown>;
  data_ok?: boolean;
  rationale?: string;
  error?: string;
}

export interface SimulationRow {
  symbol: string;
  trades?: number;
  return_pct?: number | null;
  profit_factor?: number | null;
  win_rate?: number | null;
  max_drawdown_pct?: number | null;
  bars?: number;
  equity?: number[];
  error?: string;
}

export interface PaperSummary {
  capital: number;
  open_positions: number;
  closed_trades: number;
  wins: number;
  losses: number;
  win_rate: number | null;
  realised_pnl: number;
  unrealised_pnl: number;
  total_pnl: number;
  profit_pct: number;
  profit_factor: number | null;
  max_drawdown: number;
  avg_pnl_pct: number | null;
  equity: number[];
  [k: string]: unknown;
}

export interface PaperPosition {
  id?: number;
  symbol?: string;
  direction?: string;
  qty?: number;
  entry_price?: number;
  last_price?: number;
  pnl_rupees?: number;
  pnl_pct?: number;
  status?: string;
  [k: string]: unknown;
}

export interface Decision {
  id: number;
  ts?: string;
  symbol?: string;
  direction?: string;
  composite?: number;
  confidence?: number;
  entry?: number | null;
  stop?: number | null;
  target?: number | null;
  qty?: number | null;
  risk_rupees?: number | null;
  rationale?: string;
  backend?: string;
  models?: string[];
  outcome?: Record<string, unknown> | null;
  [k: string]: unknown;
}

export interface DecisionDetail extends Decision {
  outcome?: Record<string, unknown> | null;
  thesis?: unknown;
  indicators?: unknown;
  reasoning?: unknown;
}

export interface Job {
  id: string;
  kind: string;
  status: "queued" | "running" | "done" | "failed" | string;
  created?: string;
  finished?: string | null;
  progress?: string;
  error?: string | null;
  result?: unknown;
}

export interface GatewayAuditEntry {
  ts?: string;
  task?: string;
  model?: string;
  status?: string;
  error?: string;
  [k: string]: unknown;
}

export interface Lesson {
  ts?: string;
  symbol?: string;
  kind?: string;
  lesson?: string;
  [k: string]: unknown;
}

export interface Report {
  name: string;
  path?: string;
  size?: number;
  modified?: number;
}

export interface Receipt {
  receipt_id?: string;
  ts?: string;
  symbol?: string;
  direction?: string;
  composite?: number;
  decision_score?: number;
  rationale?: string;
  path?: string;
}

export interface Config {
  market: Record<string, unknown>;
  watchlist: string[];
  risk: Record<string, unknown>;
  reasoning: Record<string, unknown>;
  backtest: Record<string, unknown>;
  router: { base_url: string; default_model: string; tasks: Record<string, string>; otpm_budget: number; api_key_set: boolean };
  gateway: Record<string, unknown>;
}

export interface Thesis {
  symbol?: string;
  price?: number;
  direction?: string;
  confidence?: number;
  composite?: number;
  rationale?: string;
  entry?: number | null;
  stop?: number | null;
  target?: number | null;
  qty?: number | null;
  risk_rupees?: number | null;
  reasons?: string[];
  contrarian?: string[];
  evidence?: Record<string, unknown>;
  indicators?: Record<string, unknown>;
  meta?: Record<string, unknown>;
}

export interface SymbolDetail {
  symbol: string;
  thesis?: Thesis;
  flows?: Record<string, unknown> | null;
  flow_sources?: Record<string, string>;
  indicators?: Record<string, number>;
  quality?: Record<string, unknown>;
  regime?: Record<string, unknown>;
  receipt?: Record<string, unknown>;
  meta?: Record<string, unknown>;
  news?: { title?: string; summary?: string; published?: string | number; url?: string }[];
}

export interface Overview {
  market: Record<string, unknown>;
  watchlist: string[];
  risk: Record<string, unknown>;
  router: Record<string, unknown>;
  gateway: Record<string, unknown>;
  capital: number;
  portfolio: PortfolioState;
  stats: Stats;
  lessons: number;
  receipts: number;
  reports: number;
  gateway_calls: number;
}

export interface ModelReport {
  status?: string;
  hint?: string;
  [k: string]: unknown;
}

export type BenchmarkRow = Record<string, unknown>;
