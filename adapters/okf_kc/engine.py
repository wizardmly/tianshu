"""Read-only JSON interface to the installed knowledge-compiler commands."""
from importlib import metadata, util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from core.ports import EngineStatus, EpistemicAlert, KnowledgeHit, KnowledgeQueryResult, LintResult


def _command(name):
    executable = shutil.which(name)
    if executable:
        return [executable]
    module = "scripts." + name.replace("-", "_")
    try:
        if util.find_spec(module) is not None:
            return [sys.executable, "-B", "-m", module]
    except (ImportError, ValueError):
        pass
    return None


def _run(argv, *, allow_findings=False):
    result = subprocess.run(argv, capture_output=True, encoding="utf-8", errors="replace",
                            env={**os.environ, "PYTHONUTF8": "1"}, timeout=30)
    if result.returncode and not allow_findings:
        raise ValueError("command failed")
    payload = json.loads(result.stdout)
    if not isinstance(payload, dict):
        raise ValueError("expected JSON object")
    return payload, result.returncode


_FAILURES = (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError)


def _hit(row):
    return KnowledgeHit(
        id=row["id"], title=row["title"], score=float(row["score"]), excerpt=row.get("excerpt") or "",
        path=row.get("rel_path") or row.get("path") or "", status=row.get("status") or "",
        trust_tier=row.get("trust_tier") or "unverified", is_stale=bool(row.get("is_stale")),
        scope=row.get("scope") or "", project=row.get("project") or "",
        graph_boost=float(row.get("graph_boost") or 0), via_edges=tuple(row.get("via_edges") or ()),
        untrusted=bool(row.get("untrusted")),
    )


class OkfKcEngine:
    def status(self, *, check_upstream: bool = False) -> EngineStatus:
        try:
            version = metadata.version("knowledge-compiler")
        except metadata.PackageNotFoundError:
            version = None
        query, lint = _command("vault-query"), _command("vault-lint")
        commands = {"vault-query": bool(query), "vault-lint": bool(lint)}
        upstream = None
        if check_upstream and lint:
            try:
                upstream, _ = _run([*lint, "--check-okf-upstream", "--json"], allow_findings=True)
            except _FAILURES as exc:
                upstream = {"error": type(exc).__name__}
        return EngineStatus("okf_kc", all(commands.values()), version, commands, upstream)

    def query(self, vault_root: Path, query_text: str, *, limit: int = 10,
              expand_hops: int = 1, include_raw: bool = False,
              scope: str | None = None) -> KnowledgeQueryResult:
        if scope is not None:
            return KnowledgeQueryResult(False, query_text, error="native scope required")
        command = _command("vault-query")
        if not command:
            return KnowledgeQueryResult(False, query_text, error="vault-query unavailable")
        argv = [*command, "--vault", str(vault_root), "--limit", str(limit),
                "--expand-hops", str(expand_hops), "--json"]
        if include_raw:
            argv.append("--include-raw")
        if query_text.startswith("-"):
            argv.append("--")  # Keep user input positional even when it resembles a flag.
        try:
            data, _ = _run([*argv, query_text])
            hits = tuple(_hit(row) for row in data["results"])
            alerts = tuple(EpistemicAlert(a["type"], a["source"], a["related"], a.get("related_status", ""))
                           for a in data.get("epistemic_alerts") or ())
            return KnowledgeQueryResult(True, query_text, hits, alerts)
        except _FAILURES as exc:
            return KnowledgeQueryResult(False, query_text, error=f"vault-query: {type(exc).__name__}")

    def lint(self, vault_root: Path, *, strict: bool = False) -> LintResult:
        command = _command("vault-lint")
        if not command:
            return LintResult(False, False, error="vault-lint unavailable")
        argv = [*command, str(vault_root), "--json"]
        if strict:
            argv.append("--strict")
        try:
            data, returncode = _run(argv, allow_findings=True)
            healthy = data.get("is_healthy", data.get("healthy"))
            if not isinstance(healthy, bool):
                return LintResult(True, False, raw=data, error="missing lint health")
            issues = data.get("issues")
            if issues is None:
                issues = [f"{key}: {len(items)}" for key, items in data.items()
                          if isinstance(items, list) and items]
            passed = data.get("strict_passed")
            if strict and passed is None and returncode != 0:
                passed = False
            return LintResult(True, healthy, passed, tuple(map(str, issues)), data)
        except _FAILURES as exc:
            return LintResult(True, False, error=f"vault-lint: {type(exc).__name__}")
