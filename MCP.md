# Aaroh as an MCP server

Aaroh speaks **Model Context Protocol**, so any MCP client — Claude Desktop,
Cursor, Windsurf, or your own code — can drive the same analysis the CLI and
the HTTP API expose. One source of truth, three surfaces.

```
python -m aaroh.app.mcp_server            # stdio, for a local client
python -m aaroh.app.mcp_server --http     # Streamable HTTP on :8766/mcp
```

The deployed FastAPI service also mounts MCP at **`/mcp`**, so the hosted API
and the hosted MCP endpoint are the same process and the same data.

---

## Remote client configuration

Point the client at `https://sentinel-rl1x.onrender.com/mcp`.

**Claude Desktop** — `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "aaroh": {
      "url": "https://sentinel-rl1x.onrender.com/mcp",
      "transport": "streamableHttp"
    }
  }
}
```

**Cursor / Windsurf / any MCP client** — `.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "aaroh": {
      "type": "streamable-http",
      "url": "https://sentinel-rl1x.onrender.com/mcp"
    }
  }
}
```

**Local stdio** (same machine, no network):

```json
{
  "mcpServers": {
    "aaroh": {
      "command": "python",
      "args": ["-m", "aaroh.app.mcp_server"],
      "cwd": "C:/Users/divya/OneDrive/Desktop/okk/sentinel"
    }
  }
}
```

---

## Tools

| tool | what it returns |
|---|---|
| `aaroh_overview` | capital, open positions, exposure, artefact counts |
| `aaroh_watchlist` | every watchlist name: direction, composite, regime |
| `aaroh_analyze(symbol)` | thesis, indicators, regime, receipt |
| `aaroh_flows(symbol)` | volume participation and flow verdict |
| `aaroh_paper` | paper-trading summary — no real order is ever placed |
| `aaroh_positions` | open paper positions |
| `aaroh_receipt(symbol)` | order summary / transaction receipt |
| `aaroh_fundamentals(symbol)` | growth, profitability, leverage, ownership |
| `aaroh_quality(symbol)` | data-integrity report |
| `aaroh_decisions(limit)` | recent decisions from the ledger |
| `aaroh_benchmark` | buy-and-hold the index, and its risk-adjusted metrics |
| `aaroh_costs(notional)` | itemised Indian equity round-trip cost |
| `aaroh_scenario(start, end)` | point-in-time portfolio simulation |
| `aaroh_skip_analysis` | what each refusal rule skipped, and what it saved |
| `aaroh_diagnose(symbol)` | why a name wins or loses |

---

## Two things to know before sharing it

1. **It is read-only and paper-only.** Nothing places an order. `aaroh_paper`
   marks positions to market, which writes to the paper ledger, but that is
   simulation state, not a trade.

2. **`aaroh_scenario` is expensive on first use** — it walks a portfolio through
   every trading day of the window. Results are cached in the database for a
   week, so the first request after a deploy can take a couple of minutes and
   every later one is instant. Nothing here is a real-time feed.

3. **The endpoint is unauthenticated.** Anyone with the URL can read the
   analysis and run scenarios. The free Render tier sleeps after 15 minutes
   idle, so the first request can also take about a minute to wake. If you want
   it private, put a token in front of it — say the word and I'll add that.
