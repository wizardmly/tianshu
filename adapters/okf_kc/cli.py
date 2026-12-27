"""Inspect, mirror, search or check the local memory vault."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))

from adapters.okf_kc import OkfKcEngine
from core.memory_service import MemoryService, default_vault_path
from core.recall import RecallAccessError


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=lambda v: Path(v).expanduser(), default=ROOT)
    parser.add_argument("--vault", type=lambda v: Path(v).expanduser())
    actions = parser.add_subparsers(dest="action", required=True)
    status = actions.add_parser("status")
    status.add_argument("--check-upstream", action="store_true")
    sync = actions.add_parser("sync-raw")
    sync.add_argument("--dry-run", action="store_true")
    sync.add_argument("--force", action="store_true")
    query = actions.add_parser("query")
    query.add_argument("query")
    query.add_argument("--limit", type=int, default=10)
    query.add_argument("--expand-hops", type=int, choices=(0, 1), default=1)
    query.add_argument("--include-raw", action="store_true")
    query.add_argument("--project")
    query.add_argument("--prefer-project")
    query.add_argument("--role", choices=("main", "child"))
    query.add_argument("--scope")
    query.add_argument("--allow-cross-scope", action="store_true")
    query.add_argument("--requirement")
    query.add_argument("--workspace")
    query.add_argument("--repo")
    query.add_argument("--expected-branch")
    query.add_argument("--expected-commit")
    check = actions.add_parser("check")
    check.add_argument("--strict", action="store_true")
    for sub in (status, sync, query, check):
        sub.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    service = MemoryService(args.root, default_vault_path(args.root, args.vault), OkfKcEngine())
    failed = False
    if args.action == "status":
        result = service.status(check_upstream=args.check_upstream)
    elif args.action == "sync-raw":
        result = service.sync_raw(dry_run=args.dry_run, force=args.force)
        failed = bool(result["rejected"])
    elif args.action == "query":
        if args.limit < 1:
            parser.error("--limit must be positive")
        try:
            result = service.query(args.query, access_args=args, limit=args.limit, expand_hops=args.expand_hops,
                                   include_raw=args.include_raw, project=args.project, prefer_project=args.prefer_project)
        except RecallAccessError as exc:
            parser.error(str(exc))
    else:
        result = service.check(strict=args.strict)
        failed = not result["ok"]
    print(json.dumps(result, ensure_ascii=False, indent=None if args.json else 2))
    return int(failed)


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
