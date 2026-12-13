from contextlib import closing, redirect_stdout
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, call, patch

from adapters.orca import tidy_codex_threads as tidy


class TidyTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(tidy.tempfile, "gettempdir", return_value=str(self.home)))
        self.enterContext(patch.object(tidy.shutil, "which", return_value="codex"))
        self.real_popen = subprocess.Popen
        self.popen = self.enterContext(patch.object(tidy.subprocess, "Popen"))
        self.proc = self.popen.return_value
        self.proc.stdin = Mock()
        self.path = self.home / "state_12.sqlite"
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                CREATE TABLE thread_sections(id, name);
                CREATE TABLE threads(id, originator, cwd, name, title, first_user_message,
                                     thread_section_id, archived);
            """)

    def execute(self, sql, *params):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute(sql, params)
            db.commit()

    def thread(self, tid, origin="orca_desktop", cwd="/work/demo", name=None, title="", section=None, archived=0):
        self.execute("INSERT INTO threads VALUES (?,?,?,?,?,?,?,?)",
                     tid, origin, cwd, name, title, "# Task: Fix `cache`", section, archived)

    def cli(self, *args, status=0):
        with redirect_stdout(io.StringIO()) as output:
            code = tidy.main(["--codex-home", str(self.home), "--orca-bots-dir", str(self.home / "bots"), "--json", *args])
        self.assertEqual(code, status, output.getvalue())
        return json.loads(output.getvalue())

    def replies(self, *results):
        lines = [json.dumps({"method": "notice"})]
        for index, result in enumerate(results, 1):
            payload = {"error": {"code": -1, "message": "private detail"}} if result is None else {"result": result}
            lines.append(json.dumps({"id": index, **payload}))
        self.proc.stdout = io.StringIO("\n".join(lines))

    def requests(self):
        return [json.loads(write.args[0]) for write in self.proc.stdin.write.call_args_list]

    def test_discovery_schema_and_missing(self):
        other = self.home / "state_latest.sqlite"
        other.touch()
        older = self.home / "state_9.sqlite"
        older.touch()
        self.assertEqual(tidy.state_db(self.home), self.path)
        self.execute("ALTER TABLE threads DROP COLUMN archived")
        self.assertIn("incompatible", self.cli(status=1)["errors"][0])
        self.path.unlink()
        older.unlink()
        self.assertEqual(tidy.state_db(self.home), other)
        self.assertIn("incompatible", self.cli(status=1)["errors"][0])
        other.unlink()
        self.assertIn("No Codex state", self.cli(status=1)["errors"][0])
        self.popen.assert_not_called()

    def test_paths(self):
        cwd = r"\\?\C:\Work\Bots\Demo"
        self.assertTrue(tidy.under_bots(cwd, "c:/work/bots/"))
        self.assertEqual(tidy.new_name(cwd, None, "Look around"), "[Demo] Look around")
        self.assertTrue(tidy.under_bots("/bots/demo/", "/bots"))
        self.assertFalse(tidy.under_bots("/bots/../demo", "/bots"))
        self.assertFalse(tidy.under_bots("/bots-other/demo", "/bots"))
        self.assertFalse(tidy.under_bots("/bots", "/bots"))

    def test_titles(self):
        for message in ("# Task: **Fix** `cache`", "## Task\n\nFix _cache_",
                        "=== CLI COMMANDS ===\n# Ignore\n=== TASK ===\nFix cache\n## Constraints",
                        "intro\n## Fix cache", tidy.PREAMBLE + "\nYour task ID is: 1\nFix cache"):
            self.assertEqual(tidy.new_name("/work/demo/", None, message), "[demo] Fix cache")
        self.assertEqual(tidy.new_name("/work", "Look around", "details"), "[work] Look around")
        self.assertIsNone(tidy.new_name("/work", "My title", "Look around"))
        self.assertLessEqual(len(tidy.new_name("a" * 150, None, "b" * 200)), 90)
        self.assertEqual(tidy.new_name("/work", None, "password=" + "a" * 20), "[work] Orca Worker")

    def test_scope_and_preview(self):
        self.thread("normal", "desktop", title="Re: " + tidy.PREAMBLE)
        self.thread("neighbor", "desktop", str(self.home / "bots-old" / "demo"))
        self.thread("archive", archived=1)
        self.thread("bot", "desktop", str(self.home / "bots" / "example"))
        self.thread("title", "desktop", title=tidy.PREAMBLE + ".")
        self.thread("origin", name="Custom")
        before = self.path.read_bytes()
        result = self.cli("--dry-run")
        self.assertTrue(result["would_create_section"])
        self.assertEqual(result["pending"], 3)
        names = {item["id"]: item["name"] for item in result["changes"]}
        self.assertEqual(names, {"bot": "[example] Fix cache", "title": "[demo] Fix cache", "origin": None})
        self.assertEqual(self.path.read_bytes(), before)
        self.popen.assert_not_called()

    def test_no_op_and_lock(self):
        self.execute("INSERT INTO thread_sections VALUES ('s', 'Orca Workers')")
        self.thread("done", name="Custom", section="s")
        with tidy.lock(self.home), tidy.lock(self.home / "second"):
            self.assertIn("lock", self.cli(status=1)["errors"][0])
        self.assertEqual(self.cli()["pending"], 0)
        self.popen.assert_not_called()

    def test_create_and_apply(self):
        self.thread("worker")
        self.replies({}, {"data": []}, {"section": {"id": "s"}}, {}, {})
        with patch.dict(os.environ, CODEX_HOME=str(self.home / "other")):
            result = self.cli("--section", "Group")
        self.assertEqual(self.popen.call_args.kwargs["env"]["CODEX_HOME"], str(self.home))
        self.assertEqual((result["moved"], result["renamed"]), (1, 1))
        requests = self.requests()
        self.assertEqual([r["method"] for r in requests], [
            "initialize", "initialized", "threadSection/list", "threadSection/create",
            "thread/section/move", "thread/name/set"])
        self.assertNotIn("id", requests[1])
        self.assertEqual(requests[3]["params"]["name"], "Group")
        self.assertEqual(requests[4]["params"], {"threadId": "worker", "sectionId": "s"})
        self.assertEqual(requests[5]["params"], {"threadId": "worker", "name": "[demo] Fix cache"})

    def test_reuse_and_continue_after_error(self):
        self.execute("INSERT INTO thread_sections VALUES ('s', 'Orca Workers')")
        self.thread("move", name="Custom")
        self.thread("rename", section="s")
        self.replies({}, {"data": [{"name": "Orca Workers", "id": "s"}]}, None, {})
        result = self.cli(status=1)
        self.assertEqual(result["errors"], ["move: thread/section/move failed"])
        self.assertEqual((result["moved"], result["renamed"]), (0, 1))
        self.assertEqual([r["params"]["threadId"] for r in self.requests()[3:]], ["move", "rename"])

    def test_environment_home_and_rename_error(self):
        self.thread("worker")
        self.replies({}, {"data": [{"name": "Orca Workers", "id": "s"}]}, {}, None)
        with patch.dict(os.environ, CODEX_HOME=str(self.home)), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(tidy.main(["--json"]), 1)
        result = json.loads(output.getvalue())
        self.assertEqual(result["errors"], ["worker: thread/name/set failed"])
        self.assertEqual(result["moved"], 1)

    def test_bad_list_does_not_create(self):
        self.thread("worker")
        self.replies({}, {"data": None})
        self.assertTrue(self.cli(status=1)["errors"])
        self.assertEqual(len(self.requests()), 3)

    def test_sqlite_uri(self):
        for raw, expected in (
            ("/data/a #?.sqlite", "file:///data/a%20%23%3F.sqlite"),
            (r"C:\data\a.sqlite", "file:///C:/data/a.sqlite"),
            (r"\\?\C:\data\a.sqlite", "file:///C:/data/a.sqlite"),
            (r"\\?\UNC\server\share\a.sqlite", "file:////server/share/a.sqlite"),
        ):
            self.assertEqual(tidy.sqlite_uri(raw), expected + "?mode=ro")

    def test_private_folder_and_idempotence(self):
        for base in ("/" + "Users/", "C:" + "\\Users\\"):
            self.assertEqual(tidy.new_name(base + "alice", None, "Fix bug"), "[~] Fix bug")
        self.assertIsNone(tidy.new_name("/work/Orca:bot", "[Orca:bot] Fix bug", "Fix bug"))

    def test_relative_bots_and_text_preview(self):
        self.thread("bot", "desktop", str(Path.cwd() / "bots" / "demo"))
        with redirect_stdout(io.StringIO()) as output:
            code = tidy.main(["--codex-home", str(self.home), "--orca-bots-dir", "bots", "--dry-run"])
        self.assertEqual(code, 0)
        self.assertIn("Create section Orca Workers\nbot move [demo] Fix cache", output.getvalue())
        self.assertIn("Planned 1, moved 0, renamed 0", output.getvalue())
        self.popen.assert_not_called()

    def test_invalid_input(self):
        self.thread("bad/id")
        self.assertIn("Invalid section", self.cli("--section", " ", status=1)["errors"][0])
        self.assertIn("Invalid Codex thread ID", self.cli(status=1)["errors"][0])
        self.popen.assert_not_called()

    def test_invalid_section_id(self):
        self.thread("worker")
        self.replies({}, {"data": []}, {"section": {"id": ""}})
        self.assertIn("Invalid section ID", self.cli(status=1)["errors"][0])
        self.assertEqual(self.requests()[-1]["method"], "threadSection/create")

    def test_windows_unlock_on_exception(self):
        crt = Mock()
        with patch.dict(sys.modules, msvcrt=crt), patch.object(tidy, "os", wraps=os) as windows:
            windows.name = "nt"
            windows.O_CREAT, windows.O_RDWR = os.O_CREAT, os.O_RDWR
            windows.O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
            del windows.getuid
            with self.assertRaises(ValueError), tidy.lock(self.home):
                raise ValueError
        fd = crt.locking.call_args.args[0]
        self.assertEqual(crt.locking.call_args_list, [call(fd, crt.LK_NBLCK, 1), call(fd, crt.LK_UNLCK, 1)])

    @unittest.skipUnless(hasattr(os, "O_NOFOLLOW"), "requires O_NOFOLLOW")
    def test_lock_rejects_symlink(self):
        with tidy.lock(self.home):
            path, = self.home.glob("*.lock")
            self.assertEqual(path.stat().st_mode & 0o077, 0)
        path.unlink()
        path.symlink_to(self.path)
        with self.assertRaises(OSError), tidy.lock(self.home):
            self.fail("followed lock symlink")

    def test_rename_only_blank_lines_and_null_error(self):
        self.execute("INSERT INTO thread_sections VALUES ('s', 'Orca Workers')")
        self.thread("worker", section="s")
        self.proc.stdout = io.StringIO(' \n{"id":1,"result":{}}\n\n{"id":2,"error":null,"result":{}}\n')
        self.assertEqual(self.cli()["renamed"], 1)
        self.assertEqual([r["method"] for r in self.requests()], ["initialize", "initialized", "thread/name/set"])
        self.assertEqual(self.popen.call_args.kwargs["errors"], "replace")

    def test_eof_and_timeout(self):
        self.thread("worker")
        self.proc.stdout = io.StringIO()
        self.assertIn("closed stdout", self.cli(status=1)["errors"][0])
        self.proc.stdout = io.StringIO()
        with patch.object(tidy.time, "monotonic", side_effect=[0, 16]):
            self.assertIn("timed out", self.cli(status=1)["errors"][0])

    def test_stuck_reader_cleanup_is_bounded(self):
        self.thread("worker")
        self.proc.wait.side_effect = [subprocess.TimeoutExpired("wrapper", 2)] * 2 + [0]
        with patch.object(tidy.threading, "Thread") as thread, patch.object(tidy.time, "monotonic", side_effect=[0, 16]):
            self.cli(status=1)
        self.assertEqual(self.proc.wait.call_args_list, [call(timeout=2)] * 3)
        self.proc.terminate.assert_called_once()
        self.proc.kill.assert_called_once()
        thread.return_value.join.assert_called_once_with(timeout=1)
        self.proc.stdout.close.assert_not_called()

    def test_wrapper_child_exits_on_stdin_eof(self):
        child = """
import json, sys
from pathlib import Path
request = json.loads(sys.stdin.readline())
print(json.dumps({"id": request["id"], "result": {}}), flush=True)
assert json.loads(sys.stdin.readline())["method"] == "initialized"
assert sys.stdin.read() == ""
Path("eof").touch()
"""
        wrapper = """
import subprocess, sys
subprocess.run([sys.executable, "-B", "-c", sys.argv[1]], check=True, timeout=5)
"""

        def launch(args, **kwargs):
            self.wrapper = self.real_popen([sys.executable, "-B", "-c", wrapper, child], cwd=self.home, **kwargs)
            return self.wrapper

        self.popen.side_effect = launch
        with tidy.app_server(self.home):
            self.assertIsNone(self.wrapper.poll())
        self.assertEqual(self.wrapper.returncode, 0)
        self.assertTrue((self.home / "eof").exists())
        self.assertTrue(self.wrapper.stdout.closed)
