import io
import json
import os
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from adapters.orca.context import host_context, recall_arguments
from core import recall
from core.capsule import write_capsule


_PROCESS_ENV_KEYS = frozenset(
    {"PATH", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "TMP", "TEMP"}
)


class ContextIsolationTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.episodes = self.root / "memory" / "episodes" / "demo"
        self.episodes.mkdir(parents=True)
        for name, scope in (("one", "orca_chat_id:one"), ("two", "orca_chat_id:two")):
            write_capsule(
                self.episodes / f"2026-12-25-{name}.md",
                {"id": name, "context_scope": scope},
                f"# {name}\n\n{scope}",
            )

    def run_recall(self, args, environ):
        env = {k: v for k, v in os.environ.items() if k.upper() in _PROCESS_ENV_KEYS}
        env.update(environ)
        output, errors = io.StringIO(), io.StringIO()
        with patch.dict(os.environ, env, clear=True), redirect_stdout(output), redirect_stderr(errors):
            status = recall.main(["--root", str(self.root), *args])
        raw = output.getvalue()
        return status, (json.loads(raw) if raw else None), errors.getvalue()

    def git_boundary(self):
        workspace = self.root / "workspace"
        repo = workspace / "repo"
        repo.mkdir(parents=True)
        subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.invalid"], check=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
        (repo / "tracked.txt").write_text("boundary\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "tracked.txt"], check=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-qm", "boundary"], check=True)
        branch = subprocess.check_output(["git", "-C", str(repo), "branch", "--show-current"], text=True).strip()
        commit = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
        return workspace, repo, branch, commit

    def test_main_chat_keeps_global_recall(self):
        status, payload, _ = self.run_recall(["list", "--role", "main", "--json"], {})
        self.assertEqual(status, 0)
        self.assertEqual({row["id"] for row in payload["episodes"]}, {"one", "two"})

    def test_child_defaults_to_current_scope(self):
        status, payload, _ = self.run_recall(
            ["list", "--role", "child", "--json"], {"ORCA_CHAT_ID": "one"}
        )
        self.assertEqual(status, 0)
        self.assertEqual([row["id"] for row in payload["episodes"]], ["one"])

    def test_host_child_marker_cannot_be_widened_by_role_flag(self):
        status, payload, _ = self.run_recall(
            ["list", "--role", "main", "--json"],
            {"AGENT_CORE_CONTEXT_ROLE": "child", "ORCA_CHAT_ID": "one"},
        )
        self.assertEqual(status, 0)
        self.assertEqual([row["id"] for row in payload["episodes"]], ["one"])

    def test_cross_scope_requires_explicit_authorization_and_boundary(self):
        workspace, repo, branch, commit = self.git_boundary()
        status, payload, _ = self.run_recall(
            ["list", "--role", "child", "--scope", "orca_chat_id:two", "--allow-cross-scope",
             "--requirement", "REQ-1", "--workspace", str(workspace), "--repo", str(repo),
             "--expected-branch", branch, "--expected-commit", commit, "--json"],
            {"ORCA_CHAT_ID": "one"},
        )
        self.assertEqual(status, 0)
        self.assertEqual([row["id"] for row in payload["episodes"]], ["two"])
        self.assertEqual(payload["authorization"]["kind"], "cross-scope")
        self.assertEqual(payload["authorization"]["requirement"], "REQ-1")

    def test_scope_mismatch_is_rejected_without_authorization(self):
        with self.assertRaises(SystemExit) as raised:
            self.run_recall(
                ["list", "--role", "child", "--scope", "orca_chat_id:two", "--json"],
                {"ORCA_CHAT_ID": "one"},
            )
        self.assertEqual(raised.exception.code, 2)

    def test_show_and_check_share_child_scope_boundary(self):
        status, _, _ = self.run_recall(["show", "two", "--role", "child", "--json"], {"ORCA_CHAT_ID": "one"})
        self.assertEqual(status, 1)
        status, payload, _ = self.run_recall(["check", "--role", "child"], {"ORCA_CHAT_ID": "one"})
        self.assertEqual(status, 0)
        self.assertEqual(payload["checked"], 1)

    def test_boundary_mismatch_rejects_cross_scope(self):
        workspace, repo, branch, commit = self.git_boundary()
        with self.assertRaises(SystemExit) as raised:
            self.run_recall(
                ["list", "--role", "child", "--scope", "orca_chat_id:two", "--allow-cross-scope",
                 "--requirement", "REQ-1", "--workspace", str(workspace), "--repo", str(repo),
                 "--expected-branch", branch + "-wrong", "--expected-commit", commit, "--json"],
                {"ORCA_CHAT_ID": "one"},
            )
        self.assertEqual(raised.exception.code, 2)

    def test_missing_git_binary_rejects_cross_scope_cleanly(self):
        workspace = self.root / "workspace"
        repo = workspace / "repo"
        repo.mkdir(parents=True)
        with patch("core.context_guard.subprocess.run", side_effect=FileNotFoundError("git")):
            with self.assertRaises(SystemExit) as raised:
                self.run_recall(
                    ["list", "--role", "child", "--scope", "orca_chat_id:two", "--allow-cross-scope",
                     "--requirement", "REQ-1", "--workspace", str(workspace), "--repo", str(repo),
                     "--expected-branch", "main", "--expected-commit", "0" * 40, "--json"],
                    {"ORCA_CHAT_ID": "one"},
                )
        self.assertEqual(raised.exception.code, 2)

    def test_orca_adapter_adds_child_defaults(self):
        self.assertEqual(
            recall_arguments(["list"], {"AGENT_CORE_CONTEXT_ROLE": "child"}),
            ["list", "--role", "child", "--scope", "current"],
        )
        self.assertEqual(
            host_context({"AGENT_CORE_CONTEXT_ROLE": "child", "ORCA_CHAT_ID": "one"}),
            {"context_role": "child", "context_scope": "orca_chat_id:one"},
        )


if __name__ == "__main__":
    unittest.main()
