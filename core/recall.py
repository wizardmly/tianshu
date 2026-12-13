"""Scan shared episodes locally. The index is disposable and built in memory."""
import argparse
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))
from core.capsule import check_secrets, load_episodes, supersedes_cycles


FIELDS = "id date project status superseded_by commit_sha summary anchors".split()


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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=lambda value: Path(value).expanduser(), default=ROOT)
    parser.add_argument("action", choices=["list", "show", "check"], nargs="?", default="list")
    parser.add_argument("id", nargs="?")
    parser.add_argument("--project")
    parser.add_argument("--prefer-project")
    parser.add_argument("--query", default="")
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if (args.action == "show") != bool(args.id) or args.limit < 1:
        parser.error("show requires one id, list/check take none, limit must be positive")

    directory = args.root / "memory" / "episodes"
    if not directory.is_dir():
        parser.error("missing memory/episodes")
    errors = []
    episodes, dangling = load_episodes(directory, errors=errors)
    links = {"dangling_supersedes": dangling}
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
