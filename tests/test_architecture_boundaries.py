"""Check static dependencies, including imports nested inside functions."""
import ast
from importlib.util import resolve_name
from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
ALLOWED = {
    "core": ("core",),
    "routing": ("core.security",),
    "adapters.orca": ("core", "adapters.orca"),
    "adapters.okf_kc": ("core", "adapters.okf_kc"),
}


def violations(source, package, layer):
    tree = ast.parse(source)
    dynamic = {"__import__", "import_module", "run_module", "spec_from_file_location"}
    aliases = {item.asname for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
               for item in node.names if item.name in dynamic and item.asname}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [item.name for item in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = resolve_name("." * node.level + (node.module or ""), package)
            names = [base + "." + item.name for item in node.names]
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id in dynamic | aliases:
                yield node.lineno, func.id
            elif isinstance(func, ast.Attribute) and func.attr in dynamic:
                yield node.lineno, func.attr
            continue
        else:
            continue
        for name in names:
            if name.partition(".")[0] in sys.stdlib_module_names:
                continue
            if not any(name == prefix or name.startswith(prefix + ".") for prefix in ALLOWED[layer]):
                yield node.lineno, name


class ArchitectureTests(unittest.TestCase):
    def test_imports_point_inward(self):
        for layer in ALLOWED:
            directory = ROOT.joinpath(*layer.split("."))
            for path in directory.rglob("*.py"):
                package = ".".join(path.parent.relative_to(ROOT).parts)
                with self.subTest(path=path.relative_to(ROOT)):
                    self.assertEqual(list(violations(path.read_text(encoding="utf-8"), package, layer)), [])

    def test_detects_forbidden_dependencies(self):
        for layer, source in (
            ("core", "import json, adapters.orca as adapter"),
            ("core", "def f():\n    from routing import probe_models"),
            ("core", "import third_party"),
            ("routing", "from core import security, ports"),
            ("routing", "import core.security_extra"),
            ("adapters.orca", "from .. import okf_kc"),
            ("adapters.okf_kc", "from ..orca.export_episode import export"),
            ("adapters.okf_kc", "import scripts.vault_query"),
        ):
            with self.subTest(source=source):
                self.assertEqual(len(list(violations(source, layer, layer))), 1)

    def test_dynamic_imports_and_discovery(self):
        for source in (
            "__import__('adapters.orca')",
            "importlib.import_module(target)",
            "from importlib import import_module as load\nload(target)",
            "runpy.run_module('routing')",
            "util.spec_from_file_location(name, path)",
        ):
            with self.subTest(source=source):
                self.assertEqual(len(list(violations(source, "core", "core"))), 1)
        self.assertEqual(list(violations("util.find_spec(name)", "core", "core")), [])
