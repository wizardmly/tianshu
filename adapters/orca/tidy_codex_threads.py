"""Group Orca workers in the Codex sidebar and name untitled threads on demand."""
import argparse
from contextlib import closing, contextmanager, suppress
import getpass
from hashlib import sha256
import json
import os
from pathlib import Path
import posixpath
import queue
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import quote

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from core.security import check_secrets, redact_locations

PREAMBLE = "You are working inside Orca"


def normalize_path(raw):
    path = str(raw or "").replace("\\", "/")
    if path.startswith("//?/"):
        path = path[4:]
        if path[:4].upper() == "UNC/":
            path = "//" + path[4:]
    return posixpath.normpath(path) if path else ""


def under_bots(cwd, bots):
    path, base = normalize_path(cwd), normalize_path(bots)
    if os.name == "nt" or re.match(r"^(?:[A-Za-z]:/|//)", base):
        path, base = path.casefold(), base.casefold()
    return bool(base) and path.startswith(base.rstrip("/") + "/")


def summary(text):
    parts = re.split(r"(?im)^===\s*TASK\s*===\s*$", text, maxsplit=1)
    text = re.sub(r"(?ms)^```.*?^```[^\n]*", "", parts[-1])
    first = heading = ""
    task = len(parts) > 1
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith((PREAMBLE, "Your coordinator", "Your task ID", "Your Orca session",
                                        "The coordinator", "Use task-update", "Do only this task",
                                        "Terminals you open", "orca ", "[Orca:", "===", "---")):
            continue
        is_heading = line.startswith("#")
        line = line.lstrip("# ").replace("`", "").replace("**", "")
        line = re.sub(r"(?<!\w)(\*|__|_)(.+?)\1(?!\w)", r"\2", line)
        line = " ".join(line.split())
        if not line or line.startswith(("CLI COMMANDS", "Role &", "Strict Workspace", "AGENTS.md")):
            continue
        if re.fullmatch(r"Task[:：]?", line, re.I):
            task = True
            continue
        if not first and (line == "Look around" or line.startswith("Look around:")):
            return "Look around"
        if task or re.match(r"Task[:：]", line, re.I):
            return re.sub(r"^Task[:：]\s*", "", line, flags=re.I)
        if is_heading and not heading:
            heading = line
        first = first or line
    return heading or first or "Orca Worker"


def new_name(cwd, name, message):
    name = (name or "").strip()
    if name and name != "Look around" and not name.startswith((PREAMBLE, "[Orca:")):
        return None
    folder = posixpath.basename(redact_locations(normalize_path(cwd)).rstrip("/")) or "orca"
    title = name if name == "Look around" else summary(message or "")
    if check_secrets(folder):
        folder = "orca"
    if check_secrets(title):
        title = "Orca Worker"
    label = f"[{folder[:32]}] {redact_locations(title)}"
    if len(label) > 90:
        label = label[:89].rstrip() + "…"
    return None if label == name else label


def state_db(home):
    def version(path):
        suffix = path.stem.removeprefix("state_")
        return (int(suffix) if suffix.isdecimal() else -1, path.name)

    files = (p for p in home.glob("state_*.sqlite") if p.is_file())
    path = max(files, key=version, default=None)
    if path is None:
        raise ValueError("No Codex state database found. Check --codex-home.")
    return path


def sqlite_uri(path):
    path = quote(normalize_path(path), safe="/:")
    prefix = "file:////" if path.startswith("//") else "file:///"
    return prefix + path.lstrip("/") + "?mode=ro"


def pending_threads(home, bots, section):
    uri = sqlite_uri(state_db(home).resolve())
    pending = []
    with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db:
        # Explicit projections validate the schema even when both tables are empty.
        row = db.execute("SELECT id FROM thread_sections WHERE name = ?", (section,)).fetchone()
        rows = db.execute("""SELECT id, originator, cwd, name, title, first_user_message, thread_section_id
                             FROM threads WHERE archived = 0""")
        for tid, origin, cwd, name, title, message, current in rows:
            if not (origin == "orca_desktop" or under_bots(cwd, bots) or (title or "").startswith(PREAMBLE)):
                continue
            if not isinstance(tid, str) or not re.fullmatch(r"[\w.-]+", tid) or check_secrets(tid):
                raise ValueError("Invalid Codex thread ID")
            move = row is None or current != row[0]
            rename = new_name(cwd, name, message or title)
            if move or rename:
                pending.append({"id": tid, "move": move, "name": rename})
    return row is None, pending


@contextmanager
def lock(home):
    user = os.getuid() if hasattr(os, "getuid") else quote(getpass.getuser(), safe="")
    digest = sha256(normalize_path(home.resolve()).encode()).hexdigest()[:16]
    path = Path(tempfile.gettempdir()) / f"tianshu-orca-tidy-{user}-{digest}.lock"
    fd = os.open(path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(fd, "r+b") as handle:
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError("Cannot lock sidebar. Another tidy may be running.") from exc
        try:
            yield
        finally:
            if os.name == "nt":
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


class RpcError(RuntimeError):
    pass


@contextmanager
def app_server(home):
    exe = shutil.which("codex") or shutil.which("codex", path=str(Path.home() / ".local" / "bin"))
    if not exe:
        raise RuntimeError("Codex CLI unavailable. Check PATH.")
    lines = queue.Queue()

    def read():
        try:
            for line in proc.stdout:
                lines.put(line)
        finally:
            lines.put(None)

    request_id = 0

    def call(method, params):
        nonlocal request_id
        request_id += 1
        request = {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
        proc.stdin.write(json.dumps(request) + "\n")
        proc.stdin.flush()
        deadline = time.monotonic() + 15
        while True:
            remaining = deadline - time.monotonic()
            try:
                if remaining <= 0:
                    raise queue.Empty
                line = lines.get(timeout=remaining)
            except queue.Empty:
                raise RuntimeError(f"{method} timed out") from None
            if line is None:
                raise RuntimeError(f"Codex closed stdout during {method}")
            if not line.strip():
                continue
            reply = json.loads(line)
            if reply.get("id") != request_id or "method" in reply:
                continue
            if reply.get("error") is not None:
                raise RpcError(f"{method} failed")
            return reply["result"]

    proc = subprocess.Popen([exe, "app-server", "--listen", "stdio://"], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding="utf-8", errors="replace",
                            env=dict(os.environ, CODEX_HOME=str(home)),
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    try:
        call("initialize", {"clientInfo": {"name": "tianshu-orca-tidy", "version": "1.0.0"},
                            "capabilities": {"experimentalApi": True}})
        proc.stdin.write('{"jsonrpc":"2.0","method":"initialized","params":{}}\n')
        proc.stdin.flush()
        yield call
    finally:
        with suppress(OSError):
            proc.stdin.close()
        try:
            for stop in (proc.terminate, proc.kill):
                try:
                    proc.wait(timeout=2)
                    break
                except subprocess.TimeoutExpired:
                    stop()
            else:
                proc.wait(timeout=2)
        finally:
            # A wrapper's child can still hold the pipe and the reader's stream lock.
            reader.join(timeout=1)
            if not reader.is_alive():
                proc.stdout.close()


def section_id(call, section):
    sections = call("threadSection/list", {})["data"]
    if not isinstance(sections, list):
        raise RuntimeError("Invalid section list")
    target = next((s for s in sections if s["name"] == section), None)
    if target is None:
        created = call("threadSection/create", {"name": section, "appearance": None})
        target = created.get("section", created)
    sid = target["id"]
    if not isinstance(sid, str) or not sid.strip():
        raise RuntimeError("Invalid section ID")
    return sid


def apply_changes(call, section, pending, result):
    if any(item["move"] for item in pending):
        sid = section_id(call, section)
    for item in pending:
        tid = item["id"]
        if item["move"]:
            try:
                call("thread/section/move", {"threadId": tid, "sectionId": sid})
                result["moved"] += 1
            except RpcError as exc:
                result["errors"].append(f"{tid}: {exc}")
        if item["name"]:
            try:
                call("thread/name/set", {"threadId": tid, "name": item["name"]})
                result["renamed"] += 1
            except RpcError as exc:
                result["errors"].append(f"{tid}: {exc}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--section", default="Orca Workers")
    parser.add_argument("--codex-home", type=Path)
    parser.add_argument("--orca-bots-dir", type=Path, default=Path.home() / ".orca" / "bots")
    parser.add_argument("--dry-run", action="store_true", help="preview changes without starting Codex")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    result = {"pending": 0, "moved": 0, "renamed": 0, "errors": []}
    try:
        home = args.codex_home or Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
        home = home.expanduser().resolve()
        if not args.section.strip() or check_secrets(args.section):
            raise ValueError("Invalid section name")
        bots = args.orca_bots_dir.expanduser()
        if not bots.is_absolute():
            bots = bots.resolve()
        with lock(home):
            missing, pending = pending_threads(home, bots, args.section)
            result["pending"] = len(pending)
            if args.dry_run:
                result["section"] = redact_locations(args.section)
                result["would_create_section"] = missing and bool(pending)
                result["changes"] = pending
            if pending and not args.dry_run:
                with app_server(home) as call:
                    apply_changes(call, args.section, pending, result)
    except sqlite3.Error:
        result["errors"].append("Unreadable or incompatible Codex state database. Check schema and access.")
    except (OSError, subprocess.SubprocessError, KeyError, TypeError, AttributeError, json.JSONDecodeError) as exc:
        result["errors"].append("Cannot read state or communicate with Codex: " + type(exc).__name__)
    except (RuntimeError, ValueError) as exc:
        result["errors"].append(str(exc))
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        if result.get("changes"):
            print("Create section" if result["would_create_section"] else "Section", result["section"])
        for change in result.get("changes", []):
            print(change["id"], "move" if change["move"] else "", change["name"] or "")
        print(f"Planned {result['pending']}, moved {result['moved']}, renamed {result['renamed']}")
        for error in result["errors"]:
            print(error, file=sys.stderr)
    return int(bool(result["errors"]))


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
