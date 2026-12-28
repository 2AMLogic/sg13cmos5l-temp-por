"""PDK wiring, deck composition and pins, against a fake PDK tree. No PDK."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from testutil import SIM_DIR

from harness import corners, pdk, runner, testbench, toolchain

CONFIG = json.loads((SIM_DIR / "pdk.json").read_text())
PIN = CONFIG["source"]["commit"]


def fake_pdk(root: Path, revision: str, sibling_revision: str) -> None:
    variant = root / CONFIG["default_variant"]
    for rel in [*CONFIG["family_libs"].values(), *CONFIG["osdi"]]:
        (variant / rel).parent.mkdir(parents=True, exist_ok=True)
        (variant / rel).write_text("")
    (variant / CONFIG["version_file"]).write_text(revision + "\n")
    sibling = root / CONFIG["sibling_variant"]
    sibling.mkdir()
    (sibling / CONFIG["version_file"]).write_text(sibling_revision + "\n")


def find(root: Path) -> pdk.Pdk:
    with mock.patch.dict("os.environ", {"PDK_ROOT": str(root)}, clear=True):
        return pdk.find_pdk(SIM_DIR)


def drifted(found: pdk.Pdk) -> list[str]:
    drifts = toolchain.check(found.version, "ngspice-47", "3.12", toolchain.load_pins(SIM_DIR))
    return [d.tool for d in drifts]


class PinTests(unittest.TestCase):
    def test_toolchain_pin_is_the_pdk_pin(self):
        self.assertEqual(PIN, toolchain.load_pins(SIM_DIR)["pdk_version"])
        self.assertIn(PIN, CONFIG["source"]["tarball_url"])

    def test_both_trees_must_be_at_the_pin(self):
        for sibling, expected in ((PIN, []), ("0.3.0", ["pdk"]), ("", ["pdk"])):
            with self.subTest(sibling=sibling), tempfile.TemporaryDirectory() as tmp:
                fake_pdk(Path(tmp), PIN, sibling)
                found = find(Path(tmp))
                self.assertEqual(expected, drifted(found))
                self.assertEqual(sibling or "unknown",
                                 found.provenance()["trees"][CONFIG["sibling_variant"]])


class DeckTests(unittest.TestCase):
    def test_each_family_has_its_library_and_osdi_loads_in_control(self):
        tb = testbench.load(SIM_DIR / "smoke-devices")
        with tempfile.TemporaryDirectory() as tmp:
            fake_pdk(Path(tmp), PIN, PIN)
            point = corners.build_grid(corners.resolve_corners(["tt"]), [27], [1.2])[0]
            deck = runner.compose_deck(tb, find(Path(tmp)), point)
        for lib, section in (("cornerMOSlv", "mos_tt"), ("cornerRES", "res_typ"),
                             ("cornerCAP", "cap_typ"), ("cornerPNP", "typ")):
            self.assertRegex(deck, rf'\.lib ".*{lib}\.lib" {section}\n')
        control = deck[deck.index("\n.control"):deck.index("\n.endc")]
        self.assertEqual(len(CONFIG["osdi"]), control.count("pre_osdi "))
        self.assertLess(control.rindex("pre_osdi "), control.index("  op"))


class CornerTests(unittest.TestCase):
    def test_single_passive_corners_move_only_that_family(self):
        typical = corners.CORNERS["tt"].sections
        for family in ("res", "cap"):
            index = corners.FAMILIES.index(family)
            for name in (f"{family}_bcs", f"{family}_wcs"):
                sections = corners.CORNERS[name].sections
                self.assertEqual([index], [i for i, (a, b) in
                                           enumerate(zip(sections, typical)) if a != b], name)

    def test_control_is_in_no_set(self):
        for members in corners.CORNER_SETS.values():
            self.assertNotIn("control_bad_section", members)


if __name__ == "__main__":
    unittest.main()
