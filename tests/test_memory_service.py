from argparse import Namespace
from dataclasses import asdict
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from core.capsule import SecretDetectedError, write_capsule
from core.memory_service import MemoryService, default_vault_path, mirror_episode_to_vault
from core.ports import EngineStatus, EpistemicAlert, KnowledgeHit, KnowledgeQueryResult, LintResult
from core.recall import RecallAccessError


CHILD = {"AGENT_CORE_CONTEXT_ROLE": "child", "AGENT_CORE_CONTEXT_SCOPE": "local"}


class FakeEngine:
    def __init__(self):
        self.calls = []
        self.hit = KnowledgeHit("note", "方法", 2, "内容", "wiki/entities/demo.md")
        self.alert = EpistemicAlert("CONTRADICTS", "note", "other")
        self.health = LintResult(True, True)

    def status(self, *, check_upstream=False):
        self.calls.append(check_upstream)
        return EngineStatus("fake", True)

    def query(self, vault_root, query_text, *, limit=10, expand_hops=1):
        self.calls.append((vault_root, query_text, limit, expand_hops))
        return KnowledgeQueryResult(True, query_text, (self.hit,), (self.alert,))

    def lint(self, vault_root, *, strict=False):
        self.calls.append((vault_root, strict))
        return self.health


class MemoryTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.vault = self.root / "vault"
        self.raw = self.vault / "raw" / "episodes"
        self.wiki = self.vault / "wiki"
        self.episodes = self.root / "memory" / "episodes"
        self.engine = FakeEngine()
        self.service = MemoryService(self.root, self.vault, self.engine)

    def episode(self, key, project="demo", scope="local", supersedes=()):
        path = self.episodes / project / (key + ".md")
        write_capsule(path, {"id": key, "context_scope": scope, "supersedes": list(supersedes)}, "缓存")
        return path

    def test_default_vault_path(self):
        env = {"KC_VAULT_PATH": "~/custom"}
        self.assertEqual(default_vault_path(self.root, Path("~/chosen"), env), Path.home() / "chosen")
        self.assertEqual(default_vault_path(self.root, environ=env), Path.home() / "custom")
        self.assertEqual(default_vault_path(self.root, environ={"KC_VAULT_PATH": ""}),
                         self.root / "memory" / "vault")

    def test_mirror(self):
        def mirror(text, **opts):
            return mirror_episode_to_vault("demo", "a.md", text, self.vault, **opts)

        self.assertIsNone(mirror("one"))
        self.assertFalse(self.vault.exists())
        self.raw.parent.mkdir(parents=True)
        self.assertEqual(mirror("one"), {"path": "raw/episodes/demo/a.md", "action": "written"})
        self.assertEqual(mirror("two")["action"], "skipped")
        self.assertEqual((self.raw / "demo/a.md").read_text(encoding="utf-8"), "one")
        self.assertEqual(mirror("two", overwrite=True)["action"], "written")
        for content in ("sk-" + uuid4().hex, "/home" + "/" + uuid4().hex):
            with self.assertRaises(SecretDetectedError) as exc:
                mirror(content)
            self.assertNotIn(content, str(exc.exception))
        for project, filename in (("..", "a.md"), ("demo", "../a.md"), ("demo", r"..\a.md"),
                                  ("demo/../archive", "a.md"), ("demo/invalid?", "a.md"),
                                  ("demo/home" + "/" + uuid4().hex, "a.md")):
            with self.assertRaises(ValueError):
                mirror_episode_to_vault(project, filename, "one", self.vault)

    def test_status_recognizes_all_reference_forms(self):
        self.wiki.mkdir(parents=True)
        for key in ("first", "second", "third", "zeta", "fourth"):
            write_capsule(self.raw / f"2026-01-01-note-{key}.md", {"id": key}, "body")
        (self.wiki / "index.md").write_text("2026-01-01-note-first.md", encoding="utf-8")
        (self.wiki / "page.md").write_text("[[note-second]] third fourth-extra", encoding="utf-8")
        self.episode("local")
        status = self.service.status(check_upstream=True)
        self.assertEqual(self.engine.calls, [True])
        self.assertEqual(status["engine"]["name"], "fake")
        self.assertTrue(status["vault_exists"])
        self.assertEqual(status["episodes_total"], 1)
        self.assertEqual(status["raw_episodes_total"], 5)
        self.assertEqual(status["wiki_notes_total"], 1)
        self.assertEqual(status["uncompiled_episodes"], ["fourth", "zeta"])

    def test_status_does_not_read_external_references_or_capsules(self):
        self.wiki.mkdir(parents=True)
        reference = self.wiki / "external.md"
        reference.write_text("uncompiled", encoding="utf-8")
        external = self.raw / "external.md"
        write_capsule(external, {"id": "hidden"}, "body")
        write_capsule(self.raw / "uncompiled.md", {"id": "uncompiled"}, "body")
        resolve = Path.resolve
        with patch.object(Path, "resolve", lambda p: self.root if p in (external, reference) else resolve(p)):
            self.assertEqual(self.service.status()["uncompiled_episodes"], ["uncompiled"])

    def test_sync_preserves_nested_paths_and_skips_until_forced(self):
        source = self.episode("a", "demo/sub")
        target = self.raw / "demo/sub/a.md"
        self.assertEqual(self.service.sync_raw(dry_run=True)["copied"], ["demo/sub/a.md"])
        self.assertFalse(self.vault.exists())
        self.assertEqual(self.service.sync_raw()["copied"], ["demo/sub/a.md"])
        source.write_text("update", encoding="utf-8")
        self.assertEqual(self.service.sync_raw()["skipped"], ["demo/sub/a.md"])
        self.assertNotEqual(target.read_text(encoding="utf-8"), "update")
        self.service.sync_raw(force=True)
        self.assertEqual(target.read_text(encoding="utf-8"), "update")

    def test_sync_rejects_sensitive_content_and_escaping_target(self):
        for key, prefix in (("one", "sk-"), ("two", "/home" + "/")):
            self.episode(key).write_text(prefix + uuid4().hex, encoding="utf-8")
        self.assertEqual(len(self.service.sync_raw()["rejected"]), 2)
        self.assertFalse(self.vault.exists())

    def test_sync_strips_bom_and_applies_vault_terms_only_on_copy(self):
        private = uuid4().hex
        self.episode("one").write_text("缓存", encoding="utf-8-sig")
        self.episode("two").write_text(private, encoding="utf-8")
        self.episode("three", project=private)
        with patch.dict(os.environ, AGENT_CORE_PRIVATE_TERMS="unused,\n; " + private.upper()):
            self.assertTrue(self.service.check()["ok"])
            report = self.service.sync_raw()
            self.assertEqual(report["copied"], ["demo/one.md"])
            self.assertCountEqual(report["rejected"], ["demo/two.md", "[redacted]"])
            self.assertNotIn(private, str(report))
            self.assertEqual((self.raw / "demo/one.md").read_text(encoding="utf-8"), "缓存")
            self.assertTrue(self.service.check()["ok"])

    def test_sync_and_mirror_reject_resolved_path_escape(self):
        self.episode("one")
        self.raw.mkdir(parents=True)
        target = self.raw / "demo/one.md"
        resolve = Path.resolve
        with patch.object(Path, "resolve", lambda p: self.root if p == target else resolve(p)):
            with self.assertRaises(ValueError):
                mirror_episode_to_vault("demo", "one.md", "text", self.vault)
            self.assertEqual(self.service.sync_raw()["rejected"], ["demo/one.md"])
        self.assertFalse(target.exists())

    def test_wiki_and_project_fallback(self):
        self.wiki.mkdir(parents=True)
        self.episode("a", "other")
        self.episode("b")
        result = self.service.query("缓存", access_args=Namespace(), limit=4, expand_hops=0,
                                    project="demo", environ={})
        self.assertEqual(self.engine.calls, [(self.vault, "缓存", 4, 0)])
        self.assertEqual(result["wiki_results"], [asdict(self.engine.hit)])
        self.assertEqual(result["epistemic_alerts"], [asdict(self.engine.alert)])
        self.assertEqual(result["episodes"], [])
        result = self.service.query("缓存", access_args=Namespace(), project="other", environ={})
        self.assertEqual(result["wiki_results"], [])
        self.assertEqual([row["id"] for row in result["episodes"]], ["a"])
        result = self.service.query("缓存", access_args=Namespace(), include_raw=True,
                                    prefer_project="demo", environ={})
        self.assertEqual([row["id"] for row in result["episodes"]], ["b", "a"])

    def test_child_cannot_widen_or_see_hidden_links(self):
        self.wiki.mkdir(parents=True)
        self.episode("one", supersedes=["missing"])
        self.episode("two", scope="remote", supersedes=["one", "other"])
        with self.assertRaises(RecallAccessError):
            self.service.query("缓存", access_args=Namespace(role="main", scope="all"), environ=CHILD)
        self.assertFalse(self.engine.calls)
        for args, env in ((Namespace(role="main"), CHILD), (Namespace(role="main", scope="local"), {})):
            result = self.service.query("缓存", access_args=args, environ=env)
            self.assertEqual(result["wiki_results"], [])
            self.assertEqual(result["epistemic_alerts"], [])
            self.assertEqual(self.engine.calls, [])
            self.assertEqual([row["id"] for row in result["episodes"]], ["one"])
            self.assertEqual(result["episodes"][0]["superseded_by"], [])
            self.assertEqual(result["dangling_supersedes"], [{"id": "one", "supersedes": "missing"}])

    def test_query_keeps_good_episodes_and_reports_redacted_errors(self):
        self.episode("good")
        self.episode("good", project="other")
        name = "DESKTOP-" + uuid4().hex[:8]
        bad = self.episodes / (name + ".md")
        bad.write_bytes(b"\xff")
        outside = self.episode("outside")
        resolve = Path.resolve
        with patch.object(Path, "resolve", lambda p: self.root if p == outside else resolve(p)):
            for env in ({}, CHILD):
                result = self.service.query("缓存", access_args=Namespace(), environ=env)
                self.assertEqual([row["id"] for row in result["episodes"]], ["good"])
                self.assertEqual(len(result["episode_errors"]), 3)
                self.assertNotIn(name, str(result))
                if env:
                    self.assertNotIn("outside", str(result))

    def test_project_filter_preserves_cross_project_supersession_and_zero_score_order(self):
        self.episode("2026-01-01-old")
        self.episode("2026-01-02-new", project="other", supersedes=["2026-01-01-old", "missing"])
        result = self.service.query("缓存", access_args=Namespace(), project="demo", environ=CHILD)
        self.assertEqual(len(result["episodes"]), 1)
        self.assertEqual(result["episodes"][0]["superseded_by"], ["2026-01-02-new"])
        self.assertEqual(result["dangling_supersedes"], [{"id": "2026-01-02-new", "supersedes": "missing"}])
        result = self.service.query("absent", access_args=Namespace(), prefer_project="demo", environ={})
        self.assertEqual(result["episodes"][0]["project"], "other")

    def test_verified_cross_scope(self):
        self.wiki.mkdir(parents=True)
        repo = self.root / "workspace" / "repo"
        repo.mkdir(parents=True)

        def git(*args):
            return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()

        git("init", "-q")
        git("-c", "user.name=test", "-c", "user.email=test@example.invalid",
            "commit", "--allow-empty", "-qm", "boundary")
        self.episode("one")
        self.episode("two", scope="remote")
        args = Namespace(scope="remote", allow_cross_scope=True, requirement="REQ-1",
                         workspace=str(repo.parent), repo=str(repo), expected_branch=git("branch", "--show-current"),
                         expected_commit=git("rev-parse", "HEAD"))
        result = self.service.query("缓存", access_args=args, environ=CHILD)
        self.assertEqual(result["authorization"]["kind"], "cross-scope")
        self.assertEqual([row["id"] for row in result["episodes"]], ["two"])
        self.assertEqual(self.engine.calls, [])
        args.scope = "all"
        result = self.service.query("缓存", access_args=args, environ=CHILD)
        self.assertEqual(result["authorization"]["kind"], "cross-scope")
        self.assertEqual(result["wiki_results"], [asdict(self.engine.hit)])
        self.assertEqual(result["epistemic_alerts"], [asdict(self.engine.alert)])
        self.assertEqual(self.engine.calls, [(self.vault, "缓存", 10, 1)])

    def test_no_engine_uses_raw_only_when_local_empty(self):
        service = MemoryService(self.root, self.vault)
        write_capsule(self.raw / "a.md", {"id": "raw"}, "缓存")
        self.episodes.mkdir(parents=True)
        self.assertFalse(service.status()["engine"]["available"])
        for key in ("raw", "local"):
            result = service.query("缓存", access_args=Namespace(), environ={})
            self.assertFalse(result["upstream_available"])
            self.assertEqual([row["id"] for row in result["episodes"]], [key])
            if key == "raw":
                self.episode("local")

    def test_check_security_and_lint(self):
        self.wiki.mkdir(parents=True)
        self.raw.mkdir(parents=True)
        self.engine.health = LintResult(True, True, False, ("drift",))
        self.assertTrue(self.service.check()["ok"])
        self.assertFalse(self.service.check(strict=True)["ok"])
        self.assertEqual(self.engine.calls[-1], (self.vault, True))
        self.engine.health = LintResult(True, False)
        self.assertFalse(self.service.check()["ok"])
        self.engine.health = LintResult(False, False)
        self.assertTrue(self.service.check()["ok"])
        private = uuid4().hex
        (self.wiki / "index.md").write_text("sk-" + uuid4().hex, encoding="utf-8")
        (self.raw / "x.md").write_text("/home" + "/" + uuid4().hex, encoding="utf-8")
        (self.vault / "log.md").write_text(private, encoding="utf-8")
        self.assertEqual(len(self.service.check(environ={})["security_errors"]), 2)
        result = self.service.check(environ={"AGENT_CORE_PRIVATE_TERMS": "unused;\n," + private.upper()})
        self.assertFalse(result["ok"])
        self.assertEqual(len(result["security_errors"]), 3)
        self.assertNotIn(private, str(result))

    def test_check_both_episode_libraries(self):
        self.episode("a", supersedes=["b"])
        self.episode("b", supersedes=["a"])
        self.episode("a", project="other")
        write_capsule(self.raw / "missing.md", {"supersedes": ["unknown"]}, "body")
        result = self.service.check()
        self.assertFalse(result["ok"])
        self.assertEqual(len(result["episode_errors"]), 1)
        self.assertEqual(result["supersedes_cycles"], [["a", "b", "a"]])
        self.assertEqual(result["dangling_supersedes"], [{"id": "missing", "supersedes": "unknown"}])

    def test_check_scans_unsynced_episodes_and_arbitrary_vault_directories(self):
        credential = "sk-" + uuid4().hex
        location = "/home" + "/" + uuid4().hex
        self.episode("first").write_text(credential, encoding="utf-8")
        self.episode("second").write_text(location, encoding="utf-8")
        self.assertFalse(self.vault.exists())
        result = self.service.check()
        self.assertFalse(result["ok"])
        self.assertEqual(len(result["security_errors"]), 2)
        self.assertNotIn(credential, str(result))
        self.assertNotIn(location, str(result))
        nested = self.vault / "archive" / "more"
        nested.mkdir(parents=True)
        (nested / "page.md").write_text(credential, encoding="utf-8")
        self.assertEqual(len(self.service.check()["security_errors"]), 3)
