"""Plain Markdown episodes with an optional small frontmatter subset."""
import csv
import json
import os
from pathlib import Path
import re
from textwrap import dedent


class SecretDetectedError(ValueError):
    pass


_COMPONENT = r"""[^\s/\\'"`()\[\]{}<>,;:!?，。；：（）【】、！？“”‘’]+"""
PRIVATE_LOCATION = re.compile(
    rf"(?P<home>(?:[a-z]:[\\/]+users|/(?:users|home))[\\/]+{_COMPONENT})(?<!\.)|"
    rf"\b(?:desktop|laptop)-[a-z0-9]{{5,}}(?:[\\/]+{_COMPONENT})?\b", re.I
)
_PRIVATE = re.compile(r"-----BEGIN (?:[\w-]+ )*PRIVATE KEY(?: BLOCK)?-----", re.I)
_PREFIX = re.compile(r"""(?x)
    (?<![A-Za-z0-9])(?:(?:sk-|gh[pousr]_|xox[baprs]-)[\w-]{12,}|
    (?:AKIA|ASIA)[A-Z0-9]{16}|AIza[\w-]{35}|github_pat_\w{20,})
""")
_USERINFO = re.compile(r"\bhttps?://[^/\s:@]+:([^/\s@]{6,})@", re.I)
_AUTH = re.compile(r"""(?ix)
    (?:\bAuthorization["']?\s*[:=]\s*["']?(?:[A-Za-z]+\s+)?|\bBearer\s+)["']?
    ([\w.+/=-]{8,})
""")
_ASSIGN = re.compile(r"""(?ix)
    (?<![a-z0-9])(?:[a-z0-9]+[_-])*
    (?:api[_-]?key|app[_-]?secret|client[_-]?secret|password|passwd|access[_-]?token|
       refresh[_-]?token|auth[_-]?token|secret[_-]?key|secret|token)
    ["']?\s*[:=]\s*
    (?:"([^"\r\n]+)"|'([^'\r\n]+)'|([^\s,;'"<>，。；：、！？]+))
""")
_SAFE = re.compile(r"""(?ix)
    [a-f0-9]{40}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}|
    (?:ctx|task|cli|on)_[\w-]+|x+|\*+|\$\{?[\w.:-]+\}?|
    (?:redacted|placeholder|masked|changeme|your[_-][\w-]+|\[redacted\]|<[\w.-]+>)|
    \{\{(?:placeholder|secret_[\w-]+)\}\}
""")


def redact_locations(text):
    return PRIVATE_LOCATION.sub(lambda m: "~" if m["home"] else "<host>", text)


def check_secrets(text):
    """Return finding types only. Never echo the matched values."""
    text = text.replace('\\"', '"')
    hits = []
    if _PRIVATE.search(text):
        hits.append("private key")
    if _PREFIX.search(text):
        hits.append("credential prefix")
    for name, pattern, minimum in (("authorization", _AUTH, 8), ("credential assignment", _ASSIGN, 8),
                                   ("URL credentials", _USERINFO, 6)):
        for match in pattern.finditer(text):
            value = match[match.lastindex].strip()
            if pattern is _ASSIGN and match[3]:
                value = value.strip("`()[].,;，。；：（）【】、！？“”‘’")
                if not value.startswith("{{"):
                    value = value.strip("{}")
            if len(value) >= minimum and not _SAFE.fullmatch(value):
                hits.append(name)
                break
    return hits


def atomic_write(path, text, *, overwrite=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive staging serializes writers to this name without exposing partial content.
    temp = path.with_name("." + path.name + ".tmp")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            if not overwrite and os.path.lexists(path):
                raise FileExistsError(str(path))
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise


def serialize_capsule(metadata, body):
    fields = []
    for key, value in metadata.items():
        if not re.fullmatch(r"[\w-]+", key):
            raise ValueError("invalid frontmatter key")
        if value is not None:
            fields.append(f"{key}: {json.dumps(value, ensure_ascii=False)}")
    return "---\n" + "\n".join(fields) + "\n---\n\n" + body.strip() + "\n"


def write_capsule(path, metadata, body, *, overwrite=False):
    text = serialize_capsule(metadata, body)
    hits = check_secrets(text)
    if hits:
        raise SecretDetectedError(", ".join(hits))
    atomic_write(path, text, overwrite=overwrite)


def _unquote(raw):
    match = re.fullmatch(r"'((?:[^']|'')*)'", raw)
    return match[1].replace("''", "'") if match else raw


def _value(raw):
    if raw.startswith(('"', '[')):
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, (str, list)):
                return parsed
        except ValueError:
            pass
    if raw.startswith("[") and raw.endswith("]"):
        try:
            return [_unquote(s.strip()) for s in next(csv.reader([raw[1:-1]], skipinitialspace=True))]
        except csv.Error:
            return raw
    return _unquote(raw)


def parse_capsule(path):
    path = Path(path)
    text = path.read_text(encoding="utf-8-sig")
    meta = {}
    header = re.match(r"\A---[ \t]*\n(.*?)^---[ \t]*(?:\n|$)", text, re.S | re.M)
    if header:
        key = None
        lines = header[1].splitlines()
        index = 0
        while index < len(lines):
            line = lines[index]
            index += 1
            if key and re.match(r"^\s*-\s+", line):
                meta[key].append(_value(line.strip()[1:].strip()))
            elif match := re.match(r"^([\w-]+):\s*(.*)$", line):
                key, raw = match.groups()
                raw = raw.strip()
                if raw in ("|", ">"):
                    start = index
                    while index < len(lines) and (not lines[index] or lines[index][0].isspace()):
                        index += 1
                    block = dedent("\n".join(lines[start:index])).strip("\n")
                    meta[key] = block if raw == "|" else re.sub(r"(?<!\n)\n(?!\n)", " ", block)
                else:
                    meta[key] = _value(raw) if raw else []
                if raw:
                    key = None
    body = text[header.end():] if header else text
    first = next((line.lstrip("# ").strip() for line in body.splitlines() if line.strip()), "")
    date = re.match(r"\d{4}-\d\d-\d\d", path.stem)
    defaults = {"id": path.stem, "project": path.parent.name, "date": date[0] if date else "",
                "summary": first[:180] or path.stem, "status": "", "commit_sha": "",
                "context_scope": "", "session_scope": ""}
    for key, default in defaults.items():
        if not isinstance(meta.get(key), str) or not meta[key].strip():
            meta[key] = default
    for key in ("supersedes", "anchors", "artifacts"):
        values = meta.get(key, [])
        meta[key] = [str(v) for v in (values if isinstance(values, list) else [values]) if v]
    # ``session_scope`` was the first on-disk spelling.  Keep reading it while
    # making ``context_scope`` the canonical field for new adapters.
    scope = meta.get("context_scope") or meta.get("session_scope") or ""
    meta["context_scope"] = scope
    meta["session_scope"] = scope
    return {**meta, "body": body.strip(), "text": text, "path": path, "superseded_by": []}


def episode_scope(record):
    """Return an episode's canonical context scope, if it has one."""

    return record.get("context_scope") or record.get("session_scope") or ""


def load_episodes(episodes_dir, *, errors=None):
    records = {}
    for path in sorted(Path(episodes_dir).rglob("*.md")):
        try:
            if not path.resolve().is_relative_to(Path(episodes_dir).resolve()):
                raise ValueError("episode outside library")
            episode = parse_capsule(path)
            if episode["id"] in records:
                raise ValueError("duplicate id")
            records[episode["id"]] = episode
        except (OSError, ValueError) as exc:
            if errors is None:
                raise
            name = "[redacted]" if check_secrets(path.name) else path.name
            errors.append(f"{name}: {type(exc).__name__}")
    dangling = []
    for record in records.values():
        for old in dict.fromkeys(record["supersedes"]):
            if old in records:
                records[old]["superseded_by"].append(record["id"])
            else:
                dangling.append({"id": record["id"], "supersedes": old})
    return list(records.values()), dangling


def supersedes_cycles(episodes):
    """Return closed paths for DFS back edges, even in chains deeper than the recursion limit."""
    edges = {r["id"]: dict.fromkeys(r["supersedes"]) for r in episodes}
    done, cycles = set(), []
    for start in edges:
        if start in done:
            continue
        active = {start: 0}
        stack = [(start, iter(edges[start]))]
        while stack:
            node, children = stack[-1]
            child = next(children, None)
            if child is None:
                done.add(node)
                del active[node]
                stack.pop()
            elif child in active:
                cycles.append([key for key, _ in stack[active[child]:]] + [child])
            elif child in edges and child not in done:
                active[child] = len(stack)
                stack.append((child, iter(edges[child])))
    return cycles
