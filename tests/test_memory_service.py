from argparse import Namespace
from dataclasses import asdict
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from core.security import SecretDetectedError, atomic_write
from core.okf_format import dump_document, init_vault, parse_raw_episode
from core.memory_service import MemoryService, default_vault_path
from core.ports import EngineStatus, EpistemicAlert, KnowledgeHit, KnowledgeQueryResult, LintResult
from core.recall import RecallAccessError


CHILD = {"AGENT_CORE_CONTEXT_ROLE": "child", "AGENT_CORE_CONTEXT_SCOPE": "local"}


class FakeEngine:
    def __init__(self):
        self.calls = []
        self.hit = KnowledgeHit("note", "方法", 2, "内容", "wiki/entities/demo.md", project="demo")
        self.alert = EpistemicAlert("CONTRADICTS", "note", "other")
        self.health = LintResult(True, True)

    def status(self, *, check_upstream=False):
        self.calls.append(check_upstream)
        return EngineStatus("fake", True)

    def query(self, vault_root, query_text, *, limit=10, expand_hops=1, include_raw=False, scope=None):
        self.calls.append((vault_root, query_text, limit, expand_hops))
        return KnowledgeQueryResult(True, query_text, (self.hit,), (self.alert,))

    def lint(self, vault_root, *, strict=False):
        self.calls.append((vault_root, strict))
        return self.health


def link_directory(link, target):
    if os.name == "nt":
        # Junctions work on Windows without developer mode or elevation.
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


class MemoryTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.vault = self.root / "vault"
        self.raw = self.vault / "raw" / "episodes"
        self.wiki = self.vault / "wiki"
        self.episodes = self.root / "memory" / "episodes"
        self.engine = FakeEngine()
        self.service = MemoryService(self.root, self.vault, self.engine)

    def episode(self, key, project="demo", scope="local", supersedes=()):
        path = self.raw / project / (key + ".md")
        self.service.write_raw_episode(project, path.name, {"id": key, "context_scope": scope,
                                                            "supersedes": list(supersedes)}, "缓存")
        return path

    def test_default_vault_path(self):
        env = {"KC_VAULT_PATH": "~/custom"}
        self.assertEqual(default_vault_path(self.root, Path("~/chosen"), env), Path.home() / "chosen")
        self.assertEqual(default_vault_path(self.root, environ=env), Path.home() / "custom")
        self.assertEqual(default_vault_path(self.root, environ={"KC_VAULT_PATH": ""}),
                         self.root / "memory" / "vault")

    def test_write(self):
        def save(text, **opts):
            return self.service.write_raw_episode("demo", "a.md", {}, text, **opts)

        self.assertEqual(save("one", dry_run=True)["action"], "dry-run")
        self.assertFalse(self.vault.exists())
        self.raw.parent.mkdir(parents=True)
        self.assertEqual(save("one"), {"path": "raw/episodes/demo/a.md", "action": "written"})
        self.assertEqual(save("two")["action"], "skipped")
        self.assertEqual(parse_raw_episode(self.raw / "demo/a.md")["body"], "one")
        self.assertEqual(save("two", overwrite=True)["action"], "written")
        for content in ("sk-" + uuid4().hex, "/home" + "/" + uuid4().hex):
            with self.assertRaises(SecretDetectedError) as exc:
                save(content)
            self.assertNotIn(content, str(exc.exception))
        for project, filename in (("..", "a.md"), ("demo", "../a.md"), ("demo", r"..\a.md"),
                                  ("demo/../archive", "a.md"), ("demo/invalid?", "a.md"),
                                  ("demo/home" + "/" + uuid4().hex, "a.md")):
            with self.assertRaises(ValueError):
                self.service.write_raw_episode(project, filename, {}, "one")

    def test_status_recognizes_all_reference_forms(self):
        self.wiki.mkdir(parents=True)
        for key in ("first", "second", "third", "zeta", "fourth"):
            atomic_write(self.raw / f"2026-01-01-note-{key}.md", dump_document({"id": key}, "body"))
        (self.wiki / "index.md").write_text("2026-01-01-note-first.md", encoding="utf-8")
        (self.wiki / "page.md").write_text("[[note-second]] third fourth-extra", encoding="utf-8")
        atomic_write(self.episodes / "legacy.md", "local")
        status = self.service.status(check_upstream=True)
        self.assertEqual(self.engine.calls, [True])
        self.assertEqual(status["engine"]["name"], "fake")
        self.assertTrue(status["vault_exists"])
        self.assertEqual(status["legacy_episodes_remaining"], 1)
        self.assertEqual(status["raw_episodes_total"], 5)
        self.assertEqual(status["wiki_notes_total"], 1)
        self.assertEqual(status["uncompiled_episodes"], ["fourth", "zeta"])

    def test_status_does_not_read_external_references_or_capsules(self):
        self.wiki.mkdir(parents=True)
        reference = self.wiki / "external.md"
        reference.write_text("uncompiled", encoding="utf-8")
        external = self.raw / "external.md"
        atomic_write(external, dump_document({"id": "hidden"}, "body"))
        atomic_write(self.raw / "uncompiled.md", dump_document({"id": "uncompiled"}, "body"))
        resolve = Path.resolve
        with patch.object(Path, "resolve", lambda p: self.root if p in (external, reference) else resolve(p)):
            self.assertEqual(self.service.status()["uncompiled_episodes"], ["uncompiled"])

    def test_write_and_migrate_reject_resolved_path_escape(self):
        atomic_write(self.episodes / "demo/one.md", "text")
        target = self.raw / "demo/one.md"
        resolve = Path.resolve
        with patch.object(Path, "resolve", lambda p: self.root if p == target else resolve(p)):
            with self.assertRaises(ValueError):
                self.service.write_raw_episode("demo", "one.md", {}, "text")
            self.assertEqual(self.service.migrate_legacy_episodes()["rejected"], ["[redacted]"])
        self.assertFalse(target.exists())

    def test_global_uses_available_engine(self):
        self.service.init()
        result = self.service.query("缓存", access_args=Namespace(), limit=4, expand_hops=0,
                                    project="demo", environ={})
        self.assertEqual(self.engine.calls, [False, (self.vault, "缓存", 4, 0)])
        self.assertEqual(result["wiki_results"], [asdict(self.engine.hit)])
        self.assertEqual(result["epistemic_alerts"], [asdict(self.engine.alert)])
        self.assertEqual(result["episodes"], [])
        self.assertEqual(result["engine"], "fake")

    def test_child_cannot_widen_or_see_hidden_links(self):
        self.wiki.mkdir(parents=True)
        self.episode("one", supersedes=["missing"])
        self.episode("two", scope="remote", supersedes=["one", "other"])
        with self.assertRaises(RecallAccessError):
            self.service.query("缓存", access_args=Namespace(role="main", scope="all"), environ=CHILD)
        self.assertFalse(self.engine.calls)
        for args, env in ((Namespace(role="main"), CHILD), (Namespace(role="main", scope="local"), {})):
            result = self.service.query("缓存", include_raw=True, access_args=args, environ=env)
            self.assertEqual(result["wiki_results"], [])
            self.assertEqual(result["epistemic_alerts"], [])
            self.assertEqual(self.engine.calls, [])
            self.assertEqual([row["id"] for row in result["episodes"]], ["one"])
            self.assertEqual(result["episodes"][0]["superseded_by"], [])
            self.assertEqual(result["dangling_supersedes"], [])

    def test_query_keeps_good_episodes_and_reports_redacted_errors(self):
        self.episode("good")
        self.episode("good", project="other")
        name = "DESKTOP-" + uuid4().hex[:8]
        bad = self.raw / (name + ".md")
        bad.write_bytes(b"\xff")
        outside = self.episode("outside")
        resolve = Path.resolve
        with patch.object(Path, "resolve", lambda p: self.root if p == outside else resolve(p)):
            for env in ({}, CHILD):
                result = self.service.query("缓存", include_raw=True, access_args=Namespace(), environ=env)
                self.assertEqual({row["id"] for row in result["episodes"]}, {"good"})
                self.assertEqual(len(result["episode_errors"]), 3)
                self.assertNotIn(name, str(result))
                if env:
                    self.assertNotIn("outside", str(result))

    def test_project_filter_preserves_cross_project_supersession_and_zero_score_order(self):
        self.episode("2026-01-01-old")
        self.episode("2026-01-02-new", project="other", supersedes=["2026-01-01-old", "missing"])
        result = self.service.query("缓存", access_args=Namespace(), project="demo", include_raw=True, environ=CHILD)
        self.assertEqual(len(result["episodes"]), 1)
        self.assertEqual(result["episodes"][0]["superseded_by"], ["2026-01-02-new"])
        self.assertEqual(result["dangling_supersedes"], [])
        result = self.service.query("", access_args=Namespace(), include_raw=True, prefer_project="other", environ=CHILD)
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
        result = self.service.query("缓存", include_raw=True, access_args=args, environ=CHILD)
        self.assertEqual(result["authorization"]["kind"], "cross-scope")
        self.assertEqual([row["id"] for row in result["episodes"]], ["two"])
        self.assertEqual(self.engine.calls, [])
        args.scope = "all"
        result = self.service.query("缓存", include_raw=True, access_args=args, environ=CHILD)
        self.assertEqual(result["authorization"]["kind"], "cross-scope")
        self.assertEqual(result["wiki_results"], [asdict(self.engine.hit)])
        self.assertEqual(result["epistemic_alerts"], [asdict(self.engine.alert)])
        self.assertEqual(self.engine.calls, [False, (self.vault, "缓存", 10, 1)])

    def test_absent_engine_falls_back_and_never_searches_legacy(self):
        self.episode("raw")
        atomic_write(self.episodes / "legacy.md", "缓存")
        for engine in (None, self.engine):
            service = MemoryService(self.root, self.vault, engine)
            with patch.object(self.engine, "status", return_value=EngineStatus("fake", False)):
                self.assertTrue(service.status()["engine"]["available"])
                result = service.query("缓存", include_raw=True, access_args=Namespace(), environ={})
                self.assertEqual([row["id"] for row in result["episodes"]], ["raw"])
                self.assertEqual(result["engine"], "tianshu-okf-v0.3")
                self.assertEqual(service.query("缓存", access_args=Namespace(), environ={})["episodes"], [])
        self.assertEqual(self.engine.calls, [])

    def test_check_security_and_lint(self):
        self.wiki.mkdir(parents=True)
        self.service.init()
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
        atomic_write(self.raw / "missing.md", dump_document({"supersedes": ["unknown"]}, "body"))
        result = self.service.check()
        self.assertFalse(result["ok"])
        self.assertEqual(len(result["episode_errors"]), 1)
        self.assertEqual(result["supersedes_cycles"], [["a", "b", "a"]])
        self.assertEqual(result["dangling_supersedes"], [{"id": "missing", "supersedes": "unknown"}])

    def test_check_scans_unsynced_episodes_and_arbitrary_vault_directories(self):
        credential = "sk-" + uuid4().hex
        location = "/home" + "/" + uuid4().hex
        atomic_write(self.episodes / "first.md", credential)
        atomic_write(self.episodes / "second.md", location)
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

    def test_linked_ancestor_allows_init_write_query_and_strict_check(self):
        mount, actual = self.root / "mount", self.root / "actual"
        actual.mkdir()
        link_directory(mount, actual)
        vault = mount / "space/vault"
        init_vault(vault)
        service = MemoryService(mount, vault)
        service.write_raw_episode("demo", "item.md", {}, "evidence")
        self.assertTrue((actual / "space/vault/raw/episodes/demo/item.md").is_file())
        result = service.query("evidence", include_raw=True, access_args=None, environ={})
        self.assertEqual([row["id"] for row in result["episodes"]], ["item"])
        self.assertTrue(service.check(strict=True, environ={})["ok"])

    def test_vault_subtree_link_cannot_become_a_trusted_root(self):
        self.vault.mkdir()
        outside = self.root / "outside"
        atomic_write(outside / "episodes/hidden.md", dump_document({"id": "hidden"}, "evidence"))
        link_directory(self.vault / "raw", outside)
        service = MemoryService(self.root, self.vault)
        with self.assertRaises(ValueError):
            service.init()
        with self.assertRaises(ValueError):
            service.write_raw_episode("demo", "item.md", {}, "data", dry_run=True)
        result = service.query("evidence", include_raw=True, access_args=None, environ={})
        self.assertFalse(result["results"])
        self.assertTrue(service.check(environ={})["security_errors"])
        self.assertFalse((outside / "episodes/demo").exists())

    def test_scoped_status_hides_foreign_ids_totals_and_private_terms(self):
        private_id = uuid4().hex
        self.episode(private_id)
        self.episode("visible")
        self.episode("hidden", scope="other")
        atomic_write(self.wiki / "other.md", dump_document({"type": "note", "x-tianshu-scope": "other"}, "visible"))
        atomic_write(self.episodes / "legacy.md", "legacy")
        env = {"AGENT_CORE_PRIVATE_TERMS": private_id.upper()}
        for args, host in ((None, CHILD), (Namespace(scope="local"), {})):
            report = self.service.status(check_upstream=True, access_args=args, environ={**host, **env})
            self.assertNotIn(private_id, str(report))
            self.assertNotIn("hidden", str(report))
            self.assertCountEqual(report["uncompiled_episodes"], ["visible", "[redacted]"])
            self.assertEqual((report["raw_episodes_total"], report["wiki_notes_total"]), (2, 0))
            self.assertIsNone(report["legacy_episodes_remaining"])
            self.assertIsNone(report["upstream_engine"])
            self.assertFalse(self.engine.calls)
        self.assertNotIn(private_id, str(self.service.status(environ=env)))
        self.assertEqual(self.engine.calls, [False])

    def test_check_defaults_to_child_scope_without_explicit_arguments(self):
        self.episode("one")
        self.episode("two", scope="other")
        atomic_write(self.episodes / "legacy.md", "sk-" + uuid4().hex)
        result = self.service.check(environ=CHILD)
        self.assertTrue(result["ok"])
        self.assertEqual(result["checked"], 1)
        self.assertFalse(self.engine.calls)
        self.assertFalse(self.service.check(environ={})["ok"])
        with self.assertRaises(RecallAccessError):
            self.service.check(environ={"AGENT_CORE_CONTEXT_ROLE": "child"})

    def test_scoped_strict_check_does_not_require_hidden_indexes(self):
        service = MemoryService(self.root, self.vault)
        service.init()
        atomic_write(self.wiki / "sample.md", dump_document({"type": "concept", "x-tianshu-scope": "local"}, "sample"))
        for name, prefix in (("index.md", "wiki/"), ("wiki/index.md", "")):
            with (self.vault / name).open("a", encoding="utf8") as stream:
                stream.write(f"\n- [sample]({prefix}sample.md)\n")
        for env in ({}, CHILD):
            report = service.check(strict=True, access_args=Namespace(), environ=env)
            self.assertTrue(report["ok"], report)
            self.assertTrue(report["lint"]["strict_passed"])

    def test_binary_raw_assets_keep_lint_and_enforce_filename_privacy(self):
        self.service.init()
        self.engine.health = LintResult(True, True, True, raw={"message": "diagnostic"})
        private = uuid4().hex
        asset = self.vault / "raw" / (private + ".pdf")
        asset.write_bytes(b"\xff\xfe")
        report = self.service.check(strict=True, environ={})
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["binary_assets"], [f"raw/{private}.pdf"])
        self.assertEqual(report["lint"]["raw"], self.engine.health.raw)
        report = self.service.check(environ={"AGENT_CORE_PRIVATE_TERMS": private})
        self.assertFalse(report["ok"])
        self.assertTrue(report["security_errors"])
        self.assertNotIn(private, str(report))
        self.assertIsNone(report["lint"]["raw"])

    def test_invalid_utf8_in_markdown_or_wiki_still_blocks(self):
        self.service.init()
        for name in ("raw/bad.MD", "wiki/bad.pdf", "wiki/bad.md"):
            with self.subTest(name=name):
                path = self.vault / name
                path.write_bytes(b"\xff")
                report = self.service.check(environ={})
                self.assertFalse(report["ok"])
                self.assertIn("unreadable", str(report["security_errors"]))
                self.assertEqual(report["lint"]["error"], "diagnostics redacted")
                self.assertFalse(self.engine.calls)
                path.unlink()

    def test_external_alerts_follow_final_project_and_limit_by_id_or_path(self):
        self.service.init()
        rows = (self.engine.hit, KnowledgeHit("omit", "skip", 1, "", "wiki/skip.md", project="other"),
                KnowledgeHit("last", "last", 1, "", "wiki/last.md", project="demo"))
        alerts = (self.engine.alert, EpistemicAlert("SUPERSEDES", "outside", self.engine.hit.path),
                  EpistemicAlert("SUPERSEDES", "omit", "outside"), EpistemicAlert("CONTRADICTS", "last", "other"))
        with patch.object(self.engine, "query", return_value=KnowledgeQueryResult(True, "q", rows, alerts)):
            report = self.service.query("q", access_args=None, project="demo", limit=1, environ={})
            self.assertEqual(report["epistemic_alerts"], [asdict(a) for a in alerts[:2]])
            report = self.service.query("q", access_args=None, project="none", environ={})
            self.assertFalse(report["epistemic_alerts"])
