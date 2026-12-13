import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from core.capsule import (SecretDetectedError, check_secrets, load_episodes,
                          parse_capsule, supersedes_cycles, write_capsule)
from core.recall import query_terms, score


ROOT = Path(__file__).resolve().parents[1]


class Episodes(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.bank = self.root / "memory" / "episodes"
        self.path = self.bank / "demo" / "2025-02-01-before.md"
        self.path.parent.mkdir(parents=True)

    def cli(self, *args, code=0, root=None):
        proc = subprocess.run([sys.executable, "-B", str(ROOT / "core/recall.py"), "--root",
                               str(root or self.root), *args], capture_output=True, encoding="utf-8", timeout=10)
        self.assertEqual(proc.returncode, code, proc.stderr)
        return proc.stdout

    def test_root_expands_user_without_shell(self):
        write_capsule(self.root / "bank/memory/episodes/demo/item.md", {}, "缓存")
        with patch.dict(os.environ, HOME=str(self.root), USERPROFILE=str(self.root)):
            self.assertEqual(Path.home(), self.root)
            report = self.cli("check", root="~/bank")
        self.assertEqual(json.loads(report)["checked"], 1)

    def test_free_markdown(self):
        self.path.write_text("# 自选标题\n\n不删缓存。", encoding="utf-8")
        record = parse_capsule(self.path)
        self.assertEqual(record["id"], self.path.stem)
        self.assertEqual(record["project"], "demo")
        self.assertEqual(record["date"], "2025-02-01")
        self.assertEqual(record["summary"], "自选标题")
        self.assertIn("不删", record["body"])

    def test_frontmatter_styles(self):
        self.path.write_text("---\nid: before\nanchors: [甲, 乙]\nartifacts:\n  - 一.md\n  - 二.md\n"
                             "summary: 复核：保留，别删！\n---\n正文", encoding="utf-8")
        record = parse_capsule(self.path)
        self.assertEqual(record["anchors"], ["甲", "乙"])
        self.assertEqual(record["artifacts"], ["一.md", "二.md"])
        self.assertEqual(record["summary"], "复核：保留，别删！")
        self.assertEqual(record["body"], "正文")

    def test_handwritten_whitespace_quotes_and_blocks(self):
        self.path.write_text(
            "---\nid: before  \nproject: 'demo' \t\nanchors: [甲, 'can''t']  \n"
            "supersedes: [old]   \nstatus: \"done\"   \nsummary: |  \n"
            "  第一行\n  第二行\n\n  第二段\nextra: >\n  保留\n  原图\n"
            "decision: '缓存' vs '原图'  \nfragment: '单边\n---\n正文", encoding="utf-8")
        record = parse_capsule(self.path)
        self.assertEqual([record[k] for k in ("id", "project", "status")], ["before", "demo", "done"])
        self.assertEqual(record["anchors"], ["甲", "can't"])
        self.assertEqual(record["supersedes"], ["old"])
        self.assertEqual(record["summary"], "第一行\n第二行\n\n第二段")
        self.assertEqual(record["extra"], "保留 原图")
        self.assertEqual(record["decision"], "'缓存' vs '原图'")
        self.assertEqual(record["fragment"], "'单边")
        self.assertEqual(record["body"], "正文")

    def test_round_trip_and_immutable(self):
        meta = {"summary": '中文: "好"\n第二行', "anchors": ["甲,乙", "x:y"]}
        with patch("core.capsule.os.fsync") as sync:
            write_capsule(self.path, meta, "第一版")
            sync.assert_called_once()
        episode = parse_capsule(self.path)
        for key, value in meta.items():
            self.assertEqual(episode[key], value)
        with self.assertRaises(FileExistsError):
            write_capsule(self.path, {}, "覆盖")
        with patch("core.capsule.os.replace", side_effect=OSError):
            with self.assertRaises(OSError):
                write_capsule(self.path, {}, "失败", overwrite=True)
        self.assertEqual(parse_capsule(self.path)["body"], "第一版")
        self.assertFalse(list(self.path.parent.glob("*.tmp")))

    def test_concurrent_staging_is_preserved(self):
        temp = self.path.with_name("." + self.path.name + ".tmp")
        temp.write_text("busy", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            write_capsule(self.path, {}, "other")
        self.assertEqual(temp.read_text(encoding="utf-8"), "busy")

    def test_secrets(self):
        value = "Ab" * 12
        cases = ["Bearer " + value, "Authorization: Basic " + value,
                 "AKIA" + "A" * 16, f"password = '{value}'",
                 json.dumps({"access_token": value}), "app_secret: " + value,
                 f"API_KEY={value}", f"webhook_signing_secret={value}",
                 f'Bearer "{value}"', f"Authorization: Bearer '{value}'",
                 "https://user:" + value[:6] + "@example.org", "secret: " + value,
                 "AIza" + "a" * 35, "github_pat_" + "b" * 20, "ASIA" + "A" * 16]
        cases.extend(prefix + "a" * 22 for prefix in ("sk-", "ghp_", "gho_", "xoxb-", "xoxr-"))
        cases.extend(f"-----BEGIN {kind}-----" for kind in
                     ("RSA PRIVATE KEY", "PRIVATE KEY", "PGP PRIVATE KEY BLOCK"))
        for case in cases:
            with self.subTest(case=cases.index(case)):
                self.assertTrue(check_secrets(case))
                with self.assertRaises(SecretDetectedError):
                    write_capsule(self.path, {}, case)
                self.assertFalse(self.path.exists())
        with self.assertRaises(SecretDetectedError):
            write_capsule(self.path, {"summary": cases[0]}, "clean")
        with self.assertRaises(SecretDetectedError):
            write_capsule(self.path, {"summary": f'password="{value}"'}, "clean")

    def test_safe_identifiers(self):
        values = ["0123456789abcdef" * 2 + "01234567", "12345678-1234-1234-1234-123456789012",
                  "ctx_abc0123456789", "task_123456789", "cli_abcdefghi", "on_1234567890",
                  "redacted", "************", "YOUR_API_KEY", "$API_KEY"]
        for value in values:
            with self.subTest(value=value):
                self.assertFalse(check_secrets(f"token = {value}"))
                for line in (f"(token={value})", f"`token={value}`", f"token={value}，已核对",
                             f"token={value}。", f"secret=[{value}];", f"Bearer '{value}'"):
                    self.assertFalse(check_secrets(line))
        self.assertFalse(check_secrets("secret={{PLACEHOLDER}}，已核对"))
        self.assertFalse(check_secrets("https://user:placeholder@example.org"))

    def test_links_show_and_dangling(self):
        write_capsule(self.path, {"id": "before"}, "保留")
        new = self.bank / "other" / "later.md"
        write_capsule(new, {"id": "later", "supersedes": ["before", "missing"]}, "不再保留")
        write_capsule(self.bank / "other" / "last.md", {"id": "last", "supersedes": "later"}, "恢复")
        episodes, dangling = load_episodes(self.bank)
        links = {e["id"]: e["superseded_by"] for e in episodes}
        self.assertEqual(links, {"before": ["later"], "later": ["last"], "last": []})
        self.assertEqual(dangling, [{"id": "later", "supersedes": "missing"}])
        shown = self.cli("show", "before")
        self.assertIn("later", shown.splitlines()[0])
        self.assertIn("保留", shown)
        self.assertIn("missing", self.cli("check", code=1))
        self.assertEqual(json.loads(self.cli("--json"))["dangling_supersedes"], dangling)

    def test_multiline_list_and_json_show(self):
        write_capsule(self.path, {"id": "before", "summary": "缓存\n 回滚", "anchors": ["断\t网"]}, "原文\n结论")
        write_capsule(self.path.with_name("next.md"), {"id": "next", "supersedes": "before"}, "更改")
        rows = self.cli("list").splitlines()
        self.assertEqual(len(rows), 2)
        before = next(line for line in rows if line.startswith("before "))
        for field in ("superseded_by=next", "缓存 回滚", "断 网"):
            self.assertIn(field, before)
        record = json.loads(self.cli("show", "before", "--json"))
        self.assertEqual(record["superseded_by"], ["next"])
        self.assertEqual(record["body"], "原文\n结论")
        self.assertEqual(record["summary"], "缓存\n 回滚")
        self.assertNotIn("path", record)

    def test_cycles_and_shared_ancestors(self):
        graph = {"a": ["a"], "b": ["c"], "c": ["d"], "d": ["b"], "e": ["d", "c"]}
        for key, old in graph.items():
            write_capsule(self.bank / f"{key}.md", {"id": key, "supersedes": old}, key)
        report = json.loads(self.cli("check", code=1))
        self.assertEqual(report["supersedes_cycles"], [["a", "a"], ["b", "c", "d", "b"]])
        self.assertFalse(report["dangling_supersedes"])
        listing = json.loads(self.cli("list", "--json"))
        self.assertEqual(len(listing["episodes"]), 5)
        self.assertEqual(listing["supersedes_cycles"], report["supersedes_cycles"])
        self.assertEqual(json.loads(self.cli("show", "a", "--json"))["superseded_by"], ["a"])
        chain = [{"id": str(i), "supersedes": [str(i + 1)]} for i in range(1500)]
        self.assertEqual(supersedes_cycles(chain), [])
        chain[-1]["supersedes"] = ["1498"]
        self.assertEqual(supersedes_cycles(chain), [["1498", "1499", "1498"]])

    def test_order_preference_filter_and_default_list(self):
        write_capsule(self.path, {"id": "a", "anchors": ["缓存"]}, "保留")
        write_capsule(self.bank / "beta" / "b.md", {"id": "b"}, "网络")
        rows = json.loads(self.cli("list", "--prefer-project", "beta", "--json"))["episodes"]
        self.assertEqual([r["id"] for r in rows], ["b", "a"])
        rows = json.loads(self.cli("--prefer-project", "beta", "--query", "缓存回滚",
                                   "--limit", "1", "--json"))["episodes"]
        self.assertEqual([r["id"] for r in rows], ["a"])
        rows = json.loads(self.cli("--query", "不存在 缓存", "--json"))["episodes"]
        self.assertEqual([r["id"] for r in rows], ["a", "b"])
        self.assertEqual(len(json.loads(self.cli("--project", "demo", "--json"))["episodes"]), 1)
        self.assertEqual(len(json.loads(self.cli("--limit", "1", "--json"))["episodes"]), 1)
        self.cli("check")

    def test_mixed_query_and_relevance_ties(self):
        self.assertEqual(query_terms("LRU回源 缓存回滚 库 v2.1-a_b"),
                         {"lru", "回源", "缓存", "存回", "回滚", "缓存回滚", "库", "v2.1-a_b"})
        write_capsule(self.path, {"id": "a", "summary": "LRU 缓存回滚"}, "回源")
        write_capsule(self.bank / "beta" / "b.md", {"id": "b", "summary": "LRU"}, "缓存")
        for query, expected in (("LRU回源", "a"), ("缓存回滚", "a"), ("LRU", "b")):
            rows = json.loads(self.cli("--query", query, "--prefer-project", "beta",
                                       "--limit", "1", "--json"))["episodes"]
            self.assertEqual(rows[0]["id"], expected)

    def test_check_blocks_secrets_without_echo(self):
        value = "sk-" + "a" * 24
        self.path.write_text(value, encoding="utf-8")
        output = self.cli("check", code=1)
        self.assertNotIn(value, output)
        self.assertIn("secret", output)

    def test_unreadable_and_duplicate(self):
        self.path.write_bytes(b"\xff")
        self.cli("check", code=1)
        for name in (self.path, self.path.with_name("other.md")):
            write_capsule(name, {"id": "same"}, "test", overwrite=True)
        self.cli("check", code=1)

    def test_eval(self):
        lines = (ROOT / "memory/recall-eval.jsonl").read_text(encoding="utf-8").splitlines()
        cases = [json.loads(line) for line in lines]
        self.assertEqual(len(cases), 20)
        self.assertEqual(len({r["id"] for r in cases}), len(cases))
        self.assertEqual({r["category"] for r in cases}, {"同义词", "否定项", "一审", "反转链", "跨项目"})
        anchors = ("断网 防连点 大文件 页面 缓存 推送 旧格式 下载 跨天 窗口 "
                   "空文件 排序 刷新 同步 清理 打印 重复导出 日期 字号 编辑器").split()
        for row, anchor in zip(cases, anchors, strict=True):
            self.assertTrue(row["query"])
            record = {"id": "", "project": "", "body": "", "commit_sha": "",
                      "summary": " ".join(row["expected_signals"]), "anchors": [anchor]}
            self.assertGreater(score(record, query_terms(row["query"])), 0, row["id"])
            self.assertIsInstance(row["must_verify_negation"], bool)
            self.assertIsInstance(row["expected_signals"], list)
            self.assertTrue(row["expected_signals"])
