#!/usr/bin/env python3
"""Fail on any difference between the ported core and its source that is not listed.

The source is the verbatim copy of the pinned SG13G2 netlist under ``source/``;
its sha256 is in ``design/ptat_ctat_core.port.json``. Comment lines (``*``) are
not circuit and are ignored, except the source's ``*.`` pin declarations.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "design" / "ptat_ctat_core.port.json"
PORT = ROOT / "design" / "ptat_ctat_core.spice"


def circuit(text: str) -> list[str]:
    return [ln for ln in text.splitlines()
            if ln.strip() and (not ln.startswith("*") or ln.startswith("*."))]


def check(source: str, port: str, manifest: dict) -> list[str]:
    """Problems found; an empty list means the port is the source plus the listed changes."""
    problems = []
    digest = hashlib.sha256(source.encode()).hexdigest()
    if digest != manifest["source"]["sha256"]:
        problems.append(f"source copy sha256 {digest} is not the recorded one")
    if manifest["source"]["commit"] not in port:
        problems.append("ported netlist does not name its source commit")
    expected = circuit(source)
    for diff in manifest["differences"]:
        if expected.count(diff["source"]) != 1:
            problems.append(f"listed source line not found once: {diff['source']}")
            continue
        expected[expected.index(diff["source"])] = diff["port"]
    actual = circuit(port)
    if actual != expected:
        extra = [ln for ln in actual if ln not in expected]
        missing = [ln for ln in expected if ln not in actual]
        problems += [f"unlisted line in the port: {ln}" for ln in extra]
        problems += [f"line absent from the port: {ln}" for ln in missing]
        if not extra and not missing:
            problems.append("lines are reordered or repeated relative to the source")
    return problems


def main() -> int:
    manifest = json.loads(MANIFEST.read_text())
    source = (ROOT / manifest["source"]["copy"]).read_text()
    problems = check(source, PORT.read_text(), manifest)
    for p in problems:
        print(p, file=sys.stderr)
    print("port check: " + ("FAIL" if problems else
          f"ok, {len(manifest['differences'])} listed difference(s)"))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
