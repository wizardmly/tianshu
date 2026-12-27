"""Manage and search a local OKF vault."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))
from core.context_guard import BoundaryError, authorize_cross_scope
from core.session_scope import context_role, current_scope


class RecallAccessError(ValueError):
    """The requested recall is outside the active context boundary."""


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


def _access_flags(parser):
    parser.add_argument("--scope", "--context-scope", dest="scope")
    parser.add_argument("--role", "--context-role", choices=("main", "child"))
    parser.add_argument("--allow-cross-scope", "--authorize-cross-scope", "--cross-scope",
                        "--authorize", dest="allow_cross_scope", action="store_true")
    parser.add_argument("--requirement", "--requirement-id")
    parser.add_argument("--workspace")
    parser.add_argument("--repo", "--repository", dest="repo")
    parser.add_argument("--expected-branch")
    parser.add_argument("--expected-commit", "--expected-head", dest="expected_commit")


def main(argv=None, *, engine=None):
    from core.memory_service import MemoryService

    common = argparse.ArgumentParser(add_help=False, argument_default=argparse.SUPPRESS, allow_abbrev=False)
    common.add_argument("--root", type=lambda v: Path(v).expanduser())
    common.add_argument("--vault", type=lambda v: Path(v).expanduser())
    common.add_argument("--json", action="store_true")
    parser = argparse.ArgumentParser(description=__doc__, parents=[common], allow_abbrev=False)
    commands = parser.add_subparsers(dest="action", required=True)

    def action(name):
        return commands.add_parser(name, parents=[common], allow_abbrev=False)

    action("init").add_argument("--force", action="store_true")
    status = action("status")
    _access_flags(status)
    status.add_argument("--check-upstream", action="store_true")
    for name in ("query", "list"):
        query = action(name)
        _access_flags(query)
        query.add_argument("query_text", nargs="?", default="")
        query.add_argument("--query")
        query.add_argument("--limit", type=int, default=10 if name == "query" else sys.maxsize)
        query.add_argument("--expand-hops", type=int, choices=(0, 1), default=1)
        query.add_argument("--include-raw", action="store_true", default=name == "list")
        query.add_argument("--project")
        query.add_argument("--prefer-project")
    show = action("show")
    _access_flags(show)
    show.add_argument("target")
    check = action("check")
    _access_flags(check)
    check.add_argument("--strict", action="store_true")
    if engine is None:
        migrate = action("migrate-legacy")
        migrate.add_argument("--legacy-dir", type=Path)
        migrate.add_argument("--dry-run", action="store_true")
        migrate.add_argument("--force", action="store_true")
    argv = list(sys.argv[1:] if argv is None else argv)
    _, rest = common.parse_known_args(argv)
    if not rest or (rest[0].startswith("-") and rest[0] not in ("-h", "--help")):
        argv.insert(0, "list")
    args = parser.parse_args(argv)
    service = MemoryService(getattr(args, "root", ROOT), getattr(args, "vault", None), engine)
    failed = False
    try:
        if args.action == "init":
            result = service.init(force=args.force)
        elif args.action == "status":
            result = service.status(check_upstream=args.check_upstream, access_args=args)
        elif args.action in ("query", "list"):
            if args.limit < 1:
                parser.error("--limit must be positive")
            result = service.query(args.query if args.query is not None else args.query_text,
                                   access_args=args, limit=args.limit, expand_hops=args.expand_hops,
                                   include_raw=args.include_raw, project=args.project, prefer_project=args.prefer_project)
        elif args.action == "check":
            result = service.check(strict=args.strict, access_args=args)
            failed = not result["ok"]
        elif args.action == "show":
            result = service.show(args.target, access_args=args)
        else:
            result = service.migrate_legacy_episodes(legacy_dir=args.legacy_dir, dry_run=args.dry_run, force=args.force)
            failed = bool(result["rejected"])
    except RecallAccessError as exc:
        parser.error(str(exc))
    except (OSError, ValueError, RuntimeError) as exc:
        failed = True
        result = {"error": "note unavailable" if args.action == "show" else type(exc).__name__}
    print(json.dumps(result, ensure_ascii=False, indent=None if getattr(args, "json", False) else 2))
    return int(failed)


if __name__ == "__main__":
    # Use the same exception class in the CLI and the application service.
    from core.recall import main as run
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    raise SystemExit(run())
