import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sentinel.core import benchmark, paper
from sentinel.core.paper import PaperConfig
from sentinel.core.signal import RiskLimits
from sentinel.service import exit_policy


def _df(n=400, drift=0.0004, vol=0.012, seed=3):
    import numpy as np
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(rng.normal(drift, vol, n)))
    high = close * (1 + abs(rng.normal(0, vol / 2, n)))
    low = close * (1 - abs(rng.normal(0, vol / 2, n)))
    idx = pd.date_range(end=pd.Timestamp.today().normalize(), periods=n, freq="D")
    return pd.DataFrame({"open": close, "high": high, "low": low,
                         "close": close, "volume": rng.integers(1e5, 1e6, n).astype(float)},
                        index=idx)


# ---- benchmark -----------------------------------------------------------

def test_benchmark_measures_a_real_series(monkeypatch):
    df = pd.DataFrame({"close": [100.0 + i * 0.05 for i in range(40)]})
    monkeypatch.setattr(benchmark.market_data, "history", lambda *a, **k: [])
    monkeypatch.setattr(benchmark.market_data, "to_frame", lambda *a, **k: df)
    b = benchmark.measure("TEST")
    assert b.available is True and b.bars == 40
    assert b.total_return_pct == round((df["close"].iloc[-1] / 100.0 - 1) * 100, 2)


def test_benchmark_reports_unavailable(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("no data")

    monkeypatch.setattr(benchmark.market_data, "history", boom)
    b = benchmark.measure("NOPE")
    assert b.available is False and "RuntimeError" in b.error


def test_compare_puts_the_strategy_behind():
    rows = [{"available": True, "symbol": "X", "cagr_pct": 9.15},
            {"available": False, "symbol": "Y", "cagr_pct": 99.0}]
    c = benchmark.compare(-0.35, rows)
    assert c["best_benchmark"] == "X"
    assert c["gap_pct_points"] == 9.5


def test_compare_handles_no_strategy():
    assert benchmark.compare(None, [])["gap_pct_points"] is None


# ---- exit policies -------------------------------------------------------

def test_every_policy_runs_and_reports():
    df = _df()
    lim = RiskLimits()
    cfg = PaperConfig()
    for name in exit_policy.POLICIES:
        r = exit_policy.run(df, lim, cfg, name)
        assert "trades" in r and "net" in r
        assert r["policy"] == name


def test_fixed_policy_exits_on_stop():
    df = _df()
    lim = RiskLimits()
    cfg = PaperConfig(horizon=50)
    r = exit_policy.run(df, lim, cfg, "fixed")
    assert r["trades"] >= 0
    assert set(r["reasons"]) <= {"stop", "target", "horizon", "open_at_end"}


def test_breakeven_moves_the_stop_up():
    p = exit_policy.Pos(entry=100.0, qty=10.0, atr=2.0,
                        stop=97.0, target=106.0, peak=100.0)
    bar = pd.Series({"high": 104.0, "low": 103.0, "close": 103.5})
    exit_policy.breakeven(p, bar, PaperConfig())
    assert p.stop == 100.0          # moved to entry once +1R was traded


def test_chandelier_trails_below_the_peak():
    p = exit_policy.Pos(entry=100.0, qty=10.0, atr=2.0,
                        stop=97.0, target=110.0, peak=100.0)
    bar = pd.Series({"high": 112.0, "low": 111.0, "close": 111.5})
    exit_policy.chandelier(p, bar, PaperConfig())
    assert p.stop == 106.0           # 112 - 3*2


def test_time_profit_cuts_a_trade_that_is_not_progressing():
    p = exit_policy.Pos(entry=100.0, qty=10.0, atr=2.0,
                        stop=97.0, target=106.0, peak=100.0, bars=12)
    bar = pd.Series({"high": 100.2, "low": 99.8, "close": 100.0})
    out = exit_policy.time_profit(p, bar, PaperConfig(), wait=10)
    assert out is not None and out[1] == "no_progress"


def test_partial_takes_the_first_rung():
    p = exit_policy.Pos(entry=100.0, qty=10.0, atr=2.0,
                        stop=97.0, target=106.0, peak=100.0)
    bar = pd.Series({"high": 104.0, "low": 103.0, "close": 103.5})
    out = exit_policy.partial(p, bar, PaperConfig())
    assert out is None and p.partial_taken == 1 and p.stop == 100.0


def test_compare_ranks_policies():
    dfs = {"A": _df(seed=1), "B": _df(seed=2)}
    rows = exit_policy.compare(dfs, RiskLimits(), PaperConfig())
    assert len(rows) == len(exit_policy.POLICIES)
    assert rows[0]["net"] >= rows[-1]["net"]
