import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient

from sentinel.app import api, server
from sentinel.core import ledger


@pytest.fixture()
def client():
    return TestClient(server.app)


def _df(n=260):
    return pd.DataFrame(
        {"open": [100.0] * n, "high": [101.0] * n, "low": [99.0] * n,
         "close": list(range(100, 100 + n)), "volume": [1_000_000.0] * n},
        index=pd.date_range(end=pd.Timestamp.today().normalize(), periods=n, freq="D"),
    )


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert "status" in r.json()


def test_index(client):
    r = client.get("/")
    assert r.status_code == 200
    assert r.json()["service"] == "sentinel-api"


def test_config_is_not_secret(client):
    body = client.get("/api/config").json()
    assert "router" in body
    assert "api_key" not in body["router"]
    assert body["router"]["api_key_set"] in (True, False)


def test_watchlist_shape(client, monkeypatch):
    monkeypatch.setattr(api, "_symbol_df", lambda *a, **k: _df())
    monkeypatch.setattr(api.market_data, "quote_meta", lambda s: {})
    rows = client.get("/api/watchlist")
    assert rows.status_code == 200
    data = rows.json()
    assert isinstance(data, list) and data
    assert {"symbol", "direction", "composite", "regime", "data_ok"} <= set(data[0])


def test_symbol_detail(client, monkeypatch):
    monkeypatch.setattr(api, "_symbol_df", lambda *a, **k: _df())
    monkeypatch.setattr(api.market_data, "quote_meta", lambda s: {"longName": "Test"})
    monkeypatch.setattr(api.market_data, "news", lambda s, **k: [])
    body = client.get("/api/symbols/TEST.NS").json()
    assert body["symbol"] == "TEST.NS"
    for key in ("thesis", "indicators", "quality", "regime", "receipt", "news"):
        assert key in body


def test_symbol_quality_and_regime(client, monkeypatch):
    monkeypatch.setattr(api, "_symbol_df", lambda *a, **k: _df())
    q = client.get("/api/symbols/TEST.NS/quality").json()
    assert "ok" in q and "checks" in q
    r = client.get("/api/symbols/TEST.NS/regime").json()
    assert r["kind"] in ("trending", "range", "high_vol")


def test_symbol_404(client, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("no data")

    monkeypatch.setattr(api, "_symbol_df", boom)
    assert client.get("/api/symbols/NOPE.NS").status_code == 404


def test_symbol_flows(client, monkeypatch):
    monkeypatch.setattr(api, "_symbol_df", lambda *a, **k: _df())
    monkeypatch.setattr(api.market_data, "news", lambda s, **k: [])
    body = client.get("/api/symbols/TEST.NS/flows").json()
    assert "verdict" in body and "delta" in body


def test_symbol_detail_carries_flows(client, monkeypatch):
    monkeypatch.setattr(api, "_symbol_df", lambda *a, **k: _df())
    monkeypatch.setattr(api.market_data, "news", lambda s, **k: [])
    monkeypatch.setattr(api.market_data, "quote_meta", lambda s: {})
    body = client.get("/api/symbols/TEST.NS").json()
    assert "flows" in body and "flow_sources" in body


def test_decisions_and_detail(client):
    d = client.get("/api/decisions")
    assert d.status_code == 200 and isinstance(d.json(), list)
    assert client.get("/api/decisions/999999").status_code == 404


def test_stats_portfolio_lessons_runs(client):
    for path in ("/api/stats", "/api/portfolio", "/api/lessons", "/api/runs"):
        r = client.get(path)
        assert r.status_code == 200, path


def test_gateway_audit(client):
    r = client.get("/api/gateway/audit")
    assert r.status_code == 200 and isinstance(r.json(), list)


def test_receipts_and_reports(client):
    assert client.get("/api/receipts").status_code == 200
    assert client.get("/api/reports").status_code == 200


def test_close_decision_rejects_unknown(client):
    r = client.post("/api/decisions/999999/close", json={"price": 100.0})
    assert r.status_code == 404


def test_analyze_job_is_async(client):
    r = client.post("/api/analyze/TEST.NS", json={"reason": False})
    assert r.status_code == 200
    job = r.json()
    assert job["status"] in ("queued", "running", "done")
    jid = job["id"]
    got = client.get(f"/api/jobs/{jid}")
    assert got.status_code == 200
    assert got.json()["id"] == jid


def test_unknown_job_404(client):
    assert client.get("/api/jobs/deadbeef").status_code == 404


def test_openapi_is_generated(client):
    spec = client.get("/openapi.json").json()
    paths = spec["paths"]
    for p in ("/api/health", "/api/overview", "/api/watchlist",
              "/api/symbols/{symbol}", "/api/decisions", "/api/jobs/{job_id}"):
        assert p in paths
