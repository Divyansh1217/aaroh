"""Technical indicators, pure pandas/numpy (no external ta-lib)."""
from __future__ import annotations

import numpy as np
import pandas as pd


def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n, min_periods=n).mean()


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False, min_periods=n).mean()


def rsi(s: pd.Series, n: int = 14) -> pd.Series:
    d = s.diff()
    up = d.clip(lower=0.0)
    down = -d.clip(upper=0.0)
    roll_up = up.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    roll_down = down.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    rs = roll_up / roll_down.replace(0, np.nan)
    out = 100 - (100 / (1 + rs))
    # Wilder's convention: no down moves means RSI 100; a perfectly flat
    # series means 50, not NaN.
    out = out.mask((roll_down == 0) & (roll_up > 0), 100.0)
    out = out.mask((roll_down == 0) & (roll_up == 0), 50.0)
    return out


def macd(s: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9):
    line = ema(s, fast) - ema(s, slow)
    sig = ema(line.dropna(), signal).reindex(line.index)
    return line, sig, line - sig


def true_range(df: pd.DataFrame) -> pd.Series:
    h, l, c = df["high"], df["low"], df["close"]
    prev_c = c.shift(1)
    return pd.concat([h - l, (h - prev_c).abs(), (l - prev_c).abs()], axis=1).max(axis=1)


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    return true_range(df).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def bollinger(s: pd.Series, n: int = 20, k: float = 2.0):
    mid = sma(s, n)
    sd = s.rolling(n, min_periods=n).std()
    return mid, mid + k * sd, mid - k * sd


def bollinger_bandwidth(s: pd.Series, n: int = 20, k: float = 2.0) -> pd.Series:
    """(upper - lower) / mid. Contracts before breakouts, expands in trends."""
    mid, up, lo = bollinger(s, n, k)
    return (up - lo) / mid


def adx(df: pd.DataFrame, n: int = 14):
    """Average Directional Index with the +DI / -DI pair.

    ADX measures how *strong* a trend is, independently of its direction —
    which is the one thing a moving-average crossover cannot tell you. A
    crossover in a low-ADX market is noise; the same crossover above 25 is a
    trend. Returns (adx, plus_di, minus_di).
    """
    h, l, c = df["high"], df["low"], df["close"]
    up_move = h.diff()
    down_move = -l.diff()
    plus_dm = up_move.where((up_move > down_move) & (up_move > 0), 0.0)
    minus_dm = down_move.where((down_move > up_move) & (down_move > 0), 0.0)
    a = atr(df, n)
    plus_di = 100 * plus_dm.ewm(alpha=1 / n, adjust=False, min_periods=n).mean() / a
    minus_di = 100 * minus_dm.ewm(alpha=1 / n, adjust=False, min_periods=n).mean() / a
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    return dx.ewm(alpha=1 / n, adjust=False, min_periods=n).mean(), plus_di, minus_di


def max_drawdown(s: pd.Series) -> float:
    peak = s.cummax()
    return float(((s - peak) / peak).min())


def annualized_vol(s: pd.Series) -> float:
    ret = s.pct_change().dropna()
    return float(ret.std() * np.sqrt(252))
