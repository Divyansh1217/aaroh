// Typed client for the Aaroh backend.
// In the browser this calls the Render API directly (CORS is open).
// Set NEXT_PUBLIC_API_URL to override the base URL.

import type {
  BenchmarkRow,
  Config,
  Decision,
  DecisionDetail,
  GatewayAuditEntry,
  Health,
  Job,
  Lesson,
  LiveResponse,
  ModelReport,
  Overview,
  PaperPosition,
  PaperSummary,
  PortfolioState,
  Receipt,
  Report,
  SimulationRow,
  Stats,
  SymbolDetail,
  WatchlistRow,
} from "./types";

const BASE =
  (process.env.NEXT_PUBLIC_API_URL || "https://sentinel-rl1x.onrender.com").replace(/\/$/, "");

export class ApiError extends Error {
  status: number;
  constructor(message: string, status = 0) {
    super(message);
    this.status = status;
  }
}

const TOKEN_KEY = "aaroh_token";
export function getToken(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem(TOKEN_KEY);
}
export function setToken(token: string | null) {
  if (typeof window === "undefined") return;
  if (token) localStorage.setItem(TOKEN_KEY, token);
  else localStorage.removeItem(TOKEN_KEY);
}
export function clearToken() {
  setToken(null);
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const token = getToken();
  const res = await fetch(`${BASE}${path}`, {
    ...init,
    headers: {
      "content-type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(init?.headers || {}),
    },
  });
  if (!res.ok) {
    if (res.status === 401 && path !== "/api/auth/login") {
      clearToken();
      if (typeof window !== "undefined") window.dispatchEvent(new Event("aaroh:unauthorized"));
    }
    let detail = "";
    try {
      const j = await res.json();
      detail = typeof j?.detail === "string" ? j.detail : JSON.stringify(j);
    } catch {
      detail = await res.text().catch(() => "");
    }
    throw new ApiError(`${res.status} ${detail}`, res.status);
  }
  return (await res.json()) as T;
}

function get<T>(path: string): Promise<T> {
  return request<T>(path);
}

function post<T>(path: string, body?: unknown): Promise<T> {
  return request<T>(path, body ? { method: "POST", body: JSON.stringify(body) } : { method: "POST" });
}

export const api = {
  health: () => get<Health>("/api/health"),
  // fast, unauthenticated liveness probe used by the nav status dot
  authStatus: () => get<{ enforced: boolean; authed: boolean }>("/api/auth/status"),
  login: (username: string, password: string) =>
    request<{ token: string; user: string; expires_in: number }>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }).then((r) => {
      setToken(r.token);
      return r;
    }),
  logout: () => setToken(null),
  overview: () => get<Overview>("/api/overview"),
  live: () => get<LiveResponse>("/api/live"),
  watchlist: () => get<WatchlistRow[]>("/api/watchlist"),
  decisions: (status?: string) => get<Decision[]>(`/api/decisions${status ? `?status=${status}` : ""}`),
  decision: (id: number) => get<DecisionDetail>(`/api/decisions/${id}`),
  closeDecision: (id: number, price: number, note?: string) =>
    post<DecisionDetail>(`/api/decisions/${id}/close`, { price, note: note ?? "" }),
  portfolio: () => get<PortfolioState>("/api/portfolio"),
  stats: () => get<Stats>("/api/stats"),
  lessons: () => get<Lesson[]>("/api/lessons"),
  runs: (limit?: number) => get<Record<string, unknown>[]>(`/api/runs${limit ? `?limit=${limit}` : ""}`),
  gatewayAudit: (tail = 100) => get<GatewayAuditEntry[]>(`/api/gateway/audit?tail=${tail}`),
  reports: () => get<Report[]>("/api/reports"),
  receipts: () => get<Receipt[]>("/api/receipts"),
  config: () => get<Config>("/api/config"),

  model: (period = "5y") => get<ModelReport>(`/api/model?period=${period}`),
  trainModel: (period = "5y") => post<Job>("/api/model", { period }),
  benchmark: (period = "3y") => get<BenchmarkRow[]>(`/api/benchmark?period=${period}`),
  simulation: () => get<SimulationRow[]>("/api/simulation"),
  scenario: (params: { start?: string; end?: string; symbols?: string } = {}) => {
    const qs = new URLSearchParams();
    if (params.start) qs.set("start", params.start);
    if (params.end) qs.set("end", params.end);
    if (params.symbols) qs.set("symbols", params.symbols);
    const q = qs.toString();
    return get<unknown>(`/api/scenario${q ? `?${q}` : ""}`);
  },

  paper: () => get<PaperSummary>("/api/paper"),
  paperEquity: () => get<PaperSummary>("/api/paper/equity"),
  paperPositions: (status = "OPEN") => get<PaperPosition[]>(`/api/paper/positions?status=${status}`),
  paperReplay: (symbol: string) => get<unknown>(`/api/paper/replay/${symbol}`),
  paperSync: () => post<unknown>("/api/paper/sync"),
  paperClose: (positionId: number, price: number, reason = "manual") =>
    post<unknown>(`/api/paper/close/${positionId}`, { price, reason }),

  analyze: (symbol: string, body?: { reason?: boolean; news?: boolean }) =>
    post<Job>(`/api/analyze/${symbol}`, body ?? { reason: true, news: false }),
  monitor: () => post<Job>("/api/monitor"),
  jobs: (limit = 20) => get<Job[]>(`/api/jobs?limit=${limit}`),
  job: (id: string) => get<Job>(`/api/jobs/${id}`),

  symbol: (symbol: string) => get<SymbolDetail>(`/api/symbols/${symbol}`),
  symbolHistory: (symbol: string, period = "1y") =>
    get<{ symbol: string; period: string; bars: { t: string; o: number; h: number; l: number; c: number; v: number }[] }>(
      `/api/symbols/${symbol}/history?period=${period}`,
    ),
  symbolBacktest: (symbol: string) => get<Record<string, unknown>>(`/api/symbols/${symbol}/backtest`),
};

export type { Overview } from "./types";
