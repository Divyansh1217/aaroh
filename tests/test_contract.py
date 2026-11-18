import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sentinel.schemas.contract import SCHEMAS, validate, schema_for
from sentinel.core.signal import RiskLimits, Thesis, build_thesis, _deterministic_rationale


def test_validate_coerces_and_returns_normalised():
    obj = {"verdict": "accept", "risk_reward": "2.0", "concerns": ["a", 1], "detail": "ok"}
    out = validate(obj, SCHEMAS["risk"])
    assert out["verdict"] == "accept"
    assert out["risk_reward"] == 2.0
    assert out["concerns"] == ["a", "1"]
    assert "max_drawdown_pct" not in out  # optional and absent


def test_validate_rejects_missing_required():
    assert validate({"concerns": [], "detail": "x"}, SCHEMAS["risk"]) is None


def test_validate_rejects_bad_enum():
    assert validate({"verdict": "maybe", "concerns": [], "detail": "x"}, SCHEMAS["risk"]) is None


def test_validate_rejects_non_object():
    assert validate([1, 2, 3], SCHEMAS["risk"]) is None
    assert validate("nope", SCHEMAS["risk"]) is None


def test_validate_rejects_unsupported_direction():
    bad = {"direction": "HOLD", "composite_delta": 0.0, "confidence_delta": 0.0,
           "rationale": "r", "add_reasons": [], "add_contrarian": [], "drop_contrarian": []}
    assert validate(bad, SCHEMAS["synthesis"]) is None
    good = dict(bad, direction="NEUTRAL")
    assert validate(good, SCHEMAS["synthesis"])["direction"] == "NEUTRAL"


def test_validate_none_schema_passthrough():
    assert validate({"a": 1}, None) == {"a": 1}


def test_schema_for_unknown_task():
    assert schema_for("nope") is None


def _fake_df():
    import pandas as pd

    n = 210
    return pd.DataFrame(
        {
            "open": [100.0] * n,
            "high": [101.0] * n,
            "low": [99.0] * n,
            "close": list(range(100, 100 + n)),
            "volume": [1_000_000.0] * n,
        }
    )


def test_build_thesis_has_plain_language_rationale():
    t = build_thesis("TEST.NS", _fake_df(), RiskLimits(), {})
    assert t.rationale
    assert "TEST.NS" in t.rationale
    assert "Why:" in t.rationale
    assert "What would prove us wrong:" in t.rationale


def test_deterministic_rationale_neutral_mentions_staying_out():
    t = Thesis(symbol="X.NS", price=10.0, direction="NEUTRAL", confidence=10.0, composite=0.5)
    r = _deterministic_rationale(t)
    assert "stay out" in r


def test_apply_revision_prefers_llm_rationale():
    from sentinel.core.signal import Revision, apply_revision

    t = build_thesis("TEST.NS", _fake_df(), RiskLimits(), {})
    before = t.rationale
    rev = Revision(direction="NEUTRAL", rationale="Risk limits are breached; stand aside.")
    out = apply_revision(t, rev, RiskLimits())
    assert out.rationale == "Risk limits are breached; stand aside."
    assert before != out.rationale


def test_apply_revision_keeps_rationale_when_revision_empty():
    from sentinel.core.signal import Revision, apply_revision

    t = build_thesis("TEST.NS", _fake_df(), RiskLimits(), {})
    out = apply_revision(t, Revision(direction="NEUTRAL"), RiskLimits())
    assert out.rationale == t.rationale
