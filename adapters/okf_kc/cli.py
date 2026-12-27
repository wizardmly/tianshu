"""Use the optional knowledge-compiler bridge with native fallback."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))

from adapters.okf_kc import OkfKcEngine
from core.recall import main as recall_main


def main(argv=None):
    return recall_main(argv, engine=OkfKcEngine())


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
