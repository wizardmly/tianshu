"""Check static dependencies, including imports nested inside functions."""
import ast
from importlib.util import resolve_name
from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
ALLOWED = {
    "core": ("core",),
    "routing": ("core.capsule",),
    "adapters.orca": ("core", "adapters.orca"),
    "adapters.okf_kc": ("core", "adapters.okf_kc"),
}


def violations(source, package, layer):
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names = [item.name for item in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = resolve_name("." * node.level + (node.module or ""), package)
            names = [base + "." + item.name for item in node.names]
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
            ("routing", "from core import capsule, ports"),
            ("routing", "import core.capsule_extra"),
            ("adapters.orca", "from .. import okf_kc"),
            ("adapters.okf_kc", "from ..orca.export_episode import export"),
            ("adapters.okf_kc", "import scripts.vault_query"),
        ):
            with self.subTest(source=source):
                self.assertEqual(len(list(violations(source, layer, layer))), 1)
