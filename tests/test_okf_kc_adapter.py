from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from adapters.okf_kc import OkfKcEngine, cli, engine
from core.memory_service import MemoryService


def response(data, code=0):
    return subprocess.CompletedProcess([], code, json.dumps(data, ensure_ascii=False))


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.adapter = OkfKcEngine()
        self.vault = Path("vault")
        which = patch.object(shutil, "which", side_effect=lambda name: name)
        which.start()
        self.addCleanup(which.stop)
        run = patch.object(subprocess, "run")
        self.run = run.start()
        self.addCleanup(run.stop)

    def test_status_only_checks_upstream_on_request(self):
        with patch.object(engine.metadata, "version", return_value="installed") as version:
            status = self.adapter.status()
            version.assert_called_once_with("knowledge-compiler")
            self.assertTrue(status.available)
            self.assertEqual(status.commands, {"vault-query": True, "vault-lint": True})
            self.run.assert_not_called()
            self.run.return_value = response({"current": True})
            self.assertEqual(self.adapter.status(check_upstream=True).upstream, {"current": True})
            self.assertEqual(self.run.call_args.args[0], ["vault-lint", "--check-okf-upstream", "--json"])

    def test_query_maps_native_fields_and_passes_utf8(self):
        row = {"id": "one", "rel_path": "wiki/one.md", "title": "缓存", "score": 3.5,
               "excerpt": "离线", "status": "stable", "untrusted": True, "graph_boost": 1.2,
               "via_edges": [{"source": "two"}]}
        alert = {"type": "SUPERSEDES", "source": "one", "related": "two", "related_status": "old"}
        self.run.return_value = response({"results": [row], "epistemic_alerts": [alert]})
        result = self.adapter.query(self.vault, "缓存", limit=2, expand_hops=0)
        argv = self.run.call_args.args[0]
        self.assertEqual(argv, ["vault-query", "--vault", str(self.vault), "--limit", "2",
                                "--expand-hops", "0", "--json", "缓存"])
        self.assertNotIn("--include-raw", argv)
        options = self.run.call_args.kwargs
        self.assertEqual(options["env"]["PYTHONUTF8"], "1")
        self.assertEqual(options["encoding"], "utf-8")
        self.assertEqual(options["errors"], "replace")
        self.assertEqual(options["timeout"], 30)
        self.assertTrue(result.available)
        self.assertEqual(result.results[0].path, row["rel_path"])
        self.assertEqual(result.results[0].via_edges, tuple(row["via_edges"]))
        self.assertTrue(result.results[0].untrusted)
        self.assertEqual(result.epistemic_alerts[0].related_status, "old")

    def test_scope_and_raw(self):
        self.assertFalse(self.adapter.query(self.vault, "q", scope="restricted").available)
        self.run.assert_not_called()
        self.run.return_value = response({"results": []})
        self.adapter.query(self.vault, "q", include_raw=True)
        self.assertIn("--include-raw", self.run.call_args.args[0])

    def test_native_fallback(self):
        with TemporaryDirectory() as temp, patch.object(engine, "_command", return_value=None):
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(cli.main(["query", "q", "--root", temp, "--json"]), 0)
            self.assertEqual(json.loads(out.getvalue())["engine"], "tianshu-okf-v0.3")
            self.run.assert_not_called()

    def test_module_fallback(self):
        self.run.return_value = response({"results": []})
        with patch.object(shutil, "which", return_value=None), patch.object(engine.util, "find_spec") as find:
            self.assertTrue(self.adapter.query(self.vault, "query").available)
            find.assert_called_once_with("scripts.vault_query")
            self.assertEqual(self.run.call_args.args[0][:4], [sys.executable, "-B", "-m", "scripts.vault_query"])

    def test_nullable_query_fields_do_not_disable_wiki(self):
        row = {"id": "one", "title": "缓存", "score": 1, "graph_boost": None}
        self.run.return_value = response({"results": [row], "epistemic_alerts": None})
        result = self.adapter.query(self.vault, "缓存")
        self.assertTrue(result.available)
        self.assertEqual(result.results[0].graph_boost, 0.0)
        self.assertEqual(result.epistemic_alerts, ())

    def test_absent(self):
        with (patch.object(shutil, "which", return_value=None),
              patch.object(engine.util, "find_spec", side_effect=ModuleNotFoundError),
              patch.object(engine.metadata, "version", side_effect=engine.metadata.PackageNotFoundError)):
            status = self.adapter.status(check_upstream=True)
            self.assertFalse(status.available)
            self.assertIsNone(status.version)
            self.assertFalse(self.adapter.query(self.vault, "q").available)
            self.assertFalse(self.adapter.lint(self.vault).available)
            self.run.assert_not_called()

    def test_invalid_output_and_failure(self):
        for result in (response({"results": []}, 1), subprocess.CompletedProcess([], 0, "invalid")):
            self.run.return_value = result
            query = self.adapter.query(self.vault, "q")
            self.assertFalse(query.available)
            self.assertTrue(query.error)
        self.assertTrue(self.adapter.lint(self.vault).error)
        self.run.side_effect = subprocess.TimeoutExpired([], 30)
        self.assertFalse(self.adapter.query(self.vault, "q").available)

    def test_lint_finding_exit_code(self):
        data = {"is_healthy": True, "strict_passed": False, "orphan_notes": ["one"]}
        self.run.return_value = response(data, 1)
        lint = self.adapter.lint(self.vault, strict=True)
        self.assertEqual(self.run.call_args.args[0], ["vault-lint", str(self.vault), "--json", "--strict"])
        self.assertTrue(lint.available)
        self.assertTrue(lint.healthy)
        self.assertFalse(lint.strict_passed)
        self.assertIsNone(lint.error)
        self.assertEqual(lint.raw, data)
        self.assertIn("orphan_notes: 1", lint.issues)
        self.run.return_value = response({"healthy": False, "issues": ["broken"]}, 1)
        self.assertEqual(self.adapter.lint(self.vault).issues, ("broken",))

    def test_strict_nonzero_without_verdict_fails_closed(self):
        self.run.return_value = response({"is_healthy": True}, 1)
        lint = self.adapter.lint(self.vault, strict=True)
        self.assertTrue(lint.healthy)
        self.assertIs(lint.strict_passed, False)
        self.assertIsNone(self.adapter.lint(self.vault).strict_passed)
        self.run.return_value = response({"is_healthy": True}, 0)
        self.assertIsNone(self.adapter.lint(self.vault, strict=True).strict_passed)

    def test_cli_failures(self):
        with TemporaryDirectory() as temp, redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            vault = Path(temp) / "custom"
            args = ["--root", temp, "--vault", str(vault)]
            with patch.dict(os.environ, AGENT_CORE_CONTEXT_ROLE="child", AGENT_CORE_CONTEXT_SCOPE="current"):
                with self.assertRaises(SystemExit) as exc:
                    cli.main([*args, "query", "缓存", "--role", "main", "--scope", "all"])
                self.assertEqual(exc.exception.code, 2)
            episodes = Path(temp) / "memory" / "episodes"
            episodes.mkdir(parents=True)
            (episodes / "a.md").write_text("sk-" + uuid4().hex, encoding="utf-8")
            with self.assertRaises(SystemExit):
                cli.main([*args, "sync-raw", "--json"])
            vault.mkdir()
            (vault / "purpose.md").write_text("sk-" + uuid4().hex, encoding="utf-8")
            self.assertEqual(cli.main([*args, "check", "--strict", "--json"]), 1)
            self.run.assert_not_called()


@unittest.skipUnless(shutil.which("vault-query") and shutil.which("vault-lint"), "requires knowledge-compiler")
class InstalledEngineTests(unittest.TestCase):
    def test_real_raw_preserves_tianshu_identity(self):
        with TemporaryDirectory() as temp:
            service = MemoryService(temp, Path(temp) / "custom", OkfKcEngine())
            service.write_raw_episode("demo", "date-example.md", {"id": "example", "context_scope": "one"}, "离线缓存")
            report = service.query("离线缓存", include_raw=True, access_args=None, environ={})
            self.assertEqual(report["engine"], "okf_kc")
            hit, = report["episodes"]
            self.assertEqual((hit["id"], hit["scope"], hit["project"]), ("example", "one", "demo"))
            self.assertTrue(hit["untrusted"])
            self.assertTrue(service.check(strict=True)["ok"])

    def test_real_chinese_query_and_lint(self):
        with TemporaryDirectory() as temp:
            vault = Path(temp)
            note = vault / "wiki" / "entities" / "demo.md"
            note.parent.mkdir(parents=True)
            (vault / "raw").mkdir()
            note.write_text("---\nid: demo\ntitle: 离线缓存\ntype: entity\n---\n# 离线缓存\n离线缓存", encoding="utf-8")
            adapter = OkfKcEngine()
            result = adapter.query(vault, "离线缓存")
            self.assertTrue(result.available, result.error)
            self.assertEqual(result.results[0].title, "离线缓存")
            self.assertEqual(result.results[0].path, "wiki/entities/demo.md")
            lint = adapter.lint(vault, strict=True)
            self.assertTrue(lint.available)
            self.assertIsNone(lint.error)
            self.assertIn("strict_passed", lint.raw)
