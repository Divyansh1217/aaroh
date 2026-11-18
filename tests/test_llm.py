"""LLM-layer tests that need no router: parsing and error semantics."""
import pytest

from sentinel.endpoints.llm import LLMUnavailable, OmniRouteClient, extract_json


def test_extract_bare_json():
    assert extract_json('{"a": 1}') == {"a": 1}


def test_extract_fenced_json():
    text = "Here you go:\n```json\n{\"a\": 2, \"b\": [1,2]}\n```\nDone."
    assert extract_json(text) == {"a": 2, "b": [1, 2]}


def test_extract_json_from_prose():
    text = 'Sure! The answer is {"direction": "BUY", "composite_delta": -0.5} as requested.'
    assert extract_json(text) == {"direction": "BUY", "composite_delta": -0.5}


def test_extract_returns_none_on_garbage():
    assert extract_json("I cannot answer that.") is None
    assert extract_json("") is None


def test_unavailable_carries_clean_message_and_detail():
    err = LLMUnavailable("router down", {"status": 503})
    assert str(err) == "router down"
    assert err.detail == {"status": 503}


def test_model_routing_maps_tasks():
    client = OmniRouteClient(
        "http://localhost:20128/v1",
        "k",
        tasks={"research": "auto/best-reasoning", "technical": "auto/best-fast"},
    )
    assert client.model_for("research") == "auto/best-reasoning"
    assert client.model_for("technical") == "auto/best-fast"
    assert client.model_for("unknown-task") == "auto"


def test_probe_reports_unreachable_router():
    client = OmniRouteClient("http://127.0.0.1:1/v1", "k", timeout=2)
    out = client.probe()
    assert out["ok"] is False
    assert "error" in out
