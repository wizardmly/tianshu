"""Run core recall with Orca's context-isolation defaults."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))

from adapters.orca.context import recall_arguments
from core.recall import main as recall_main


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    # Normalize both long forms so the bridge never appends a second scope.
    normalized = []
    for arg in args:
        key, sep, value = arg.partition("=")
        if key in ("--scope", "--context-scope", "--role", "--context-role"):
            normalized.append(key.replace("--context-", "--"))
            if sep:
                normalized.append(value)
        else:
            normalized.append(arg)
    return recall_main(recall_arguments(normalized))


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
