"""Configuration loading for Sentinel.

The ``router`` block is what makes model selection need-driven: each agent
task maps to an OmniRoute combo id (``auto/best-reasoning``,
``auto/best-fast``, ...). The router then picks the concrete upstream model
and fails over across providers.

The client API key is read from the environment variable named by
``api_key_env`` (default ``OMNIROUTE_API_KEY``) — never from this file.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

def _find_root() -> Path:
    """Locate the project root (the directory holding ``config.yaml``).

    The package is nested (``<root>/sentinel/core/config.py``), so walking up
    beats hard-coding a number of ``parent`` hops.
    """
    here = Path(__file__).resolve()
    for cand in here.parents:
        if (cand / "config.yaml").exists():
            return cand
    return here.parents[2]


ROOT = _find_root()
DATA_DIR = ROOT / "data"
CONFIG_PATH = ROOT / "config.yaml"

# Task -> OmniRoute aggregate model id. The router scores each request and
# picks the best concrete upstream for that task, then fails over.
DEFAULT_TASK_MODELS = {
    "research": "auto/best-reasoning",
    "fundamental": "auto/best-reasoning",
    "technical": "auto/best-fast",
    "contrarian": "auto/best-reasoning",
    "risk": "auto/best-reasoning",
    "verifier": "auto/best-reasoning",
    "synthesis": "auto/best-reasoning",
    "screening": "auto/best-fast",
}


def _load_dotenv(path: Path) -> None:
    """Minimal .env loader (no external dependency). Existing env wins."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def load_config(path: Path | str | None = None) -> dict:
    p = Path(path) if path else CONFIG_PATH
    if not p.exists():
        raise FileNotFoundError(f"config not found: {p}")
    return yaml.safe_load(p.read_text(encoding="utf-8")) or {}


@dataclass
class RouterConfig:
    base_url: str = "http://localhost:20128/v1"
    api_key: str = ""
    timeout: int = 120
    default_model: str = "auto"
    tasks: dict = field(default_factory=lambda: dict(DEFAULT_TASK_MODELS))
    # Groq's free tier allows 1000 output tokens per minute; staying under
    # that keeps a multi-agent run from tripping the provider's rate limiter.
    otpm_budget: int = 900

    def model_for(self, task: str) -> str:
        return self.tasks.get(task, self.default_model)


@dataclass
class Settings:
    market: dict = field(default_factory=dict)
    watchlist: list = field(default_factory=list)
    risk: dict = field(default_factory=dict)
    router: RouterConfig = field(default_factory=RouterConfig)
    reasoning: dict = field(default_factory=dict)
    backtest: dict = field(default_factory=dict)
    gateway: dict = field(default_factory=dict)
    alerts: dict = field(default_factory=dict)
    universes: dict = field(default_factory=dict)

    @classmethod
    def from_dict(cls, cfg: dict) -> "Settings":
        _load_dotenv(ROOT / ".env")
        r = cfg.get("router", {}) or {}
        tasks = dict(DEFAULT_TASK_MODELS)
        tasks.update(r.get("tasks", {}) or {})
        api_key = os.environ.get(r.get("api_key_env", "OMNIROUTE_API_KEY"), "") or r.get(
            "api_key", ""
        )
        router = RouterConfig(
            base_url=r.get("base_url", "http://localhost:20128/v1"),
            api_key=api_key,
            timeout=int(r.get("timeout", 120)),
            default_model=r.get("default_model", "auto"),
            tasks=tasks,
            otpm_budget=int(r.get("otpm_budget", 900)),
        )
        return cls(
            market=cfg.get("market", {}) or {},
            watchlist=list(cfg.get("watchlist", []) or []),
            risk=cfg.get("risk", {}) or {},
            router=router,
            reasoning=cfg.get("reasoning", {}) or {},
            backtest=cfg.get("backtest", {}) or {},
            gateway=cfg.get("gateway", {}) or {},
            universes=cfg.get("universes", {}) or {},
            alerts=cfg.get("alerts", {}) or {},
        )

    @classmethod
    def load(cls, path: Path | str | None = None) -> "Settings":
        return cls.from_dict(load_config(path))
