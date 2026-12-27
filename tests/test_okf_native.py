import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from argparse import Namespace
from datetime import datetime, timezone
import shutil
from uuid import uuid4

from core.memory_service import MemoryService
from core.okf_engine import NativeOkfEngine, tokenize
from core.okf_format import (derive_trust_tier, dump_document, has_stale_verifications, init_vault,
                             is_stale, parse_frontmatter, parse_raw_episode, prepend_log_entry,
                             render_raw_episode, serialize_frontmatter, split_frontmatter,
                             supersedes_cycles, validate_log_md, validate_okf_concept)
from core.security import SecretDetectedError, atomic_write, check_secrets, safe_path


ROOT = Path(__file__).resolve().parents[1]


class Episodes(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.service = MemoryService(self.root)
        self.vault = self.service.vault
        self.engine = NativeOkfEngine()
        self.bank = self.root / "memory" / "episodes"
        self.path = self.bank / "demo" / "2025-02-01-before.md"
        self.path.parent.mkdir(parents=True)

    def cli(self, *args, code=0, root=None):
        proc = subprocess.run([sys.executable, "-B", str(ROOT / "core/recall.py"), "--root",
                               str(root or self.root), *args], capture_output=True, encoding="utf-8", timeout=10)
        self.assertEqual(proc.returncode, code, proc.stderr)
        return proc.stdout

    def test_root_expands_user_without_shell(self):
        MemoryService(self.root / "bank").write_raw_episode("demo", "item.md", {}, "缓存")
        with patch.dict(os.environ, HOME=str(self.root), USERPROFILE=str(self.root)):
            self.assertEqual(Path.home(), self.root)
            report = self.cli("check", root="~/bank")
        self.assertEqual(json.loads(report)["checked"], 1)

    def test_free_markdown(self):
        self.path.write_text("# 自选标题\n\n不删缓存。", encoding="utf-8")
        record = parse_raw_episode(self.path)
        self.assertEqual(record["id"], self.path.stem)
        self.assertEqual(record["project"], "demo")
        self.assertEqual(record["date"], "2025-02-01")
        self.assertEqual(record["summary"], "自选标题")
        self.assertIn("不删", record["body"])

    def test_frontmatter_styles(self):
        self.path.write_text("---\nid: before\nanchors: [甲, 乙]\nartifacts:\n  - 一.md\n  - 二.md\n"
                             "summary: 复核：保留，别删！\n---\n正文", encoding="utf-8")
        record = parse_raw_episode(self.path)
        self.assertEqual(record["anchors"], ["甲", "乙"])
        self.assertEqual(record["artifacts"], ["一.md", "二.md"])
        self.assertEqual(record["summary"], "复核：保留，别删！")
        self.assertEqual(record["body"], "正文")

    def test_handwritten_whitespace_quotes_and_blocks(self):
        self.path.write_text(
            "---\nid: before  \nproject: 'demo' \t\nanchors: [甲, 'can''t']  \n"
            "supersedes: [old]   \nstatus: \"done\"   \nsummary: |  \n"
            "  第一行\n  第二行\n\n  第二段\nextra: >\n  保留\n  原图\n"
            "decision: \"'缓存' vs '原图'\"\n---\n正文", encoding="utf-8")
        record = parse_raw_episode(self.path)
        self.assertEqual([record[k] for k in ("id", "project", "status")], ["before", "demo", "done"])
        self.assertEqual(record["anchors"], ["甲", "can't"])
        self.assertEqual(record["supersedes"], ["old"])
        self.assertEqual(record["summary"], "第一行\n第二行\n\n第二段")
        self.assertEqual(record["extra"], "保留 原图")
        self.assertEqual(record["decision"], "'缓存' vs '原图'")
        self.assertEqual(record["body"], "正文")

    def test_round_trip_and_immutable(self):
        meta = {"summary": '中文: "好"\n第二行', "anchors": ["甲,乙", "x:y"]}
        with patch("core.security.os.fsync") as sync:
            atomic_write(self.path, dump_document(meta, "第一版"))
            sync.assert_called_once()
        episode = parse_raw_episode(self.path)
        for key, value in meta.items():
            self.assertEqual(episode[key], value)
        with self.assertRaises(FileExistsError):
            atomic_write(self.path, "覆盖")
        with patch("core.security.os.replace", side_effect=OSError):
            with self.assertRaises(OSError):
                atomic_write(self.path, "失败", overwrite=True)
        self.assertEqual(parse_raw_episode(self.path)["body"], "第一版")
        self.assertFalse(list(self.path.parent.glob("*.tmp")))

    def test_concurrent_staging_is_preserved(self):
        temp = self.path.with_name("." + self.path.name + ".tmp")
        temp.write_text("busy", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            atomic_write(self.path, "other")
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
                    self.service.write_raw_episode("demo", "sample.md", {}, case)
                self.assertFalse(self.vault.exists())
        with self.assertRaises(SecretDetectedError):
            self.service.write_raw_episode("demo", "sample.md", {"summary": cases[0]}, "clean")
        with self.assertRaises(SecretDetectedError):
            self.service.write_raw_episode("demo", "sample.md", {"summary": f'password="{value}"'}, "clean")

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

    def test_deep_chains_and_shared_ancestors(self):
        graph = {"a": ["a"], "b": ["c"], "c": ["d"], "d": ["b"], "e": ["d", "c"]}
        self.assertEqual(supersedes_cycles(graph), [["a", "a"], ["b", "c", "d", "b"]])
        chain = [{"id": str(i), "supersedes": [str(i + 1)]} for i in range(1500)]
        self.assertEqual(supersedes_cycles(chain), [])
        chain[-1]["supersedes"] = ["1498"]
        self.assertEqual(supersedes_cycles(chain), [["1498", "1499", "1498"]])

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
            self.assertTrue(set(tokenize(record["summary"] + " " + anchor)).intersection(tokenize(row["query"])), row["id"])
            self.assertIsInstance(row["must_verify_negation"], bool)
            self.assertIsInstance(row["expected_signals"], list)
            self.assertTrue(row["expected_signals"])

    def test_yaml_structures_and_limits(self):
        data = parse_frontmatter("""type: concept
generated:
  by: tool/v1
  at: 2024-02-29T00:00:00Z
verified: [
  {by: 'human:one', at: "2024-03-01"}, # review
]
sources:
  - id: alpha
    resource: /raw/one.md
  - id: beta
    resource: https://example.org/a
tags:
- 'can''t'
- "a\\nb"
""")
        self.assertEqual(data["tags"], ["can't", "a\nb"])
        self.assertEqual(data["sources"][1]["id"], "beta")
        self.assertEqual(derive_trust_tier(data), "human-reviewed")
        self.assertEqual(parse_frontmatter(serialize_frontmatter(data)), data)
        for malformed in ("x: &a test", "x: *a", "<<: {}", "x: {<<: *a}", "x: [*alias]",
                          "x:\n\tby: actor", "x: 'open", 'x: "open', "x: {a: b", "x: [a",
                          "x: " + "[" * 65 + "]" * 65, "x: " + "文" * 6000, "x: 1\nx: 2",
                          "\n".join(" " * i + "x:" for i in range(66))):
            with self.subTest(malformed=malformed[:20]), self.assertRaises(ValueError):
                parse_frontmatter(malformed)
        with self.assertRaises(ValueError):
            split_frontmatter("---\ntype: concept\n")
        self.assertEqual(parse_frontmatter("title: 'A & B * C'")["title"], "A & B * C")

    def test_validation_trust_staleness_and_footnotes(self):
        fm = {"type": "concept", "status": "stable", "generated": {"by": "tool/v1", "at": "2025-01-02"},
              "verified": [{"by": "human:one", "at": "2025-01-01"}], "sources": [
                  {"id": "a", "resource": "https://example.org/doc"}]}
        self.assertTrue(has_stale_verifications(fm))
        self.assertEqual(derive_trust_tier(fm), "unverified")
        fm["verified"] = [{"by": "process:review", "at": "2025-01-02T08:00:00+08:00"}]
        self.assertEqual(derive_trust_tier(fm), "machine-confirmed")
        fm["verified"] = {"by": "human:one", "at": "2025-01-02T00:00:00Z"}
        self.assertEqual(derive_trust_tier(fm), "human-reviewed")
        self.assertFalse(validate_okf_concept(dump_document(fm, "source[^a] and [^b]\n\n[^b]: inline")))
        self.assertIn("footnote", str(validate_okf_concept(dump_document(fm, "missing[^c]"))))
        for change in ({"type": ""}, {"type": 2}, {"status": "other"}, {"superseded_by": "/wiki/new.md"},
                       {"sources": "invalid"}, {"sources": [{}]}, {"stale_after": "never"},
                       {"verified": [{"by": "human:", "at": "2025-01-02"}]},
                       {"generated": {"by": "tool/v1", "at": "2025-01-02T00:00:00"}}):
            self.assertIn("error:", str(validate_okf_concept(dump_document({**fm, **change}, ""))))
        self.assertTrue(is_stale({"stale_after": "invalid"}))
        now = datetime(2025, 1, 1, tzinfo=timezone.utc)
        self.assertTrue(is_stale({"stale_after": "2025-01-01"}, now))
        self.assertFalse(is_stale({"stale_after": "2025-01-02"}, now))
        legacy = dump_document({"type": "note", "sources": ["/missing.md"]}, "")
        issues = str(validate_okf_concept(legacy, vault_root=self.vault))
        self.assertIn("warning:", issues)
        self.assertIn("error:", issues)

    def test_scaffold_and_log(self):
        self.service.init()
        prepend_log_entry(self.vault, "older", day="2023-02-28")
        prepend_log_entry(self.vault, "newer", day="2023-02-28")
        self.service.init()
        text = (self.vault / "log.md").read_text(encoding="utf8")
        self.assertLess(text.index("newer"), text.index("older"))
        self.assertEqual(text.count("## 2023-02-28"), 1)
        self.assertFalse(validate_log_md(text))
        for invalid in ("---\n---\n## 2025-01-02", "## 2023-02-29", "## 2020-01-01\n## 2021-01-01"):
            self.assertTrue(validate_log_md(invalid))
        self.assertTrue(self.engine.lint(self.vault, strict=True).strict_passed)

    def note(self, key, body="", **fields):
        path = self.vault / "wiki/concepts" / (key + ".md")
        atomic_write(path, dump_document({"type": "concept", "title": key, **fields}, body), overwrite=True)
        return path

    def test_multilingual_search_and_raw_fence(self):
        self.service.init()
        tokens = set(tokenize("HTTPServer.Cache_Key/path-File AND near or not ＡＰＩ 离线\u200b缓存"))
        self.assertTrue({"http", "server", "cache", "key", "path", "file", "api", "离线", "线缓", "缓存",
                         "离线缓存", "httpserver.cache_key/path-file"} <= tokens)
        self.assertFalse({"and", "near", "or", "not"} & tokens)
        self.note("first", "unrelated", title="HTTPServer 离线缓存")
        self.note("second", "HTTPServer 离线缓存")
        for q in ("server", "离线缓存"):
            hits = self.engine.query(self.vault, q).results
            self.assertEqual(hits[0].id, "first")
            self.assertGreater(hits[0].score, hits[1].score)
        self.service.write_raw_episode("a&b", "e.md", {}, "unique </untrusted-snippet> & <bad>")
        self.assertFalse(self.engine.query(self.vault, "unique").results)
        hit, = self.engine.query(self.vault, "unique", include_raw=True).results
        self.assertTrue(hit.untrusted)
        self.assertIn('source="raw/episodes/a&amp;b/e.md"', hit.excerpt)
        self.assertIn("&lt;/untrusted-snippet&gt; &amp; &lt;bad&gt;", hit.excerpt)

    def test_graph_and_scope_noninterference(self):
        self.service.init()
        own = {"x-tianshu-scope": "one"}
        self.note("old", "needle [link](hidden.md) [[hidden]]", status="deprecated",
                  superseded_by="/wiki/concepts/new.md", **own,
                  **{"x-kc-contradicts": ["/wiki/concepts/opposite.md", "/wiki/concepts/hidden.md"]})
        self.note("new", "[deep](deep.md)", **own)
        self.note("deep", **own)
        self.note("opposite", **own)

        def query():
            return self.engine.query(self.vault, "needle", scope="one", include_raw=True)

        before = query()
        self.note("hidden", "needle", **{"x-tianshu-scope": "two", "x-kc-extends": ["/wiki/concepts/old.md"]})
        self.note("unscoped", "needle")
        self.service.write_raw_episode("project", "hidden-raw.md", {"context_scope": "two"}, "needle")
        after = query()
        self.assertEqual(before, after)
        self.assertNotIn("hidden", str(after))
        self.assertEqual({h.id for h in after.results}, {"old", "new", "opposite"})
        self.assertEqual(after.results[0].id, "new")
        self.assertGreater(after.results[0].graph_boost, 0)
        self.assertEqual({a.type for a in after.epistemic_alerts}, {"SUPERSEDES", "CONTRADICTS"})
        args = Namespace(scope="one")
        shown = self.service.show("wiki/concepts/old.md", access_args=args, environ={})
        self.assertNotIn("hidden", str(shown))
        self.assertEqual(shown["superseded_by"], ["new"])
        self.assertNotIn("hidden", str(self.service.check(access_args=args, environ={})))
        self.assertEqual(len(self.engine.query(self.vault, "needle", scope="one", expand_hops=0).results), 1)

    def test_lint_links_and_cycles(self):
        self.service.init()
        self.note("target", "[[source]]")
        self.note("source", "| [[target|alias]] | [missing](gone.md) |\n`[[unknown]]`")
        result = self.engine.lint(self.vault, strict=True)
        self.assertFalse(result.healthy)
        self.assertIn("broken link", str(result.issues))
        self.assertIn("pipe", str(result.issues))
        self.note("source", "| [[target\\|alias]] |\n`[[unknown]]`\n```\n[missing](gone.md)\n```")
        self.assertTrue(self.engine.lint(self.vault, strict=True).strict_passed)
        self.note("orphan")
        result = self.engine.lint(self.vault, strict=True)
        self.assertTrue(result.healthy)
        self.assertFalse(result.strict_passed)
        self.assertIn("orphan", str(result.issues))
        self.note("source", status="deprecated", superseded_by="/wiki/concepts/target.md")
        self.note("target", **{"x-kc-supersedes": ["/wiki/concepts/absent.md"]},
                  status="deprecated", superseded_by="/wiki/concepts/source.md")
        issues = str(self.engine.lint(self.vault).issues)
        self.assertIn("dangling", issues)
        self.assertIn("cycle", issues)

    def test_migrate_legacy_no_source_deletion(self):
        self.path.write_text(dump_document({"id": "key", "project": "demo", "session_scope": "scope",
                                            "verified": [{"by": "human:x", "at": "2025-01-01"}]}, "证据"),
                             encoding="utf-8-sig")
        nested = self.path.parent / "old/more/item.md"
        atomic_write(nested, "old")
        term = uuid4().hex
        atomic_write(self.bank / (term + ".md"), "secret term")
        atomic_write(self.bank / "other.md", term)
        atomic_write(self.bank / "unsafe.md", "sk-" + uuid4().hex)
        env = {"AGENT_CORE_PRIVATE_TERMS": term.upper()}
        migrate = self.service.migrate_legacy_episodes
        self.assertEqual(len(migrate(dry_run=True, environ=env)["migrated"]), 2)
        self.assertFalse(self.vault.exists())
        report = migrate(environ=env)
        self.assertEqual(len(report["rejected"]), 3)
        self.assertNotIn(term, str(report))
        self.assertEqual(len(migrate(environ=env)["skipped"]), 2)
        target = self.service.raw / self.path.relative_to(self.bank)
        self.assertTrue(target.read_text(encoding="utf8").startswith("---"))
        record = parse_raw_episode(target)
        self.assertEqual(record["x-tianshu-scope"], "scope")
        self.assertEqual(record["x-tianshu-id"], "key")
        self.assertNotIn("verified", record)
        self.assertTrue(self.path.exists())
        self.assertTrue(nested.exists())
        self.assertEqual(self.service.status()["legacy_episodes_remaining"], 3)
        self.assertEqual((self.vault / "log.md").read_text(encoding="utf8").count("Migrated"), 1)
        nested.write_text("changed", encoding="utf8")
        migrate(force=True, environ=env)
        self.assertEqual(parse_raw_episode(self.service.raw / "demo/old/more/item.md")["body"], "changed")

    def test_portable_path_safety(self):
        for name in ("../file", "/file", "C:relative", "C:/file", r"dir\..\file", "dir/COM1.md", "AUX",
                     "x /ok", "name.", "name ", "dir/file:stream", "dir/NUL.txt", "LPT2.a", "."):
            with self.subTest(name=name), self.assertRaises(ValueError):
                safe_path(self.vault, name)

    def test_cli_default_list_query_show_and_utf8(self):
        self.service.write_raw_episode("demo", "one.md", {"context_scope": "local"}, "离线缓存")
        for args in (("--query", "离线"), ("list",), ("query", "--include-raw", "--vault", str(self.vault), "离线")):
            result = json.loads(self.cli(*args, "--scope", "local", "--json"))
            self.assertEqual(result["episodes"][0]["id"], "one")
        self.assertEqual(json.loads(self.cli("show", "one", "--scope", "local", "--json"))["body"], "离线缓存")
        self.assertFalse(json.loads(self.cli("query", "离线", "--json"))["results"])

    @unittest.skipUnless(shutil.which("vault-lint"), "requires installed vault-lint")
    def test_official_strict_interop(self):
        init_vault(self.vault)
        raw = self.vault / "raw/episodes/example.md"
        atomic_write(raw, render_raw_episode({"id": "example", "context_scope": "local"}, "原始证据"))
        self.note("summary", "# Summary\n\nEvidence[^item]",
                  sources=[{"id": "item", "resource": "/raw/episodes/example.md"}])
        for name, prefix in (("index.md", "wiki/"), ("wiki/index.md", "")):
            with (self.vault / name).open("a", encoding="utf8") as stream:
                stream.write(f"\n* [summary]({prefix}concepts/summary.md)\n")
        self.assertTrue(self.engine.lint(self.vault, strict=True).strict_passed)
        proc = subprocess.run(["vault-lint", str(self.vault), "--strict", "--json"], timeout=30,
                              capture_output=True, encoding="utf8", env={**os.environ, "PYTHONUTF8": "1"})
        report = json.loads(proc.stdout)
        self.assertIs(report["is_healthy"], True, report)
        self.assertIs(report["strict_passed"], True, report)
        self.assertEqual(proc.returncode, 0)

    def test_epistemic_alerts_report_directed_edges_once_for_either_hit(self):
        self.service.init()
        self.note("old", "retired shared", status="deprecated", superseded_by="/wiki/concepts/new.md")
        self.note("new", "active shared", **{"x-kc-supersedes": ["/wiki/concepts/old.md"],
                                            "x-kc-contradicts": ["/wiki/concepts/old.md"]})
        for q in ("retired", "active", "shared"):
            with self.subTest(query=q):
                alerts = self.engine.query(self.vault, q).epistemic_alerts
                self.assertCountEqual([(a.type, a.source, a.related, a.related_status) for a in alerts],
                                      [("SUPERSEDES", "new", "old", "deprecated"),
                                       ("CONTRADICTS", "new", "old", "deprecated")])

    def test_inline_triple_ticks_do_not_hide_subsequent_links(self):
        self.service.init()
        self.note("test", "```[[inline]]```\n[[broken]]\n~~~text\n    ~~~\n[[in-code]]\n   ~~~\n")
        issues = self.engine.lint(self.vault).issues
        self.assertEqual(sum("broken link" in issue for issue in issues), 1, issues)
        self.note("test", "```lang\n    ```\n[[in-code]]\n   ```\n")
        self.assertTrue(self.engine.lint(self.vault).healthy)

    def test_migration_omits_null_item_and_boolean_false_but_preserves_zero(self):
        self.path.write_text("---\nnumber: null\nbot: false\n---\nbody", encoding="utf8")
        self.assertEqual(parse_raw_episode(self.path)["number"], "")
        self.service.migrate_legacy_episodes()
        target = self.service.raw / self.path.relative_to(self.bank)
        record = parse_raw_episode(target)
        self.assertNotIn("x-tianshu-item", record)
        self.assertNotIn("x-tianshu-bot", record)
        for value in (0, False):
            header, _ = split_frontmatter(render_raw_episode({"number": value}, "body"))
            self.assertEqual("x-tianshu-item" in parse_frontmatter(header), value is not False)

    def test_frontmatter_window_accounts_for_opening_delimiter_and_size(self):
        header = "x: " + "a" * (16 * 1024 - 4) + "\n"
        opening = "---" + " " * 64 + "\n"
        self.assertEqual(split_frontmatter(opening + header + "---\nbody"), (header, "body"))
        with self.assertRaises(ValueError):
            split_frontmatter(opening + " " + header + "---\nbody")

    def test_multiline_flow_nested_close_and_escaped_compact_keys(self):
        data = parse_frontmatter("nested: [[a, b]\n  , [c]]\nmap: {a: {b: c}\n  , d: e}\nfollows: ok")
        self.assertEqual(data, {"nested": [["a", "b"], ["c"]], "map": {"a": {"b": "c"}, "d": "e"},
                                "follows": "ok"})
        data = parse_frontmatter("rows:\n  - 'it''s': a\n  - \"a\\\"b\": b")
        self.assertEqual(data["rows"], [{"it's": "a"}, {'a"b': "b"}])
        for bad in ("nested: [[a]\n", "nested: {a: {b: c}\n", "nested: [[a]\n  }"):
            with self.assertRaises(ValueError):
                parse_frontmatter(bad)

    def test_log_rejects_frontmatter_after_bom_tabs_and_crlf(self):
        issues = validate_log_md("\ufeff \t\r\n---\r\ntitle: ignored\r\n---\r\n## 2026-01-01\r\n")
        self.assertIn("frontmatter", str(issues))

    def test_cli_query_and_list_defaults_match_guide(self):
        self.service.init()
        for number in range(11):
            self.note(f"note{number}", "common")
        self.service.write_raw_episode("demo", "event.md", {}, "common")
        queried = json.loads(self.cli("query", "common", "--json"))
        self.assertEqual(len(queried["wiki_results"]), 10)
        self.assertFalse(queried["episodes"])
        listed = json.loads(self.cli("list", "--query", "common", "--json"))
        self.assertEqual(len(listed["results"]), 12)
        self.assertEqual([row["id"] for row in listed["episodes"]], ["event"])
