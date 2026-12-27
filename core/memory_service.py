# SPDX-License-Identifier: MIT
"""Application boundary for one canonical OKF vault."""
from dataclasses import asdict
import json
import os
from pathlib import Path
import re

from core import recall
from core.okf_engine import Corpus, NativeOkfEngine
from core.okf_format import (derive_trust_tier, init_vault, is_stale, parse_raw_episode,
                             prepend_log_entry, render_raw_episode)
from core.ports import KnowledgeEnginePort
from core.security import SecretDetectedError, atomic_write, is_unsafe, private_terms, safe_path, walk_files


def default_vault_path(root, explicit=None, environ=None):
    env = os.environ if environ is None else environ
    return Path(explicit or env.get("KC_VAULT_PATH") or Path(root) / "memory/vault").expanduser()


def _uncompiled(corpus):
    references = "\n".join([*corpus.indexes.values(), *(n.text for n in corpus.notes.values() if not n.raw)])
    missing = []
    for note in corpus.notes.values():
        if not note.path.startswith("raw/episodes/"):
            continue
        path = Path(note.path)
        short = re.sub(r"^\d{4}-\d\d-\d\d[-_]", "", path.stem)
        if not any(key in references and re.search(r"(?<![\w-])" + re.escape(key) + r"(?![\w-])", references)
                   for key in {path.name, path.stem, short, note.id} - {""}):
            missing.append(note.id)
    return sorted(missing)


def _protect(values, terms):
    for value in values:
        if is_unsafe(value, terms):
            raise SecretDetectedError("sensitive content")


def _diagnostics(corpus, terms):
    def safe(value):
        return "[redacted]" if is_unsafe(value, terms) else value

    return {
        "episode_errors": ["[redacted]" if corpus.scope is not None else safe(e) for e in corpus.errors],
        "dangling_supersedes": [{k: safe(v) for k, v in row.items()} for row in corpus.dangling],
        "supersedes_cycles": [[safe(key) for key in cycle] for cycle in corpus.cycles()],
    }


class MemoryService:
    def __init__(self, root, vault=None, engine: KnowledgeEnginePort | None = None):
        self.root = Path(root).expanduser().resolve()
        self.vault = default_vault_path(self.root, vault).resolve()
        self.native = NativeOkfEngine()
        self.engine = engine if engine is not None else self.native
        self.legacy = self.root / "memory/episodes"
        self.raw = self.vault / "raw/episodes"

    def init(self, *, force=False):
        init_vault(self.vault, force=force)
        return {"vault": str(self.vault), "okf_version": "0.3", "engine": self.native.status().name}

    def _remaining(self, corpus, paths):
        return sum("raw/episodes/" + p.relative_to(self.legacy).as_posix() not in corpus.notes for p in paths)

    def _legacy_files(self, errors):
        return walk_files(self.root, errors, markdown_only=True, subdir="memory/episodes")

    def status(self, check_upstream=False, *, access_args=None, environ=None):
        scope, receipt = recall.resolve_access(access_args, environ=environ)
        corpus = Corpus(self.vault, scope)
        terms = private_terms(environ)
        native = self.native.status()
        upstream = None
        remaining = None
        if scope is None:
            remaining = self._remaining(corpus, self._legacy_files([]))
            if self.engine is not self.native:
                upstream = self.engine.status(check_upstream=check_upstream)
        engine = upstream if upstream and upstream.available else native
        return {
            "vault": str(self.vault), "vault_exists": self.vault.is_dir(), "okf_version": "0.3",
            "raw_episodes_total": sum(p.startswith("raw/episodes/") for p in corpus.notes),
            "wiki_notes_total": sum(not n.raw for n in corpus.notes.values()),
            "uncompiled_episodes": ["[redacted]" if is_unsafe(key, terms) else key for key in _uncompiled(corpus)],
            "legacy_episodes_remaining": remaining,
            "engine": asdict(engine), "native_engine": asdict(native),
            "upstream_engine": asdict(upstream) if upstream else None,
            "authorization": receipt,
        }

    def query(self, query_text, *, access_args, limit=10, expand_hops=1, include_raw=False, project=None,
              prefer_project=None, environ=None):
        scope, receipt = recall.resolve_access(access_args, environ=environ)
        if limit < 1 or expand_hops not in (0, 1):
            raise ValueError("invalid query options")
        corpus = Corpus(self.vault, scope, include_raw)
        result = None
        name = self.native.status().name
        if scope is None and self.engine is not self.native and not corpus.errors and query_text.strip():
            status = self.engine.status()
            if status.available:
                candidate_limit = max(limit, len(corpus.notes)) if project or prefer_project else limit
                result = self.engine.query(self.vault, query_text, limit=candidate_limit, expand_hops=expand_hops,
                                           include_raw=include_raw)
                if result.available:
                    name = status.name
        if result is None or not result.available:
            result = self.native.query_corpus(corpus, query_text, limit, expand_hops, project, prefer_project)
        rows = []
        replacements = corpus.replacements()
        for hit in result.results:
            row = asdict(hit)
            note = corpus.notes.get(hit.path)
            if note:
                row.update(id=note.id, project=note.fm.get("x-tianshu-project", hit.project),
                           scope=note.fm.get("x-tianshu-scope", hit.scope),
                           trust_tier=derive_trust_tier(note.fm), is_stale=is_stale(note.fm))
            if project and project != row["project"]:
                continue
            if hit.path.startswith("raw/"):
                if not include_raw:
                    continue
                row["superseded_by"] = replacements[hit.path]
            rows.append(row)
        if prefer_project:
            rows.sort(key=lambda row: (row["score"], row["project"] == prefer_project), reverse=True)
        rows = rows[:limit]
        selected = {key for row in rows for key in (row["id"], row["path"]) if key}
        alerts = [asdict(a) for a in result.epistemic_alerts if a.source in selected or a.related in selected]
        episodes = [row for row in rows if row["path"].startswith("raw/")]
        wiki = [row for row in rows if not row["path"].startswith("raw/")]
        diagnostics = _diagnostics(corpus, private_terms(environ))
        diagnostics["episode_errors"].extend(corpus.unreadable)
        return {
            "query": query_text, "engine": name, "wiki_results": wiki, "episodes": episodes, "results": rows,
            "epistemic_alerts": alerts, "authorization": receipt,
            **diagnostics,
        }

    def show(self, target, *, access_args, environ=None):
        scope, receipt = recall.resolve_access(access_args, environ=environ)
        corpus = Corpus(self.vault, scope)
        key = str(target).replace("\\", "/").removeprefix("/")
        note = corpus.notes.get(key)
        if note is None:
            matches = [n for n in corpus.notes.values() if key in (n.id, n.fm.get("id"))]
            if len(matches) != 1:
                raise ValueError("note not found or ambiguous")
            note = matches[0]
        meta = dict(note.fm)
        if scope is not None:
            # Never forward unresolved provenance or graph references to scoped clients.
            for field in list(meta):
                if field.startswith("x-kc-") or field in (
                    "sources", "superseded_by", "supersedes", "contradicts", "extends", "complements", "corroborates"
                ):
                    del meta[field]
        return {"id": note.id, "path": note.path, "title": note.title, "metadata": meta, "body": note.body,
                "status": note.status, "trust_tier": derive_trust_tier(meta), "is_stale": is_stale(meta),
                "superseded_by": corpus.replacements()[note.path], "authorization": receipt, "untrusted": note.raw}

    def _write(self, relative, meta, body, *, overwrite, dry_run, terms, log_entry, actor):
        target = safe_path(self.vault, f"raw/episodes/{relative}")
        if target.suffix.lower() != ".md" or target.is_dir():
            raise ValueError("invalid episode file")
        name = target.relative_to(self.vault).as_posix()
        text = render_raw_episode(meta, body, actor=actor)
        _protect((name, json.dumps(meta, ensure_ascii=False), body, text, log_entry or ""), terms)
        if target.exists() and not overwrite:
            return {"action": "skipped", "path": name}
        if not dry_run:
            self.init()
            atomic_write(target, text, overwrite=overwrite)
            if log_entry is not None:
                prepend_log_entry(self.vault, log_entry or f"Wrote {name}")
        return {"action": "dry-run" if dry_run else "written", "path": name}

    def write_raw_episode(self, project, filename, meta, body, *, overwrite=False, dry_run=False,
                          log_entry=None, environ=None):
        if not project or not Path(project).parts or not filename or re.search(r"[/\\]", str(filename)):
            raise ValueError("invalid episode path")
        record = {"id": Path(filename).stem, "project": Path(project).parts[0], **meta}
        actor = "tianshu/orca-exporter" if record.get("bot") else "tianshu/native-okf"
        return self._write(f"{project}/{filename}", record, body, overwrite=overwrite, dry_run=dry_run,
                           terms=private_terms(environ), log_entry=log_entry or "", actor=actor)

    def migrate_legacy_episodes(self, *, legacy_dir=None, dry_run=False, force=False, environ=None):
        base = Path(legacy_dir).expanduser().resolve() if legacy_dir else self.legacy
        if base.is_relative_to(self.vault) or self.vault.is_relative_to(base):
            raise ValueError("legacy directory and vault must be disjoint")
        terms = private_terms(environ)
        report = {"migrated": [], "skipped": [], "rejected": [], "dry_run": dry_run}
        errors = []
        paths = walk_files(base, errors, markdown_only=True) if legacy_dir else self._legacy_files(errors)
        for path in paths:
            relative = path.relative_to(base)
            name = relative.as_posix()
            try:
                record = parse_raw_episode(path)
                _protect((name, record["text"]), terms)
                body = record.pop("body")
                record.pop("text")
                record.pop("path")
                result = self._write(relative, record, body, overwrite=force, dry_run=dry_run,
                                     terms=terms, log_entry=None, actor="tianshu/native-okf")
                report["skipped" if result["action"] == "skipped" else "migrated"].append(name)
            except (OSError, ValueError, RuntimeError, TypeError):
                report["rejected"].append("[redacted]")
        report["rejected"].extend(["[redacted]"] * len(errors))
        if report["migrated"] and not dry_run:
            prepend_log_entry(self.vault, f"Migrated {len(report['migrated'])} legacy episodes.")
        return report

    def check(self, *, strict=False, access_args=None, environ=None):
        scope, receipt = recall.resolve_access(access_args, environ=environ)
        corpus = Corpus(self.vault, scope)
        terms = private_terms(environ)
        security = []
        binary_assets = []
        remaining = None

        def inspect(name, text):
            if is_unsafe(name, terms) or is_unsafe(text, terms):
                security.append("[redacted]: secret or private content")

        if scope is None:
            for base in (self.vault, self.legacy):
                errors = []
                if base == self.legacy:
                    paths = list(self._legacy_files(errors))
                    remaining = self._remaining(corpus, paths)
                else:
                    paths = list(walk_files(base, errors))
                security.extend(["[redacted]: unsafe path"] * len(errors))
                for path in paths:
                    name = path.relative_to(base).as_posix()
                    try:
                        inspect(name, path.read_text(encoding="utf-8-sig"))
                    except UnicodeDecodeError:
                        if base == self.vault and name.startswith("raw/") and path.suffix.lower() != ".md":
                            if is_unsafe(name, terms):
                                security.append("[redacted]: private asset name")
                            else:
                                binary_assets.append(name)
                        else:
                            security.append("[redacted]: unreadable")
                    except OSError:
                        security.append("[redacted]: unreadable")
        else:
            for note in corpus.notes.values():
                inspect(note.path, note.text)
        native = self.native.lint_corpus(corpus, strict)
        lint = native
        name = self.native.status().name
        if scope is None and not security and self.engine is not self.native:
            status = self.engine.status()
            if status.available:
                upstream = self.engine.lint(self.vault, strict=strict)
                if upstream.available:
                    lint, name = upstream, status.name

        def diagnostics_for(result):
            details = asdict(result)
            if security or is_unsafe(json.dumps(details, ensure_ascii=False), terms):
                details.update(raw=None, issues=(), error="diagnostics redacted")
            return details

        diagnostics = _diagnostics(corpus, terms)
        passed = all(report.healthy and (not strict or report.strict_passed is not False) for report in (native, lint))
        return {"ok": passed and not security and not any(diagnostics.values()), "checked": len(corpus.notes),
                "authorization": receipt, "security_errors": security, "engine": name,
                "lint": diagnostics_for(lint), "native_lint": diagnostics_for(native),
                "legacy_episodes_remaining": remaining, "binary_assets": binary_assets,
                "warnings": ["Legacy episodes remain. Run migrate-legacy."] if remaining else [], **diagnostics}
