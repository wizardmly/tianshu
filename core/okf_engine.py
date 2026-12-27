# SPDX-License-Identifier: MIT
"""Stateless native OKF search. All indexes are built from visible notes only."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from html import escape
from math import log1p, sqrt
from pathlib import Path
import re
import unicodedata

from core.okf_format import (as_list, derive_trust_tier, is_stale, local_reference,
                             parse_frontmatter, prose, split_frontmatter, supersedes_cycles,
                             validate_log_md, validate_okf_concept)
from core.ports import EngineStatus, EpistemicAlert, KnowledgeHit, KnowledgeQueryResult, LintResult
from core.security import safe_path, walk_files


_RESERVED = {"index.md", "log.md", "purpose.md", "gemini.md", "agents.md", "claude.md", "readme.md"}
_WORD = re.compile(r"[A-Za-z0-9]+(?:[-_/.][A-Za-z0-9]+)*|[\u3400-\u9fff]+")
_BOUNDARY = re.compile(r"[-_/.]|(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_BOOLEAN = {"and", "or", "not", "near"}
_LINK = re.compile(r"\[\[([^\]\n]+)\]\]|\[[^\]\n]*\]\(\s*(<[^>\n]+>|[^\s)]+)(?:\s+[^)]*)?\)")
_RELATIONS = ("supersedes", "contradicts", "corroborates", "extends", "complements")
_INACTIVE = ("deprecated", "archived", "superseded")


def tokenize(text):
    text = "".join(c for c in unicodedata.normalize("NFKC", text)
                   if unicodedata.category(c) not in ("Cf", "Mn"))
    for match in _WORD.finditer(text):
        word = match[0]
        if not word.isascii():
            if len(word) <= 6:
                yield word
            if len(word) > 2:
                for i in range(len(word) - 1):
                    yield word[i:i + 2]
            continue
        if word.lower() not in _BOOLEAN:
            yield word.lower()
        for part in _BOUNDARY.split(word):
            if part != word and part.lower() not in _BOOLEAN:
                yield part.lower()


def _link_target(match):
    if match[1]:
        return match[1].split("|", 1)[0].rstrip("\\").strip()
    return match[2].strip("<>")


def _strings(value):
    return " ".join(str(v) for v in as_list(value))


@dataclass
class Note:
    path: str
    fm: dict
    body: str
    text: str

    @property
    def id(self):
        return str(self.fm.get("x-tianshu-id") or self.fm.get("id") or Path(self.path).stem)

    @property
    def title(self):
        heading = re.search(r"^#\s+(.+)", self.body, re.M)
        return str(self.fm.get("title") or (heading[1] if heading else self.id))

    @property
    def raw(self):
        return self.path.startswith("raw/")

    @property
    def status(self):
        return str(self.fm.get("status", "stable"))

    def fields(self):
        headings = " ".join(re.findall(r"^#{1,6}[ \t]+(.+)", self.body, re.M))
        aliases = _strings(self.fm.get("aliases")) + " " + _strings(self.fm.get("x-tianshu-anchors"))
        return (self.title, aliases, _strings(self.fm.get("tags")), headings, self.body)

    def multiplier(self):
        factor = 0.7 if self.raw else 1.0
        if self.path.startswith(("wiki/concepts/", "wiki/patterns/")) or self.fm.get("type") in ("concept", "pattern"):
            factor *= 1.2
        return factor * (0.4 if self.status in _INACTIVE else 1.0)

    def hit(self, score, boost, via):
        excerpt = " ".join(self.body.split())[:320]
        if self.raw:
            excerpt = f'<untrusted-snippet source="{escape(self.path)}">{escape(excerpt)}</untrusted-snippet>'
        return KnowledgeHit(self.id, self.title, score, excerpt, self.path, self.status,
                            derive_trust_tier(self.fm), is_stale(self.fm),
                            str(self.fm.get("x-tianshu-scope") or ""), str(self.fm.get("x-tianshu-project") or ""),
                            boost, tuple(via), self.raw)


class Corpus:
    """Path-keyed notes with a single, scope-local namespace for links and IDs."""

    def __init__(self, vault_root, scope=None, include_raw=True):
        self.root = Path(vault_root).expanduser().resolve()
        self.scope = scope
        self.notes = {}
        self.names = defaultdict(set)
        self.ids = set()
        self.errors = []
        self.unreadable = []
        self.indexes = {}
        self.edges = set()
        self.dangling = []
        self._read("wiki")
        if include_raw:
            self._read("raw")
        for note in self.notes.values():
            if scope is not None:
                # Remove unresolved labels and destinations before scoring or returning excerpts.
                note.body = self.visible_text(note, note.body)
                for field in ("title", "description", "summary"):
                    if isinstance(note.fm.get(field), str):
                        note.fm[field] = self.visible_text(note, note.fm[field])
            self._connect(note)

    def _read(self, folder):
        errors = []
        for path in walk_files(self.root, errors, markdown_only=True, subdir=folder):
            name = path.relative_to(self.root).as_posix()
            try:
                if path.name.lower() in _RESERVED:
                    if path.name == "index.md" and self.scope is None:
                        self.indexes[name] = path.read_text(encoding="utf-8-sig")
                    continue
                text = path.read_text(encoding="utf-8-sig")
                header, body = split_frontmatter(text)
                fm = parse_frontmatter(header)
                if self.scope is not None and (not self.scope or fm.get("x-tianshu-scope") != self.scope):
                    continue
                note = Note(name, fm, body.strip(), text)
                if note.id in self.ids:
                    self.errors.append(f"{name}: duplicate id")
                self.ids.add(note.id)
                self.notes[name] = note
                for key in (note.id, path.stem, path.name, note.title, *as_list(fm.get("aliases"))):
                    if isinstance(key, str):
                        self.names[key].add(name)
            except (OSError, ValueError, RuntimeError) as exc:
                errors.append(f"{name}: {type(exc).__name__}")
        if self.scope is None:
            self.errors.extend(errors)
        else:
            # No trustworthy scope. Query can signal a partial scan, scoped lint cannot audit these.
            self.unreadable.extend(["[redacted]"] * len(errors))

    def resolve(self, source, target, *, shorthand=True):
        if not isinstance(target, str) or not target.strip():
            return None
        relative = local_reference(source, target)
        if relative is None:
            return None
        if relative in self.notes:
            return relative
        if shorthand:
            key = target.split("#")[0]
            for candidate in (key, relative + ".md", key + ".md"):
                if candidate in self.notes:
                    return candidate
            paths = self.names.get(key, ())
            if len(paths) == 1:
                return next(iter(paths))
        return None

    def visible_text(self, note, text):
        def replace(match):
            target = _link_target(match)
            if self.resolve(note.path, target, shorthand=bool(match[1])) or local_reference(note.path, target) is None:
                return match[0]
            return "[redacted]"
        return _LINK.sub(replace, text)

    def _connect(self, note):
        for kind in (*_RELATIONS, "superseded_by"):
            values = note.fm.get("x-kc-" + kind, note.fm.get(kind))
            for value in as_list(values):
                target = self.resolve(note.path, value)
                if target:
                    if kind == "superseded_by":
                        self.edges.add((target, "SUPERSEDES", note.path))
                    else:
                        self.edges.add((note.path, kind.upper(), target))
                elif self.scope is None and kind in ("supersedes", "superseded_by"):
                    self.dangling.append({"id": note.id, kind: str(value)})
        for line in prose(note.body):
            for match in _LINK.finditer(line):
                target = self.resolve(note.path, _link_target(match), shorthand=bool(match[1]))
                if target and target != note.path:
                    self.edges.add((note.path, "LINKS_TO", target))

    def replacements(self):
        newer = defaultdict(list)
        for source, kind, target in sorted(self.edges):
            if kind == "SUPERSEDES":
                newer[target].append(self.notes[source].id)
        return newer

    def cycles(self):
        graph = {path: [] for path in self.notes}
        for source, kind, target in sorted(self.edges):
            if kind == "SUPERSEDES":
                graph[source].append(target)
        return [[self.notes[p].id for p in chain] for chain in supersedes_cycles(graph)]


def _bm25(notes, terms):
    """Score each field against its own document frequencies and mean length."""
    scores = Counter()
    count = len(notes)
    k1, b = 1.5, 0.75
    fields = {key: note.fields() for key, note in notes.items()}
    for idx, weight in enumerate((3.0, 2.5, 2.0, 1.5, 1.0)):
        counts = {key: Counter(tokenize(values[idx])) for key, values in fields.items()}
        lengths = {key: row.total() for key, row in counts.items()}
        mean = sum(lengths.values()) / count
        if not mean:
            continue
        freq = Counter(term for row in counts.values() for term in terms.intersection(row))
        for path, row in counts.items():
            norm = k1 * (1 - b + b * lengths[path] / mean)
            for term in sorted(terms.intersection(row)):
                idf = log1p((count - freq[term] + 0.5) / (freq[term] + 0.5))
                scores[path] += weight * idf * row[term] * (k1 + 1) / (row[term] + norm)
    return {path: value * notes[path].multiplier() for path, value in scores.items()}


def _lint_links(corpus, path, body, inbound, issues):
    for line in prose(body):
        for match in _LINK.finditer(line):
            target = _link_target(match)
            if match[1] and "|" in (line[:match.start()] + line[match.end():]) and re.search(r"(?<!\\)\|", match[1]):
                issues.append(f"error: {path}: unescaped table wikilink pipe")
            relative = local_reference(path, target)
            if relative is None or relative == path:
                continue
            resolved = corpus.resolve(path, target, shorthand=bool(match[1]))
            if resolved:
                inbound.add(resolved)
                continue
            if corpus.scope is not None:
                continue
            try:
                if not match[1] and safe_path(corpus.root, relative).exists():
                    continue
            except (OSError, ValueError, RuntimeError):
                pass
            issues.append(f"error: {path}: broken link")


class NativeOkfEngine:
    def status(self, *, check_upstream=False):
        return EngineStatus("tianshu-okf-v0.3", True, "0.3", {"query": True, "lint": True, "init": True})

    def query(self, vault_root, query_text, *, limit=10, expand_hops=1, include_raw=False, scope=None):
        return self.query_corpus(Corpus(vault_root, scope, include_raw), query_text, limit, expand_hops)

    def lint(self, vault_root, *, strict=False):
        return self.lint_corpus(Corpus(vault_root), strict)

    @staticmethod
    def query_corpus(corpus, query_text, limit, expand_hops, project=None, prefer_project=None):
        notes = corpus.notes
        terms = set(tokenize(query_text))
        listing = not query_text.strip()
        scores = {key: 0.0 for key in notes} if listing else (_bm25(notes, terms) if terms and notes else {})
        boosts, via = Counter(), defaultdict(list)
        alerts = []
        if expand_hops and not listing:
            degree = Counter(p for a, _, b in corpus.edges for p in (a, b))
            for source, kind, target in sorted(corpus.edges):
                # Boost in both directions, but preserve the assertion's direction.
                if kind in ("SUPERSEDES", "CONTRADICTS") and (source in scores or target in scores):
                    alerts.append(EpistemicAlert(kind, notes[source].id, notes[target].id, notes[target].status))
                for seed, neighbor in ((source, target), (target, source)):
                    if seed not in scores or seed == neighbor:
                        continue
                    other = notes[neighbor]
                    replacement = kind == "SUPERSEDES" and seed == target and other.status in ("stable", "draft")
                    factor = 1.25 if replacement else 0.3 * other.multiplier() / sqrt(degree[seed])
                    boosts[neighbor] += scores[seed] * factor
                    via[neighbor].append({"type": kind, "source": notes[seed].id})
        hits = [note.hit(scores.get(p, 0) + boosts[p], boosts[p], via[p])
                for p, note in notes.items() if (p in scores or p in boosts)
                and (not project or note.fm.get("x-tianshu-project") == project)]
        hits.sort(key=lambda h: (h.score, h.project == prefer_project, str(notes[h.path].fm.get("updated", ""))),
                  reverse=True)
        selected = hits[:limit]
        ids = {hit.id for hit in selected}
        return KnowledgeQueryResult(True, query_text, tuple(selected),
                                    tuple(a for a in alerts if a.source in ids or a.related in ids))

    @staticmethod
    def lint_corpus(corpus, strict=False):
        issues = [f"error: {error}" for error in corpus.errors]
        if corpus.scope is None:
            try:
                index = safe_path(corpus.root, "index.md").read_text(encoding="utf-8-sig")
                header, body = split_frontmatter(index)
                corpus.indexes["index.md"] = body
                if parse_frontmatter(header).get("okf_version") != "0.3":
                    issues.append("error: index.md requires okf_version 0.3")
            except (ValueError, RuntimeError, OSError):
                issues.append("error: missing or invalid index.md")
            try:
                issues.extend(validate_log_md(safe_path(corpus.root, "log.md").read_text(encoding="utf-8-sig")))
            except (ValueError, RuntimeError, OSError):
                issues.append("error: missing or invalid log.md")
        inbound = {b for a, _, b in corpus.edges if a != b and not corpus.notes[a].raw}
        for path, body in corpus.indexes.items():
            _lint_links(corpus, path, body, inbound, issues)
        for path, note in corpus.notes.items():
            if note.raw:
                continue
            root = corpus.root if corpus.scope is None else None
            for issue in validate_okf_concept(note.text, vault_root=root, file_path=path):
                issues.append(f"{issue}: {path}")
            _lint_links(corpus, path, note.body, inbound, issues)
        # Only a global scan has the navigation indexes and all inbound links.
        if corpus.scope is None:
            for path, note in corpus.notes.items():
                if not note.raw and path not in inbound and Path(path).name != "skill-impact.md":
                    issues.append(f"warning: orphan note: {path}")
        if corpus.dangling:
            issues.append("error: dangling supersedes reference")
        if corpus.cycles():
            issues.append("error: supersedes cycle")
        healthy = not any(issue.startswith("error:") for issue in issues)
        return LintResult(True, healthy, not issues if strict else None, tuple(issues))
