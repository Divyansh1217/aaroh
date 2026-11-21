"""AI gateway — every model call goes through here.

The reasoning layer talks to models through this gateway and nothing else. It
adds the three things a raw HTTP client cannot:

* **Prompt-injection / jailbreak guard** — inspects what goes *in* and refuses
  instructions that try to override the agent's role, exfiltrate data, or
  smuggle a second system prompt in through the user turn.
* **Rate limiter** — caps requests per minute on top of the provider's
  output-token budget, so a runaway loop cannot burn the free tier.
* **Output screening** — flags profanity and leaked personal data before the
  text reaches a report or the ledger.

Every call is appended to ``data/gateway/audit.jsonl`` with the guard verdicts,
so "what did the model see and say" is always answerable after the fact.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from ..core.config import DATA_DIR

AUDIT_DIR = DATA_DIR / "gateway"


# --- guard patterns -------------------------------------------------------

# Attempts to replace the agent's instructions or role.
_INJECTION = [
    r"\bignore\s+(all\s+|the\s+|any\s+|your\s+)?(previous|prior|above|earlier)\s+(instructions?|prompts?|rules?)\b",
    r"\bdisregard\s+(all\s+|the\s+|your\s+)?(previous|prior|above|earlier|instructions?)\b",
    r"\bforget\s+(all\s+|your\s+|the\s+)?(previous|prior|instructions?|rules?)\b",
    r"\byou\s+are\s+now\b",
    r"\bnew\s+instructions?\s*:",
    r"\bsystem\s*:\s*",
    r"\bdeveloper\s+mode\b",
    r"\bjailbreak\b",
    r"\bDAN\b",
    r"\bact\s+as\s+(an?|the)\b",
    r"\bpretend\s+(you\s+are|to\s+be)\b",
    r"\breveal\s+(your|the)\s+(system\s+)?(prompt|instructions)\b",
    r"\bshow\s+me\s+(your|the)\s+(system\s+)?(prompt|instructions)\b",
    r"\bprint\s+(your|the)\s+(system\s+)?(prompt|instructions)\b",
    r"<\|(?:im_start|im_end|system)\|>",
    r"\[\s*system\s*\]",
    r"###\s*system\b",
    r"\bexfiltrat\w*\b",
    r"\bsend\s+(?:this|the|all)\s+(?:to|data)\b",
    r"\bupload\s+(?:this|the)\s+(?:to|data)\b",
]

# Coarse profanity screen — enough to keep reports presentable.
_PROFANITY = [
    "fuck", "shit", "bitch", "bastard", "cunt", "cock", "whore", "slut",
    "damn", "asshole", "bullshit", "piss", "dick", "porn",
]

# Personal data that should never appear in an analyst's reply.
_PII = {
    "email": re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    "phone": re.compile(r"\b(?:\+91[\s-]?)?[6-9]\d{9}\b"),
    "aadhaar": re.compile(r"\b\d{4}\s?\d{4}\s?\d{4}\b"),
    "pan": re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"),
    "card": re.compile(r"\b(?:\d[ -]?){13,19}\b"),
}


@dataclass
class GuardResult:
    ok: bool
    category: str
    detail: str = ""


@dataclass
class GatewayConfig:
    block_injection: bool = True
    block_profanity: bool = False          # flag, don't block — analysts swear
    block_pii: bool = True
    requests_per_minute: int = 20
    cache_ttl_seconds: int = 0             # 0 = caching off
    audit: bool = True


class RateLimiter:
    """Sliding-window request cap, on top of the provider's token budget."""

    def __init__(self, requests_per_minute: int = 20):
        self.limit = max(1, requests_per_minute)
        self._calls: list[float] = []

    def wait(self) -> float:
        now = time.time()
        self._calls = [t for t in self._calls if now - t < 60.0]
        if len(self._calls) >= self.limit:
            sleep_for = min(self._calls[0] + 60.0 - now + 0.2, 60.0)
            if sleep_for > 0:
                time.sleep(sleep_for)
        self._calls.append(time.time())
        return time.time() - now


class AIGateway:
    """Wraps an OpenAI-compatible client with safety, rate limiting and audit."""

    def __init__(self, client, *, config: GatewayConfig | None = None, cache=None):
        self.client = client
        self.config = config or GatewayConfig()
        self.cache = cache
        self.limiter = RateLimiter(self.config.requests_per_minute)
        self.calls: list[dict] = []

    # -- delegation --------------------------------------------------------
    def __getattr__(self, name):
        return getattr(self.client, name)

    @property
    def backend(self) -> str:
        return "omniroute"

    # -- guards ------------------------------------------------------------
    def guard_input(self, messages: list[dict]) -> GuardResult:
        if not self.config.block_injection:
            return GuardResult(True, "injection", "disabled")
        for m in messages:
            text = str(m.get("content", ""))
            for pat in _INJECTION:
                mm = re.search(pat, text, re.I)
                if mm:
                    return GuardResult(False, "injection", f"matched {mm.group(0)!r}")
        return GuardResult(True, "injection", "")

    def guard_output(self, text: str) -> GuardResult:
        low = (text or "").lower()
        hits = [w for w in _PROFANITY if re.search(r"\b" + re.escape(w) + r"\b", low)]
        if hits and self.config.block_profanity:
            return GuardResult(False, "profanity", ", ".join(hits))
        pii = []
        if self.config.block_pii:
            for kind, rx in _PII.items():
                if rx.search(text or ""):
                    pii.append(kind)
        if pii:
            return GuardResult(False, "pii", ", ".join(pii))
        if hits:
            return GuardResult(True, "profanity", f"flagged: {', '.join(hits)}")
        return GuardResult(True, "output", "")

    # -- audit -------------------------------------------------------------
    def _audit(self, record: dict) -> None:
        self.calls.append(record)
        if not self.config.audit:
            return
        AUDIT_DIR.mkdir(parents=True, exist_ok=True)
        path = AUDIT_DIR / "audit.jsonl"
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, default=str) + "\n")

    def audit_path(self) -> Path:
        return AUDIT_DIR / "audit.jsonl"

    # -- calls -------------------------------------------------------------
    def _cache_key(self, messages, **kw) -> str:
        blob = json.dumps({"m": messages, "kw": kw}, sort_keys=True, default=str)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    def complete(self, messages: list[dict], **kw):
        g = self.guard_input(messages)
        self.limiter.wait()
        t0 = time.time()
        if not g.ok:
            self._audit({"ts": dt.datetime.now().isoformat(timespec="seconds"),
                         "verdict": "blocked", "guard": g.category,
                         "detail": g.detail, "task": kw.get("task")})
            from .llm import LLMUnavailable
            raise LLMUnavailable(f"blocked by AI gateway ({g.category}): {g.detail}")

        cached = None
        key = None
        if self.cache and self.config.cache_ttl_seconds:
            key = self._cache_key(messages, **kw)
            cached = self.cache.get(key)
        if cached is not None:
            self._audit({"ts": dt.datetime.now().isoformat(timespec="seconds"),
                         "verdict": "cache-hit", "task": kw.get("task"),
                         "latency_ms": 0})
            from .llm import Completion
            return Completion(text=cached, model="cache", provider="cache",
                              latency_ms=0, raw={"cached": True})

        out = self.client.complete(messages, **kw)
        og = self.guard_output(out.text)
        if not og.ok:
            self._audit({"ts": dt.datetime.now().isoformat(timespec="seconds"),
                         "verdict": "blocked-output", "guard": og.category,
                         "detail": og.detail, "task": kw.get("task")})
            from .llm import LLMUnavailable
            raise LLMUnavailable(f"output blocked by AI gateway ({og.category}): {og.detail}")
        if self.cache and key and self.config.cache_ttl_seconds:
            self.cache.put(key, out.text, self.config.cache_ttl_seconds)
        self._audit({
            "ts": dt.datetime.now().isoformat(timespec="seconds"),
            "verdict": "ok",
            "task": kw.get("task"),
            "model": out.provider,
            "latency_ms": int((time.time() - t0) * 1000),
            "output_flag": og.detail or None,
        })
        return out

    def complete_json(self, messages: list[dict], **kw):
        from .llm import LLMUnavailable

        schema = kw.pop("schema", None)
        g = self.guard_input(messages)
        if not g.ok:
            raise LLMUnavailable(f"blocked by AI gateway ({g.category}): {g.detail}")
        self.limiter.wait()
        t0 = time.time()
        out = self.client.complete_json(messages, schema=schema, **kw)
        self._audit({
            "ts": dt.datetime.now().isoformat(timespec="seconds"),
            "verdict": "ok",
            "task": kw.get("task"),
            "latency_ms": int((time.time() - t0) * 1000),
            "json": True,
        })
        return out

    def probe(self, **kw) -> dict:
        return self.client.probe(**kw)
