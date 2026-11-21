"""Participation and flow data — who is actually buying and selling.

The honest situation: NSE's per-symbol delivery quantity and the FII/DII daily
series are not exposed to a plain HTTP client anymore (every path we probed
returns 404 or Access Denied). What *is* reachable is:

* the traded volume series (Yahoo), which carries the participation signal —
  up/down volume split, volume on the move, accumulation vs distribution;
* NSE market-wide turnover, which tells you whether the whole market is
  participating or not;
* news headlines, which tell you *why*.

So this module builds the flow picture from those, and says plainly when a
source is unavailable instead of inventing a number.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

import pandas as pd
from curl_cffi import requests

from .market_data import CACHE_DIR

POSITIVE = ("surge", "rally", "beat", "growth", "upgrade", "record", "profit",
            "expansion", "order wins", "partnership", "buyback", "outperform",
            "strong", "jump", "soar", "gains", "bonus", "dividend", "deal")
NEGATIVE = ("plunge", "slump", "miss", "downgrade", "fraud", "probe", "loss",
            "weak", "fall", "drop", "cut", "sell-off", "underperform", "crash",
            "investigation", "penalty", "default", "layoff", "debt")


# --------------------------------------------------------------------------
# external sources
# --------------------------------------------------------------------------

def market_turnover() -> dict:
    """NSE market-wide participation. This endpoint does work."""
    try:
        r = requests.get("https://www.nseindia.com/api/market-turnover",
                         impersonate="chrome", timeout=25,
                         headers={"Referer": "https://www.nseindia.com/",
                                  "Accept": "application/json"})
        if r.status_code != 200:
            return {"available": False, "reason": f"HTTP {r.status_code}"}
        data = r.json().get("data", [])
        out = {"available": True, "source": "nseindia.com/api/market-turnover",
               "segments": {}}
        for row in data:
            name = row.get("name")
            y = row.get("yesterday") or {}
            t = row.get("today") or {}
            out["segments"][name] = {
                "yesterday_volume": y.get("volume"),
                "yesterday_value": y.get("value"),
                "today_volume": t.get("volume"),
                "today_value": t.get("value"),
            }
        return out
    except Exception as e:
        return {"available": False, "reason": f"{type(e).__name__}: {e}"}


def fii_dii() -> dict:
    """Daily FII/DII net buy-sell. Currently unavailable to a plain client."""
    try:
        r = requests.get("https://www.nseindia.com/api/reports?type=fiidii",
                         impersonate="chrome", timeout=25,
                         headers={"Referer": "https://www.nseindia.com/",
                                  "Accept": "application/json"})
        body = r.json() if r.status_code == 200 else None
        if r.status_code == 200 and isinstance(body, list) and body:
            return {"available": True, "rows": body}
        return {"available": False,
                "reason": f"HTTP {r.status_code}: "
                          f"{(body or {}).get('error', 'no rows') if isinstance(body, dict) else 'no rows'}"}
    except Exception as e:
        return {"available": False, "reason": f"{type(e).__name__}: {e}"}


def assess_safe(profile: dict):
    """Flow verdict from a volume profile alone; None when the data is missing."""
    if not profile or not profile.get("available"):
        return None
    from ..core import flow_score
    return flow_score.assess(profile).verdict


def news_sentiment(items: list[dict]) -> dict:
    """Keyword tone of the headlines we already fetch. -1 bearish .. +1 bullish."""
    titles = [str(it.get("title", "")) for it in (items or [])]
    text = " ".join(titles).lower()
    pos = sum(1 for k in POSITIVE if k in text)
    neg = sum(1 for k in NEGATIVE if k in text)
    denom = pos + neg
    score = round((pos - neg) / denom, 3) if denom else 0.0
    return {"score": score, "positive_hits": pos, "negative_hits": neg,
            "headlines": len(titles),
            "verdict": "bullish" if score > 0.15 else ("bearish" if score < -0.15 else "mixed")}


# --------------------------------------------------------------------------
# participation from the volume series
# --------------------------------------------------------------------------

def volume_profile(df: pd.DataFrame) -> dict:
    """Who is buying and selling, read off the volume.

    NSE delivery quantity is unavailable, so this uses the traded volume
    series: how much traded, on up days or down days, and whether volume
    confirms or contradicts the price.
    """
    if df is None or len(df) < 40:
        return {"available": False, "reason": "not enough bars"}

    close = df["close"].astype(float)
    vol = df["volume"].astype(float)
    ret = close.pct_change(fill_method=None)

    adv20 = float(vol.tail(20).mean())
    adv50 = float(vol.tail(50).mean())
    last_vol = float(vol.iloc[-1])

    up = ret.tail(20) > 0
    up_vol = float(vol.tail(20)[up.fillna(False)].sum())
    total_vol = float(vol.tail(20).sum())
    up_vol_pct = round(up_vol / total_vol * 100, 1) if total_vol else 50.0

    # volume confirms price when it rises on the same days price rises
    vw = pd.DataFrame({"r": ret.tail(20), "v": vol.tail(20)}).dropna()
    corr = float(vw["r"].corr(vw["v"])) if len(vw) > 5 and vw["v"].std() else 0.0

    # accumulation / distribution line over the last 20 bars
    adl = 0.0
    for bar in df.tail(20).itertuples():
        clv = ((float(bar.close) - float(bar.low)) -
               (float(bar.high) - float(bar.close))) / (float(bar.high) - float(bar.low) or 1)
        adl += clv * float(bar.volume)
    adl_slope = 0.0
    if len(df) >= 40:
        half = df.tail(40).iloc[:20]
        adl_prev = 0.0
        for bar in half.itertuples():
            clv = ((float(bar.close) - float(bar.low)) -
                   (float(bar.high) - float(bar.close))) / (float(bar.high) - float(bar.low) or 1)
            adl_prev += clv * float(bar.volume)
        adl_slope = adl - adl_prev

    price_20d = float(close.iloc[-1] / close.iloc[-21] - 1) * 100
    vol_ratio = round(last_vol / adv20, 2) if adv20 else 0.0
    vol_trend = round(adv20 / adv50, 2) if adv50 else 0.0

    return {
        "available": True,
        "source": "yahoo:volume (NSE delivery quantity unavailable)",
        "price_20d_pct": round(price_20d, 2),
        "up_volume_pct": up_vol_pct,
        "vol_ratio": vol_ratio,
        "vol_trend_20_50": vol_trend,
        "adv20": round(adv20, 0),
        "last_volume": round(last_vol, 0),
        "volume_price_corr": round(corr, 3),
        "adl_slope": round(adl_slope, 0),
        "money_flow_20d": round(float((close.tail(20) * vol.tail(20)).sum()), 0),
    }
