"""Temperature-core port and campaign (issue #5). Needs neither PDK nor ngspice."""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import testutil

sys.path.insert(0, str(testutil.SIM_DIR / "temp-core"))
import campaign  # noqa: E402
import check_port  # noqa: E402
import record  # noqa: E402


class PortCheck(unittest.TestCase):
    def setUp(self):
        self.manifest = json.loads(check_port.MANIFEST.read_text())
        self.source = (check_port.ROOT / self.manifest["source"]["copy"]).read_text()
        self.port = check_port.PORT.read_text()

    def problems(self, port=None, source=None):
        return check_port.check(source or self.source, port or self.port, self.manifest)

    def test_committed_port_passes(self):
        self.assertEqual(self.problems(), [])

    def test_unlisted_changes_fail(self):
        for old, new in (("w=20u l=4u", "w=21u l=4u"),            # a size
                         ("XCMT Ctail nbias", "XCMT Ctail nbias_c"),  # a net
                         ("XR2 pt vss", "* XR2 pt vss"),           # a removal
                         (".ends", "Cx pt vss 1p\n.ends"),         # an addition
                         ("l=54.04e-6", "l=55e-6")):               # a listed line
            with self.subTest(old=old):
                self.assertIn(old, self.port)
                self.assertTrue(self.problems(port=self.port.replace(old, new, 1)))

    def test_edited_source_copy_fails(self):
        self.assertTrue(self.problems(source=self.source.replace("l=210u", "l=211u")))


class Campaign(unittest.TestCase):
    def test_mismatch_reaches_every_mos_and_resistor(self):
        text = campaign.DUT.read_text()
        devices = [ln for ln in text.splitlines()
                   if ln.startswith("X") and (" sg13_lv_" in ln or " rppd " in ln)]
        self.assertEqual(campaign.circuit(text, True, 0).count("mm_ok=1"), len(devices))
        self.assertNotIn("mm_ok", campaign.circuit(text, False, 0))

    def test_mismatch_reaches_the_bias_diode_in_the_assembled_deck(self):
        unit = campaign.units("mc_tt")[0]
        lines = campaign.deck(FakePdk(), unit).splitlines()
        devices = [ln for ln in lines
                   if ln.startswith("X") and (" sg13_lv_" in ln or " rppd " in ln)]
        self.assertTrue(any(ln.startswith("XBD ") for ln in devices))
        self.assertEqual([ln for ln in devices if "mm_ok=1" not in ln], [])
        self.assertNotIn("mm_ok", campaign.deck(FakePdk(), campaign.units("corners")[0]))

    def test_inserted_dvbe_is_in_series_with_q2(self):
        out = campaign.circuit(campaign.DUT.read_text(), False, 1e-3)
        self.assertIn("XQ2 vss vss e2x pnpMPA", out)
        self.assertIn("Vdvbe e2 e2x 0.001", out)

    def test_trim_and_grade(self):
        self.assertAlmostEqual(record.error_k(0.6, 0.6, 27), 0.0)
        self.assertIsNone(record.error_k(None, 0.6, 27))
        self.assertIsNone(record.error_k(0.6, 0.0, 27))   # trim die did not start
        self.assertEqual(record.grade([0.1, -2.9]), "within")
        self.assertEqual(record.grade([0.1, None]), "not scored")
        self.assertEqual(record.grade([-3.1, None]), "fail")

    def test_unit_ids_are_unique(self):
        ids = [u.uid for g in campaign.GROUPS for u in campaign.units(g)]
        self.assertEqual(len(ids), len(set(ids)))


class FakePdk:
    """Enough of a PDK to compose a deck."""
    variant = "fake"
    path = Path("/fake")
    osdi_rel: list = []

    def family_lib(self, family):
        return self.path / f"{family}.lib"


class Record(unittest.TestCase):
    def collect_with_one_corner_report(self, netlist):
        """One finished unit, built from the committed DUT; collected against ``netlist``."""
        unit = campaign.units("corners")[0]
        with tempfile.TemporaryDirectory() as tmp:
            group = Path(tmp) / "corners"
            (group / "decks").mkdir(parents=True)
            text = campaign.deck(FakePdk(), unit)
            (group / "decks" / f"{unit.uid}.spice").write_text(text)
            pin = json.loads((testutil.SIM_DIR / "pdk.json").read_text())["source"]["commit"]
            report = {"environment": {"remote": {"worker_environment": {
                          "pdk": {"stamp_text": f"store:{pin}"}}}},
                      "units": [{"id": unit.uid, "exit_code": 1, "timed_out": False,
                                 "deck_sha256": hashlib.sha256(text.encode()).hexdigest()}]}
            (group / "report.json").write_text(json.dumps(report))
            with mock.patch.object(campaign, "BUILD", Path(tmp)), \
                    mock.patch.object(campaign, "find_pdk", FakePdk):
                return record.collect(netlist)

    def test_results_are_bound_to_the_circuit_that_ran(self):
        netlist = campaign.DUT.read_text()
        points, _ = self.collect_with_one_corner_report(netlist)
        self.assertIn(campaign.units("corners")[0].uid, points)
        with self.assertRaises(SystemExit):
            self.collect_with_one_corner_report(netlist.replace("l=210u", "l=420u"))

    def points(self, keep):
        values = {"ptat": 0.6, "pt": 0.6, "ab": 0.0, "idd": 4e-6,
                  "ptat_x2": 0.6, "ptat_mid": 0.6, "ptat_pp": 0.0}
        return {u.uid: ({"status": "ok", "values": values} if keep(u)
                        else {"status": "not run", "values": {}})
                for g in campaign.GROUPS for u in campaign.units(g)}

    def test_partial_corner_evidence_is_still_written(self):
        hole = "\n".join(record.corner_section(
            self.points(lambda u: (u.temp, u.vdd) != (125, 1.08))))
        self.assertIn("125 °C, 1.08 V: not scored.", hole)
        empty = "\n".join(record.corner_section(self.points(lambda u: False)))
        self.assertIn("Worst: not scored.", empty)

    def test_worst_corner_is_chosen_point_by_point(self):
        stats = {(cn, t, v): (30, 0.1, 0.1) for cn in campaign.CORNERS
                 for t, v in campaign.MC_POINTS}
        stats["fs", -40, 1.08] = (30, 2.0, 0.1)
        stats["fs", 27, 1.32] = (0, None, None)
        rows = record.limit_section(stats, self.points(lambda u: True))
        cold = next(r for r in rows if r.startswith("| -40 | 1.08 |"))
        self.assertIn("| 9 | 2.30 | fs |", cold)

    def test_dvbe_limit_holds_for_both_signs(self):
        def error(d0, d, temp):
            t = temp + 273.15
            return (d - d0 * t / record.T0) / (record.SLOPE + d0 / record.T0)

        for temp in (-40, 125):
            const, uncorr = (x * 1e-3 for x in record.dvbe_limit_mv(2.0, temp))
            self.assertAlmostEqual(
                max(abs(error(s * const, s * const, temp)) for s in (-1, 1)), 2.0)
            self.assertAlmostEqual(
                max(abs(error(a * uncorr, b * uncorr, temp))
                    for a in (-1, 1) for b in (-1, 1)), 2.0)
        self.assertIsNone(record.dvbe_limit_mv(2.0, 27)[0])


class Withdrawal(unittest.TestCase):
    def test_superseded_record_says_so_itself(self):
        path = testutil.SIM_DIR / "temp-core" / "records" / f"{record.SUPERSEDED}.md"
        head = path.read_text().split("\n## ")[0]
        for text in ("PARTLY WITHDRAWN", "XBD", "per point", "First-order"):
            self.assertIn(text, head)


if __name__ == "__main__":
    unittest.main()
