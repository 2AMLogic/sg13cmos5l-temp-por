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


def window(w, *, pin0, vdd0, rdy=(), cmp=(), rel=(), ast=(), lv=(), low=()) -> dict:
    """One window's log. Events are (time, VDD[, vref]); `low` names nodes that went low."""
    out = {f"m_{w}_pin0": pin0, f"m_{w}_vdd0": vdd0}
    for key, events in (("rdy", rdy), ("cmp", cmp), ("rel", rel), ("ast", ast), ("lv", lv)):
        out[f"m_{w}_n_{key}"] = float(len(events))
        for n, event in enumerate(events, 1):
            for name, value in zip(("at", "vdd", "ref"), event):
                out[f"m_{w}_{key}{n}_{name}"] = value
    for key in ("rdy", "cmp", "rel"):
        out[f"m_{w}_{key}_min"] = -0.4 if key in low else 0.4
    return out


MARKS = run.dips_wave(1.2).marks
WAVE = {w[0]: w for w in loaded_record.WAVES}


def fault(w, i, **changes) -> dict:
    """A fault that asserts 1.5 us after the fall and releases 5 us after the return."""
    a, b = MARKS[f"fall{i}"][0], MARKS[f"rise{i}"][0]
    values = dict(pin0=1.2, vdd0=1.2, rdy=[(b + 4e-6, 1.2, 0.561)], cmp=[(b + 4.5e-6, 1.2, 0.560)],
                  rel=[(b + 5e-6, 1.2, 0.560)], ast=[(a + 1.5e-6, 0.6)], lv=[(b + 5e-6, 1.2)],
                  low=("rdy", "cmp", "rel"))
    values.update(changes)
    return window(w, **values)


def clean(**changes) -> dict:
    """Measurements of a unit that is within everything the tests read."""
    start = dict(pin0=0.001, rdy=[(0.0775, 0.93, 0.561)], cmp=[(0.0801, 0.962, 0.560)],
                 rel=[(0.0802, 0.9621, 0.560)], lv=[(0.0802, 0.9621)], low=("rdy", "cmp", "rel"))
    values = {
        "m_slow_rdy_min_vdd": 0.90, "m_slow_nrdy_max_vdd": 0.93, "m_slow_ref_final": 0.560,
        "m_fast_ref_final": 0.560, "m_dip_ref_final": 0.560,
        "m_slow_cmp_min_vdd": 0.892, "m_slow_pin_min_vdd": 0.892,
        "m_up_cmp_min_vdd": 0.962, "m_up_pin_min_vdd": 0.9621,
        "m_down_cmp_min_vdd": 0.892, "m_down_pin_min_vdd": 0.892,
        "m_up_rdy_vdd": 0.93, "m_up_rdy_ref": 0.561,
        "m_up_cmp_vdd": 0.962, "m_up_cmp_ref": 0.560, "m_up_pin_vdd": 0.9621, "m_up_pin_ref": 0.560,
        "m_cmp_cycle": 1.0, "m_pin_cycle": 1.0, "m_cmp_edges": 2.0, "m_pin_edges": 2.0,
        "m_rdy_edges": 2.0,
        **window("up", vdd0=0.4, **start), **window("fast", vdd0=0.4, **start),
        **window("start", vdd0=0.4, **start),
        **window("down", pin0=1.2, vdd0=1.2, ast=[(0.1277, 0.892)], low=("rdy", "cmp", "rel")),
        **window("4a", pin0=1.2, vdd0=1.2),
        **fault("4b60", 2), **fault("4bod", 3), **fault("4c", 4),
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
        self.assertEqual([(u.corner, u.temp) for u in units if u.variant == "return"], points)
        with mock.patch.object(run, "FINE_RETURN", False):
            self.assertEqual({u.variant for u in loaded.units()}, {"loaded", "bypass"})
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
        self.assertIn("m_up_cmp_min_vdd", control)
        self.assertNotIn("m_refined_high", control)

    def test_the_fine_return_has_its_own_deck(self):
        fine = loaded.deck(run.unit("return", "fs", -40, 1.2))
        self.assertIn("* fine 12 V/s return trace: on", fine)
        self.assertIn("* fine 12 V/s return trace: off", self.deck)
        self.assertIn("vrise_rel4_lo", fine)
        self.assertNotIn("vrise_rel4_lo", self.deck)
        self.assertNotIn("m_up_n_rel", fine)
        self.assertGreater(loaded.tick_windows(1.2, True)[3][1] - loaded.tick_windows(1.2)[3][1], 0.06)
        circuit = [ln for ln in self.lines if ln.startswith("X")]
        self.assertEqual([ln for ln in fine.splitlines() if ln.startswith("X")], circuit)

    def test_deck_is_reproducible_and_carries_its_fingerprint(self):
        self.assertEqual(self.deck, loaded.deck(self.unit))
        self.assertIn(f"echo {loaded.MARKER} ", self.deck)
        self.assertEqual(self.lines[0], "* por_reset loaded loaded_fs_m40_120")

    def test_every_bench_measures_readiness_the_comparator_and_the_pin(self):
        for key in ("m_slow_rdy_min_vdd", "m_slow_nrdy_max_vdd", "m_up_rdy_vdd", "m_up_cmp_ref",
                    "m_up_pin_vdd", "m_down_rdy_vdd", "m_fast_rdy_at", "m_fast_cmp_ref",
                    "m_fast_pin_vdd", "m_fast_ref_final", "vrise_fast", "m_rel2_pin_ref",
                    "m_4bod_rdy_fall", "m_4c_assert_vdd", "m_dip_pin_edges", "m_4c_n_rel",
                    "m_4c_rel2_vdd", "m_4c_ast2_vdd", "m_4b60_rdy1_ref", "m_up_cmp_min_vdd",
                    "m_down_cmp_min_vdd", "m_refined_high", "vrise_ramp_lo"):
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
        self.assertTrue(loaded_record.floor_score(v, "up"))
        self.assertIs(loaded_record.control_score(v), False)
        self.assertTrue(loaded_record.all_sequences_score(v))
        self.assertTrue(loaded_record.excursion_score(v))
        for wave in loaded_record.BAND_WAVES:
            expected = None if wave[0] == "4a" else True     # nothing moved on the rejected dip
            self.assertIs(loaded_record.band_score(v, wave), expected, wave[0])

    def test_ready_below_the_hold_off_or_late_is_outside(self):
        self.assertIs(loaded_record.r1_score(clean(m_slow_rdy_min_vdd=0.80)), False)
        self.assertIs(loaded_record.r2_score(clean(m_slow_nrdy_max_vdd=0.96)), False)
        self.assertIsNone(loaded_record.r1_score({}))
        self.assertIs(loaded_record.ready_low_score({"m_4c_rdy_min_vdd": 0.40}, "4c"), False)
        self.assertIsNone(loaded_record.ready_high_score({}, "4c"))

    def test_the_ready_rise_counts_on_every_return(self):
        # pnp_bcs, -40: `ready` rose 22.74 % low on the 3 us fault's return.
        b = MARKS["rise2"][0]
        early = clean(**fault("4b60", 2, rdy=[(b + 1e-7, 1.08, 0.4331)]))
        self.assertIs(loaded_record.band_score(early, WAVE["4b60"]), False)
        self.assertIs(loaded_record.band_score(early, WAVE["4b60"], low_only=True), True)
        # The W-slow `ready` rise 2.07 % high is a miss although the minimum is in band.
        high = clean(m_up_rdy1_ref=0.560 * 1.0207, m_up_ref_min_ready=0.5597)
        self.assertIs(loaded_record.band_score(high, WAVE["up"]), False)
        # Every event in the window is read, a later one included.
        twice = clean(**fault("4c", 4, cmp=[(b, 0.4, 0.560), (b + 1e-6, 0.4, 0.40)]))
        self.assertIs(loaded_record.band_score(twice, WAVE["4c"]), False)

    def test_missing_band_evidence_is_unscored_unless_a_miss_was_measured(self):
        for key in ("m_up_rdy1_ref", "m_up_cmp1_ref", "m_up_rel1_ref", "m_up_n_rdy", "m_up_n_cmp"):
            v = clean()
            del v[key]
            self.assertIsNone(loaded_record.band_score(v, WAVE["up"]), key)
            v["m_up_rel1_ref" if key != "m_up_rel1_ref" else "m_up_cmp1_ref"] = 0.560 * 0.97
            self.assertIs(loaded_record.band_score(v, WAVE["up"]), False, key)
        missed = clean(**fault("4bod", 3, rdy=[], cmp=[], rel=[], ast=[], lv=[], low=()))
        self.assertIsNone(loaded_record.band_score(missed, WAVE["4bod"]))

    def test_the_low_side_row_passes_a_high_reference_and_fails_a_low_one(self):
        high = clean(m_up_cmp1_ref=0.560 * 1.10)
        self.assertIs(loaded_record.band_score(high, WAVE["up"]), False)
        self.assertIs(loaded_record.band_score(high, WAVE["up"], low_only=True), True)
        low = clean(m_up_rel1_ref=0.560 * 0.97)
        self.assertIs(loaded_record.band_score(low, WAVE["up"], low_only=True), False)

    def test_an_extra_event_in_one_dip_does_not_hide_a_missing_one_in_another(self):
        # bcs, -40: a false assertion and release on the 1 us dip, none on the overdrive fault.
        a = MARKS["fall1"][0]
        v = clean(**window("4a", pin0=1.2, vdd0=1.2, ast=[(a + 1.3e-6, 1.2)], rel=[(a + 1.6e-6, 1.2, 0.64)],
                           lv=[(a + 1.6e-6, 1.2)], low=("rdy", "cmp", "rel")),
                  **fault("4bod", 3, rdy=[], cmp=[], rel=[], ast=[], lv=[], low=()),
                  m_dip_pin_edges=7.0)
        self.assertIs(loaded_record.sequence_score(v, WAVE["4a"]), False)
        self.assertIs(loaded_record.sequence_score(v, WAVE["4bod"]), False)
        self.assertIs(loaded_record.sequence_score(v, WAVE["4b60"]), True)
        self.assertIs(loaded_record.all_sequences_score(v), False)

    def test_a_release_during_the_hold_is_found_and_listed_with_its_supply(self):
        # pnp_bcs, -40: 0.386 us above 0.20 V at VDD = 0.40 V, 6.8 us into the hold.
        a, b = MARKS["fall4"][0], MARKS["rise4"][0]
        relapse = fault("4c", 4, ast=[(a + 3.7e-6, 0.4), (a + 7.2e-6, 0.4)],
                        rel=[(a + 6.8e-6, 0.4, 0.08), (b + 0.0435, 0.9228, 0.5816)],
                        lv=[(a + 6.8e-6, 0.4), (b + 0.0435, 0.9228)])
        v = clean(**relapse)
        self.assertIs(loaded_record.sequence_score(v, WAVE["4c"]), False)
        _, sequence, excursions = loaded_record.pin_sequence(v, "4c")
        self.assertEqual([(k, vdd) for k, _, vdd in sequence],
                         [("A", 0.4), ("R", 0.4), ("A", 0.4), ("R", 0.9228)])
        self.assertEqual(excursions, [])
        text = "\n".join(loaded_record.transition_table([(run.unit("loaded", "pnp_bcs", -40, 1.2), v)]))
        self.assertIn("A 0.4000 V @ 3.700 µs, R 0.4000 V @ 6.800 µs, A 0.4000 V @ 7.200 µs", text)
        # One assertion and one release, but the release is inside the hold.
        early = clean(**fault("4c", 4, rel=[(a + 6.8e-6, 0.4, 0.08)], lv=[(a + 6.8e-6, 0.4)]))
        self.assertIs(loaded_record.sequence_score(early, WAVE["4c"]), False)

    def test_an_excursion_is_not_a_transition_and_a_missing_log_is_unscored(self):
        a = MARKS["fall4"][0]
        v = clean(**fault("4c", 4, ast=[(a + 1.5e-6, 0.4), (a + 9e-6, 0.4)]))
        self.assertIs(loaded_record.sequence_score(v, WAVE["4c"]), True)
        self.assertIs(loaded_record.excursion_score(v), False)
        v = clean()
        del v["m_4c_ast1_vdd"]
        self.assertIsNone(loaded_record.sequence_score(v, WAVE["4c"]))
        self.assertIsNone(loaded_record.all_sequences_score(v))
        self.assertIs(loaded_record.sequence_score(clean(m_up_pin0=0.39), WAVE["up"]), False)
        self.assertIsNone(loaded_record.sequence_score(clean(m_4b60_pin0=0.0), WAVE["4b60"]))
        self.assertIs(loaded_record.sequence_score(clean(m_up_n_rel=9.0), WAVE["up"]), False)

    def test_the_control_needs_a_measured_high_on_the_way_up(self):
        never = clean(m_up_cmp_min_vdd=10.0, m_up_pin_min_vdd=10.0, m_cmp_cycle=0.0, m_pin_cycle=0.0,
                      m_cmp_edges=0.0, m_pin_edges=0.0, m_slow_cmp_min_vdd=10.0, m_slow_pin_min_vdd=10.0)
        self.assertIs(loaded_record.control_score(never), False)
        # Chatter or a late fall on the descent is no early good.
        self.assertIs(loaded_record.control_score(clean(m_cmp_cycle=0.0, m_cmp_edges=4.0)), False)
        late = clean(m_down_cmp_min_vdd=0.40, m_slow_cmp_min_vdd=0.40)
        self.assertIs(loaded_record.control_score(late), False)
        self.assertIs(loaded_record.descent_good_score(late), True)
        # High at the 0.4 V boundary, or the comparator alone at 0.85 V.
        self.assertIs(loaded_record.control_score(clean(m_up_cmp_min_vdd=0.40)), True)
        self.assertIs(loaded_record.control_score(clean(m_up_cmp_min_vdd=0.85)), True)
        self.assertIsNone(loaded_record.control_score({}))
        self.assertIsNone(loaded_record.control_score({"m_up_cmp_min_vdd": 10.0}))
        self.assertIs(loaded_record.comparator_floor_score(clean(m_up_cmp_vdd=0.85), "up"), False)

    def test_t8_reads_released_high_for_both_limits(self):
        # Leaves 0.20 V 0.8 us after the trip, reaches half-rail at 1.2 us.
        v = {"vrise_fast_lo": 0.9600, "vrise_fast_hi": 0.9601, "m_fast_start": 0.0, "m_fast_end": 0.6}
        trip = 0.9601 / run.RATE_FAST
        v |= {"m_fast_t": trip + 0.8e-6, "m_fast_high": trip + 1.2e-6}
        self.assertIs(record.release_score(v, 1.2, "fast"), False)
        self.assertIs(loaded_record.t8_score(v, 1.2, "fast"), True)
        v["m_fast_high"] = trip + 0.8e-6
        self.assertIs(loaded_record.t8_score(v, 1.2, "fast"), False)

    def test_the_refined_slow_start_resolves_t8(self):
        trip = 0.96 / run.QS_RATE
        v = {"vrise_lo": 0.9590, "vrise_hi": 0.9617, "m_ramp_start": 0.0, "m_ramp_end": 0.6,
             "m_ramp_t": trip + 4e-6, "m_ramp_high": trip + 5e-6}
        self.assertIsNone(loaded_record.t8_score(v, 1.2, "ramp"))
        v |= {"vrise_ramp_lo": 0.96 - 5e-6, "vrise_ramp_hi": 0.96 + 5e-6}
        self.assertIsNone(loaded_record.t8_score(v, 1.2, "ramp"))    # the 10 us step remains
        v |= {"m_refined_start": 0.0, "m_refined_end": 0.6, "m_refined_t": trip + 4e-6,
              "m_refined_high": trip + 5e-6, "m_refined_step": 10e-9}
        self.assertIs(loaded_record.t8_score(v, 1.2, "ramp"), True)
        v |= {"m_refined_t": trip + 1e-7, "m_refined_high": trip + 1.2e-6}
        self.assertIsNone(loaded_record.t8_score(v, 1.2, "ramp"))    # the bracket spans the 1 us limit
        v |= {"m_refined_high": trip + 1.5e-7}
        self.assertIs(loaded_record.t8_score(v, 1.2, "ramp"), False)
        v |= {"m_refined_high": trip + 5e-6}
        v |= {"m_refined_again": trip + 9e-6}
        self.assertIs(loaded_record.t8_score(v, 1.2, "ramp"), False)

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

    def test_the_fine_return_replaces_only_that_edge(self):
        point, fine = run.unit("loaded", "tt", 27, 1.2), run.unit("return", "tt", 27, 1.2)
        v = clean(m_rel4_step=2e-6, m_rel4_again=0.07)
        found = loaded_record.merged({point: v, fine: {"m_rel4_step": 1e-8, "m_dip2_step": 9.0}})
        self.assertEqual(found[point]["m_rel4_step"], 1e-8)
        self.assertNotIn("m_rel4_again", found[point])
        self.assertNotIn("m_dip2_step", found[point])
        self.assertEqual(loaded_record.merged({point: v, fine: {}})[point], v)
        self.assertEqual(loaded_record.merged({point: {}, fine: {"m_rel4_step": 1e-8}})[point], {})

    def test_record_accounts_for_every_unit(self):
        results = {u: (clean() if u.corner != "wcs" else {}) for u in loaded.units()}
        jobs = {"loaded": {"job": None, "instance": None, "pool": 2, "elapsed_s": 1,
                           "state": None, "pdk_stamp": None, "backend": "local-parallel"}}
        text = loaded_record.markdown(results, {}, jobs, {}, "test", "a synthetic subset")
        self.assertIn("PARTIAL RECORD: 70 of 77", text)
        self.assertIn("30 of 33 are verified", text)
        self.assertIn("30 verified of 33 points", text)
        self.assertIn("a verified unit at 30 of the T-set's 315 points (33 were asked for)", text)
        self.assertNotIn("XCH", text)
        for u in loaded.units():
            if u.corner == "wcs":
                self.assertIn(f"`{u.uid}`", text.split("## Units without a verified result")[1])
        for start, stop in (("## Readiness and A's band", "## W-slow: comparator"),
                            ("## Pin transitions", "## Control")):
            table = text.split(start)[1].split(stop)[0]
            self.assertEqual(sum(bool(re.match(r"\| \w+, -?\d+ \|", line))
                                 for line in table.splitlines()), 30 * len(loaded_record.WAVES))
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
                with self.assertRaises(SystemExit):        # 1 of 77 without a reason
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
