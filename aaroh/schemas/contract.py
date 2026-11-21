"""JSON contracts for every agent call.

Each agent role must return one specific object. These schemas are that
contract: ``validate`` returns a normalised dict when the model's reply
conforms, and ``None`` when it does not. ``OmniRouteClient.complete_json``
uses them to retry with a corrective message instead of letting a malformed
reply silently become an empty field.

Type specs
----------
``str`` ``float`` ``int`` ``bool`` ``any`` ``list`` ``dict``
``list[str]`` ``list[dict]`` ``enum:A,B,C`` and any of those with a ``?``
suffix to mark the field optional.
"""
from __future__ import annotations


SCHEMAS: dict[str, dict] = {
    "research_brief": {
        "verdict": "enum:BUY,SELL,HOLD",
        "conviction": "int",
        "rationale": "str",
        "evidence_for": "list[str]",
        "evidence_against": "list[str]",
        "what_would_change_mind": "str",
        "news_tone": "enum:bullish,bearish,mixed,unknown",
    },
    "research": {
        "summary": "str",
        "market_expectation": "str",
        "key_questions": "list[str]",
        "belief_revision": "str",
    },
    "fundamental": {
        "verdict": "str",
        "strengths": "list[str]",
        "weaknesses": "list[str]",
        "note": "str",
    },
    "technical": {
        "trend": "str",
        "momentum": "str",
        "volatility": "str",
        "levels": "list[str]",
    },
    "contrarian": {
        "points": "list[dict]",
        "severity": "float",
    },
    "verifier": {
        "verifications": "list[dict]",
    },
    "risk": {
        "verdict": "enum:accept,reduce,reject",
        "risk_reward": "float?",
        "max_drawdown_pct": "float?",
        "concerns": "list[str]",
        "detail": "str",
    },
    "synthesis": {
        "direction": "enum:BUY,SELL,NEUTRAL",
        "composite_delta": "float",
        "confidence_delta": "float",
        "rationale": "str",
        "add_reasons": "list[str]",
        "add_contrarian": "list[str]",
        "drop_contrarian": "list[str]",
    },
}


def _coerce(value, typ: str):
    if typ == "str":
        return str(value)
    if typ == "float":
        return float(value)
    if typ == "int":
        return int(value)
    if typ == "bool":
        return bool(value)
    if typ == "any":
        return value
    if typ == "list":
        return value if isinstance(value, list) else None
    if typ == "dict":
        return value if isinstance(value, dict) else None
    if typ == "list[str]":
        return [str(x) for x in value] if isinstance(value, list) else None
    if typ == "list[dict]":
        return [x for x in value if isinstance(x, dict)] if isinstance(value, list) else None
    if typ.startswith("enum:"):
        allowed = typ[5:].split(",")
        s = str(value)
        return s if s in allowed else None
    return value


def validate(obj, schema: dict | None):
    """Return a normalised dict matching ``schema``, or ``None``.

    Required fields must be present and coercible; optional fields (``?``)
    are passed through when present and omitted when absent. An empty list
    is a valid value for a ``list`` type — the absence of a key is not.
    """
    if schema is None:
        return obj
    if not isinstance(obj, dict):
        return None
    out: dict = {}
    for key, spec in schema.items():
        optional = spec.endswith("?")
        typ = spec[:-1] if optional else spec
        if key not in obj or obj[key] is None:
            if optional:
                continue
            return None
        val = _coerce(obj[key], typ)
        if val is None and not optional:
            return None
        out[key] = val
    return out


def schema_for(task: str) -> dict | None:
    return SCHEMAS.get(task)
