"""Market-data tests with a stubbed transport (no network)."""
import pandas as pd

from sentinel.endpoints import market_data


def _payload(n=40):
    ts = [1700000000 + i * 86400 for i in range(n)]
    close = [10.5 + i * 0.1 for i in range(n)]
    if n > 5:
        close[5] = None  # a null bar that must be dropped
    quote = {
        "open": [10.0 + i * 0.1 for i in range(n)],
        "high": [11.0 + i * 0.1 for i in range(n)],
        "low": [9.0 + i * 0.1 for i in range(n)],
        "close": close,
        "volume": [100] * n,
    }
    return {
        "chart": {
            "result": [
                {
                    "timestamp": ts,
                    "indicators": {"quote": [quote], "adjclose": [{"adjclose": close}]},
                    "meta": {"longName": "Test Co"},
                }
            ]
        }
    }


def test_to_frame_sets_date_index():
    rows = [
        {"date": "2024-01-02", "open": 1, "high": 2, "low": 0.5, "close": 1.5, "volume": 10, "adj_close": 1.5},
        {"date": "2024-01-01", "open": 1, "high": 2, "low": 0.5, "close": 1.4, "volume": 10, "adj_close": 1.4},
    ]
    df = market_data.to_frame(rows)
    assert isinstance(df.index, pd.DatetimeIndex)
    assert df.index.is_monotonic_increasing


def test_history_parses_rows_and_drops_nulls(monkeypatch, tmp_path):
    payload = _payload(40)
    monkeypatch.setattr(market_data, "_fetch_chart", lambda *a, **k: payload)
    monkeypatch.setattr(market_data, "CACHE_DIR", tmp_path)
    rows = market_data.history("TEST.NS", use_cache=False)
    assert len(rows) == 39  # one null bar dropped
    assert rows[0]["close"] == 10.5
    assert rows[-1]["close"] == 14.4


def test_history_raises_on_short_series(monkeypatch, tmp_path):
    payload = _payload(10)
    monkeypatch.setattr(market_data, "_fetch_chart", lambda *a, **k: payload)
    monkeypatch.setattr(market_data, "CACHE_DIR", tmp_path)
    try:
        market_data.history("TEST.NS", use_cache=False)
        assert False, "expected DataUnavailable"
    except market_data.DataUnavailable:
        pass


def test_quote_meta_reads_name_and_price(monkeypatch, tmp_path):
    payload = _payload(2)
    payload["chart"]["result"][0]["meta"] = {
        "longName": "Test Co",
        "regularMarketPrice": 12.5,
        "currency": "INR",
    }
    monkeypatch.setattr(market_data, "_fetch_chart", lambda *a, **k: payload)
    monkeypatch.setattr(market_data, "CACHE_DIR", tmp_path)
    meta = market_data.quote_meta("TEST.NS")
    assert meta["longName"] == "Test Co"
    assert meta["regularMarketPrice"] == 12.5
