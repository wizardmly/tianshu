import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from core.capsule import PRIVATE_LOCATION, check_secrets


ROOT = Path(__file__).resolve().parents[1]
LOCAL_DATA = {"routing/catalog.json", "routing/bindings.json"}
MODEL_DATA = LOCAL_DATA | {"routing/catalog.example.json", "routing/bindings.example.json"}
LOOPBACK_PORT = re.compile(r"(?<![a-z0-9.-])(?:localhost\.?|127(?:\.\d{1,3}){3}|\[::1\]):\d+", re.I)


def binding_models(node):
    if isinstance(node, list):
        for item in node:
            yield from binding_models(item)
    elif isinstance(node, dict):
        for key, value in node.items():
            if key == "model":
                yield value
            elif key in ("blocked_models", "blocked_families"):
                yield from value
            elif key == "automatic_ceiling":
                yield from (name for name in value if name != "antigravity")
            else:
                yield from binding_models(value)


def model_pattern(*documents):
    models = []
    names, efforts = set(), set()
    for data in documents:
        if "codex" in data:
            models.extend(data["codex"]["models"])
            names.update(data["agy"]["models"])
        else:
            names.update(binding_models(data))
            efforts.update(data["blocked_efforts"])
    names.update(m["slug"] for m in models)
    efforts.update(level for m in models for level in m["supported_reasoning_levels"])
    tokens = {part for name in names for part in name.split("-") if part and not part.isdecimal()}
    # Individual words may occur inside schema fields such as supported_reasoning_levels.
    features = [re.escape(name) for name in sorted(names)]
    features.extend(r"(?<!_)" + re.escape(token) + r"(?!_)" for token in sorted(tokens - efforts))
    # Also flag previously unseen versioned slugs and context-size shorthand.
    baseline = r"[a-z][a-z0-9]*-\d+\.\d+(?:-[a-z0-9.-]+)?|[a-z]+-\d+-[a-z]+-(?:\w*high|medium|low)|\d{3,}k"
    alternatives = "|".join([baseline, *features])
    return re.compile(r"(?<![a-z0-9])(?:" + alternatives + r")(?![a-z0-9])", re.I)


def private_terms():
    raw = os.environ.get("AGENT_CORE_PRIVATE_TERMS", "")
    return [word.strip().casefold() for word in re.split(r"[,;\n]", raw) if word.strip()]


def runtime_file(path):
    return path in LOCAL_DATA or (path.startswith("memory/episodes/") and path.endswith(".md"))


def public_files():
    if (ROOT / ".git").exists() and shutil.which("git"):
        files = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
        yield from files.decode("utf-8").split("\0")[:-1]
    else:
        # Source archives have no Git index.
        for path in ROOT.rglob("*"):
            rel = path.relative_to(ROOT)
            if {".git", "__pycache__", ".pytest_cache"} & set(rel.parts):
                continue
            if path.is_file() and not runtime_file(rel.as_posix()):
                yield rel.as_posix()


def source_lines():
    for path in public_files():
        if not runtime_file(path):
            for number, line in enumerate((ROOT / path).read_text(encoding="utf-8").splitlines(), 1):
                yield path, number, line


class HardcodeBoundary(unittest.TestCase):
    def test_only_data_files_name_models(self):
        pattern = model_pattern(*(json.loads((ROOT / path).read_text(encoding="utf-8"))
                                  for path in sorted(MODEL_DATA)
                                  if path not in LOCAL_DATA or (ROOT / path).is_file()))
        # A host's product name may share a word with a local model.
        self.assertEqual([f"{path}:{n}" for path, n, line in source_lines()
                          if path not in MODEL_DATA and pattern.search(line.replace("Claude Code", ""))], [])

    def test_public_files_have_no_runtime_data_ports_or_secrets(self):
        for path in public_files():
            with self.subTest(path=path):
                self.assertFalse(runtime_file(path), "private file tracked by Git")
                text = (ROOT / path).read_text(encoding="utf-8")
                self.assertIsNone(LOOPBACK_PORT.search(text), "loopback endpoint")
                self.assertEqual(check_secrets(text), [])

    def test_loopback_port_detection(self):
        for host in ("127.0.0.1", "127.0.0.2", "LOCALHOST", "[::1]"):
            self.assertRegex(f"http://{host}:1234/path", LOOPBACK_PORT)
        self.assertNotRegex("https://host.test:8443", LOOPBACK_PORT)

    def test_model_features_come_from_catalog_and_bindings(self):
        catalog = {"agy": {"models": ["series-signal-high"]},
                   "codex": {"models": [{"slug": "engine-codeword", "supported_reasoning_levels": ["high"]}]}}
        bindings = {"slots": [{"model": "series-newword"}], "blocked_models": ["engine-retired"],
                    "blocked_families": ["series-inactive"], "blocked_efforts": ["low"],
                    "escalation": {"automatic_ceiling": {"engine-ceilingonly": "high"}}}
        pattern = model_pattern(catalog, bindings)
        for feature in ("series-", "signal", "codeword", "newword", "retired", "inactive", "ceilingonly",
                        "series-signal-high", "other-" + "1.2-next", f"{256}K"):
            self.assertRegex(feature, pattern)
        self.assertNotRegex("high low superseries signaler", pattern)

    def test_no_personal_names_paths_or_machines_including_data(self):
        terms = private_terms()
        self.assertEqual([f"{path}:{n}" for path, n, line in source_lines()
                          if any(term in line.casefold() for term in terms) or PRIVATE_LOCATION.search(line)], [])

    def test_runtime_episodes_allow_names_but_forbid_private_locations(self):
        for path in (ROOT / "memory/episodes").rglob("*.md"):
            if path.is_file():
                for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                    self.assertIsNone(PRIVATE_LOCATION.search(line), f"{path.relative_to(ROOT)}:{n}")

        with TemporaryDirectory() as directory, patch(__name__ + ".ROOT", Path(directory)):
            episodes = ROOT / "memory/episodes"
            (episodes / "project").mkdir(parents=True)
            (episodes / ".gitkeep").write_text("keep", encoding="utf-8")
            (episodes / "project/item.md").write_text("bot: PrivateOne\nmodel: other-" + "1.2", encoding="utf-8")
            self.assertEqual(list(source_lines()), [("memory/episodes/.gitkeep", 1, "keep")])

    def test_optional_private_terms(self):
        with patch.dict(os.environ, AGENT_CORE_PRIVATE_TERMS=""):
            self.assertEqual(private_terms(), [])
        with patch.dict(os.environ, AGENT_CORE_PRIVATE_TERMS="PrivateOne; privateTwo,\n"):
            self.assertEqual(private_terms(), ["privateone", "privatetwo"])

    def test_private_location_examples(self):
        account = uuid4().hex
        for sep in ("/", "\\", "\\\\"):
            self.assertRegex(sep.join(("C:", "Users", account, "file")), PRIVATE_LOCATION)
        for folder in ("Users", "home"):
            self.assertRegex("/" + folder + "/" + account, PRIVATE_LOCATION)
        self.assertRegex("DESKTOP-" + uuid4().hex[:7], PRIVATE_LOCATION)
        for generic in ("~/.agent-core", "~/.codex/config.toml", r"%USERPROFILE%\.agent-core"):
            self.assertNotRegex(generic, PRIVATE_LOCATION)
