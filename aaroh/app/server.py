"""HTTP backend for the dashboard.

The frontend is a later conversation; this is the data surface it will eat.
Every endpoint returns JSON and every long operation (reasoning, monitoring)
runs as a background job you poll, so a slow model never holds a request open.

Run it with ``python run.py serve`` (or ``uvicorn aaroh.app.server:app``).
"""
from __future__ import annotations

import datetime as dt
import threading
import uuid
from dataclasses import dataclass, field
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from . import api
from . import auth as authz
from ..core import signal
from ..core.config import Settings
from ..service.analysis import analyse
from ..service.agents import make_agents


# --------------------------------------------------------------------------
# background jobs
# --------------------------------------------------------------------------

@dataclass
class Job:
    id: str
    kind: str
    status: str = "queued"
    created: str = field(default_factory=lambda: dt.datetime.now().isoformat(timespec="seconds"))
    finished: str | None = None
    result: Any = None
    error: str | None = None
    progress: str = ""

    def as_dict(self) -> dict:
        return {
            "id": self.id, "kind": self.kind, "status": self.status,
            "created": self.created, "finished": self.finished,
            "progress": self.progress, "error": self.error,
            "result": self.result,
        }


class JobStore:
    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()

    def new(self, kind: str) -> Job:
        j = Job(id=uuid.uuid4().hex[:12], kind=kind)
        with self._lock:
            self._jobs[j.id] = j
        return j

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def recent(self, limit: int = 20) -> list[dict]:
        jobs = sorted(self._jobs.values(), key=lambda j: j.created, reverse=True)
        return [j.as_dict() for j in jobs[:limit]]


JOBS = JobStore()


def _run_job(job: Job, fn) -> None:
    job.status = "running"
    try:
        job.result = fn()
        job.status = "done"
    except Exception as e:  # noqa: BLE001 — the API must report, not crash
        job.status = "failed"
        job.error = f"{type(e).__name__}: {e}"
    finally:
        job.finished = dt.datetime.now().isoformat(timespec="seconds")


# --------------------------------------------------------------------------
# app
# --------------------------------------------------------------------------

# MCP over Streamable HTTP, served from the same deployment as the REST API so
# remote clients (Claude Desktop, Cursor, ...) reach the same tools and numbers.
# The sub-app already routes /mcp, so it is mounted at root; FastAPI matches its
# own routes first and anything unmatched falls through to MCP.
from contextlib import asynccontextmanager

from . import mcp_server as _mcp

_mcp_starlette = _mcp.http_app()


@asynccontextmanager
async def _lifespan(_app):
    # A mounted Starlette app's lifespan never runs on its own — Starlette only
    # runs the root app's. The MCP session manager needs it, so drive it here.
    async with _mcp_starlette.router.lifespan_context(_mcp_starlette):
        yield


app = FastAPI(
    title="Aaroh API",
    description="Autonomous financial intelligence — backend data surface.",
    version="0.2.0",
    lifespan=_lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def _auth_middleware(request: Request, call_next):
    path = request.url.path
    if path.startswith("/api/") and path not in (
        "/api/health",
        "/api/auth/login",
        "/api/auth/status",
    ):
        hdr = request.headers.get("authorization", "")
        if not hdr.startswith("Bearer "):
            return JSONResponse({"detail": "missing bearer token"}, status_code=401)
        if authz.decode_token(hdr[7:]) is None:
            return JSONResponse({"detail": "invalid or expired token"}, status_code=401)
    return await call_next(request)


@app.get("/api/health")
def health() -> dict:
    return api.health()


class LoginBody(BaseModel):
    username: str
    password: str


@app.post("/api/auth/login")
def login(body: LoginBody) -> dict:
    if not authz.check_credentials(body.username, body.password):
        raise HTTPException(401, "invalid credentials")
    return {"token": authz.make_token(body.username), "user": body.username, "expires_in": authz.TTL}


@app.get("/api/auth/status")
def auth_status(authorization: str | None = Header(default=None)) -> dict:
    authed = bool(
        authorization
        and authorization.startswith("Bearer ")
        and authz.decode_token(authorization[7:]) is not None
    )
    return {"enforced": True, "authed": authed}


@app.get("/api/overview")
def overview() -> dict:
    return api.overview()


@app.get("/api/model")
def model(period: str = "5y") -> dict:
    """Cached model report, or {"status": "not_ready"} until trained."""
    try:
        cached = api.model_cached(period)
    except Exception as e:
        raise HTTPException(502, f"model lookup failed: {e}")
    if cached is None:
        return {"status": "not_ready",
                "hint": "POST /api/model to train; poll the returned job"}
    return cached


@app.post("/api/model")
def train_model(period: str = "5y") -> dict:
    """Train the model in the background — it takes minutes."""
    job = JOBS.new("model")

    def work():
        return api.model_report(period=period)

    threading.Thread(target=_run_job, args=(job, work), daemon=True).start()
    return job.as_dict()


@app.get("/api/live")
def live() -> dict:
    """The agent's live reaction, with the rule that decided it."""
    try:
        return api.live()
    except Exception as e:
        raise HTTPException(502, f"live failed: {e}")


@app.get("/api/watchlist")
def watchlist() -> list[dict]:
    return api.watchlist_scan()


# --- per symbol -----------------------------------------------------------

@app.get("/api/symbols/{symbol}")
def symbol_detail(symbol: str) -> dict:
    try:
        return api.symbol_detail(symbol)
    except Exception as e:
        raise HTTPException(404, f"{symbol}: {e}")


@app.get("/api/symbols/{symbol}/indicators")
def symbol_indicators(symbol: str) -> dict:
    return api.symbol_indicators(symbol)


@app.get("/api/symbols/{symbol}/flows")
def symbol_flows(symbol: str) -> dict:
    try:
        from ..endpoints import flows as flows_ep
        from ..core import flow_score
        df = api._symbol_df(symbol)
        market = flows_ep.market_turnover()
        alignment = flow_score.assess(
            flows_ep.volume_profile(df),
            flows_ep.news_sentiment(api.market_data.news(symbol)[:8]),
            market,
        )
        return alignment.as_dict()
    except Exception as e:
        raise HTTPException(502, f"flows failed: {e}")


@app.get("/api/symbols/{symbol}/quality")
def symbol_quality(symbol: str) -> dict:
    return api.symbol_quality(symbol)


@app.get("/api/symbols/{symbol}/regime")
def symbol_regime(symbol: str) -> dict:
    return api.symbol_regime(symbol)


@app.get("/api/symbols/{symbol}/receipt")
def symbol_receipt(symbol: str) -> dict:
    return api.symbol_receipt(symbol)


@app.get("/api/symbols/{symbol}/history")
def symbol_history(symbol: str, period: str = "1y") -> dict:
    try:
        return api.symbol_history(symbol, period)
    except Exception as e:
        raise HTTPException(502, f"history failed: {e}")


@app.get("/api/benchmark")
def benchmark(period: str = "3y") -> list[dict]:
    try:
        return api.benchmark(period)
    except Exception as e:
        raise HTTPException(502, f"benchmark failed: {e}")


@app.get("/api/symbols/{symbol}/backtest")
def symbol_backtest(symbol: str) -> dict:
    try:
        return api.symbol_backtest(symbol)
    except Exception as e:
        raise HTTPException(502, f"backtest failed: {e}")


# --- ledger ---------------------------------------------------------------

@app.get("/api/decisions")
def decisions(status: str | None = None) -> list[dict]:
    return api.decisions(status)


@app.get("/api/decisions/{decision_id}")
def decision_detail(decision_id: int) -> dict:
    try:
        return api.decision_detail(decision_id)
    except LookupError as e:
        raise HTTPException(404, str(e))


class CloseBody(BaseModel):
    price: float
    note: str = ""


@app.post("/api/decisions/{decision_id}/close")
def close_decision(decision_id: int, body: CloseBody) -> dict:
    try:
        return api.close_decision(decision_id, body.price, body.note)
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.get("/api/portfolio")
def portfolio() -> dict:
    return api.portfolio_state()


@app.get("/api/stats")
def stats() -> dict:
    return api.stats()


@app.get("/api/lessons")
def lessons() -> list[dict]:
    return api.lessons()


@app.get("/api/runs")
def runs(limit: int = 50) -> list[dict]:
    return api.runs(limit)


# --- artefacts / audit ----------------------------------------------------

@app.get("/api/gateway/audit")
def gateway_audit(tail: int = 100) -> list[dict]:
    return api.gateway_audit(tail)


@app.get("/api/reports")
def reports() -> list[dict]:
    return api.reports_list()


@app.get("/api/receipts")
def receipts() -> list[dict]:
    return api.receipts_list()


@app.get("/api/config")
def config() -> dict:
    """Non-secret configuration, so the UI can render what it is talking to."""
    s = Settings.load()
    return {
        "market": s.market,
        "watchlist": s.watchlist,
        "risk": s.risk,
        "reasoning": s.reasoning,
        "backtest": s.backtest,
        "router": {
            "base_url": s.router.base_url,
            "default_model": s.router.default_model,
            "tasks": s.router.tasks,
            "otpm_budget": s.router.otpm_budget,
            "api_key_set": bool(s.router.api_key),
        },
        "gateway": s.gateway,
    }


# --- jobs -----------------------------------------------------------------

class AnalyzeBody(BaseModel):
    reason: bool = True
    news: bool = False
    symbol: str | None = None


@app.post("/api/analyze/{symbol}")
def start_analyze(symbol: str, body: AnalyzeBody | None = None) -> dict:
    body = body or AnalyzeBody()
    s = Settings.load()
    job = JOBS.new("analyze")

    def work():
        agents = None
        if body.reason:
            from ..endpoints.gateway import AIGateway, GatewayConfig
            from ..endpoints.llm import OmniRouteClient
            client = OmniRouteClient.from_config(s.router)
            gw = AIGateway(client, config=GatewayConfig(
                requests_per_minute=int((s.gateway or {}).get("requests_per_minute", 20))))
            probe = gw.probe()
            agents = make_agents(gw) if probe.get("ok") else make_agents(None)
        return analyse(symbol, s, agents=agents, run_reasoning=body.reason,
                       include_news=body.news).as_dict()

    threading.Thread(target=_run_job, args=(job, work), daemon=True).start()
    return job.as_dict()


@app.post("/api/monitor")
def start_monitor() -> dict:
    s = Settings.load()
    job = JOBS.new("monitor")

    def work():
        from ..endpoints.gateway import AIGateway, GatewayConfig
        from ..endpoints.llm import OmniRouteClient
        from ..core import portfolio
        client = OmniRouteClient.from_config(s.router)
        gw = AIGateway(client, config=GatewayConfig())
        agents = make_agents(gw) if gw.probe().get("ok") else make_agents(None)
        state = portfolio.state_from_ledger(float(s.risk.get("capital", 1_000_000)))
        out = []
        for sym in s.watchlist:
            try:
                out.append(analyse(sym, s, agents=agents, run_reasoning=True,
                                   include_news=False, portfolio_state=state).as_dict())
            except Exception as e:
                out.append({"symbol": sym, "error": f"{type(e).__name__}: {e}"})
        return out

    threading.Thread(target=_run_job, args=(job, work), daemon=True).start()
    return job.as_dict()


@app.get("/api/jobs")
def jobs(limit: int = 20) -> list[dict]:
    return JOBS.recent(limit)


# --- live paper trading ---------------------------------------------------

@app.get("/api/paper")
def paper() -> dict:
    return api.paper_summary()


@app.get("/api/scenario")
def scenario(start: str | None = None, end: str | None = None,
             symbols: str | None = None) -> dict:
    try:
        return api.scenario(start, end, symbols)
    except Exception as e:
        raise HTTPException(502, f"scenario failed: {e}")


@app.get("/api/simulation")
def simulation() -> list[dict]:
    try:
        return api.simulation()
    except Exception as e:
        raise HTTPException(502, f"simulation failed: {e}")


@app.get("/api/paper/equity")
def paper_equity() -> dict:
    try:
        return api.paper_equity()
    except Exception as e:
        raise HTTPException(502, f"equity failed: {e}")


@app.get("/api/paper/positions")
def paper_positions(status: str = "OPEN") -> list[dict]:
    return api.paper_positions(status)


@app.get("/api/paper/replay/{symbol}")
def paper_replay(symbol: str) -> dict:
    try:
        return api.paper_replay(symbol)
    except Exception as e:
        raise HTTPException(502, f"replay failed: {e}")


class ClosePaperBody(BaseModel):
    price: float
    reason: str = "manual"


@app.post("/api/paper/sync")
def paper_sync() -> dict:
    """One live pass over the watchlist. Paper only — no order is placed."""
    return api.paper_sync()


@app.post("/api/paper/close/{position_id}")
def paper_close(position_id: int, body: ClosePaperBody) -> dict:
    try:
        return api.paper_close(position_id, body.price, body.reason)
    except LookupError as e:
        raise HTTPException(404, str(e))


@app.get("/api/jobs/{job_id}")
def job_detail(job_id: str) -> dict:
    j = JOBS.get(job_id)
    if not j:
        raise HTTPException(404, f"no job {job_id}")
    return j.as_dict()


@app.get("/")
def index() -> dict:
    return {
        "service": "aaroh-api",
        "docs": "/docs",
        "health": "/api/health",
        "openapi": "/openapi.json",
    }


app.mount("/", _mcp_starlette)
