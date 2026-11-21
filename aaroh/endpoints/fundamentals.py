"""Fundamental and ownership data from Screener.in.

This is the input the price-only score is missing. Price is the *when*;
this is the *what*.

Screener's HTML company page is reachable without a login and carries the
annual and quarterly P&L, compounded growth, ROE, the balance sheet, and the
shareholding split — including the FII/DII holding trend, which is the closest
free proxy for institutional flow (NSE's own FII/DII series is not exposed).

Everything is cached to ``data/cache/fundamentals_<SYMBOL>.json``.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pandas as pd
from curl_cffi import requests

from .market_data import CACHE_DIR

BASE = "https://www.screener.in/company/{symbol}/"


def _num(v) -> float | None:
    if v is None:
        return None
    s = str(v).replace(",", "").replace("%", "").replace("+", "").strip()
    if s in ("", "-", "nan", "None", "x,xxx"):
        return None
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    return float(m.group()) if m else None


def _tables(symbol: str) -> list[pd.DataFrame]:
    url = BASE.format(symbol=symbol)
    r = requests.get(url, impersonate="chrome", timeout=40, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml",
    })
    r.raise_for_status()
    from io import StringIO
    return pd.read_html(StringIO(r.text))


def _find(tables, *needles) -> pd.DataFrame | None:
    for t in tables:
        col = t.columns[0].__str__() if len(t.columns) else ""
        head = " ".join(str(x) for x in t.iloc[:, 0].tolist()[:40])
        if any(n.lower() in head.lower() for n in needles):
            return t
    return None


def _row(table: pd.DataFrame, *needles) -> list:
    """First column value of the row whose label matches any needle."""
    for _, r in table.iterrows():
        label = str(r.iloc[0]).lower()
        if any(n.lower() in label for n in needles):
            return r.tolist()
    return []


def _last_numeric(row: list, prefer_last=True) -> float | None:
    vals = [v for v in row[1:] if _num(v) is not None]
    return _num(vals[-1] if prefer_last else vals[0]) if vals else None


def _ratio_table(tables, title: str) -> dict:
    for t in tables:
        if title.lower() in " ".join(str(c) for c in t.columns).lower():
            out = {}
            for _, r in t.iterrows():
                label = str(r.iloc[0]).strip().rstrip(":")
                val = _num(r.iloc[1])
                if val is not None:
                    out[label] = val
            return out
    return {}


def history(symbol: str, use_cache: bool = True) -> dict:
    """Point-in-time fundamental history.

    Only a figure that was *public* by the decision date may be used, so each
    annual row is stamped with the date it became usable (FY end + ~60 days,
    when the annual results are filed). Using the 2026 numbers to trade in 2020
    is the look-ahead bug this prevents.
    """
    symbol = symbol.upper().replace(".NS", "").replace(".BO", "")
    cache_path = CACHE_DIR / f"fundamental_history_{symbol}.json"
    if use_cache and cache_path.exists():
        age_h = (pd.Timestamp.now() - pd.Timestamp(cache_path.stat().st_mtime, unit="s")).total_seconds() / 3600
        if age_h < 24:
            return json.loads(cache_path.read_text(encoding="utf-8"))

    try:
        tables = _tables(symbol)
    except Exception as e:
        return {"symbol": symbol, "available": False,
                "reason": f"{type(e).__name__}: {e}"}

    # annual P&L = the table with a TTM column
    pl = None
    for t in tables:
        cols = [str(c) for c in t.columns]
        if "TTM" in cols and any("Sales" in str(x) for x in t.iloc[:, 0].tolist()[:40]):
            pl = t
            break
    bs = _find(tables, "Borrowings", "Reserves")
    if bs is not None and pl is not None:
        # prefer the balance sheet table that also has annual columns
        pass

    out = {"symbol": symbol, "available": True, "source": "screener.in",
           "fetched": pd.Timestamp.now().isoformat(timespec="seconds"),
           "annual": []}
    if pl is None:
        out["available"] = False
        out["reason"] = "no annual table"
        return out

    cols = [str(c) for c in pl.columns[1:]]
    rows = {str(r.iloc[0]).strip(): r.tolist() for _, r in pl.iterrows()}
    borrow = reserve = {}
    if bs is not None:
        bcols = [str(c) for c in bs.columns[1:]]
        for _, r in bs.iterrows():
            lbl = str(r.iloc[0]).strip()
            if lbl.startswith("Borrowings"):
                borrow = {c: _num(v) for c, v in zip(bcols, r.tolist()[1:])}
            elif lbl.startswith("Reserves"):
                reserve = {c: _num(v) for c, v in zip(bcols, r.tolist()[1:])}

    def pick(label, *needles):
        for k, v in rows.items():
            if any(n.lower() in k.lower() for n in needles):
                return dict(zip(cols, v[1:]))
        return {}

    sales = pick("Sales", "Sales")
    sgrowth = pick("growth", "growth", "YoY Sales growth")
    profit = pick("profit", "Net Profit")
    eps = pick("EPS", "EPS")
    op = pick("Operating Profit", "Operating Profit")

    for i, col in enumerate(cols):
        if col == "TTM":
            continue
        yr = None
        for part in col.split():
            if part.isdigit():
                yr = int(part)
        if yr is None:
            continue
        rec = {
            "fy": col,
            "usable_from": f"{yr}-06-01",     # annual results filed ~May
            "sales": _num(sales.get(col)),
            "sales_growth": _num(sgrowth.get(col)),
            "net_profit": _num(profit.get(col)),
            "eps": _num(eps.get(col)),
            "operating_profit": _num(op.get(col)),
            "borrowings": borrow.get(col),
            "reserves": reserve.get(col),
        }
        if rec["sales"] is not None:
            out["annual"].append(rec)

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    if out.get("available"):
        cache_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out


def fetch(symbol: str, use_cache: bool = True) -> dict:
    symbol = symbol.upper().replace(".NS", "").replace(".BO", "")
    cache_path = CACHE_DIR / f"fundamentals_{symbol}.json"
    if use_cache and cache_path.exists():
        age_h = (pd.Timestamp.now() - pd.Timestamp(cache_path.stat().st_mtime, unit="s")).total_seconds() / 3600
        if age_h < 24:
            return json.loads(cache_path.read_text(encoding="utf-8"))

    try:
        tables = _tables(symbol)
    except Exception as e:
        return {"symbol": symbol, "available": False,
                "reason": f"{type(e).__name__}: {e}"}

    pl = _find(tables, "Sales", "Net Profit")
    ratios_sales = _ratio_table(tables, "Compounded Sales Growth")
    ratios_profit = _ratio_table(tables, "Compounded Profit Growth")
    ratios_roe = _ratio_table(tables, "Return on Equity")
    ratios_price = _ratio_table(tables, "Stock Price CAGR")
    bs = _find(tables, "Borrowings", "Reserves")
    sh = _find(tables, "Promoters", "FIIs", "DIIs")

    out = {"symbol": symbol, "available": True, "source": "screener.in",
           "fetched": pd.Timestamp.now().isoformat(timespec="seconds")}

    if pl is not None:
        row = _row(pl, "Sales", "Net Profit", "EPS")
        out["sales_ttm"] = _last_numeric(_row(pl, "Sales")) if _row(pl, "Sales") else None
        out["net_profit_ttm"] = _last_numeric(_row(pl, "Net Profit"))
        out["eps_ttm"] = _last_numeric(_row(pl, "EPS"))
        out["operating_margin"] = _last_numeric(_row(pl, "Operating Profit"))
        out["sales_growth_latest"] = _last_numeric(_row(pl, "YoY Sales growth"))
        cols = [str(c) for c in pl.columns[1:]]
        out["periods"] = cols[:6]

    out["sales_growth"] = ratios_sales
    out["profit_growth"] = ratios_profit
    out["roe"] = ratios_roe
    out["price_cagr"] = ratios_price

    if bs is not None:
        out["borrowings"] = _last_numeric(_row(bs, "Borrowings"))
        out["reserves"] = _last_numeric(_row(bs, "Reserves"))
        out["equity_capital"] = _last_numeric(_row(bs, "Equity Capital"))
        de = None
        eq = out.get("reserves") or 0
        if out.get("borrowings") is not None and eq:
            de = round(out["borrowings"] / eq, 2)
        out["debt_to_reserves"] = de

    if sh is not None:
        def series(needle):
            r = _row(sh, needle)
            vals = [_num(v) for v in r[1:]]
            return [v for v in vals if v is not None]
        out["fii_pct"] = series("FIIs")
        out["dii_pct"] = series("DIIs")
        out["promoter_pct"] = series("Promoters")
        if len(out["fii_pct"]) >= 2:
            out["fii_trend"] = round(out["fii_pct"][-1] - out["fii_pct"][-2], 2)
        if len(out["dii_pct"]) >= 2:
            out["dii_trend"] = round(out["dii_pct"][-1] - out["dii_pct"][-2], 2)

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out
