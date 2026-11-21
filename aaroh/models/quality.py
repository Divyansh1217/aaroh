"""Data-quality model: the result of validating a price series."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class QualityCheck:
    name: str
    ok: bool
    detail: str = ""


@dataclass
class QualityReport:
    symbol: str
    rows: int
    checks: list[QualityCheck] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return all(c.ok for c in self.checks)

    @property
    def failures(self) -> list[QualityCheck]:
        return [c for c in self.checks if not c.ok]

    def as_dict(self) -> dict:
        return {
            "symbol": self.symbol,
            "rows": self.rows,
            "ok": self.ok,
            "checks": [c.__dict__ for c in self.checks],
        }
