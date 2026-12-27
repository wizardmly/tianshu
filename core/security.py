# SPDX-License-Identifier: MIT
"""Shared data-loss prevention checks and filesystem boundary."""
import os
from pathlib import Path, PureWindowsPath
import re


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


def private_terms(environ=None):
    env = os.environ if environ is None else environ
    return [word.strip().casefold() for word in re.split(r"[,;\n]", env.get("AGENT_CORE_PRIVATE_TERMS", ""))
            if word.strip()]


def is_unsafe(text, terms=()):
    return bool(check_secrets(text) or PRIVATE_LOCATION.search(text)
                or any(term in text.casefold() for term in terms))


_DEVICE = re.compile(r"(?:con|prn|aux|nul|conin\$|conout\$|(?:com|lpt)[0-9¹²³])", re.I)


def safe_path(root, relative):
    """Validate a portable relative name before joining, even on POSIX."""
    base = Path(root).expanduser().resolve()
    name = str(relative).replace("\\", "/")
    if PureWindowsPath(name).anchor:
        raise ValueError("absolute path")
    target = base
    for part in name.split("/"):
        if (not part or part.endswith((".", " ")) or _DEVICE.fullmatch(part.split(".")[0].rstrip())
                or re.search(r'[<>:"|?*\x00-\x1f]', part)):
            raise ValueError("invalid path component")
        if target.exists() and not target.is_dir():
            raise ValueError("invalid parent")
        target /= part
        if target.is_symlink() or getattr(target, "is_junction", lambda: False)():
            raise ValueError("linked path")
    resolved = target.resolve()
    if resolved != target or not resolved.is_relative_to(base):
        raise ValueError("path escaped root")
    return target


def walk_files(root, errors, *, markdown_only=False, subdir=None):
    """Only the caller-selected root may traverse links, never a subtree within it."""
    try:
        base = Path(root).expanduser().resolve()
        directory = safe_path(base, subdir) if subdir is not None else base
        if not directory.exists():
            return
        if not directory.is_dir():
            raise ValueError("invalid directory")
    except (ValueError, OSError, RuntimeError):
        errors.append("invalid directory")
        return
    for parent, dirs, files in os.walk(directory, onerror=lambda _: errors.append("unreadable directory")):
        dirs.sort()
        for part in [*dirs, *sorted(files)]:
            is_dir = part in dirs
            if not is_dir and markdown_only and not part.lower().endswith(".md"):
                continue
            relative = (Path(parent) / part).relative_to(base)
            try:
                path = safe_path(base, relative)
                if not is_dir:
                    if not path.is_file():
                        raise ValueError("invalid file")
                    yield path
            except (ValueError, OSError, RuntimeError):
                errors.append(f"{relative.as_posix()}: unsafe path")
                if is_dir:
                    dirs.remove(part)
