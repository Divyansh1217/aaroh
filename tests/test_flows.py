import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sentinel.core import flow_score
from sentinel.core.signal import RiskLimits, build_thesis
from sentinel.endpoints import flows


def _df(n=120, rise=True, up_vol=True):
    idx = pd.date_range(end=pd.Timestamp.today().normalize(), periods=n, freq="D")
    c = [100.0 + (i * 0.5 if rise else -i * 0.5) for i in range(n)]
    if up_vol:
        v = [1_000_000.0 + i * 8_000 for i in range(n)]
    else:
        v = [1_000_000.0 + (n - i) * 8_000 for i in range(n)]
    return pd.DataFrame({"open": c, "high": [x * 1.01 for x in c],
                         "low": [x * 0.99 for x in c], "close": c,
                         "volume": v}, index=idx)


def _prof(**kw):
    base = {"available": True, "price_20d_pct": 3.0, "up_volume_pct": 62.0,
            "vol_trend_20_50": 1.3, "vol_ratio": 1.2, "adl_slope": 5e7,
            "volume_price_corr": 0.4}
    base.update(kw)
    return base


def test_accumulation_when_price_and_volume_agree():
    a = flow_score.assess(_prof())
    assert a.verdict == "accumulation"
    assert a.delta > 0
    assert a.delta <= flow_score.MAX_DELTA


def test_distribution_when_price_rises_on_weak_volume():
    a = flow_score.assess(_prof(up_volume_pct=38.0))
    assert a.verdict == "distribution"
    assert a.delta < 0


def test_capitulation_on_falling_price_with_heavy_volume():
    a = flow_score.assess(_prof(price_20d_pct=-4.0, up_volume_pct=60.0))
    assert a.verdict == "capitulation"
    assert a.delta < 0


def test_thin_demand_on_falling_price_quiet_volume():
    a = flow_score.assess(_prof(price_20d_pct=-4.0, up_volume_pct=40.0))
    assert a.verdict == "thin_demand"


def test_news_tone_moves_the_score():
    base = flow_score.assess(_prof())
    bull = flow_score.assess(_prof(), {"score": 0.6, "verdict": "bullish", "headlines": 5})
    bear = flow_score.assess(_prof(), {"score": -0.6, "verdict": "bearish", "headlines": 5})
    assert bull.delta > base.delta > bear.delta


def test_delta_is_bounded():
    a = flow_score.assess(_prof(), {"score": 1.0, "verdict": "bullish", "headlines": 5},
                          {"available": True,
                           "segments": {"Equities": {"yesterday_value": 1e12,
                                                     "today_value": 2e12}}})
    assert a.delta == flow_score.MAX_DELTA


def test_no_data_is_neutral():
    a = flow_score.assess({"available": False})
    assert a.verdict == "no_data"
    assert a.delta == 0.0


def test_news_sentiment_keyword_scoring():
    s = flows.news_sentiment([{"title": "Company posts record profit, shares surge"}])
    assert s["score"] > 0
    assert s["verdict"] == "bullish"
    s2 = flows.news_sentiment([{"title": "Fraud probe announced, shares plunge"}])
    assert s2["verdict"] == "bearish"
    assert flows.news_sentiment([])["score"] == 0.0


def test_volume_profile_reports_participation():
    p = flows.volume_profile(_df(rise=True, up_vol=True))
    assert p["available"] is True
    assert p["up_volume_pct"] > 50
    assert p["adv20"] > 0


def test_volume_profile_needs_history():
    assert flows.volume_profile(_df(n=20))["available"] is False


def test_market_turnover_reports_availability():
    r = flows.market_turnover()
    assert "available" in r
    if r["available"]:
        assert "Equities" in r["segments"]


def test_fii_dii_reports_unavailable_honestly():
    r = flows.fii_dii()
    assert "available" in r and "reason" in r


def test_flow_adjusts_the_thesis_and_records_evidence():
    df = _df(n=260, rise=True, up_vol=True)
    a = flow_score.assess(_prof())
    t = build_thesis("X.NS", df, RiskLimits(), flows=a)
    raw = build_thesis("X.NS", df, RiskLimits())
    assert t.composite == pytest.approx(min(5.0, raw.composite + a.delta))
    assert "flow" in t.evidence
    assert any("flow" in r for r in t.reasons + t.contrarian)


def test_no_flow_leaves_composite_untouched():
    df = _df(n=260)
    assert build_thesis("X.NS", df, RiskLimits()).composite == \
        build_thesis("X.NS", df, RiskLimits(), flows=None).composite
