"""Market data for Sentinel.

- OHLCV: Yahoo Finance chart API via ``curl_cffi`` (browser TLS impersonation;
  plain requests get HTTP 429). Cached on disk for a few minutes.
- Quote meta: exchange/name/52-week range/volume from the same chart payload.
- News: Google News RSS (free, no key).
- Key statistics: Yahoo ``quoteSummary`` — currently blocked (401 invalid
  crumb) from this network, so ``key_stats`` returns ``{}`` and the reasoning
  layer treats fundamentals as unavailable rather than inventing numbers.

Rows are returned oldest -> newest.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

from curl_cffi import requests as cr

from ..core.config import DATA_DIR

CACHE_DIR = DATA_DIR / "cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)

_CACHE_TTL_SECONDS = 300

_META_KEYS = [
    "longName",
    "shortName",
    "currency",
    "exchangeName",
    "regularMarketPrice",
    "fiftyTwoWeekHigh",
    "fiftyTwoWeekLow",
    "regularMarketVolume",
    "averageDailyVolume3Month",
    "marketCap",
    "trailingPE",
]


class DataUnavailable(RuntimeError):
    """Raised when a symbol has no usable data."""


def _fetch_chart(symbol: str, *, period: str, interval: str) -> dict:
    r = cr.get(
        f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}",
        params={"range": period, "interval": interval, "events": "div,splits"},
        impersonate="chrome",
        timeout=30,
    )
    r.raise_for_status()
    return r.json()


def history(
    symbol: str,
    *,
    period: str = "1y",
    interval: str = "1d",
    use_cache: bool = True,
) -> list[dict]:
    """OHLCV rows oldest -> newest with null rows dropped."""
    key = (
        CACHE_DIR
        / f"{symbol.replace('^', '_').replace('/', '_')}_{period}_{interval}.json"
    )
    raw = None
    if use_cache and key.exists():
        age = (dt.datetime.now() - dt.datetime.fromtimestamp(key.stat().st_mtime)).total_seconds()
        if age < _CACHE_TTL_SECONDS:
            raw = json.loads(key.read_text(encoding="utf-8"))
    if raw is None:
        raw = _fetch_chart(symbol, period=period, interval=interval)
        key.write_text(json.dumps(raw), encoding="utf-8")

    result = raw.get("chart", {}).get("result")
    if not result:
        raise DataUnavailable(f"no data for {symbol}: {raw.get('chart', {}).get('error')}")
    res = result[0]
    ts = res.get("timestamp") or []
    quote = (res.get("indicators", {}).get("quote") or [{}])[0]
    adj = (res.get("indicators", {}).get("adjclose") or [{}])[0].get("adjclose") or quote.get(
        "close"
    )
    n = len(ts)

    def col(name, fallback=None):
        values = quote.get(name)
        return values if values is not None and len(values) == n else [fallback] * n

    rows = []
    for i, t in enumerate(ts):
        close = col("close")[i]
        if close is None:
            continue
        rows.append(
            {
                "date": dt.datetime.fromtimestamp(t, dt.UTC).date().isoformat(),
                "open": col("open")[i],
                "high": col("high")[i],
                "low": col("low")[i],
                "close": close,
                "volume": col("volume", 0)[i] or 0,
                "adj_close": adj[i] if adj and adj[i] is not None else close,
            }
        )
    if len(rows) < 30:
        raise DataUnavailable(f"only {len(rows)} rows for {symbol}; need at least 30")
    return rows


def to_frame(rows: list[dict]):
    """Rows -> pandas DataFrame indexed by date."""
    import pandas as pd

    df = pd.DataFrame(rows)
    df["date"] = pd.to_datetime(df["date"])
    return df.set_index("date").sort_index()


def quote_meta(symbol: str) -> dict:
    """Name, exchange, 52-week range, volume from the chart payload."""
    key = CACHE_DIR / f"{symbol.replace('^', '_').replace('/', '_')}_1d_1d.json"
    raw = None
    if key.exists():
        age = (dt.datetime.now() - dt.datetime.fromtimestamp(key.stat().st_mtime)).total_seconds()
        if age < _CACHE_TTL_SECONDS:
            raw = json.loads(key.read_text(encoding="utf-8"))
    if raw is None:
        raw = _fetch_chart(symbol, period="1d", interval="1d")
        key.write_text(json.dumps(raw), encoding="utf-8")
    result = raw.get("chart", {}).get("result")
    if not result:
        raise DataUnavailable(f"no meta for {symbol}")
    meta = result[0].get("meta", {}) or {}
    return {k: meta.get(k) for k in _META_KEYS if meta.get(k) is not None}


def key_stats(symbol: str) -> dict:
    """Yahoo quoteSummary key statistics.

    Returns ``{}`` when the endpoint refuses (it currently demands a valid
    crumb). Never fabricates numbers.
    """
    try:
        r = cr.get(
            f"https://query2.finance.yahoo.com/v10/finance/quoteSummary/{symbol}",
            params={"modules": "summaryDetail,defaultKeyStatistics,price,financialData"},
            impersonate="chrome",
            timeout=30,
        )
        if r.status_code != 200:
            return {}
        data = r.json().get("finance", {}).get("result")
        if not data:
            return {}
        out: dict = {}
        for module in data:
            if isinstance(module, dict):
                out.update({k: v for k, v in module.items() if not isinstance(v, (dict, list))})
        return out
    except Exception:
        return {}


_ITEM_RE = re.compile(r"<item>(.*?)</item>", re.S)
_TAG_RE = re.compile(r"<(?P<tag>title|link|pubDate|source)[^>]*>(?P<val>.*?)</(?P=tag)>", re.S)


def news(symbol: str, query: str | None = None, max_items: int = 8) -> list[dict]:
    """Recent headlines from Google News RSS. Free, no key, no crumb."""
    q = query or f"{symbol} stock"
    try:
        r = cr.get(
            "https://news.google.com/rss/search",
            params={"q": q, "hl": "en-IN", "gl": "IN", "ceid": "IN:en"},
            impersonate="chrome",
            timeout=30,
        )
        if r.status_code != 200:
            return []
    except Exception:
        return []

    items = []
    for block in _ITEM_RE.findall(r.text)[:max_items]:
        tags = {m.group("tag"): re.sub(r"<[^>]+>", "", m.group("val")).strip() for m in _TAG_RE.finditer(block)}
        source = tags.get("source", "")
        if isinstance(source, str) and source.startswith("http"):
            source = source.split("//")[-1].split("/")[0]
        title = tags.get("title", "")
        if not title or title.lower() == "google news":
            continue
        items.append(
            {
                "title": title,
                "link": tags.get("link", ""),
                "published": tags.get("pubDate", ""),
                "source": source,
            }
        )
    return items
