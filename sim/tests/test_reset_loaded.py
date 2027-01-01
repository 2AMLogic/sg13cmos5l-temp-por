"""The loaded reset-path bench and its scorer (issue #25), without a PDK or ngspice."""

import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from testutil import SIM_DIR, load_bench

port, run, record, loaded, loaded_record = load_bench(
    "reset-path", "port", "run", "record", "loaded", "loaded_record")
(campaign,) = load_bench("reset-ref", "campaign")


def clean(**changes) -> dict:
    """Measurements of a unit that is within everything on W-slow."""
    values = {
        "m_slow_rdy_min_vdd": 0.90, "m_slow_nrdy_max_vdd": 0.93, "m_slow_ref_final": 0.560,
        "m_slow_ref_min_ready": 0.558, "m_up_rdy_vdd": 0.93, "m_up_rdy_ref": 0.561,
        "m_up_cmp_vdd": 0.962, "m_up_cmp_ref": 0.560, "m_up_pin_vdd": 0.9621, "m_up_pin_ref": 0.560,
        "m_cmp_cycle": 1.0, "m_pin_cycle": 1.0, "m_cmp_edges": 2.0, "m_pin_edges": 2.0,
        "m_rdy_edges": 2.0,
    }
    values.update(changes)
    return values


class GridTests(unittest.TestCase):
    def test_grid_is_the_reset_ref_33_points_and_a_cold_control(self):
        units = loaded.units()
        points = [(u.corner, u.temp) for u in units if u.variant == "loaded"]
        self.assertEqual(points, [(c, t) for c in campaign.CORNERS for t in campaign.TEMPS])
        self.assertEqual(len(points), 33)
        control = [u for u in units if u.variant == "bypass"]
        self.assertEqual([(u.corner, u.temp) for u in control],
                         [(c, -40) for c in campaign.CORNERS])
        self.assertEqual({u.vdd for u in units}, {1.2})
        self.assertEqual(len({u.uid for u in units}), len(units))

    def test_committed_bodies_are_the_generated_ones(self):
        for name, text in loaded.generated().items():
            self.assertEqual((run.BENCH / name).read_text(), text, name)


class DeckTests(unittest.TestCase):
    def setUp(self):
        self.unit = run.unit("loaded", "fs", -40, 1.2)
        self.deck = loaded.deck(self.unit)
        self.lines = self.deck.splitlines()

    def test_no_ideal_reference_and_nothing_forced(self):
        self.assertFalse([ln for ln in self.lines if ln.startswith("Vvref")])
        self.assertFalse([ln for ln in self.lines if ln.lower().startswith((".ic", ".nodeset"))])
        self.assertIn("Xref vdd vref vrefq ready por_refq", self.lines)
        self.assertIn("Xdut vdd 0 vrefq rst_n por_reset", self.lines)

    def test_reference_keeps_its_startup_branch_and_the_qualifier_is_whole(self):
        start = self.lines.index(".subckt por_refq vdd vref vrefq ready")
        inside = self.lines[start + 1:self.lines.index(".ends", start)]
        self.assertEqual(inside, port.device_lines(loaded.REFERENCE.read_text())
                         + port.device_lines(loaded.QUALIFIER.read_text()))
        for device in ("XMSU ", "XMPS ", "XMINV ", "XQA ", "XQB ", "XGP ", "XGN ", "XRD ", "XCD "):
            self.assertEqual(sum(ln.startswith(device) for ln in inside), 1, device)

    def test_dut_is_the_import_with_the_rescaled_divider(self):
        for d in port.DIFFERENCES:
            self.assertIn(d[2], self.lines)
            self.assertNotIn(d[1], self.lines)

    def test_pdk_wiring_covers_the_pnp_corner_and_has_no_xspice_device(self):
        libs = [ln for ln in self.lines if ln.startswith(".lib ")]
        self.assertEqual(len(libs), 4)
        self.assertTrue(all("$PDK_ROOT/ihp-sg13cmos5l/" in ln for ln in libs))
        self.assertTrue(any("cornerPNP.lib" in ln for ln in libs))
        pnp = loaded.deck(run.unit("loaded", "pnp_wcs", 27, 1.2))
        self.assertIn("cornerPNP.lib wcs", pnp)
        self.assertIn(".temp -40", self.lines)
        # An xspice device would force trtol = 1 on every transient of the deck.
        self.assertFalse([ln for ln in self.lines if ln.startswith("A")])
        self.assertEqual(sum(ln.startswith("Vtick") for ln in self.lines), 4)

    def test_bypass_changes_only_what_the_comparator_sees(self):
        a = loaded.body("loaded", 1.2).splitlines()
        b = loaded.body("bypass", 1.2).splitlines()
        changed = [(x, y) for x, y in zip(a, b) if x != y]
        self.assertEqual(len(a), len(b))
        self.assertEqual([x for x, _ in changed if not x.startswith("*")],
                         ["Xdut vdd 0 vrefq rst_n por_reset"])
        self.assertEqual([y for _, y in changed if not y.startswith("*")],
                         ["Xdut vdd 0 vref rst_n por_reset"])
        control = loaded.deck(run.unit("bypass", "fs", -40, 1.2))
        self.assertNotIn("m_4a_margin", control)          # the control owes only the starts
        self.assertIn("m_up_cmp_vdd", control)

    def test_deck_is_reproducible_and_carries_its_fingerprint(self):
        self.assertEqual(self.deck, loaded.deck(self.unit))
        self.assertIn(f"echo {loaded.MARKER} ", self.deck)
        self.assertEqual(self.lines[0], "* por_reset loaded loaded_fs_m40_120")

    def test_every_bench_measures_readiness_the_comparator_and_the_pin(self):
        for key in ("m_slow_rdy_min_vdd", "m_slow_nrdy_max_vdd", "m_up_rdy_vdd", "m_up_cmp_ref",
                    "m_up_pin_vdd", "m_down_rdy_vdd", "m_fast_rdy_at", "m_fast_cmp_ref",
                    "m_fast_pin_vdd", "m_fast_ref_final", "vrise_fast", "m_rel2_pin_ref",
                    "m_4bod_rdy_fall", "m_4c_assert_vdd", "m_dip_pin_edges"):
            self.assertIn(key, self.deck, key)

    def test_ticks_cover_each_dip_window_and_park_afterwards(self):
        on, off = loaded.ticks(1.2, True), loaded.ticks(1.2, False)
        self.assertEqual(len(on), 4)
        for line, (start, stop) in zip(on, loaded.tick_windows(1.2)):
            fields = line.split("[ ")[1].split()
            self.assertLess(float(fields[2]), start)
            self.assertGreater(float(fields[2]) + int(fields[7]) * 4 * run.FINE_S, stop)
        self.assertTrue(all(" 1000 " in line for line in off))


class ScorerTests(unittest.TestCase):
    def test_a_clean_unit_is_within_readiness(self):
        v = clean()
        self.assertTrue(loaded_record.r1_score(v))
        self.assertTrue(loaded_record.r2_score(v))
        self.assertTrue(loaded_record.band_score(v, "up", "m_slow_ref_final"))
        self.assertTrue(loaded_record.ready_band_score(v, "slow", "m_slow_ref_final"))
        self.assertTrue(loaded_record.floor_score(v, "up"))
        self.assertIs(loaded_record.control_score(v), False)

    def test_ready_below_the_hold_off_or_late_is_outside(self):
        self.assertIs(loaded_record.r1_score(clean(m_slow_rdy_min_vdd=0.80)), False)
        self.assertIs(loaded_record.r2_score(clean(m_slow_nrdy_max_vdd=0.96)), False)
        self.assertIsNone(loaded_record.r1_score({}))

    def test_a_reference_out_of_its_band_is_outside_and_no_release_is_unscored(self):
        low = clean(m_up_cmp_ref=0.560 * 0.97)
        self.assertIs(loaded_record.band_score(low, "up", "m_slow_ref_final"), False)
        no_release = clean()
        del no_release["m_up_pin_ref"]
        self.assertIsNone(loaded_record.band_score(no_release, "up", "m_slow_ref_final"))
        self.assertIs(loaded_record.ready_band_score(clean(m_slow_ref_min_ready=0.54), "slow",
                                                     "m_slow_ref_final"), False)
        self.assertIsNone(loaded_record.ready_band_score(clean(m_slow_ref_min_ready=10.0), "slow",
                                                         "m_slow_ref_final"))

    def test_the_low_side_row_passes_a_high_reference_and_fails_a_low_one(self):
        high = clean(m_up_cmp_ref=0.560 * 1.10)
        self.assertIs(loaded_record.band_score(high, "up", "m_slow_ref_final"), False)
        self.assertIs(loaded_record.low_side_score(high, "up", "m_slow_ref_final"), True)
        low = clean(m_up_pin_ref=0.560 * 0.97)
        self.assertIs(loaded_record.low_side_score(low, "up", "m_slow_ref_final"), False)
        no_release = clean()
        del no_release["m_up_pin_ref"]
        self.assertIsNone(loaded_record.low_side_score(no_release, "up", "m_slow_ref_final"))

    def test_the_grader_calls_an_early_good(self):
        # The comparator reads good at 0.85 V; the pin follows it.
        early = clean(m_up_cmp_vdd=0.85, m_up_pin_vdd=0.851, m_up_cmp_ref=0.48)
        self.assertIs(loaded_record.comparator_floor_score(early, "up"), False)
        self.assertIs(loaded_record.floor_score(early, "up"), False)
        self.assertIs(loaded_record.control_score(early), True)
        # The comparator alone is early; the filter kept the pin low.
        decision_only = clean(m_up_cmp_vdd=0.85)
        self.assertIs(loaded_record.comparator_floor_score(decision_only, "up"), False)
        self.assertTrue(loaded_record.floor_score(decision_only, "up"))
        self.assertIs(loaded_record.control_score(decision_only), True)
        # Extra transitions on the round trip are an early good as well.
        chatter = clean(m_cmp_cycle=0.0, m_cmp_edges=4.0)
        self.assertIs(loaded_record.control_score(chatter), True)
        # Already high when the window opens at 0.4 V: no rising edge to find.
        held = clean(m_slow_cmp_min_vdd=0.40, m_slow_pin_min_vdd=0.40)
        self.assertIs(loaded_record.held_good_score(held), True)
        self.assertIs(loaded_record.control_score(held), True)
        # A clean descent keeps both high down to the falling trip, not below the floor.
        self.assertIs(loaded_record.held_good_score(
            clean(m_slow_cmp_min_vdd=0.892, m_slow_pin_min_vdd=0.892)), False)
        self.assertIsNone(loaded_record.held_good_score({}))
        self.assertIsNone(loaded_record.control_score({}))

    def test_a_split_request_carries_its_pdk_stamp_per_fleet_job(self):
        report = {"environment": {"max_workers": 8, "remote": {"shards": [
            {"index": 0, "job_id": "klt-sim-a", "state": "unlaunched", "unit_ids": ["u1", "u2"],
             "worker_pdk": None, "remote": {"error": "unfinished"}},
            {"index": 1, "job_id": "klt-sim-b", "state": "failed", "unit_ids": ["u3"],
             "worker_pdk": {"stamp_text": "store:abc"},
             "remote": {"instance_type": "c7i.4xlarge", "elapsed_seconds": 575}}]}}}
        shards = loaded_record.shard_facts(report)
        self.assertEqual([s["pdk_stamp"] for s in shards], [None, "store:abc"])
        self.assertEqual(shards[1]["units"], ["u3"])
        lines = loaded_record.job_lines({"loaded": {"pool": 8, "shards": shards, "job": None}})
        self.assertIn("split into 2 fleet jobs", lines[0])
        self.assertIn("returned no worker report", lines[1])
        self.assertIn("worker PDK stamp `store:abc`", lines[2])
        self.assertEqual(loaded_record.shard_facts({}), [])

    def test_transition_counts_name_missing_and_extra(self):
        rows = [(run.unit("loaded", "tt", 27, 1.2), clean(m_pin_edges=4.0, m_fast_pin_edges=0.0))]
        text = "\n".join(loaded_record.transition_table(rows))
        self.assertIn("W-slow round trip, pin: 4 (expected 2, extra)", text)
        self.assertIn("W-fast, pin: 0 (expected 1, missing)", text)
        self.assertIs(loaded_record.edges_score(rows[0][1]), False)

    def test_record_accounts_for_every_unit(self):
        results = {u: (clean() if u.corner != "wcs" else {}) for u in loaded.units()}
        jobs = {"loaded": {"job": None, "instance": None, "pool": 2, "elapsed_s": 1,
                           "state": None, "pdk_stamp": None, "backend": "local-parallel"}}
        text = loaded_record.markdown(results, {}, jobs, {}, "test", "a synthetic subset")
        self.assertIn("PARTIAL RECORD: 40 of 44", text)
        for u in loaded.units():
            if u.corner == "wcs":
                self.assertIn(f"`{u.uid}`", text.split("## Units without a verified result")[1])
        table = text.split("## Readiness on W-slow")[1].split("## W-slow: comparator")[0]
        self.assertEqual(sum(bool(re.match(r"\| \w+, -?\d+ \|", line))
                             for line in table.splitlines()), 30)
        self.assertIn("| bypass_fs_m40_120 |", text)
        self.assertIn("against a **proposed** row", text)
        self.assertIn("Monte Carlo: not run", text)

    def test_write_record_is_append_only_and_refuses_a_stale_deck(self):
        u = run.unit("loaded", "tt", 27, 1.2)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "campaign"
            job = out / "loaded"
            (job / "artifacts" / u.uid).mkdir(parents=True)
            marker = next(ln[5:] for ln in loaded.deck(u).splitlines()
                          if ln.startswith(f"echo {loaded.MARKER} "))
            stream = f"Circuit: * por_reset loaded {u.uid}\nm_slow_rdy_min_vdd = 9.0e-01\n{marker}\n"
            (job / "artifacts" / u.uid / "stdout.bin").write_text(stream)
            entry = {"id": u.uid, "status": "pass", "deck": f"{u.uid}.spice", "deck_sha256": "0" * 64}
            (job / "report.json").write_text(json.dumps({"backend": "local-parallel", "units": [entry]}))
            results, _, unfinished, _, _, _ = loaded_record.collect(out)
            self.assertFalse(results[u])
            self.assertEqual(unfinished[u.uid]["diagnostics"][0]["code"], "ambiguous_or_stale_deck")
            import hashlib
            entry["deck_sha256"] = hashlib.sha256(loaded.deck(u).encode()).hexdigest()
            (job / "report.json").write_text(json.dumps({"backend": "local-parallel", "units": [entry]}))
            results, _, unfinished, _, _, _ = loaded_record.collect(out)
            self.assertEqual(results[u], {"m_slow_rdy_min_vdd": 0.9})
            with mock.patch.object(loaded_record, "HERE", Path(tmp)):
                with self.assertRaises(SystemExit):        # 1 of 44 without a reason
                    loaded_record.write_record(out, "test")
                loaded_record.write_record(out, "test", "one synthetic unit")
                self.assertTrue((Path(tmp) / "records" / "test.md").is_file())
                self.assertTrue((Path(tmp) / "records" / "test" / "stdout.json.gz").is_file())
                with self.assertRaises(SystemExit):        # append-only
                    loaded_record.write_record(out, "test", "one synthetic unit")
            # A batch report must carry the worker PDK stamp of the pin.
            (job / "report.json").write_text(json.dumps({"backend": "batch", "units": [entry]}))
            with self.assertRaises(SystemExit):
                loaded_record.collect(out)


if __name__ == "__main__":
    unittest.main()
