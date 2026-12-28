"""The smoke bench on the real PDK. Skipped, with the reason, without one."""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import unittest

from testutil import SIM_DIR

from harness import corners, pdk, runner, toolchain


def unavailable() -> str:
    """Why the smoke bench cannot run here, or "" when it can."""
    try:
        found = pdk.find_pdk(SIM_DIR)
        ngspice = runner.ngspice_version()
    except pdk.PdkNotFound:
        return "no SG13CMOS5L PDK found (run scripts/setup-env.sh)"
    except runner.NgspiceMissing:
        return "no ngspice on PATH (run scripts/setup-env.sh, then source .cache/env.sh)"
    drifts = toolchain.check(found.version, ngspice, sys.version.split()[0],
                             toolchain.load_pins(SIM_DIR))
    if drifts:
        return "not the pinned toolchain: " + "; ".join(str(d) for d in drifts)
    return ""


REASON = unavailable()


def run(*extra: str) -> subprocess.CompletedProcess:
    with tempfile.TemporaryDirectory() as tmp:
        return subprocess.run(
            [sys.executable, "-m", "harness.cli", "run", "smoke-devices", "--no-write",
             "--workdir", tmp, *extra],
            cwd=SIM_DIR, capture_output=True, text=True, check=False,
        )


@unittest.skipIf(REASON, f"PDK smoke test skipped: {REASON}")
class SmokeTests(unittest.TestCase):
    def test_smoke_passes(self):
        proc = run()
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn("1/1 points ok", proc.stdout)

    def test_control_wrong_section_fails(self):
        proc = run("--corners", "control_bad_section")
        self.assertNotEqual(0, proc.returncode, proc.stdout)
        self.assertIn("0/1 points ok", proc.stdout)

    def test_every_corner_section_exists_in_its_library(self):
        found = pdk.find_pdk(SIM_DIR)
        defined = {
            family: {s.lower() for s in re.findall(
                r"(?im)^\s*\.lib\s+(\w+)\s*$", found.family_lib(family).read_text())}
            for family in corners.FAMILIES
        }
        for name in corners.CORNER_SETS["pvt"]:
            for family, section in zip(corners.FAMILIES, corners.CORNERS[name].sections):
                self.assertIn(section.lower(), defined[family], f"{name}: {family}")


if __name__ == "__main__":
    unittest.main()
