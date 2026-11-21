"""Prompt-response cache.

Identical prompts are common when a run is repeated or a loop retries. The
cache stores responses on disk under ``data/gateway/cache/`` with a TTL, so a
re-run costs nothing and a retry after a transport failure does not re-bill.

Caching is **off by default** for a trading agent: a thesis that is an hour old
is not the same thesis. Enable it deliberately with a short TTL.
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from ..core.config import DATA_DIR

CACHE_DIR = DATA_DIR / "gateway" / "cache"


class PromptCache:
    def __init__(self, directory: Path | None = None, default_ttl: int = 0):
        self.dir = directory or CACHE_DIR
        self.default_ttl = default_ttl

    def _path(self, key: str) -> Path:
        return self.dir / f"{key}.json"

    def get(self, key: str) -> str | None:
        p = self._path(key)
        if not p.exists():
            return None
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return None
        if rec.get("expires", 0) < time.time():
            p.unlink(missing_ok=True)
            return None
        return rec.get("text")

    def put(self, key: str, text: str, ttl: int | None = None) -> None:
        ttl = self.default_ttl if ttl is None else ttl
        if ttl <= 0:
            return
        self.dir.mkdir(parents=True, exist_ok=True)
        self._path(key).write_text(
            json.dumps({"ts": time.time(), "expires": time.time() + ttl, "text": text}),
            encoding="utf-8",
        )

    def clear(self) -> int:
        n = 0
        if self.dir.exists():
            for p in self.dir.glob("*.json"):
                p.unlink()
                n += 1
        return n
