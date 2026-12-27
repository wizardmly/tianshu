"""Immutable OKF knowledge engine contracts."""
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol


@dataclass(frozen=True)
class KnowledgeHit:
    id: str
    title: str
    score: float
    excerpt: str
    path: str = ""
    status: str = ""
    trust_tier: str = "unverified"
    is_stale: bool = False
    scope: str = ""
    project: str = ""
    graph_boost: float = 0.0
    via_edges: tuple[dict[str, Any], ...] = ()
    untrusted: bool = False


@dataclass(frozen=True)
class EpistemicAlert:
    type: str
    source: str
    related: str
    related_status: str = ""


@dataclass(frozen=True)
class KnowledgeQueryResult:
    available: bool
    query: str
    results: tuple[KnowledgeHit, ...] = ()
    epistemic_alerts: tuple[EpistemicAlert, ...] = ()
    error: str | None = None


@dataclass(frozen=True)
class LintResult:
    available: bool
    healthy: bool
    strict_passed: bool | None = None
    issues: tuple[str, ...] = ()
    raw: dict[str, Any] | None = None
    error: str | None = None


@dataclass(frozen=True)
class EngineStatus:
    name: str
    available: bool
    version: str | None = None
    commands: dict[str, bool] = field(default_factory=dict)
    upstream: dict[str, Any] | None = None


class KnowledgeEnginePort(Protocol):
    def status(self, *, check_upstream: bool = False) -> EngineStatus: ...

    def query(self, vault_root: Path, query_text: str, *, limit: int = 10,
              expand_hops: int = 1, include_raw: bool = False,
              scope: str | None = None) -> KnowledgeQueryResult: ...

    def lint(self, vault_root: Path, *, strict: bool = False) -> LintResult: ...
