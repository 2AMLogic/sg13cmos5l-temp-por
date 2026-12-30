"""PDK wiring, deck composition and pins, against a fake PDK tree. No PDK."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import testutil
from testutil import SIM_DIR

from harness import cli, corners, klt_request, pdk, runner, testbench, toolchain

(reset_ref,) = testutil.load_bench("reset-ref", "campaign")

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


    def test_sibling_is_the_one_the_model_links_reach(self):
        """The variant is exposed through a directory symlink, beside a pinned
        sibling; its relative model link resolves beside the physical tree."""
        variant, sibling = CONFIG["default_variant"], CONFIG["sibling_variant"]
        rel = next(v for v in CONFIG["family_libs"].values() if "MOSlv" in v)
        for physical_sibling, expected in ((PIN, []), ("0.3.0", ["pdk"])):
            with self.subTest(physical_sibling), tempfile.TemporaryDirectory() as tmp:
                real, exposed = Path(tmp) / "real", Path(tmp) / "exposed"
                real.mkdir()
                fake_pdk(real, PIN, physical_sibling)
                (real / sibling / rel).parent.mkdir(parents=True)
                (real / sibling / rel).write_text("")
                link = real / variant / rel
                link.unlink()
                link.symlink_to(os.path.relpath(real / sibling / rel, link.parent))
                (exposed / sibling).mkdir(parents=True)
                (exposed / sibling / CONFIG["version_file"]).write_text(PIN + "\n")
                (exposed / variant).symlink_to(real / variant)
                found = find(exposed)
                self.assertEqual(expected, drifted(found))
                self.assertEqual(physical_sibling, found.provenance()["trees"][sibling])

    def test_a_model_link_into_a_third_tree_is_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, other = Path(tmp) / "root", Path(tmp) / "other"
            root.mkdir()
            fake_pdk(root, PIN, PIN)
            rel = next(v for v in CONFIG["family_libs"].values() if "MOSlv" in v)
            (other / rel).parent.mkdir(parents=True)
            (other / rel).write_text("")
            (other / CONFIG["version_file"]).write_text("0.3.0\n")
            (root / CONFIG["default_variant"] / rel).unlink()
            (root / CONFIG["default_variant"] / rel).symlink_to(other / rel)
            self.assertEqual(["pdk"], drifted(find(root)))


class GridTests(unittest.TestCase):
    def test_a_grid_is_refused_before_anything_is_launched(self):
        for argv in (["run", str(SIM_DIR / "smoke-devices"), "--corners", "pvt", "--no-write"],
                     ["selftest", str(SIM_DIR / "smoke-devices"), "--corners", "mos"]):
            with self.subTest(argv[0]), \
                    mock.patch.object(cli, "run_grid") as grid, \
                    mock.patch.object(cli, "_resolve_pdk") as resolve, \
                    contextlib.redirect_stderr(io.StringIO()) as err:
                if argv[0] == "selftest":
                    resolve.return_value = None
                code = cli.main(argv)
                self.assertNotEqual(0, code)
                grid.assert_not_called()
                if argv[0] == "run":
                    resolve.assert_not_called()
                    self.assertIn("klt sim", err.getvalue())

    def test_klt_request_carries_every_corner_section_and_module(self):
        tb = testbench.load(SIM_DIR / "smoke-devices")
        with tempfile.TemporaryDirectory() as tmp:
            fake_pdk(Path(tmp), PIN, PIN)
            selected = corners.resolve_corners(["pvt"])
            path = klt_request.write(tb, find(Path(tmp)), selected, Path(tmp) / "req")
            request = json.loads(path.read_text())
            netlist = (path.parent / request["netlist"]).read_text()
        process = request["corners"]["process"]
        self.assertEqual([c.name for c in selected], [p["name"] for p in process])
        for corner, entry in zip(selected, process):
            self.assertEqual(list(corner.sections), [s["section"] for s in entry["sections"]])
            self.assertEqual([CONFIG["family_libs"][f] for f in corners.FAMILIES],
                             [s["lib"] for s in entry["sections"]])
        self.assertEqual(len(CONFIG["osdi"]), len(request["options"]["osdi_preload"]))
        self.assertEqual({"min": 0.5, "max": 0.9}, request["measurements"][0]["limits"])
        self.assertTrue(netlist.startswith("*"))
        self.assertIn("XM vgs", netlist)


class DeckRequestTests(unittest.TestCase):
    def test_request_and_job_outputs_share_one_directory(self):
        decks = [{"id": "b", "deck": "decks/b.spice", "timeout_s": 7},
                 {"id": "a", "deck": "decks/a.spice", "timeout_s": 9}]
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            path = klt_request.write_decks(d, "v", decks)
            self.assertEqual(d / "request.json", path)
            self.assertEqual({"backend": "batch", "models": {"pdk": "v"}, "decks": decks,
                              "batch": {"job_timeout_s": 3500}}, json.loads(path.read_text()))
            common = ["-o", str(d / "out"), "--report-out", str(d / "report.json"),
                      "--format", "json"]
            for backend, extra in (("batch", ["--wait-for-capacity", "600"]), ("local", [])):
                with self.subTest(backend), \
                        mock.patch.object(klt_request.subprocess, "Popen") as popen:
                    job = klt_request.submit_decks(path, backend)
                    self.assertIs(popen.return_value, job)
                    job.wait.assert_not_called()
                    self.assertEqual(["klt", "sim", str(path), "--backend", backend,
                                      *common, *extra], popen.call_args.args[0])
                    self.assertEqual(str(d / "stdout.json"),
                                     popen.call_args.kwargs["stdout"].name)


class ResetRefSubmitTests(unittest.TestCase):
    def test_interrupted_wait_kills_and_reaps_the_job(self):
        job = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(job.wait)
        self.addCleanup(job.kill)
        real_wait, calls = job.wait, []

        def interrupted_once():
            calls.append(None)
            if len(calls) == 1:
                raise KeyboardInterrupt
            return real_wait(timeout=10)

        with mock.patch.object(job, "wait", interrupted_once), \
                mock.patch.object(reset_ref, "build"), \
                mock.patch.object(reset_ref, "submit_decks", return_value=job), \
                self.assertRaises(KeyboardInterrupt):
            reset_ref.submit(None, "batch")
        self.assertIsNotNone(job.returncode)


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
