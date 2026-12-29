"""Temperature-core port and campaign (issue #5). Needs neither PDK nor ngspice."""

from __future__ import annotations

import json
import sys
import unittest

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


if __name__ == "__main__":
    unittest.main()
