from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from routing import probe_models as probe


class ProbeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.cfg = self.home / ".codex" / "config.toml"
        self.cfg.parent.mkdir()
        home = patch.object(Path, "home", return_value=self.home)
        home.start()
        self.addCleanup(home.stop)
        cli = patch.object(probe, "run_readonly", side_effect=lambda cmd, warnings:
                    "model-alpha\tDisplay\nsk-" + "a" * 28 if cmd[1] == "models" else "cli 1.2.3")
        cli.start()
        self.addCleanup(cli.stop)

    def test_quotes_and_relative_path(self):
        for quote in ("'", '"'):
            self.cfg.write_text(f"model_catalog_json = {quote}sub/models.json{quote}\n"
                                f"openai_base_url = {quote}https://example.org/path{quote}", encoding="utf-8")
            self.assertEqual(probe.parse_config_paths(self.cfg),
                             (self.cfg.parent / "sub/models.json", "https://example.org/path"))

    def test_only_origin(self):
        self.assertEqual(probe.redact_url_host("https://user:demo@host.test:8443/private?q=key#token"),
                         "https://host.test:8443")
        origin = "http://[::1]:" + str(9001)
        self.assertEqual(probe.redact_url_host(origin + "/path"), origin)
        for value in ("file:///private", "http://[", "https://host:bad", None):
            self.assertIsNone(probe.redact_url_host(value))

    def test_cli_catalog_redaction_and_host(self):
        key = "sk-" + "a" * 28
        url = "https://test:" + key + "@example.org/private"
        self.cfg.write_text(f"openai_base_url='{url}'\n"
                            f"api_key='{key}'\nmodel_catalog_json='source.json'", encoding="utf-8")
        model = {"slug": "model-beta", "description": key, "priority": 2,
                 "visibility": "list", "tool_mode": "code_mode_only",
                 "supported_reasoning_levels": [{"effort": "medium"}, "high"]}
        self.cfg.with_name("source.json").write_text(json.dumps({"models": [
            model, {**model, "visibility": "hide"}, {**model, "slug": key}]}), encoding="utf-8")
        target = self.home / "out.json"
        target.write_text("old", encoding="utf-8")
        stdout = io.StringIO()
        with patch.object(probe, "check_codex_code_mode_host", return_value=None), redirect_stdout(stdout):
            self.assertEqual(probe.main(["--json", "--write-catalog", str(target)]), 0)
        text = target.read_text(encoding="utf-8")
        self.assertEqual(text, stdout.getvalue())
        for value in (key, self.home.name, "private", "source.json"):
            self.assertNotIn(value, text)
        data = json.loads(text)
        self.assertEqual(set(data), {"probed_at", "env", "agy", "codex", "warnings"})
        self.assertEqual(data["agy"]["models"], ["model-alpha"])
        self.assertEqual(len(data["codex"]["models"]), 1)
        self.assertEqual(data["codex"]["models"][0]["supported_reasoning_levels"], ["medium", "high"])
        self.assertIn("codex-code-mode-host", data["warnings"][0])

    def test_personal_locations_never_reach_snapshot(self):
        machine = "DESKTOP-" + uuid4().hex[:7]
        self.assertIsNone(probe.redact_url_host(f"http://{machine}:8080/v1"))
        target = self.home / "snapshot.json"
        target.write_text("previous", encoding="utf-8")
        private = "\\".join(("C:", "Users", self.home.name, "private"))
        out = io.StringIO()
        with patch.object(probe.platform, "release", return_value=private), redirect_stderr(out):
            with self.assertRaises(SystemExit):
                probe.main(["--write-catalog", str(target)])
        self.assertNotIn(self.home.name, out.getvalue())
        self.assertEqual(target.read_text(encoding="utf-8"), "previous")

    def test_failed_replace_keeps_old_catalog(self):
        path = self.home / "out.json"
        path.write_text("old", encoding="utf-8")
        with patch("core.capsule.os.replace", side_effect=OSError), patch("core.capsule.os.fsync") as sync:
            with self.assertRaises(OSError):
                probe.main(["--write-catalog", str(path)])
            sync.assert_called_once()
        self.assertEqual(path.read_text(encoding="utf-8"), "old")
        self.assertFalse(list(self.home.glob("*.tmp")))

    def test_cache_and_sibling(self):
        self.cfg.with_name("models_cache.json").write_text('{"models":[]}', encoding="utf-8")
        self.cfg.with_name("codex-code-mode-host").touch()
        with patch.object(probe.shutil, "which", return_value=str(self.cfg.with_name("codex"))):
            data = probe.probe()["codex"]
        self.assertEqual(data["catalog_source"], "models_cache.json")
        self.assertEqual(data["code_mode_host"], "sibling")

    def test_corrupt_catalog_does_not_replace_snapshot(self):
        self.cfg.with_name("models_cache.json").write_text("not JSON", encoding="utf-8")
        target = self.home / "snapshot.json"
        target.write_text("previous", encoding="utf-8")
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(probe.main(["--json", "--write-catalog", str(target)]), 1)
        self.assertTrue(json.loads(out.getvalue())["warnings"])
        self.assertEqual(target.read_text(encoding="utf-8"), "previous")

    def test_invalid_config_and_missing_explicit_catalog_block_cache_overwrite(self):
        self.cfg.with_name("models_cache.json").write_text('{"models": []}', encoding="utf-8")
        target = self.home / "snapshot.json"
        target.write_text("healthy", encoding="utf-8")
        for config, warning in (("not = [", probe.INVALID_CONFIG),
                                ("model_catalog_json = ''", probe.INVALID_CONFIG),
                                ("model_catalog_json = false", probe.INVALID_CONFIG),
                                ("model_catalog_json = 'missing.json'", probe.MISSING_CONFIGURED_CATALOG)):
            with self.subTest(config=config), redirect_stdout(io.StringIO()) as out:
                self.cfg.write_text(config, encoding="utf-8")
                self.assertEqual(probe.main(["--json", "--write-catalog", str(target)]), 1)
                self.assertIn(warning, json.loads(out.getvalue())["warnings"])
                self.assertNotIn("missing.json", out.getvalue())
                self.assertEqual(target.read_text(encoding="utf-8"), "healthy")

    def test_example_catalog_matches_probe_format(self):
        root = Path(__file__).resolve().parents[1] / "routing"
        example = json.loads((root / "catalog.example.json").read_text(encoding="utf-8"))
        self.cfg.write_text("model_catalog_json='source.json'", encoding="utf-8")
        self.cfg.with_name("source.json").write_text(json.dumps(example["codex"]), encoding="utf-8")
        with patch.object(probe, "check_codex_code_mode_host", return_value="sibling"):
            observed = probe.probe()
        self.assertEqual(example.keys(), observed.keys())
        for section in ("env", "agy", "codex"):
            self.assertEqual(example[section].keys(), observed[section].keys())
        self.assertEqual(example["codex"]["models"], observed["codex"]["models"])

    def test_approved_slots_exist_in_snapshot(self):
        root = Path(__file__).resolve().parents[1] / "routing"
        for suffix in (".example.json", ".json"):
            paths = [root / (name + suffix) for name in ("bindings", "catalog")]
            if suffix == ".json" and not all(path.is_file() for path in paths):
                continue
            with self.subTest(suffix=suffix):
                bindings, catalog = (json.loads(path.read_text(encoding="utf-8")) for path in paths)
                self.verify_bindings(bindings, catalog)
                if suffix == ".example.json":
                    names = set(catalog["agy"]["models"]) | {m["slug"] for m in catalog["codex"]["models"]}
                    self.assertTrue(set(bindings["blocked_models"]) <= names)
                    for prefix in bindings["blocked_families"]:
                        self.assertTrue(any(name.startswith(prefix) for name in names))

    def verify_bindings(self, bindings, catalog):
        levels = {m["slug"]: m["supported_reasoning_levels"] for m in catalog["codex"]["models"]}
        self.assertEqual(set(bindings["slots"]), set("01234"))

        agy = set(catalog["agy"]["models"])
        for model, effort in bindings["escalation"]["automatic_ceiling"].items():
            if model != "antigravity":
                self.assertIn(effort, levels[model])
            self.assertNotIn(effort, bindings["blocked_efforts"])
        slot = bindings["slots"]["2"]
        self.assertIn(slot["pre_escalation"], levels[slot["implementation"]["model"]])
        fallback = bindings["large_context_or_fallback"]
        windows = {m["slug"]: m["context_window"] for m in catalog["codex"]["models"]}
        self.assertEqual(fallback["context_window"], windows[fallback["model"]])

        def verify(node):
            if isinstance(node, list):
                for item in node:
                    verify(item)
            elif isinstance(node, dict):
                if "agent" in node:
                    model = node["model"]
                    self.assertNotIn(model, bindings["blocked_models"])
                    self.assertFalse(model.startswith(tuple(bindings["blocked_families"])))
                    if node["agent"] == "codex":
                        self.assertIn(node["effort"], levels[model])
                        self.assertNotIn(node["effort"], bindings["blocked_efforts"])
                    else:
                        self.assertEqual(node["agent"], "antigravity")
                        self.assertIn(model, agy)
                        self.assertNotIn(model.split("-")[-1], bindings["blocked_efforts"])
                for value in node.values():
                    verify(value)
        verify(bindings)
