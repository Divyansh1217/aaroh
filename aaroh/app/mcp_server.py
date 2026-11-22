"""Expose Aaroh's analysis as Model Context Protocol tools.

One source of truth, three surfaces: the CLI, the HTTP API, and MCP. An MCP
client — Claude Desktop, Cursor, or anything speaking the protocol — can ask
for a thesis, a paper P&L, a flow verdict, a receipt, or a scenario run, and
gets the same numbers the other two produce.

Transports
----------
stdio (local):   ``python -m aaroh.app.mcp_server``
HTTP (remote):   mounted into the FastAPI service at ``/mcp`` by ``app/server.py``,
                 so one deployment serves both REST and MCP.
"""
from __future__ import annotations

import os

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from ..core.config import Settings

# DNS-rebinding protection is on by default in the MCP transport: it rejects any
# request whose Host header is not explicitly allowed. Behind a cloud proxy the
# Host is the service hostname, not localhost, so the allow-list has to name it
# or every request dies with "Invalid Host header".
_ALLOWED_HOSTS = [
    "localhost",
    "localhost:*",
    "127.0.0.1",
    "127.0.0.1:*",
    "sentinel-rl1x.onrender.com",
    "aaroh-rl1x.onrender.com",
]
_ALLOWED_ORIGINS = [
    "http://localhost",
    "http://127.0.0.1",
    "https://web-self-two-18.vercel.app",
]

# Extra hosts, comma separated: AAROH_MCP_HOSTS=example.com,foo.internal
if _extra := os.getenv("AAROH_MCP_HOSTS", "").strip():
    _ALLOWED_HOSTS += [h.strip() for h in _extra.split(",") if h.strip()]
if _extra := os.getenv("AAROH_MCP_ORIGINS", "").strip():
    _ALLOWED_ORIGINS += [o.strip() for o in _extra.split(",") if o.strip()]

app = FastMCP(
    "aaroh",
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=_ALLOWED_HOSTS,
        allowed_origins=_ALLOWED_ORIGINS,
    ),
)


def _settings() -> Settings:
    return Settings.load()


@app.tool()
def aaroh_overview() -> dict:
    """Capital, open positions, exposure, stats, and artefact counts."""
    from ..app import api
    return api.overview()


@app.tool()
def aaroh_model(period: str = "5y") -> dict:
    """Walk-forward evaluation of the Random Forest prediction model.

    Returns rank IC, accuracy against the base rate, and the per-symbol split.
    IC near zero means no usable signal — the tool reports that, not a verdict.
    """
    from ..app import api
    return api.model_report(period=period)


@app.tool()
def aaroh_watchlist() -> list[dict]:
    """Every watchlist name: direction, composite, regime, data quality."""
    from ..app import api
    return api.watchlist_scan()


@app.tool()
def aaroh_analyze(symbol: str, reason: bool = False) -> dict:
    """Full analysis for one symbol — thesis, indicators, regime, receipt.

    ``reason`` would run the LLM loop; the deterministic read is fast and free,
    so it is what this tool returns.
    """
    from ..app import api
    return api.symbol_detail(symbol)


@app.tool()
def aaroh_flows(symbol: str) -> dict:
    """Who is buying and selling: volume participation and flow verdict."""
    from ..app import api
    from ..core import flow_score
    from ..endpoints import flows as fe
    from ..endpoints import market_data
    df = api._symbol_df(symbol)
    return flow_score.assess(
        fe.volume_profile(df),
        fe.news_sentiment(market_data.news(symbol)[:8]),
        fe.market_turnover(),
    ).as_dict()


@app.tool()
def aaroh_paper() -> dict:
    """Live paper-trading summary. No real order is ever placed."""
    from ..app import api
    return api.paper_summary()


@app.tool()
def aaroh_positions() -> list[dict]:
    """Open paper positions with entry, stop, target and last price."""
    from ..app import api
    return api.paper_positions()


@app.tool()
def aaroh_receipt(symbol: str) -> dict:
    """Order summary / transaction receipt for the current decision."""
    from ..app import api
    return api.symbol_receipt(symbol)


@app.tool()
def aaroh_fundamentals(symbol: str) -> dict:
    """Fundamental score: growth, profitability, leverage, ownership."""
    from ..core import fundamental
    from ..endpoints import fundamentals as F
    return fundamental.score(F.fetch(symbol)).as_dict()


@app.tool()
def aaroh_quality(symbol: str) -> dict:
    """Data-integrity report: gaps, zero-volume bars, stale or unusable series."""
    from ..app import api
    return api.symbol_quality(symbol)


@app.tool()
def aaroh_decisions(limit: int = 20) -> list[dict]:
    """Recent decisions from the ledger, newest first."""
    from ..app import api
    return api.decisions()[:limit]


@app.tool()
def aaroh_benchmark() -> list[dict]:
    """Buy-and-hold the index — the comparison that decides everything."""
    from ..app import api
    return api.benchmark()


@app.tool()
def aaroh_costs(notional: float = 100_000.0) -> dict:
    """Itemised Indian equity cost for a round trip of this size."""
    from ..core import execution
    c = execution.DEFAULT
    buy, sell = c.buy(notional), c.sell(notional)
    return {
        "notional": notional,
        "buy_total": buy["total"], "buy_pct": buy["pct"],
        "sell_total": sell["total"], "sell_pct": sell["pct"],
        "round_trip_rupees": round(buy["total"] + sell["total"], 2),
        "round_trip_pct": round(c.round_trip_pct(), 4),
        "components": ["stt", "exchange", "sebi", "gst", "stamp", "slippage"],
    }


@app.tool()
def aaroh_scenario(start: str = "2024-01-01", end: str = "2024-12-31") -> dict:
    """Point-in-time portfolio simulation over a historical window.

    Decides at the close on data available that day, fills at the next open,
    charges real costs. This is a backtest, and it is labelled as one.
    """
    from ..app import api
    return api.scenario(start, end)


@app.tool()
def aaroh_skip_analysis() -> list[dict]:
    """What each refusal rule would have skipped, and what it would have saved."""
    from ..service import skip_analysis as sa
    out = sa.analyse()
    return out if isinstance(out, list) else [out]


@app.tool()
def aaroh_diagnose(symbol: str) -> dict:
    """Why this name wins or loses: thesis, flows, regime and data quality."""
    from ..app import api
    d = api.symbol_detail(symbol)
    return {
        "symbol": d.get("symbol"),
        "thesis": d.get("thesis"),
        "flows": d.get("flows"),
        "regime": d.get("regime"),
        "quality": d.get("quality"),
    }


def http_app():
    """Starlette app speaking MCP over Streamable HTTP, for mounting."""
    return app.streamable_http_app()


def build_server():
    return app


TOOL_NAMES = [
    "aaroh_overview", "aaroh_watchlist", "aaroh_analyze", "aaroh_flows",
    "aaroh_paper", "aaroh_positions", "aaroh_receipt", "aaroh_fundamentals",
    "aaroh_quality", "aaroh_decisions", "aaroh_benchmark", "aaroh_costs",
    "aaroh_scenario", "aaroh_skip_analysis", "aaroh_diagnose",
]


def main() -> None:
    """stdio by default; ``--http`` serves MCP over Streamable HTTP."""
    import argparse

    import uvicorn
    from starlette.applications import Starlette
    from starlette.routing import Mount

    ap = argparse.ArgumentParser()
    ap.add_argument("--http", action="store_true")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8766")))
    args = ap.parse_args()

    if not args.http:
        app.run()
        return

    root = Starlette(routes=[Mount("/mcp", app=http_app())])
    uvicorn.run(root, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
