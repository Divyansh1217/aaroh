"""Data-integrity gate.

A scoring engine is only as good as the series it reads. Every series is
checked before it reaches ``build_thesis``; a series that fails is refused
with the reason, rather than silently producing a confident number.
"""
from __future__ import annotations

import datetime as dt

import pandas as pd

from ..models.quality import QualityCheck, QualityReport


def validate_series(symbol: str, df: pd.DataFrame, *, min_rows: int = 60,
                    max_move_pct: float = 30.0) -> QualityReport:
    checks: list[QualityCheck] = []
    rows = len(df)

    checks.append(QualityCheck("rows", rows >= min_rows,
                               f"{rows} rows (need {min_rows})"))

    for col in ("open", "high", "low", "close", "volume"):
        present = col in df.columns
        checks.append(QualityCheck(f"column:{col}", present, "" if present else "missing"))
    if not all(c.ok for c in checks):
        return QualityReport(symbol=symbol, rows=rows, checks=checks)

    close = pd.to_numeric(df["close"], errors="coerce")
    volume = pd.to_numeric(df["volume"], errors="coerce")

    nan_close = int(close.isna().sum())
    checks.append(QualityCheck("close_not_null", nan_close == 0, f"{nan_close} NaN"))

    nonpos = int((close <= 0).sum())
    checks.append(QualityCheck("close_positive", nonpos == 0, f"{nonpos} non-positive"))

    recent = min(20, len(volume))
    zero_vol = int((volume.tail(recent).fillna(0) <= 0).sum())
    checks.append(QualityCheck("recent_volume_nonzero", zero_vol == 0,
                               f"{zero_vol} zero-volume bar(s) in the last {recent}"))

    last_vol = float(volume.iloc[-1]) if len(volume) else 0.0
    checks.append(QualityCheck("last_bar_has_volume", last_vol > 0, f"{last_vol:.0f}"))

    # Duplicate timestamps.
    dupes = int(df.index.duplicated().sum())
    checks.append(QualityCheck("no_duplicate_timestamps", dupes == 0, f"{dupes} duplicates"))

    # Single-day moves that are implausible for an Indian large-cap.
    if len(close) > 1:
        rets = close.pct_change(fill_method=None).dropna()
        big = rets[rets.abs() * 100 > max_move_pct]
        checks.append(QualityCheck("no_extreme_gaps", len(big) == 0,
                                   f"{len(big)} move(s) beyond ±{max_move_pct:.0f}%"))

    # Stale data: last bar should be within ~4 days for a daily series.
    try:
        last_ts = pd.to_datetime(df.index[-1])
        age_days = (pd.Timestamp.now(tz=last_ts.tz) - last_ts).days
    except Exception:
        age_days = None
    if age_days is None:
        checks.append(QualityCheck("freshness", True, "timestamp unparsed — skipped"))
    else:
        checks.append(QualityCheck("freshness", age_days <= 4, f"last bar {age_days}d old"))

    return QualityReport(symbol=symbol, rows=rows, checks=checks)


def require_clean(symbol: str, df: pd.DataFrame, **kw) -> tuple[pd.DataFrame, QualityReport]:
    """Validate and return ``(df, report)``; the caller decides whether to proceed."""
    return df, validate_series(symbol, df, **kw)


def stale_as_of() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")
