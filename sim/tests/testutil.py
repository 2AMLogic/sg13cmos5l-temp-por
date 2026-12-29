"""Shared setup: puts ``sim/`` on ``sys.path`` so ``harness`` imports."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parent.parent
if str(SIM_DIR) not in sys.path:
    sys.path.insert(0, str(SIM_DIR))


def load_bench(bench: str, *names: str) -> list:
    """Import ``names`` from ``sim/<bench>/`` without leaving them cached.

    Benches reuse module names (``campaign``, ``record``), so a module left in
    ``sys.modules`` would be handed to the next bench's tests. Patch the
    returned objects (``mock.patch.object``), not dotted-name strings.
    """
    folder = SIM_DIR / bench
    local = {path.stem for path in folder.glob("*.py")}
    saved = {name: sys.modules.pop(name) for name in local if name in sys.modules}
    sys.path.insert(0, str(folder))
    try:
        return [importlib.import_module(name) for name in names]
    finally:
        sys.path.remove(str(folder))
        for name in local:
            sys.modules.pop(name, None)
        sys.modules.update(saved)
