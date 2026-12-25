"""Scan shared episodes locally. The index is disposable and built in memory."""
import argparse
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))
from core.capsule import check_secrets, episode_scope, load_episodes, supersedes_cycles
from core.context_guard import BoundaryError, authorize_cross_scope
from core.session_scope import context_role, current_scope


FIELDS = "id date project status superseded_by commit_sha summary anchors".split()


class RecallAccessError(ValueError):
    """The requested recall is outside the active context boundary."""


def query_terms(query):
    terms = set(re.findall(r"[a-z0-9][a-z0-9_.-]*", query.casefold()))
    for chunk in re.findall(r"[\u4e00-\u9fff]+", query):
        if len(chunk) <= 6:
            terms.add(chunk)
        terms.update(chunk[i:i + 2] for i in range(len(chunk) - 1))
    return terms


def score(record, terms):
    title = " ".join([record["id"], record["summary"], *record["anchors"]]).casefold()
    detail = " ".join([record["project"], record["body"], record["commit_sha"]]).casefold()
    return sum(3 * (term in title) + (term in detail) for term in terms)


def format_row(row):
    fields = []
    for key, value in row.items():
        if isinstance(value, list):
            value = ", ".join(value)
        value = " ".join(value.split())
        if key == "superseded_by" and value:
            value = f"{key}={value}"
        fields.append(value)
    return " | ".join(fields)


def resolve_access(args, *, environ=None):
    """Resolve the scope visible to a recall command.

    Main chats retain global recall.  Child chats are forced to their current
    scope unless an explicit cross-scope authorization is accompanied by a
    fresh requirement boundary receipt.
    """

    host_role = context_role(environ)
    # A host-declared child boundary cannot be widened by a command-line role
    # flag.  The explicit flag remains useful in isolated tests and adapters
    # where the host has no role marker.
    role = "child" if host_role == "child" else (getattr(args, "role", None) or host_role)
    requested = getattr(args, "scope", None)
    active = current_scope(environ)
    if role == "main":
        if requested in (None, "all", "global", "*"):
            return None, None
        if requested == "current":
            if not active:
                raise RecallAccessError("--scope current requires an Orca or Codex context scope")
            return active, None
        return requested, None

    if role != "child":
        raise RecallAccessError("context role must be main or child")
    if not active:
        raise RecallAccessError("child recall requires an active context_scope")
    if requested in (None, "current"):
        return active, None
    if requested == active:
        return active, None
    if not getattr(args, "allow_cross_scope", False):
        raise RecallAccessError(
            "cross-scope recall requires --allow-cross-scope and a verified requirement boundary"
        )
    missing = [name for name in ("requirement", "workspace", "repo", "expected_branch", "expected_commit")
               if not getattr(args, name, None)]
    if missing:
        raise RecallAccessError("cross-scope authorization missing: " + ", ".join(missing))
    try:
        receipt = authorize_cross_scope(
            requirement=args.requirement,
            workspace=args.workspace,
            repo=args.repo,
            expected_branch=args.expected_branch,
            expected_commit=args.expected_commit,
        )
    except BoundaryError as exc:
        raise RecallAccessError(f"cross-scope boundary rejected: {exc}") from exc
    return None if requested in ("all", "global", "*") else requested, receipt


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=lambda value: Path(value).expanduser(), default=ROOT)
    parser.add_argument("action", choices=["list", "show", "check"], nargs="?", default="list")
    parser.add_argument("id", nargs="?")
    parser.add_argument("--project")
    parser.add_argument("--prefer-project")
    parser.add_argument("--scope", "--context-scope", dest="scope",
                        help="memory scope, 'current', or 'all'")
    parser.add_argument("--role", "--context-role", choices=("main", "child"),
                        help="host context role; child defaults to current scope")
    parser.add_argument("--allow-cross-scope", "--authorize-cross-scope", "--cross-scope",
                        "--authorize", dest="allow_cross_scope",
                        action="store_true", help="authorize a child to read another scope")
    parser.add_argument("--requirement", "--requirement-id")
    parser.add_argument("--workspace")
    parser.add_argument("--repo", "--repository", dest="repo")
    parser.add_argument("--expected-branch")
    parser.add_argument("--expected-commit", "--expected-head", dest="expected_commit")
    parser.add_argument("--query", default="")
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if (args.action == "show") != bool(args.id) or args.limit < 1:
        parser.error("show requires one id, list/check take none, limit must be positive")
    try:
        selected_scope, receipt = resolve_access(args)
    except RecallAccessError as exc:
        parser.error(str(exc))

    directory = args.root / "memory" / "episodes"
    if not directory.is_dir():
        parser.error("missing memory/episodes")
    errors = []
    episodes, dangling = load_episodes(directory, errors=errors)
    if selected_scope is not None:
        episodes = [r for r in episodes if episode_scope(r) == selected_scope]
        visible_ids = {r["id"] for r in episodes}
        for record in episodes:
            record["superseded_by"] = [item for item in record["superseded_by"]
                                        if item in visible_ids]
        dangling = [link for link in dangling
                     if any(r["id"] == link["id"] for r in episodes)]
    links = {"dangling_supersedes": dangling}
    if receipt:
        links["authorization"] = receipt
    if args.action == "check" or (args.action == "list" and args.json):
        links["supersedes_cycles"] = supersedes_cycles(episodes)
    if args.action == "check":
        for record in episodes:
            hits = check_secrets(record["text"])
            if hits:
                name = record["path"].relative_to(directory).as_posix()
                if check_secrets(name):
                    name = "[redacted]"
                errors.append(f"{name}: secret detected: " + ", ".join(hits))
        report = {"checked": len(episodes), "errors": errors, **links}
        print(json.dumps(report, ensure_ascii=False))
        return int(bool(errors or any(links.values())))
    if errors:
        print("unreadable or duplicate episodes:", *errors, sep="\n", file=sys.stderr)
        return 1
    if args.action == "show":
        for record in episodes:
            if record["id"] == args.id:
                if args.json:
                    print(json.dumps({k: v for k, v in record.items() if k not in ("text", "path")},
                                     ensure_ascii=False))
                    return 0
                if record["superseded_by"]:
                    print("⚠ 已被替代 / superseded_by:", ", ".join(record["superseded_by"]))
                print(record["text"], end="")
                return 0
        print("episode not found", file=sys.stderr)
        return 1

    terms = query_terms(args.query)
    if args.project:
        episodes = [r for r in episodes if r["project"] == args.project]

    def rank(record):
        relevance = score(record, terms)
        preferred = record["project"] == args.prefer_project and (not terms or relevance > 0)
        return relevance, preferred, record["date"]

    episodes.sort(key=rank, reverse=True)
    rows = [{key: record[key] for key in FIELDS} for record in episodes[:args.limit]]
    if args.json:
        print(json.dumps({"episodes": rows, **links}, ensure_ascii=False))
    else:
        for row in rows:
            print(format_row(row))
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
