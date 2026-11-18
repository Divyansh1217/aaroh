"""Alert sink — notifies a human when something matters.

Deliberately boring: writes to a local inbox and, if a webhook is configured,
POSTs a small JSON payload. No third-party SDK, no silent failures — a failed
alert is logged, never raised into the research path.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import requests

from ..core.config import DATA_DIR

INBOX = DATA_DIR / "alerts"


class AlertSink:
    def __init__(self, webhook: str | None = None, path: Path | None = None):
        self.webhook = webhook
        self.path = path or (INBOX / "inbox.jsonl")

    def send(self, title: str, body: str, *, level: str = "info") -> dict:
        rec = {
            "ts": dt.datetime.now().isoformat(timespec="seconds"),
            "level": level,
            "title": title,
            "body": body,
        }
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec) + "\n")
        except Exception as e:  # never let alerting break a run
            rec["inbox_error"] = str(e)

        if self.webhook:
            try:
                requests.post(self.webhook, json=rec, timeout=10)
            except Exception as e:
                rec["webhook_error"] = str(e)
        return rec


def notify(signal: dict, sink: AlertSink | None) -> dict | None:
    """Alert on a high-conviction, tradeable thesis."""
    if sink is None:
        return None
    if signal.get("direction") == "NEUTRAL":
        return None
    if float(signal.get("decision_score") or 0) < 0.7:
        return None
    body = signal.get("rationale") or ""
    return sink.send(
        f"{signal['symbol']} {signal['direction']} ({signal.get('composite', 0):+.1f})",
        body,
        level="signal",
    )
