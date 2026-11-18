"""Expose sentinel's analysis as Model Context Protocol tools.

Same idea as the sibling ``okk/mcp`` project, but over sentinel's data: an MCP
client (Claude Desktop, or anything speaking MCP) can ask for a thesis, a
paper P&L, a flow verdict or a receipt, and get the same numbers the CLI and
the HTTP API produce — one source of truth, three surfaces.

Run: ``python -m sentinel.app.mcp_server``   (stdio transport)
"""
from __future__ import annotations

from mcp.server.fastmcp import FastMCP

from ..core import paper, signal
from ..core.config import Settings
from ..endpoints import market_data

app = FastMCP("sentinel")


def _settings() -> Settings:
    return Settings.load()


@app.tool()
def sentinel_overview() -> dict:
    """Capital, open positions, exposure, realised stats, artefact counts."""
    from ..app import api
    return api.overview()


@app.tool()
def sentinel_watchlist() -> list[dict]:
    """Every watchlist name: direction, composite, regime, data quality."""
    from ..app import api
    return api.watchlist_scan()


@app.tool()
def sentinel_analyze(symbol: str, reason: bool = False) -> dict:
    """Full analysis for one symbol — thesis, quality gate, regime, receipt."""
    from ..app import api
    return api.symbol_detail(symbol)


@app.tool()
def sentinel_flows(symbol: str) -> dict:
    """Who is buying and selling: volume participation and flow verdict."""
    from ..app import api
    from ..core import flow_score
    from ..endpoints import flows as fe
    df = api._symbol_df(symbol)
    return flow_score.assess(
        fe.volume_profile(df),
        fe.news_sentiment(market_data.news(symbol)[:8]),
        fe.market_turnover(),
    ).as_dict()


@app.tool()
def sentinel_paper() -> dict:
    """Live paper-trading position and P&L. No order is ever placed."""
    from ..app import api
    return api.paper_summary()


@app.tool()
def sentinel_receipt(symbol: str) -> dict:
    """Order summary / transaction receipt for the current decision."""
    from ..app import api
    return api.symbol_receipt(symbol)


@app.tool()
def sentinel_fundamentals(symbol: str) -> dict:
    """Fundamental selection score: growth, profitability, leverage, ownership."""
    from ..core import fundamental
    from ..endpoints import fundamentals as F
    return fundamental.score(F.fetch(symbol)).as_dict()


@app.tool()
def sentinel_diagnose(symbol: str) -> dict:
    """Why this name wins or loses: IC, score composition, trade shape."""
    from ..app import api
    return api.symbol_detail(symbol).get("flows")


def build_server():
    return app


TOOL_NAMES = [
    "sentinel_overview", "sentinel_watchlist", "sentinel_analyze",
    "sentinel_flows", "sentinel_paper", "sentinel_receipt",
    "sentinel_fundamentals", "sentinel_diagnose",
]


def main() -> None:
    app.run()


if __name__ == "__main__":
    main()
