"""Export an Orca item or saved item list to local Markdown, one way only."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))
from core.capsule import (PRIVATE_LOCATION, SecretDetectedError, atomic_write, check_secrets,
                          redact_locations, serialize_capsule)
from core.memory_service import mirror_episode_to_vault
from core.session_scope import current_scope


def read_items(args):
    if args.item is not None:
        exe = os.environ.get("ORCA_CLI_COMMAND") or shutil.which("orca") or "orca"
        cmd = [exe, "bot", "item", "show", str(args.item), "--json"]
        data = json.loads(subprocess.run(cmd, capture_output=True, check=True,
                                         encoding="utf-8", errors="replace", timeout=30).stdout)
    else:
        data = json.loads((args.from_file or args.from_list).read_text(encoding="utf-8-sig"))
    result = data.get("result", data) if isinstance(data, dict) else data
    if args.from_list:
        items = result["items"] if isinstance(result, dict) else result
        if not isinstance(items, list):
            raise ValueError("invalid item list")
        return items
    if "item" in result:
        return [{**result["item"], "events": result.get("events", result["item"].get("events"))}]
    return [result]


def moment(value):
    if isinstance(value, (int, float)) or str(value).isdigit():
        stamp = float(value)
        if stamp > 10**11:
            stamp /= 1000
        return datetime.fromtimestamp(stamp, timezone.utc)
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def day(value):
    return None if value is None or value == "" else moment(value).date().isoformat()


def link_time(link):
    for key in ("settledAt", "startedAt"):
        if link.get(key) is not None:
            try:
                return moment(link[key]).timestamp()
            except (OSError, ValueError, TypeError, OverflowError):
                continue
    return 0


def valid_project(name):
    return (bool(re.fullmatch(r"[\w.-]+", name)) and not name.endswith(".")
            and len(name.encode("utf-8")) <= 255 and not PRIVATE_LOCATION.search(name)
            and not re.fullmatch(r"(?i)(?:con|prn|aux|nul|com\d|lpt\d)(?:\..*)?", name))


def project_name(item):
    title = item.get("title") or ""
    text = title + "\n" + (item.get("description") or "")
    match = re.search(r"""(?:项目|仓库|\bproject|\brepo)\s*[:：=]\s*['"`]?([^\s,;，。；'"`()（）]+)""",
                      text, re.I)
    if not match:
        match = re.match(r"\s*[\[【]([\w.-]+)[】\]]", title)
    if match and not re.search(r"[/\\]", match[1]):
        name = match[1]
    else:
        workspace = item.get("workspace") or item.get("worktree") or item.get("repo") or ""
        if isinstance(workspace, dict):
            name = workspace.get("name")
            workspace = workspace.get("path") or ""
        else:
            name = workspace if isinstance(workspace, str) and not re.search(r"[/\\]", workspace) else None
        if not isinstance(name, str) or not name:
            match = re.search(r"\b(?:workspaces|repos|projects)[/\\]+([\w.-]+)",
                              f"{workspace}\n{text}", re.I)
            name = match[1] if match else ""
    name = name.strip().rstrip(".,;，。；：）")
    return name if valid_project(name) else "_general"


def evidence(item):
    for event in item.get("events") or []:
        data = event.get("data") or {}
        yield data.get("text") or event.get("text") or event.get("comment") or ""
    for link in sorted(item.get("links") or [], key=link_time):
        report = link.get("report") or {}
        if isinstance(report, str):
            yield report
        else:
            yield "\n".join([report.get("subject") or "", report.get("body") or ""])


def clean(text, limit=320):
    text = " ".join(redact_locations(text).split())
    return text[:limit] + ("…" if len(text) > limit else "")


def review_clues(reports):
    clues = {}
    for report in reports:
        for line in report.splitlines():
            line = line.strip()
            if line.startswith("#") or line.endswith((":", "：")):
                continue
            line = re.sub(r"^(?:[-*+]\s+)+", "", line).lstrip("# ")
            if re.fullmatch(r"(?:首审|一审|审查|盲审|review|裁决|缺陷|踩坑|风险)(?:中|报告)?", line, re.I):
                continue
            finding = re.search(r"缺陷|(?<!待)裁决|踩坑|坑点|误删|漏检|复现|退回|回归(?!测试)|测试失败|"
                                r"^P[012]\s|P[012]\s*[:：]|\bbug\b", line, re.I)
            if not finding:
                if not re.search(r"首审|一审|审查|盲审|坑|回归|失败|风险|P[012]|review|bug", line, re.I):
                    continue
                if re.search(r"拉起|启动|派发|等待|进行中|正在|开始|完成|通过|收口|已提交|"
                             r"\b(?:started|pending|in progress|completed)\b", line, re.I):
                    continue
            clues[clean(line)] = bool(finding)
    return sorted(clues, key=clues.get, reverse=True)[:3]


def parse_close_note(note):
    note = note.strip()
    parts = [part.strip() for part in note.split("｜", 3)]
    if len(parts) != 4 or not all(parts[:2]):
        return note, [], ""
    subject, action, keywords, proof = [
        re.sub(rf"^{label}\s*[:：]\s*", "", value)
        for label, value in zip(("对象", "动作", "检索词", "证据"), parts)
    ]
    words = [clean(word, 96) for word in re.split(r"[,，、;；\s]+", keywords) if word]
    return f"{subject}：{action}", words, clean(proof)


def export(item, args):
    number = int(item["number"])
    title = item.get("title") or f"Item {number}"
    bot = (item.get("owner") or {}).get("name") or "unknown"
    note, desc, done = (item.get(k) or "" for k in ("closeNote", "description", "doneMeans"))
    reports = list(evidence(item))
    project = args.project if args.project is not None else project_name(item)
    status = item.get("status") or "unknown"
    for value in (title, bot, note, desc, done, project, status, *reports):
        if check_secrets(value):
            raise SecretDetectedError("secret detected")
    if not valid_project(project):
        raise ValueError("invalid project")
    bot = redact_locations(bot)
    status = redact_locations(status)
    created, closed = day(item.get("createdAt")), day(item.get("closedAt"))
    date = closed or created
    if not date:
        raise ValueError("missing date")
    slug = re.sub(r"[^\w.-]+", "-", bot).strip(".-") or "unknown"
    episode_id = f"orca-{slug}-{number}"
    directory = args.root / "memory" / "episodes"
    # Closing or reopening changes the preferred date, but not the item identity.
    previous = list(directory.rglob(f"????-??-??-{episode_id}.md"))
    if len(previous) > 1:
        raise ValueError("duplicate episode")
    if previous:
        path = previous[0]
        parts = path.relative_to(directory).parts
        previous_project = parts[0] if len(parts) > 1 else project
        if args.project and args.project != previous_project:
            raise ValueError("conflicting project")
        project, date = previous_project, path.name[:10]
    else:
        path = directory / project / f"{date}-{episode_id}.md"
    if not path.resolve().is_relative_to(args.root.resolve() / "memory" / "episodes"):
        raise ValueError("unsafe path")
    sha = None
    for source in (note, *reversed(reports), desc, done):
        hashes = re.findall(r"(?i)(?<![a-f0-9])[a-f0-9]{40}(?![a-f0-9])", source)
        if hashes:
            sha = hashes[-1].lower()
            break
    clues = review_clues(reports)
    note, keywords, proof = parse_close_note(note)
    anchors = list(dict.fromkeys([project, clean(title, 96), f"#{number}", *keywords]))
    summary = clean(note or desc or done or title, 180)
    meta = {"id": episode_id, "date": date, "project": project, "status": status,
            "bot": bot, "number": number, "created_at": created, "closed_at": closed,
            "commit_sha": sha, "summary": summary, "anchors": anchors}
    scope = current_scope()
    if scope:
        meta["context_scope"] = scope
    lines = [f"# {clean(title)}", "", "## 交付与边界",
             "结单记录：" + (clean(note, 700) if note else "未记录，以下线索不代表已完成。")]
    if len(note) > 700:
        for sentence in re.split(r"[。；\n]", note):
            if re.search(r"保留|排除|未做|未改|不删|不含|取消|暂缓", sentence) and clean(sentence) not in lines[-1]:
                lines.append("补充边界：" + clean(sentence))
                break
    if desc:
        lines.append("背景：" + clean(desc))
    if done:
        lines.append("验收条件：" + clean(done))
    if proof:
        lines.append("证据：" + proof)
    lines.extend(["", "## 首审与踩坑"])
    lines.extend("- " + clue for clue in clues or ["未提取到明确线索。"])
    lines.extend(["", "## 召回词", " · ".join(anchors)])
    relative = path.relative_to(args.root).as_posix()
    if path.exists() and not args.force:
        return {"action": "skipped", "path": relative}
    if args.dry_run:
        return {"action": "dry-run", "path": relative}

    body = "\n".join(lines)
    serialized = serialize_capsule(meta, body)
    if check_secrets(serialized):
        raise SecretDetectedError("secret detected")
    vault = args.vault or args.root / "memory" / "vault"
    parent = path.relative_to(directory).parent
    # Validate the destination and exact bytes before committing the local episode.
    preview = mirror_episode_to_vault(parent, path.name, serialized, vault, overwrite=args.force, dry_run=True)
    atomic_write(path, serialized, overwrite=args.force)
    result = {"action": "written", "path": relative}
    if preview is not None:
        mirrored = mirror_episode_to_vault(parent, path.name, serialized, vault, overwrite=args.force)
        if mirrored is not None:
            result.update(vault_raw_path=mirrored["path"], vault_raw_action=mirrored["action"])
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--from-file", type=Path)
    source.add_argument("--from-list", type=Path)
    source.add_argument("--item", type=int)
    parser.add_argument("--project")
    parser.add_argument("--vault", type=lambda v: Path(v).expanduser())
    parser.add_argument("--root", type=lambda value: Path(value).expanduser(), default=ROOT)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    errors = (OSError, ValueError, TypeError, AttributeError, KeyError, OverflowError, RuntimeError,
              subprocess.SubprocessError)
    results = []
    try:
        items = read_items(args)
    except errors:
        results.append({"error": "cannot read Orca input"})
        items = []
    for index, item in enumerate(items, 1):
        try:
            results.append(export(item, args))
        except SecretDetectedError:
            results.append({"index": index, "error": "secret detected, refused export"})
        except errors as exc:
            results.append({"index": index, "error": "export failed: " + type(exc).__name__})
    if args.json:
        print(json.dumps(results, ensure_ascii=False))
    else:
        for result in results:
            print(*result.values())
    return int(any("error" in result for result in results))


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
