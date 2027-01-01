"""The reset-path import and bench (issue #4) stay honest without a PDK or ngspice."""

import hashlib
import importlib.util
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from testutil import SIM_DIR

RESET_PATH = SIM_DIR / "reset-path"
sys.path.insert(0, str(SIM_DIR))


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, RESET_PATH / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


port = _load("reset_path_port", "port.py")
_saved = sys.modules.get("run")
sys.modules["run"] = run = _load("reset_path_run", "run.py")
try:
    record = _load("reset_path_record", "record.py")
finally:
    if _saved is None:
        del sys.modules["run"]
    else:
        sys.modules["run"] = _saved


class ImportTests(unittest.TestCase):
    def test_committed_import_passes(self):
        self.assertEqual(port.check(), [])
        self.assertEqual(hashlib.sha256(port.UPSTREAM.read_bytes()).hexdigest(),
                         port.SOURCE_SHA256)

    def test_every_difference_is_a_listed_capacitor_or_divider_line(self):
        differences = port.list_differences()
        self.assertEqual([a for a, _, _ in differences], [d[1] for d in port.DIFFERENCES])
        self.assertEqual([b for _, b, _ in differences], [d[2] for d in port.DIFFERENCES])
        self.assertEqual([d[0] for d in port.DIFFERENCES],
                         [*port.DIVIDER_LINES, *port.CAPACITOR_LINES])
        for a, b, why in differences:
            self.assertNotEqual(why, "NOT LISTED")
            if a.split()[0] in port.CAPACITOR_LINES:
                self.assertIn("cap_cmim", a)
                self.assertIn("cap_cmomf", b)
                self.assertEqual(a.split()[1:3], b.split()[1:3])   # same nodes
            else:
                # A divider line keeps its device, nodes and width: only the length moves.
                strip = lambda line: [f for f in line.split() if not f.startswith("l=")]
                self.assertEqual(strip(a), strip(b))
                self.assertIn("rppd", a)

    def test_divider_lengths_give_the_documented_ratios(self):
        length = {d[0]: float(re.search(r"l=([0-9.]+)u", d[2])[1])
                  for d in port.DIFFERENCES if d[0] in port.DIVIDER_LINES}
        upstream = {d[0]: float(re.search(r"l=([0-9.]+)u", d[1])[1])
                    for d in port.DIFFERENCES if d[0] in port.DIVIDER_LINES}
        top, low, leg = (length[name] for name in port.DIVIDER_LINES)
        self.assertAlmostEqual((top + low) / low, port.DIVIDER_RISE, places=3)
        self.assertAlmostEqual((low / (top + low)) / ((low + leg) / (top + low + leg)),
                               port.DIVIDER_FALL_RATIO, places=3)
        # The released-state total, and so the divider current, is the pin's.
        self.assertAlmostEqual(sum(length.values()), sum(upstream.values()), places=6)

    def test_unlisted_device_change_fails(self):
        original = port.NETLIST.read_text()
        with tempfile.TemporaryDirectory() as tmp:
            copied = Path(tmp) / "por_reset.spice"
            shutil.copy(port.UPSTREAM, Path(tmp) / port.UPSTREAM.name)
            for mutate, expected in (
                    (lambda t: t.replace("XRF cmp flt vss rppd w=1u l=1044u", "XRF cmp flt vss rppd w=1u l=1045u"),
                     "XRF"),
                    (lambda t: t.replace("XON rst_n rst_i vss vss sg13_lv_nmos w=100u", "XON rst_n rst_i vss vss sg13_lv_nmos w=101u"),
                     "XON"),
                    (lambda t: t + "XEXTRA a b vss vss rppd w=1u l=1u\n", "XEXTRA"),
                    (lambda t: re.sub(r"^XNB .*\n", "", t, flags=re.M), "device lines"),
            ):
                with self.subTest(expected=expected):
                    copied.write_text(mutate(original))
                    with mock.patch.object(port, "UPSTREAM", Path(tmp) / port.UPSTREAM.name), \
                            mock.patch.object(port, "NETLIST", copied):
                        problems = port.check()
                    self.assertTrue(problems)
                    self.assertTrue(any(expected in p for p in problems), problems)
            # A source copy that is not the pin is refused before any comparison.
            copied.write_text(original)
            (Path(tmp) / port.UPSTREAM.name).write_text(original)
            with mock.patch.object(port, "UPSTREAM", Path(tmp) / port.UPSTREAM.name), \
                    mock.patch.object(port, "NETLIST", copied):
                self.assertTrue(any("SHA-256" in p for p in port.check()))

    def test_capacitor_scale_moves_only_the_capacitor_widths(self):
        base = port.dut_lines("full")
        self.assertEqual(base, port.device_lines(port.NETLIST.read_text()))
        for kc in (0.794, 1.206):
            scaled = port.dut_lines("full", kc)
            self.assertEqual(len(scaled), len(base))
            for a, b in zip(base, scaled):
                if a.split()[0] in port.CAPACITOR_LINES:
                    wa = float(re.search(r"w=([0-9.]+)u", a)[1])
                    wb = float(re.search(r"w=([0-9.]+)u", b)[1])
                    self.assertAlmostEqual(wb / wa, kc, places=5)
                    self.assertEqual([f for f in a.split() if not f.startswith("w=")],
                                     [f for f in b.split() if not f.startswith("w=")])
                else:
                    self.assertEqual(a, b)

    def test_nocap_removes_exactly_the_filter(self):
        full, nocap = port.dut_lines("full"), port.dut_lines("nocap")
        removed = [ln for ln in full if ln not in nocap]
        self.assertEqual([ln.split()[0] for ln in removed], ["XCF", "XC2", "XPS"])
        self.assertEqual([ln for ln in full if ln in nocap], nocap)
        with self.assertRaises(ValueError):
            port.dut_lines("nohys")


class GridTests(unittest.TestCase):
    def test_grid_shape(self):
        units = run.units()
        self.assertEqual(len(units), 132)
        self.assertEqual(len({u.uid for u in units}), len(units))
        full = [u for u in units if u.variant == "full"]
        nominal = [u for u in full if u.kc == 1.0]
        self.assertEqual(len(nominal), len(run.CORNERS) * len(run.TEMPS) * len(run.SUPPLIES))
        self.assertEqual({u.corner for u in nominal}, set(run.CORNERS))
        ends = [u for u in full if u.kc != 1.0]
        self.assertEqual(len(ends), 24)
        self.assertEqual({u.kc for u in ends}, set(run.KC_ENDS))
        self.assertEqual({u.corner for u in ends}, set(run.KC_WITH_RESISTOR_EXTREMES))
        self.assertEqual({u.vdd for u in ends}, {1.2})
        for u in full:
            self.assertEqual(u.group, "full")
        nocap = [u for u in units if u.variant == "nocap"]
        self.assertEqual(len(nocap), len(run.CORNERS) * len(run.TEMPS))
        self.assertTrue(all(u.vdd == 1.2 and u.kc == 1.0 for u in nocap))
        # The k_C ends always have a k_C = 1.000 unit to compare against.
        for u in ends:
            self.assertIn(run.unit("full", u.corner, u.temp, u.vdd), units)

    def test_deck_wires_this_pdk_and_the_import(self):
        for u in (run.unit("full", "tt", 27, 1.2), run.unit("full", "wcs", -40, 1.08, 1.206),
                  run.unit("nocap", "ff", 125, 1.2)):
            with self.subTest(uid=u.uid):
                text = run.deck(u)
                corner = run.resolve_corners([u.corner])[0]
                pdk = json.loads((SIM_DIR / "pdk.json").read_text())
                root = f"$PDK_ROOT/{pdk['default_variant']}"
                cards = [ln.strip() for ln in text.splitlines()
                         if ln.strip().startswith((".lib ", "pre_osdi "))]
                self.assertEqual(cards, [
                    f".lib {root}/{pdk['family_libs'][family]} {section}"
                    for family, section in zip(run.FAMILIES, corner.sections)
                ] + [f"pre_osdi {root}/{module}" for module in pdk["osdi"]])
                self.assertNotIn(".ic ", text)
                self.assertNotIn(".nodeset", text)
                self.assertTrue(text.startswith(f"* por_reset {u.uid}\n"))
                marker = next(ln for ln in text.splitlines() if ln.startswith("echo reset_path_complete "))
                fingerprint = hashlib.sha256("\n".join(text.splitlines()[:text.splitlines().index(marker)]).encode()).hexdigest()
                self.assertEqual(marker, f"echo reset_path_complete {fingerprint}")
                for line in port.dut_lines(u.variant, u.kc):
                    self.assertIn(line, text)
                self.assertEqual("cap_cmomf w=" in text, u.variant != "nocap")   # the OSDI module loads either way
                self.assertEqual("cap_cmim" in text, False)
                self.assertIn(f"k_C {u.kc:g}", text)

    def test_request_names_the_committed_variant(self):
        variant = json.loads((SIM_DIR / "pdk.json").read_text())["default_variant"]
        with tempfile.TemporaryDirectory() as tmp:
            request = run.write_campaign(Path(tmp), [run.unit("full", "tt", 27, 1.2)])
            self.assertEqual(json.loads(request.read_text())["models"], {"pdk": variant})

    def test_request_states_a_whole_job_bound_inside_the_fleet_ceiling(self):
        # Without it klt bounds the job by the serial sum of the deck timeouts
        # and the fleet refuses the submit before it starts.
        with tempfile.TemporaryDirectory() as tmp:
            request = run.write_campaign(Path(tmp), [run.unit("full", "tt", 27, 1.2)])
            bound = json.loads(request.read_text())["batch"]["job_timeout_s"]
        self.assertEqual(bound, run.JOB_TIMEOUT_S)
        self.assertLessEqual(bound, run.FLEET_JOB_CEILING_S)
        waves = run.batch_unit_limit() // run.WORKERS
        self.assertGreaterEqual(bound, run.JOB_OVERHEAD_S + waves * run.UNIT_TIMEOUT_S)

    def test_capacitor_scale_reaches_the_deck(self):
        for kc in run.KC_ENDS:
            text = run.deck(run.unit("full", "res_bcs", 27, 1.2, kc))
            cf = re.search(r"XCF flt vss cap_cmomf w=([0-9.]+)u l=48.63u", text)
            c2 = re.search(r"XC2 vdd c2 cap_cmomf w=([0-9.]+)u l=38.92u", text)
            self.assertAlmostEqual(float(cf[1]) / 48.63, kc, places=4)
            self.assertAlmostEqual(float(c2[1]) / 38.92, kc, places=4)

    def test_deck_is_reproducible(self):
        u = run.unit("full", "tt", 27, 1.2)
        self.assertEqual(run.deck(u), run.deck(u))
        self.assertNotEqual(run.deck(u), run.deck(run.unit("full", "tt", 27, 1.2, 0.794)))


class ScorerTests(unittest.TestCase):
    """Measurements of a 1.20 V unit, built from the bench's own schedule."""

    def setUp(self):
        w = run.dips_wave(1.2)
        m = w.marks
        edge = run.EDGE_S / 0.8
        # Overdrive entry on each falling edge, for a falling decision at 0.89 V.
        vod = 0.89 - run.OVERDRIVE_V
        self.entry = {tag: m[fall][0] + (1.2 - vod) / (1.2 - bottom) * edge
                      for tag, fall, bottom in (("4b60", "fall2", 0.6), ("4bod", "fall3", vod), ("4c", "fall4", 0.4))}
        self.v = {
            "vrise_lo": 0.98, "vrise_hi": 0.985, "vrise": 0.9825, "vrise_lo_pin": 0.001, "vrise_hi_pin": 1.1,
            "m_vfall": 0.89, "m_vpin": 0.88, "m_cmp_cycle": 1, "m_pin_cycle": 1,
            "m_cmp_edges": 2, "m_pin_edges": 2, "m_idd": 6.3e-6,
            "m_4a_start": 0.6, "m_4a_margin": 0.29, "m_4a_min": 0.89, "m_4a_cmp": 1.1,
            "m_4a_flt": 0.43, "m_dip1_step": 1e-8, "m_dip2_step": 1e-8, "m_dip3_step": 1e-8,
            "m_4c_hold_step": 1e-8, "m_rel4_step": 1e-8, "m_4c_max": 0.0,
            "m_cold1_max": 0.001, "m_cold2_max": 0.001, "m_cold1_hold_step": 1e-8, "m_cold2_hold_step": 1e-8,
        }
        for tag, rel in (("4b60", "rel2"), ("4bod", "rel3"), ("4c", "rel4")):
            self.v[f"m_{tag}_start"] = 0.6
            self.v[f"m_{tag}_lo"] = 0.01
            self.v[f"m_{tag}_vdd"] = {"4b60": 0.6, "4bod": vod, "4c": 0.4}[tag]
            self.v[f"m_{tag}_t"] = self.entry[tag] + 2.0e-6
            self.v[f"m_{rel}_start"] = 0.01

    def test_a_clean_unit_is_within_on_the_faults(self):
        for tag in ("4b60", "4bod", "4c"):
            self.assertAlmostEqual(record.entry_time(self.v, 1.2, tag), self.entry[tag])
            self.assertIs(record.fault_score(self.v, 1.2, tag), True, tag)
        self.assertIs(record.step_score(self.v), True)
        self.assertIs(record.immunity_score(self.v), True)

    def test_a_late_assertion_is_outside_not_unscored(self):
        for tag in ("4b60", "4bod", "4c"):
            late = dict(self.v)
            late[f"m_{tag}_t"] = self.entry[tag] + 3.5e-6
            self.assertIs(record.fault_score(late, 1.2, tag), False, tag)
            missing = dict(self.v)
            del missing[f"m_{tag}_t"]
            self.assertIsNone(record.fault_score(missing, 1.2, tag), tag)

    def test_a_bottom_above_the_overdrive_level_has_no_clock(self):
        # The sibling's six unscored trip - 50 mV faults: the deck floors the
        # bottom to the microvolt and the measured trip sits below it.
        v = dict(self.v, m_vfall=0.89, m_4bod_vdd=0.84 + 20e-9)
        self.assertIsNone(record.entry_time(v, 1.2, "4bod"))
        self.assertIsNone(record.fault_score(v, 1.2, "4bod"))

    def test_a_released_then_asserted_control_counts(self):
        released = dict(self.v, m_4a_start=0.6, m_4a_margin=-0.6)
        self.assertIs(record.control_score(released), True)
        self.assertIsNone(record.control_score(dict(released, m_dip1_step=2e-6)))
        self.assertIsNone(record.control_score(dict(released, m_4a_start=-0.5)))
        self.assertIsNone(record.control_score(dict(released, m_4a_start=-1)))
        self.assertIs(record.control_score(dict(released, m_4a_margin=0.3)), False)

    def test_record_renders_every_point_with_a_verdict(self):
        good = run.unit("full", "tt", 27, 1.2)
        nocap = run.unit("nocap", "tt", 27, 1.2)
        low = run.unit("full", "res_bcs", 27, 1.2, 0.794)
        results = {u: {} for u in run.units()}
        results[good] = self.v
        results[nocap] = dict(self.v, m_4a_start=0.6, m_4a_margin=-0.6)
        results[low] = dict(self.v, m_4a_margin=0.31, m_4a_flt=0.45)
        results[run.unit("full", "res_bcs", 27, 1.2)] = dict(self.v, m_4a_margin=0.29, m_4a_flt=0.43)
        text = record.markdown(results, {}, {"full": "batch", "nocap": "batch"}, "test-record",
                               subset_reason="three units of a test grid", netlist_sha="0" * 64)
        self.assertIn("PARTIAL RECORD: 4 of 132", text)
        self.assertIn("| T6, 3 µs fault at 0.60 V | 1 | 0 | 0 | 23 |", text)   # k_C ends: 24 units, 1 run
        self.assertIn("| T6, 3 µs fault at 0.60 V | 2 | 0 | 0 | 79 |", text)   # k_C = 1.000: 81 units, 2 run
        # The provenance names every changed line, each under its own device group.
        self.assertIn("with only `XRTP`, `XRB`, `XRB2`, `XCF`, `XC2` changed", text)
        capacitors, divider = text.split("- Capacitors: ")[1].split("- Supply divider: 3 `rppd` resistors")
        for name in port.CAPACITOR_LINES:
            self.assertIn(f"  - `{name}`: ", capacitors)
        self.assertNotIn("XR", capacitors)
        self.assertIn("Total MoM area 3880 µm² against 3321 µm² of MIM, +16.8%", capacitors)
        for name in port.DIVIDER_LINES:
            self.assertIn(f"  - `{name}`: ", divider)
        self.assertIn("1 of 1 verified controls released and then asserted", text)
        self.assertIn("| nocap_tt_27_120 | 0.600 | -0.600 | 0.8900 | 10.00 | fails as required |", text)
        self.assertIn("1 of 1 compared units moved", text)
        self.assertIn("| res_bcs, 27, 1.2 | 0.794 | 2.417 / 1.548 | 0.310 (0.290) |", text)   # C at 0.794 beside 1.000
        # The step grid at 27 °C (middle column); bold is a 3 µs step met, and
        # the k_C end unit is not in the k_C = 1.000 grid.
        self.assertIn("| `res_bcs` | — / — / — | — / **2.000** / — | — / — / — |", text)
        self.assertIn("| `tt` | — / — / — | — / **2.000** / — | — / — / — |", text)
        self.assertIn("| `res_bcs` | — / — / — | — / 2.000 / — | — / — / — |", text)   # 0.60 V fault table, not bold
        # A late step is outside and must not carry the bold that marks a step met.
        late = run.unit("full", "wcs", -40, 1.08)
        results[late] = dict(self.v, m_4c_t=self.entry["4c"] + 30e-6, m_4c_lo=0.0)
        text = record.markdown(results, {}, {}, "t", subset_reason="t", netlist_sha="0" * 64)
        step = text.split("### 0.4 V step", 1)[1].split("### ", 1)[0]
        self.assertIn("| `wcs` | 40.012 / — / — |", step)            # late: not bold, not within
        self.assertIn("| `tt` | — / — / — | — / **2.000** / — |", step)   # 2 µs and held: bold
        self.assertIn("| T6, step to 0.4 V: valid low within 3 µs and held (T7) | 2 | 1 | 0 | 78 |", text)
        # A step that asserts in time but does not hold is outside too.
        unheld = dict(self.v, m_4c_max=0.3)
        self.assertIs(record.step_timing_score(unheld, 1.2), False)
        self.assertIs(record.step_timing_score(dict(self.v, m_4c_t=self.entry["4c"] + 2e-6), 1.2), True)
        fault = text.split("### 0.60 V fault", 1)[1].split("### ", 1)[0]
        self.assertIn("| `wcs` | **12.013** / — / — |", fault)   # the same cell is a fault that never met its deadline
        self.assertNotIn("no k_C = 1.000 run", text)
        self.assertIn("- DUT `design/por_reset.spice`, SHA-256 `" + "0" * 64 + "`", text)
        verified = sorted(u.uid for u, values in results.items() if values)
        self.assertIn(f"<!-- reset-path-verified-units: {json.dumps(verified)} -->", text)
        self.assertIn("Revision" not in text and "54 / 68 / 82 aF/µm²", text)
        self.assertNotIn("nohys", text)

    def test_write_record_refuses_the_wrong_worker_pdk(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "campaign"
            directory = out / "full"
            directory.mkdir(parents=True)
            (directory / "report.json").write_text(json.dumps(
                {"backend": "batch", "units": [], "environment": {"remote": {
                    "job_id": "j", "worker_environment": {"pdk": {"stamp_text": "store:deadbeef"}}}}}))
            with mock.patch.object(record, "HERE", Path(tmp) / "rp"):
                with self.assertRaises(SystemExit) as caught:
                    record.write_record(out, "x", "--subset-reason t")
            self.assertIn("deadbeef", str(caught.exception))

    def test_each_batch_slice_requires_a_stamp_but_local_probes_can_omit_it(self):
        pin = json.loads((SIM_DIR / "pdk.json").read_text())["source"]["commit"]
        environment = {"remote": {"worker_environment": {"pdk": {"stamp_text": f"store:{pin}"}}}}
        failed = {"id": run.unit("full", "tt", 27, 1.2).uid, "status": "error"}
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "campaign"
            for name, backend, env in (("00", "batch", {}), ("01", "batch", environment),
                                       ("02", "local-parallel", {})):
                directory = out / "full" / name
                directory.mkdir(parents=True)
                (directory / "request.json").write_text("{}")
                report = {"backend": backend, "environment": env, "units": [failed]}
                (directory / "report.json").write_text(json.dumps(report))

            destination = Path(tmp) / "reset-path"
            with mock.patch.object(record, "HERE", destination):
                with self.assertRaisesRegex(SystemExit, r"full/00.*worker PDK stamp"):
                    record.write_record(out, "test", "test slices")
                self.assertFalse((destination / "records").exists())

                report_path = out / "full" / "00" / "report.json"
                report = json.loads(report_path.read_text())
                report["environment"] = environment
                report_path.write_text(json.dumps(report))
                record.write_record(out, "test", "test slices")
                self.assertTrue((destination / "records" / "test.md").is_file())


class CampaignSummaryTests(unittest.TestCase):
    def test_note_reports_100us_paused_startup_at_nominal_and_scale_ends(self):
        campaign = RESET_PATH / "records" / "20261229-045104-a2fad36.md"
        note = SIM_DIR.parent / "design" / "por_reset-note.md"

        def startup_counts(path):
            counts = []
            for line in path.read_text().splitlines():
                cells = [cell.strip() for cell in line.strip("|").split("|")]
                if cells[0] == "T8, 100 µs paused startup":
                    counts.append(cells[1:4])  # Within, Outside, Unscored
            return counts

        expected = startup_counts(campaign)
        self.assertEqual(len(expected), 2)
        self.assertEqual(startup_counts(note), expected)


if __name__ == "__main__":
    unittest.main()
