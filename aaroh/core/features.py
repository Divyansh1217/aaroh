"""Feature engineering for the prediction model.

Eighteen features, all computable from a daily OHLCV frame — price action,
trend, momentum, volatility, volume participation and the regime reading.
Nothing here looks ahead: every value at bar *t* uses only bars up to *t*.

The target is the sign of the forward ``HORIZON``-day return, which is the
question the model is actually asked. The honest result is reported by
``ml_model.evaluate`` — a model that does not beat a naive baseline says so.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import indicators as ind

HORIZON = 20          # trading days ahead the model is asked to call
MIN_BARS = 260        # need at least this much history before the first feature row

FEATURE_NAMES = [
    "rsi14", "adx", "atr_pct", "bb_width", "ann_vol", "vol_ratio",
    "ret_20d", "ret_60d", "dist_sma20", "dist_sma50", "dist_sma200",
    "sma20_slope", "sma50_slope", "trend_strength", "drawdown_250",
    "flow_score", "turnover_ratio", "macd_hist",
]


def build_frame(df: pd.DataFrame) -> pd.DataFrame:
    """One row per bar, 18 features plus the forward-return target."""
    df = df.copy()
    c = df["close"].astype(float)
    h = df["high"].astype(float)
    l = df["low"].astype(float)
    v = df["volume"].astype(float)

    sma20 = ind.sma(c, 20)
    sma50 = ind.sma(c, 50)
    sma200 = ind.sma(c, 200)
    bb_mid, bb_up, bb_lo = ind.bollinger(c, 20, 2.0)
    atr = ind.atr(df, 14)
    adx, plus_di, minus_di = ind.adx(df, 14)
    macd_line, macd_sig, macd_hist = ind.macd(c)

    # Volume participation: today's volume against its own 20-day norm.
    vol_ratio = v / v.rolling(20, min_periods=20).mean()
    # Turnover against a slower norm — a rupee-participation reading.
    turnover = (v * c) / (v * c).rolling(60, min_periods=60).mean()

    # Flow: do up-days carry more volume than down-days?
    up = c.diff() > 0
    down = c.diff() < 0
    up_vol = v.where(up, 0.0).rolling(20, min_periods=20).mean()
    down_vol = v.where(down, 0.0).rolling(20, min_periods=20).mean()
    flow = (up_vol - down_vol) / (up_vol + down_vol)

    # Trend alignment, the same reading the regime gate uses: how many of the
    # price > sma20 > sma50 > sma200 comparisons hold.
    trend = ((c > sma20).astype(float) + (sma20 > sma50).astype(float)
             + (sma50 > sma200).astype(float)) / 3.0
    trend[sma20.isna() | sma50.isna() | sma200.isna()] = np.nan

    peak = c.rolling(250, min_periods=60).max()
    drawdown = c / peak - 1.0

    out = pd.DataFrame({
        "rsi14": ind.rsi(c, 14),
        "adx": adx,
        "atr_pct": atr / c * 100.0,
        "bb_width": ind.bollinger_bandwidth(c, 20, 2.0),
        "ann_vol": c.pct_change(fill_method=None).rolling(60, min_periods=60).std() * np.sqrt(252) * 100,
        "vol_ratio": vol_ratio,
        "ret_20d": c.pct_change(20, fill_method=None),
        "ret_60d": c.pct_change(60, fill_method=None),
        "dist_sma20": c / sma20 - 1.0,
        "dist_sma50": c / sma50 - 1.0,
        "dist_sma200": c / sma200 - 1.0,
        "sma20_slope": sma20.pct_change(5, fill_method=None),
        "sma50_slope": sma50.pct_change(5, fill_method=None),
        "trend_strength": trend,
        "drawdown_250": drawdown,
        "flow_score": flow,
        "turnover_ratio": turnover,
        "macd_hist": macd_hist,
    })

    out["fwd_ret"] = c.shift(-HORIZON) / c - 1.0
    out["target"] = (out["fwd_ret"] > 0).astype(int)
    return out


def feature_matrix(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.Series]:
    """Features and labels, with the uncomputable warm-up rows dropped."""
    f = build_frame(df)
    f = f.iloc[MIN_BARS:]
    f = f.replace([np.inf, -np.inf], np.nan).dropna(subset=FEATURE_NAMES)
    return f[FEATURE_NAMES], f["target"]
