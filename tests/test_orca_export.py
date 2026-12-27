from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from adapters.orca import export_episode as exporter
from core.okf_format import parse_raw_episode
from core.memory_service import MemoryService


class ExportTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.vault = self.root / "memory/vault"
        self.raw = self.vault / "raw/episodes"
        self.file = self.root / "input.json"
        self.item = {"number": 7, "title": "[demo] 离线缓存", "status": "done", "owner": {"name": "bot-a"},
                     "description": "清理旧记录", "doneMeans": "保留离线功能", "closeNote": "只删过期项",
                     "createdAt": 1735689600000, "closedAt": "2025-02-02T08:00:00Z",
                     "links": [{"report": {"subject": "一审", "body": "时区缺陷 " + "a" * 40}}]}
        self.show = {"ok": True, "result": {"item": self.item,
                     "events": [{"kind": "commented", "data": {"text": "首审：午夜回归"}}]}}

    def execute(self, *args, code=0, root=None):
        out = io.StringIO()
        with redirect_stdout(out):
            status = exporter.main(["--root", str(root or self.root), "--json", *map(str, args)])
        self.assertEqual(status, code, out.getvalue())
        return json.loads(out.getvalue())

    def test_root_expands_user(self):
        self.file.write_text(json.dumps(self.show), encoding="utf-8")
        with patch.dict(os.environ, HOME=str(self.root), USERPROFILE=str(self.root)):
            self.assertEqual(Path.home(), self.root)
            result = self.execute("--from-file", self.file, root="~/bank")[0]
        self.assertEqual(result["action"], "written")
        self.assertEqual(parse_raw_episode(self.root / "bank" / result["path"])["number"], "7")

    def single(self, *args, code=0):
        self.file.write_text(json.dumps(self.show), encoding="utf-8")
        with patch.object(exporter.subprocess, "run") as run:
            result = self.execute("--from-file", self.file, *args, code=code)
            run.assert_not_called()
        return result[0]

    def test_canonical_vault_only(self):
        self.single("--dry-run")
        self.assertFalse(self.vault.exists())
        result = self.single()
        path = self.root / result["path"]
        self.assertEqual(path, self.raw / "demo/2025-02-02-orca-bot-a-7.md")
        self.assertFalse((self.root / "memory/episodes").exists())
        record = parse_raw_episode(path)
        self.assertEqual(record["type"], "raw-episode")
        self.assertEqual(record["generated"]["by"], "tianshu/orca-exporter")
        self.assertNotIn("verified", record)
        log = self.vault / "log.md"
        self.assertIn(path.name, log.read_text(encoding="utf8"))
        self.single()
        self.assertEqual(log.read_text(encoding="utf8").count(path.name), 1)

    def test_explicit_vault(self):
        vault = self.root / "custom"
        (vault / "raw").mkdir(parents=True)
        with patch.dict(os.environ, HOME=str(self.root), USERPROFILE=str(self.root)):
            result = self.single("--vault", "~/custom")
        self.assertTrue((self.root / result["path"]).is_relative_to(vault))
        self.assertFalse((self.root / "memory" / "vault").exists())

    def test_preflight_rejects_before_local_write(self):
        raw = self.root / "memory" / "vault" / "raw"
        raw.mkdir(parents=True)
        host = "DESKTOP-" + uuid4().hex[:8]
        with patch.dict(os.environ, AGENT_CORE_CONTEXT_SCOPE=host):
            result = self.single(code=1)
        self.assertNotIn(host, str(result))
        self.assertFalse((self.root / "memory" / "episodes").exists())
        (raw / "episodes").write_text("blocked", encoding="utf-8")
        self.single(code=1)
        self.assertFalse((self.root / "memory" / "episodes").exists())

    def test_private_content_rejected_before_truncation(self):
        private = uuid4().hex
        self.item["description"] = "x" * 500 + private
        with patch.dict(os.environ, AGENT_CORE_PRIVATE_TERMS=private):
            self.assertNotIn(private, str(self.single("--dry-run", code=1)))
        self.assertFalse(self.vault.exists())
        self.item["description"] = "清理旧记录"
        self.item["status"] = "/home" + "/" + private
        result = self.single()
        record = parse_raw_episode(self.root / result["path"])
        self.assertEqual(record["status"], "stable")
        self.assertEqual(record["x-tianshu-item-status"], "~")
        self.assertNotIn(private, record["text"])

    def test_show_and_force(self):
        result = self.single()
        path = self.root / result["path"]
        self.assertEqual(path.parent.name, "demo")
        record = parse_raw_episode(path)
        self.assertEqual(record["date"], "2025-02-02")
        self.assertEqual(record["created_at"], "2025-01-01")
        self.assertEqual(record["bot"], "bot-a")
        self.assertEqual(record["item_status"], "done")
        self.assertEqual(record["commit_sha"], "a" * 40)
        for text in ("只删过期项", "午夜回归", "时区缺陷", "保留离线功能", "清理旧记录"):
            self.assertIn(text, record["body"])
        self.assertEqual(record["body"].count("## "), 3)
        self.item["closeNote"] = "新结论"
        self.assertEqual(self.single()["action"], "skipped")
        self.assertNotIn("新结论", path.read_text(encoding="utf-8"))
        self.assertEqual(self.single("--force")["action"], "written")
        self.assertIn("新结论", path.read_text(encoding="utf-8"))

    def test_plain_and_blank_close_notes(self):
        self.item["closeNote"] = "  只删过期项。\n保留离线功能，入口是“设置｜缓存”。  "
        path = self.root / self.single()["path"]
        record = parse_raw_episode(path)
        self.assertEqual(record["summary"], "只删过期项。 保留离线功能，入口是“设置｜缓存”。")
        self.assertIn("结单记录：" + record["summary"], record["body"])
        self.item["closeNote"] = " \n\t "
        self.single("--force")
        record = parse_raw_episode(path)
        self.assertEqual(record["summary"], self.item["description"])
        self.assertIn("未记录", record["body"])

    def test_delimited_close_note(self):
        sha = "b" * 40
        self.item["closeNote"] = f" 离线缓存 ｜ 清理过期项，保留原图 ｜ 断网、照片，断网 ｜ 提交 {sha}"
        record = parse_raw_episode(self.root / self.single()["path"])
        self.assertEqual(record["summary"], "离线缓存：清理过期项，保留原图")
        self.assertEqual(record["anchors"][-2:], ["断网", "照片"])
        self.assertEqual(record["commit_sha"], sha)
        self.assertIn("证据：提交 " + sha, record["body"])
        self.assertNotIn("｜", record["body"])
        self.item["closeNote"] = "缓存｜清理｜图片｜Bearer " + "Z" * 24
        self.single("--force", code=1)

    def test_list_projects_and_no_note(self):
        base = {**self.item, "closeNote": None, "title": "兼容", "closedAt": None}
        items = [base, {**base, "number": 8, "workspace": {"path": r"D:\repos\beta"}},
                 {**base, "number": 9, "description": "项目：示例库"}]
        self.file.write_text(json.dumps({"result": {"items": items}}), encoding="utf-8")
        with patch.object(exporter.subprocess, "run") as run:
            results = self.execute("--from-list", self.file)
            run.assert_not_called()
        records = [parse_raw_episode(self.root / r["path"]) for r in results]
        self.assertEqual([r["project"] for r in records], ["_general", "beta", "示例库"])
        self.assertEqual(records[0]["summary"], "清理旧记录")
        self.assertIn("未记录", records[0]["body"])
        self.assertEqual(records[0]["date"], "2025-01-01")

    def test_closed_later_does_not_duplicate_item(self):
        self.item.update(closedAt=None, closeNote=None, status="open")
        path = self.root / self.single()["path"]
        self.item.update(closedAt="2025-03-01", closeNote="已交付。" * 200 + "明确保留设置。", status="done")
        self.assertEqual(self.single()["action"], "skipped")
        self.single("--force")
        self.assertEqual(list(self.raw.rglob("*.md")), [path])
        record = parse_raw_episode(path)
        self.assertEqual(record["closed_at"], "2025-03-01")
        self.assertIn("明确保留设置", record["body"])

    def test_nested_episode_is_reused(self):
        path = self.root / self.single()["path"]
        nested = path.parent / "history" / "older" / path.name
        nested.parent.mkdir(parents=True)
        path.rename(nested)
        self.item.update(title="[other] 已改名", closedAt="2025-03-01")
        self.assertEqual(self.single()["action"], "skipped")
        self.assertEqual(self.single("--force", "--project", "demo")["action"], "written")
        self.assertEqual(list(self.raw.rglob("*.md")), [nested])
        self.assertEqual(parse_raw_episode(nested)["project"], "demo")
        self.single("--project", "other", code=1)

    def test_lookup_uses_identity_even_after_rename(self):
        path = self.root / self.single()["path"]
        renamed = path.with_name("renamed.md")
        path.rename(renamed)
        self.assertEqual(self.root / self.single("--force")["path"], renamed)
        self.assertFalse(path.exists())
        self.assertTrue(MemoryService(self.root).check()["ok"])

    def test_dry_run_and_explicit_project(self):
        result = self.single("--project", "manual", "--dry-run")
        self.assertEqual(result["action"], "dry-run")
        self.assertIn("/manual/", result["path"])
        self.assertFalse((self.root / "memory").exists())
        for name in ("../escape", "", "project.", "con", "LPT1.txt"):
            self.single("--project", name, code=1)
        self.assertFalse(list(self.raw.rglob("*.md")))

    def test_safe_inference_and_first_project_directory(self):
        for title, workspace, expected in (
            ("项目：demo.", None, "demo"),
            ("[aux.txt] 兼容", None, "_general"),
            ("工作区 已完成迁移", None, "_general"),
            ("修复 /projects/alpha/src/app.ts", None, "alpha"),
            ("修复", {"path": r"D:\workspaces\beta\src\app.ts"}, "beta"),
            ("项目：D:\\repos\\gamma\\app.ts", None, "gamma"),
            ("修复", r"D:\other\src\app.ts", "_general"),
            ("修复", {"path": "app.ts"}, "_general"),
            ("项目：bad?name", None, "_general"),
            ("修复 /repos/related/src", {"name": "selected"}, "selected"),
            ("修复", {"name": "bad:name"}, "_general"),
            ("修复", {"name": "NUL."}, "_general"),
            ("修复", {"name": "z" * 256}, "_general"),
        ):
            with self.subTest(title=title, workspace=workspace):
                self.item.update(title=title, workspace=workspace)
                result = self.single("--dry-run")
                self.assertEqual(Path(result["path"]).parent.name, expected)
        self.assertFalse((self.root / "memory").exists())

    def test_redaction_preserves_punctuation_and_following_prose(self):
        account = self.root.name
        for sep in ("/", "\\", "\\\\"):
            home = sep.join(("C:", "Users", account))
            for suffix in ("，已完成", "。保留", "；后续", ". Next", ":done", "）", ";", "`", "]", "}"):
                self.assertEqual(exporter.clean(home + suffix), "~" + suffix)
            self.assertEqual(exporter.clean(f"`{home}{sep}src`"), f"`~{sep}src`")
            for prefix in ("DESKTOP-", "laptop-"):
                host = prefix + uuid4().hex[:7]
                self.assertEqual(exporter.clean(f"({host}{sep}{account})，已核对"), "(<host>)，已核对")
                self.assertEqual(exporter.clean(f"`{host}`"), "`<host>`")
        self.assertEqual(exporter.clean(f"/home/{account}；已核对"), "~；已核对")
        self.item["description"] = f"修复 `{home}`，已完成 ({host})"
        record = parse_raw_episode(self.root / self.single()["path"])
        self.assertIn("修复 `~`，已完成 (<host>)", record["body"])
        self.assertNotIn(account, record["text"])
        self.assertNotIn(host, record["text"])
        self.assertTrue(MemoryService(self.root).check()["ok"])

    def test_report_order_sha_and_substantive_clues(self):
        self.show["result"]["events"] = [{"text": "已拉起只读盲审\n等待一审\n盲审完成\n## 首审缺陷\n"
                                                  "- 一审：关注时区\n2. **防踩坑提示**："}]
        self.item["links"] = [
            {"startedAt": 1, "settledAt": 1735862400000, "report": {
                "subject": "首审", "body": "- P1：跨天缺陷\n- - 踩坑：边界错位\n" + "b" * 40 + " → " + "c" * 40}},
            {"startedAt": "2025-01-02T00:00:00Z", "report": {
                "subject": "## 盲审", "body": "- 裁决：退回\n" + "a" * 40}},
            {"settledAt": 1735689600, "report": "已启动审查\n" + "d" * 40},
        ]
        self.assertIn("首审\n- P1", list(exporter.evidence(self.item))[-1])
        record = parse_raw_episode(self.root / self.single()["path"])
        self.assertEqual(record["commit_sha"], "c" * 40)
        clues = record["body"].split("## 首审与踩坑\n")[1].split("\n\n")[0].splitlines()
        self.assertEqual(clues, ["- 裁决：退回", "- P1：跨天缺陷", "- 踩坑：边界错位"])
        self.assertEqual(exporter.review_clues([self.show["result"]["events"][0]["text"]]), ["一审：关注时区"])
        self.assertEqual(exporter.review_clues(["盲审中\n正在盲审\n已拉起盲审，等待裁决\nReview started"]), [])

    def test_secrets_rejected_before_truncation_and_force(self):
        path = self.root / self.single()["path"]
        before = path.read_text(encoding="utf-8")
        secret = "sk-" + "s" * 32
        self.item["closeNote"] = "正常 " * 500 + secret
        for flag in ("--force", "--dry-run"):
            result = self.single(flag, code=1)
            self.assertIn("secret", result["error"])
            self.assertNotIn(secret, str(result))
        self.assertEqual(path.read_text(encoding="utf-8"), before)
        self.item["number"] += 1
        self.item["closeNote"] = None
        self.show["result"]["events"][0]["data"]["text"] = "Bearer " + "Z" * 22
        self.single(code=1)
        self.assertEqual(list(self.raw.rglob("*.md")), [path])

    def test_only_read_command(self):
        custom = str(self.root / "custom cli")
        for env, found, expected in ((custom, "unused", custom), ("", "from-path", "from-path"), ("", None, "orca")):
            with self.subTest(expected=expected), patch.dict(os.environ, ORCA_CLI_COMMAND=env), \
                    patch.object(exporter.shutil, "which", return_value=found) as which, \
                    patch.object(exporter.subprocess, "run") as run:
                run.return_value.stdout = json.dumps(self.show)
                results = self.execute("--item", "7", "--dry-run")
                run.assert_called_once()
                self.assertEqual(run.call_args.args[0], [expected, "bot", "item", "show", "7", "--json"])
                self.assertEqual(run.call_args.kwargs["errors"], "replace")
                self.assertFalse(run.call_args.kwargs.get("shell"))
                self.assertEqual(which.called, not env)
                self.assertEqual(results[0]["action"], "dry-run")

    def test_batch_partial_failure(self):
        items = [self.item, {**self.item, "number": 8, "description": "password=" + "Ab" * 12}]
        self.file.write_text(json.dumps(items), encoding="utf-8")
        result = self.execute("--from-list", self.file, code=1)
        self.assertEqual(result[0]["action"], "written")
        self.assertIn("secret", result[1]["error"])
        self.assertEqual(len(list(self.raw.rglob("*.md"))), 1)

    def test_nested_handwritten_id_is_reused(self):
        nested = self.raw / "demo/archive/handwritten.md"
        nested.parent.mkdir(parents=True)
        nested.write_text("---\nid: orca-bot-a-7\nproject: demo\n---\nold", encoding="utf8")
        result = self.single()
        self.assertEqual(result["action"], "skipped")
        self.assertEqual(self.root / result["path"], nested)
        self.assertEqual(self.single("--force")["action"], "written")
        self.assertEqual(parse_raw_episode(nested)["x-tianshu-id"], "orca-bot-a-7")
        self.assertEqual(list(self.raw.rglob("*.md")), [nested])
