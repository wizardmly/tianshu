import io
import json
import os
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from core.capsule import write_capsule
from core import recall
from core.session_scope import current_scope


class SessionScopeTests(unittest.TestCase):
    def test_current_scope_prefers_orca_chat(self):
        self.assertEqual(
            current_scope({"ORCA_CHAT_ID": "chat-1", "ORCA_AGENT_SESSION_ID": "agent-2"}),
            "orca_chat_id:chat-1",
        )

    def test_current_scope_rejects_untrusted_identifier(self):
        self.assertEqual(current_scope({"ORCA_CHAT_ID": "not safe"}), None)

    def test_recall_current_scope_filters_episodes(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            directory = root / "memory" / "episodes" / "demo"
            directory.mkdir(parents=True)
            for name, scope in (("one", "orca_chat_id:one"), ("two", "orca_chat_id:two")):
                write_capsule(
                    directory / f"2026-12-25-{name}.md",
                    {"id": name, "project": "demo", "session_scope": scope},
                    f"# {name}\n\n{scope}",
                )
            out = io.StringIO()
            with patch.dict(os.environ, {"ORCA_CHAT_ID": "one"}, clear=False), redirect_stdout(out):
                self.assertEqual(
                    recall.main(["--root", str(root), "list", "--scope", "current", "--json"]),
                    0,
                )
            payload = json.loads(out.getvalue())
            self.assertEqual([row["id"] for row in payload["episodes"]], ["one"])


if __name__ == "__main__":
    unittest.main()
