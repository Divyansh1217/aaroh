import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from aaroh.core import execution, sizing
from aaroh.core.paper import PaperConfig
from aaroh.core.signal import RiskLimits


def _uptrend(n=500, step=0.5):
    idx = pd.date_range(end=pd.Timestamp.today().normalize(), periods=n, freq="D")
    c = [100.0 + i * step for i in range(n)]
    return pd.DataFrame({"open": c, "high": [x * 1.01 for x in c],
                         "low": [x * 0.99 for x in c], "close": c,
                         "volume": [1e6] * n}, index=idx)


# ---- execution -----------------------------------------------------------

def test_cost_model_itemises_every_leg():
    c = execution.DEFAULT
    b, s = c.buy(1_000_000), c.sell(1_000_000)
    assert b["stt"] > 0 and s["stt"] > 0
    assert b["stamp"] > s["stamp"]          # stamp duty is asymmetric
    assert b["gst"] > 0
    assert b["total"] > b["slippage"]


def test_round_trip_is_more_than_the_old_flat_assumption():
    assert execution.DEFAULT.round_trip_pct() > 0.25


def test_stress_worsens_the_cost():
    assert execution.stress(2.0).round_trip_pct() > execution.DEFAULT.round_trip_pct()


def test_paper_config_uses_the_real_cost():
    class _S:
        risk = {"capital": 1_000_000}
        backtest = {}
    c = PaperConfig.from_settings(_S())
    assert abs(c.cost_buy_pct - execution.DEFAULT.buy(1.0)["pct"]) < 1e-6
    assert c.round_trip_pct > 0.4


# ---- sizing --------------------------------------------------------------

def test_atr_size_reduces_size_when_volatile():
    calm = sizing.atr_size(1_000_000, 1.0, 100.0, atr=1.0)
    wild = sizing.atr_size(1_000_000, 1.0, 100.0, atr=5.0)
    assert wild < calm
    assert calm == 2_500          # capped at 25% of capital = 2,500 shares @ 100


def test_atr_size_respects_position_cap():
    # risk-based size 500,000 shares, position cap 2,500 shares
    assert sizing.atr_size(1_000_000, 50.0, 100.0, atr=1.0,
                           max_position_pct=25.0) == 2_500


def test_effective_bets_penalises_correlation():
    import numpy as np
    identical = pd.DataFrame(np.ones((3, 3)))
    assert sizing.effective_bets(identical) == 1.0
    orth = pd.DataFrame(np.eye(3))
    assert sizing.effective_bets(orth) > 2.9


def test_gates_enforce_concurrency():
    st = sizing.PortfolioState(capital=1_000_000,
                               positions=[{"symbol": "A", "qty": 1, "entry": 100}])
    ok, why = sizing.gates(st, "B", 10, 100, max_concurrent=1)
    assert not ok and "concurrent" in why


def test_gates_block_duplicate_symbol():
    st = sizing.PortfolioState(capital=1_000_000,
                               positions=[{"symbol": "A", "qty": 1, "entry": 100}])
    ok, why = sizing.gates(st, "A", 10, 100, max_concurrent=5)
    assert not ok and "already holding" in why


# ---- walk-forward --------------------------------------------------------

from aaroh.service import walkforward as wf


def test_walkforward_rejects_a_trailing_return_proxy():
    df = _uptrend()
    r = wf.run_walkforward("UP.NS", df, RiskLimits(), PaperConfig(),
                           train_bars=200, test_bars=40, step=40, embargo=3)
    assert "error" not in r
    assert r["blocks"] > 1
    ok, why = wf.acceptance(r)
    assert ok is False
    assert "REJECT" in why


def test_walkforward_needs_history():
    r = wf.run_walkforward("X.NS", _uptrend(100), RiskLimits(), PaperConfig())
    assert "error" in r


def test_gate_passes_when_both_criteria_met():
    fake = {"oos_mean_ic": 0.2, "oos_mean_pf": 1.5, "gate": {"passed": True}}
    ok, msg = wf.acceptance(fake)
    assert ok and "PASS" in msg


def test_gate_rejects_on_pf_alone():
    fake = {"oos_mean_ic": 0.2, "oos_mean_pf": 1.0, "gate": {"passed": False}}
    ok, msg = wf.acceptance(fake)
    assert not ok and "PF" in msg


def test_walkforward_block_results_are_reported():
    df = _uptrend()
    r = wf.run_walkforward("UP.NS", df, RiskLimits(), PaperConfig(),
                           train_bars=200, test_bars=40, step=40, embargo=3)
    assert r["block_results"]
    b = r["block_results"][0]
    assert {"start", "end", "trades", "net_pnl", "ic", "profit_factor"} <= set(b)


# ---- fundamentals --------------------------------------------------------

def test_fundamental_score_is_bounded_and_explainable():
    from aaroh.core import fundamental
    fund = {"available": True,
            "sales_growth": {"TTM": 20.0, "3 Years": 5.0},
            "profit_growth": {"TTM": 30.0, "3 Years": 8.0},
            "roe": {"Last Year": 20.0, "3 Years": 18.0},
            "debt_to_reserves": 0.4,
            "fii_trend": 1.0, "dii_trend": 0.5,
            "price_cagr": {"3 Years": 10.0}}
    s = fundamental.score(fund)
    assert s.available
    assert -5 <= s.composite <= 5
    assert s.evidence
    assert set(s.components) == {"growth", "profitability", "leverage",
                                 "ownership", "valuation"}


def test_fundamental_score_handles_missing_data():
    from aaroh.core import fundamental
    assert fundamental.score({"available": False}).composite == 0.0
    assert fundamental.score({}).available is False


# ---- point-in-time fundamental IC ----------------------------------------

def test_historical_score_uses_only_the_given_record():
    from aaroh.service import fundamental_ic
    rec = {"sales": 1000.0, "sales_growth": 20.0, "net_profit": 150.0,
           "reserves": 5000.0, "borrowings": 500.0}
    prev = {"net_profit": 120.0}
    s = fundamental_ic.historical_score(rec, prev, price=100.0, price_3y=80.0)
    assert -5 <= s["composite"] <= 5
    assert s["components"]["growth"] > 0
    assert s["components"]["leverage"] > 0       # low debt
    assert s["profit_growth"] > 0


def test_historical_score_is_bounded_without_prices():
    from aaroh.service import fundamental_ic
    rec = {"sales": 1000.0, "sales_growth": -5.0, "net_profit": 50.0}
    s = fundamental_ic.historical_score(rec, None, price=None, price_3y=None)
    assert -5 <= s["composite"] <= 5


def test_point_in_time_run_reports_verdict():
    from aaroh.service import fundamental_ic
    import pandas as pd

    dates = pd.date_range("2015-01-01", periods=500, freq="D")

    def prices(sym):
        slope = {"A": 0.10, "B": 0.05, "C": 0.15, "D": 0.08}[sym]
        df = pd.DataFrame({"close": [100.0 + i * slope for i in range(500)]},
                          index=dates)
        return df

    def hist(sym):
        bump = {"A": 0.0, "B": 5.0, "C": -5.0, "D": 2.0}[sym]
        return {"available": True, "annual": [
            {"usable_from": "2015-06-01", "sales": 1000.0, "sales_growth": 20.0 + bump,
             "net_profit": 150.0, "reserves": 5000.0, "borrowings": 500.0},
            {"usable_from": "2016-06-01", "sales": 1200.0, "sales_growth": 20.0 + bump,
             "net_profit": 180.0, "reserves": 5500.0, "borrowings": 400.0},
        ]}

    r = fundamental_ic.run(["A", "B", "C", "D"], hist, prices, horizon=20)
    assert r["available"] is True
    assert r["dates"] >= 1
    assert r["verdict"] in ("positive", "negative", "no signal")


def test_point_in_time_reports_insufficient_data():
    from aaroh.service import fundamental_ic
    r = fundamental_ic.run([], lambda s: {"available": False}, lambda s: None)
    assert r["available"] is False


# ---- ported from okk/mcp -------------------------------------------------

def test_adx_measures_trend_strength_not_direction():
    from aaroh.core import indicators as ind
    n = 120
    idx = pd.date_range(end=pd.Timestamp.today().normalize(), periods=n, freq="D")
    up = [100.0 + i for i in range(n)]
    df = pd.DataFrame({"high": [x + 1 for x in up], "low": [x - 1 for x in up],
                       "close": up, "volume": [1e6] * n}, index=idx)
    adx, pdi, mdi = ind.adx(df)
    assert adx.iloc[-1] > 20                 # a steady climb is a strong trend
    assert pdi.iloc[-1] > mdi.iloc[-1]       # and it is upward


def test_bollinger_bandwidth_contracting_and_expanding():
    from aaroh.core import indicators as ind
    idx = pd.date_range(end=pd.Timestamp.today().normalize(), periods=60, freq="D")
    flat = [100.0] * 30 + [100.0 + i * 2 for i in range(30)]
    bw = ind.bollinger_bandwidth(pd.Series(flat, index=idx))
    assert bw.iloc[-1] > bw.iloc[29]


def test_classifier_frame_matches_the_mcp_feature_list():
    from aaroh.service import classifier
    assert len(classifier.FEATURES) == 18
    df = _uptrend(300)
    X = classifier.feature_frame(df)
    assert list(X.columns) == classifier.FEATURES
    assert len(X) == 300


def test_neutral_band_labels_put_quiet_days_in_hold():
    from aaroh.service import classifier
    idx = pd.date_range(end=pd.Timestamp.today().normalize(), periods=40, freq="D")
    quiet = pd.Series([100.0 + (i % 2) * 0.1 for i in range(40)], index=idx)
    y = classifier.labels(quiet, horizon=5, band=0.015)
    assert (y == 1).mean() > 0.5               # dead zone absorbs the noise
    trending = pd.Series([100.0 * 1.01 ** i for i in range(40)], index=idx)
    y2 = classifier.labels(trending, horizon=5, band=0.015)
    assert (y2 == 2).any()


def test_classifier_reports_no_directional_signal():
    from aaroh.service import classifier
    df = _uptrend(400)
    r = classifier.evaluate(df, RiskLimits(), PaperConfig(), folds=3, embargo=3)
    assert r["available"] is True
    assert 0.0 <= r["cv_accuracy"] <= 1.0
    assert r["oos_buy_probability_ic"] is None or abs(r["oos_buy_probability_ic"]) < 0.5


def test_mcp_server_exposes_tools():
    from aaroh.app.mcp_server import TOOL_NAMES, build_server
    assert len(TOOL_NAMES) >= 6
    assert build_server() is not None




def test_mcp_exposes_the_tool_surface():
    from aaroh.app.mcp_server import TOOL_NAMES
    expected = {
        "aaroh_overview", "aaroh_watchlist", "aaroh_analyze", "aaroh_flows",
        "aaroh_paper", "aaroh_positions", "aaroh_receipt", "aaroh_fundamentals",
        "aaroh_quality", "aaroh_decisions", "aaroh_benchmark", "aaroh_costs",
        "aaroh_scenario", "aaroh_skip_analysis", "aaroh_diagnose",
    }
    assert expected <= set(TOOL_NAMES)


def test_mcp_http_app_is_mountable():
    from aaroh.app.mcp_server import http_app
    m = http_app()
    paths = [getattr(r, "path", "") for r in m.routes]
    assert "/mcp" in paths
