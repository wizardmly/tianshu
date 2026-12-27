"""Coordinate immutable episodes and an optional compiled wiki."""
from collections.abc import Mapping
from dataclasses import asdict, dataclass
import os
from pathlib import Path
import re
from typing import Any

from core import recall
from core.capsule import (PRIVATE_LOCATION, SecretDetectedError, atomic_write, check_secrets,
                          episode_scope, load_episodes, parse_capsule, supersedes_cycles)
from core.ports import EngineStatus, KnowledgeEnginePort, KnowledgeQueryResult, LintResult


def default_vault_path(root: Path, explicit: Path | None = None,
                       environ: Mapping[str, str] | None = None) -> Path:
    env = os.environ if environ is None else environ
    return (explicit or Path(env.get("KC_VAULT_PATH") or root / "memory" / "vault")).expanduser()


def _unsafe(text):
    return bool(check_secrets(text) or PRIVATE_LOCATION.search(text))


def _target(vault, relative):
    base = vault / "raw" / "episodes"
    target = base / relative
    resolved_base = vault.resolve() / "raw" / "episodes"
    if base.resolve() != resolved_base or not target.resolve().is_relative_to(resolved_base):
        raise ValueError("episode outside vault")
    return target


def _copy(target, text, overwrite, dry_run=False):
    if _unsafe(text):
        raise SecretDetectedError("secret or private location detected")
    if not overwrite and target.exists():
        return "skipped"
    if not dry_run:
        atomic_write(target, text, overwrite=overwrite)
    return "written"


def mirror_episode_to_vault(project: str, filename: str, text: str, vault_root: Path, *,
                            overwrite: bool = False) -> dict[str, str] | None:
    if not (vault_root / "raw").is_dir():
        return None
    for part in (project, filename):
        if not part.rstrip(". ") or re.search(r"[/\\:\x00]", part) or _unsafe(part):
            raise ValueError("invalid episode path component")
    target = _target(vault_root, Path(project) / filename)
    return {"action": _copy(target, text, overwrite),
            "path": target.relative_to(vault_root).as_posix()}


def _markdown(directory):
    return sorted(path for path in directory.rglob("*.md") if path.is_file())


def _uncompiled(raw, wiki):
    references = []
    for path in wiki:
        try:
            references.append(path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError):
            continue  # check() reports unreadable files.
    corpus = "\n".join(references)
    missing = []
    for path in raw:
        short = re.sub(r"^\d{4}-\d\d-\d\d[-_]", "", path.stem)
        try:
            key = parse_capsule(path)["id"]
        except (OSError, ValueError):
            key = path.stem
        aliases = {path.name, path.stem, short, key} - {""}
        if not any(alias in corpus and re.search(r"(?<![\w-])" + re.escape(alias) + r"(?![\w-])", corpus)
                   for alias in aliases):
            missing.append(key)
    return sorted(missing)


@dataclass
class MemoryService:
    root: Path
    vault: Path
    engine: KnowledgeEnginePort | None = None

    @property
    def _episodes(self):
        return self.root / "memory" / "episodes"

    @property
    def _raw(self):
        return self.vault / "raw" / "episodes"

    def status(self, *, check_upstream: bool = False) -> dict[str, Any]:
        raw = _markdown(self._raw)
        wiki = _markdown(self.vault / "wiki")
        engine = (self.engine.status(check_upstream=check_upstream) if self.engine is not None
                  else EngineStatus("none", False))
        return {
            "root": str(self.root), "vault": str(self.vault), "vault_exists": self.vault.is_dir(),
            "episodes_total": len(_markdown(self._episodes)), "raw_episodes_total": len(raw),
            "wiki_notes_total": sum(path.name != "index.md" for path in wiki),
            "uncompiled_episodes": _uncompiled(raw, wiki), "engine": asdict(engine),
        }

    def sync_raw(self, *, dry_run: bool = False, force: bool = False) -> dict[str, Any]:
        report = {"copied": [], "skipped": [], "rejected": []}
        for path in _markdown(self._episodes):
            relative = path.relative_to(self._episodes)
            name = relative.as_posix()
            if _unsafe(name):
                report["rejected"].append("[redacted]")
                continue
            try:
                if not path.resolve().is_relative_to(self._episodes.resolve()):
                    raise ValueError("episode outside library")
                target = _target(self.vault, relative)
                action = _copy(target, path.read_text(encoding="utf-8"), force, dry_run)
            except (OSError, ValueError, RuntimeError):
                report["rejected"].append(name)
            else:
                report["copied" if action == "written" else "skipped"].append(name)
        return report

    def query(self, query_text: str, *, access_args: Any, limit: int = 10, expand_hops: int = 1,
              include_raw: bool = False, project: str | None = None, prefer_project: str | None = None,
              environ: Mapping[str, str] | None = None) -> dict[str, Any]:
        scope, receipt = recall.resolve_access(access_args, environ=environ)
        upstream = KnowledgeQueryResult(False, query_text)
        if self.engine is not None and (self.vault / "wiki").is_dir():
            upstream = self.engine.query(self.vault, query_text, limit=limit, expand_hops=expand_hops)
        wiki = [asdict(hit) for hit in upstream.results if not project or any(
            project.casefold() in field.casefold() for field in (hit.id, hit.path, hit.title, hit.excerpt)
        )]
        report = {"query": query_text, "upstream_available": upstream.available,
                  "wiki_results": wiki, "epistemic_alerts": [asdict(a) for a in upstream.epistemic_alerts],
                  "episodes": []}
        report["authorization"] = receipt
        if upstream.error:
            report["engine_error"] = upstream.error
        if include_raw or not upstream.available or not wiki:
            has_local = any(path.is_file() for path in self._episodes.rglob("*.md"))
            directory = self._episodes if has_local else self._raw
            records, dangling = load_episodes(directory)
            visible = [r for r in records if (scope is None or episode_scope(r) == scope)
                       and (not project or r["project"] == project)]
            ids = {r["id"] for r in visible}
            for record in visible:
                record["superseded_by"] = [key for key in record["superseded_by"] if key in ids]
            report["dangling_supersedes"] = [link for link in dangling if link["id"] in ids]
            terms = recall.query_terms(query_text)
            visible.sort(key=lambda r: (recall.score(r, terms), r["project"] == prefer_project,
                                        r["date"]), reverse=True)
            report["episodes"] = [{key: r[key] for key in recall.FIELDS} for r in visible[:limit]]
        return report

    def check(self, *, strict: bool = False,
              environ: Mapping[str, str] | None = None) -> dict[str, Any]:
        env = os.environ if environ is None else environ
        terms = [word.strip().casefold() for word in re.split(r"[,;\n]", env.get("AGENT_CORE_PRIVATE_TERMS", ""))
                 if word.strip()]

        def sensitive(value):
            return _unsafe(value) or any(term in value.casefold() for term in terms)

        def safe(value):
            return "[redacted]" if sensitive(value) else value

        security, errors, dangling, cycles = [], [], [], []
        wiki = self.vault / "wiki"
        for path in [*_markdown(wiki), *_markdown(self.vault / "raw"), *self.vault.glob("*.md")]:
            name = path.relative_to(self.vault).as_posix()
            try:
                if not path.resolve().is_relative_to(self.vault.resolve()):
                    raise ValueError("outside vault")
                if sensitive(path.read_text(encoding="utf-8-sig")) or sensitive(name):
                    security.append(f"{safe(name)}: sensitive content")
            except (OSError, ValueError):
                security.append(f"{safe(name)}: unreadable")
        for directory in (self._episodes, self._raw):
            if directory.exists() and not directory.is_dir():
                errors.append("invalid episode directory")
                continue
            records, links = load_episodes(directory, errors=errors)
            dangling.extend({k: safe(v) for k, v in link.items()} for link in links)
            cycles.extend([safe(key) for key in cycle] for cycle in supersedes_cycles(records))
        lint = LintResult(False, False)
        if self.engine is not None and wiki.is_dir():
            lint = self.engine.lint(self.vault, strict=strict)
        lint_ok = not lint.available or (lint.healthy and (not strict or lint.strict_passed is not False))
        details = asdict(lint)
        # Upstream diagnostics can quote arbitrary source fragments.
        if security:
            details.update(raw=None, issues=(), error="diagnostics redacted" if lint.error else None)
        return {"ok": not (security or errors or dangling or cycles) and lint_ok,
                "security_errors": security, "episode_errors": [safe(e) for e in errors],
                "dangling_supersedes": dangling, "supersedes_cycles": cycles, "lint": details}
