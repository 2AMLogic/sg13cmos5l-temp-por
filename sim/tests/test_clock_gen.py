"""The clock port and waveform grader must fail closed without an installed PDK."""
import gzip
import hashlib
import json
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from pathlib import Path
import unittest
from unittest import mock

import testutil

HERE = testutil.SIM_DIR / "clock-gen"
campaign, check_import, grade, record = testutil.load_bench(
    "clock-gen", "campaign", "check_import", "grade", "record")
CIRCUIT, LOAD, Point, points = campaign.CIRCUIT, campaign.LOAD, campaign.Point, campaign.points
collect, exit_status, grade_run = record.collect, record.exit_status, record.grade_run
not_run, worker_stamps = record.not_run, record.worker_stamps


class ClockPort(unittest.TestCase):
    def test_pin_and_load(self):
        port = CIRCUIT.read_bytes().decode()
        original = check_import.original(port)
        self.assertEqual(original.count(" cap_cmim "), 13)
        self.assertEqual(hashlib.sha256(LOAD.read_bytes()).hexdigest(),
                         "6052414890cdcd9ba3933ee623b3eca6713c91c0a4aab2a8946cf0e784ae85d8")
        for edit in [port.replace("w=0.18u", "w=0.15u"),
                     port.replace("XRC2 ro3", "XRC2 ro4"), port[:-1]]:
            with self.assertRaises(ValueError):
                check_import.original(edit)

    def test_recorded_normal_and_swapped_traces(self):
        folder = HERE / "records/20261229-loaded"
        rows = json.loads((folder / "record.json").read_text())["points"]
        for name in ("nominal", "swapped"):
            row = rows[name]
            raw = gzip.decompress((folder / f"{name}.raw.gz").read_bytes())
            self.assertEqual(hashlib.sha256(raw).hexdigest(), row["raw_sha256"])
            verdict = grade.grade(Point(**row["point"]), grade.read_raw(raw))
            self.assertEqual(verdict["status"], "pass" if name == "nominal" else "fail")
            if name == "swapped":
                self.assertIn("wrong phase order", verdict["reason"])

    def test_counter9um_record_covers_the_matrix_and_replays(self):
        folder = HERE / "records/20261231-counter9um"
        record = json.loads((folder / "record.json").read_text())
        rows = record["points"]
        self.assertEqual(set(rows), {name for name, _ in points("corners")})
        self.assertEqual({row["status"] for row in rows.values()}, {"pass"})
        self.assertEqual(record["environment"]["circuit_sha256"],
                         hashlib.sha256(CIRCUIT.read_bytes()).hexdigest())
        for path in folder.glob("*.raw.gz"):
            name = path.name.removesuffix(".raw.gz")
            source = {"cold_fast": "startup", "nominal": "control",
                      "swapped": "control"}.get(name)
            row = (json.loads((folder / f"{source}.json").read_text())["points"]
                   if source else rows)[name]
            raw = gzip.decompress(path.read_bytes())
            self.assertEqual(hashlib.sha256(raw).hexdigest(), row["raw_sha256"], name)
            verdict = grade.grade(Point(**row["point"]), grade.read_raw(raw))
            self.assertEqual(verdict["status"], row["status"], name)

    def test_corner_record_extremes_replay(self):
        folder = HERE / "records/20261229-corners"
        record = json.loads((folder / "record.json").read_text())
        status = [row["status"] for row in record["points"].values()]
        self.assertEqual((status.count("pass"), status.count("not scored"),
                          record["not_run"]["points"]), (80, 1, 108))
        waveforms = sorted(folder.glob("*.raw.gz"))
        self.assertEqual(len(waveforms), 2)
        for path in waveforms:
            row = record["points"][path.name.removesuffix(".raw.gz")]
            raw = gzip.decompress(path.read_bytes())
            self.assertEqual(hashlib.sha256(raw).hexdigest(), row["raw_sha256"])
            self.assertEqual(grade.grade(Point(**row["point"]), grade.read_raw(raw))["status"], "pass")

    def test_matrix_record_replays_a_pass_and_the_ff_hot_failure(self):
        root = campaign.HERE / "records/20261229-matrix"
        rows = json.loads((root / "record.json").read_text())["points"]
        for name, status in (("tt_27c_1p20v_k1p000", "pass"),
                             ("ff_125c_1p08v_k1p000", "fail")):
            row = rows[name]
            raw = gzip.decompress((root / f"{name}.raw.gz").read_bytes())
            self.assertEqual(hashlib.sha256(raw).hexdigest(), row["raw_sha256"])
            self.assertEqual(grade.grade(Point(**row["point"]), grade.read_raw(raw))["status"],
                             status)

    def test_corner_grid(self):
        grid = dict(points("corners"))
        self.assertEqual(len(grid), 189)
        self.assertEqual({p.scale for p in grid.values()}, {0.794, 1., 1.206})


class ClockSolverVariants(unittest.TestCase):
    PDK = SimpleNamespace(variant="v", osdi_rel=[],
                          family_libs_rel={f: f"{f}.lib" for f in campaign.FAMILIES})

    def test_solver_variants_change_only_the_options_line(self):
        for name, point in points("slow-long"):
            self.assertEqual((point.corner, point.temp, point.volts, point.scale, point.ramp_s),
                             ("tt", -40, 1.08, 1.0, 0.1), name)
            plain = campaign.deck(Point(**{**campaign.asdict(point), "options": ""}),
                                  self.PDK, "circuit", "load").splitlines()
            changed = campaign.deck(point, self.PDK, "circuit", "load").splitlines()
            differing = [(a, b) for a, b in zip(plain, changed) if a != b]
            self.assertEqual(len(plain), len(changed))
            self.assertEqual(differing, [(f".options {campaign.SOLVER}",
                                          f".options {campaign.SOLVER} {point.options}")])

    def test_slow_long_batch_stays_inside_the_job_ceiling(self):
        for name, point in points("slow-long"):
            self.assertLess(campaign.deck_timeout("slow-long", point, "batch"), 3500, name)

    def test_each_slow_variant_has_a_matching_fast_ramp(self):
        slow = [(p.options, p.step_s) for _, p in points("slow-long")]
        fast = [p for _, p in points("fast-match")]
        self.assertEqual([(p.options, p.step_s) for p in fast], slow)
        self.assertEqual({p.ramp_s for p in fast}, {10e-6})

    def test_each_group_submits_distinct_decks(self):
        for group in ("slow-long", "fast-match"):
            decks = [campaign.deck(p, self.PDK, "circuit", "load") for _, p in points(group)]
            self.assertEqual((len(decks), len(set(decks))), (4, 4), group)


class ClockGrader(unittest.TestCase):
    def setUp(self):
        self.point = Point(step_s=10e-9)
        # 100 us of an ideal 200 kHz chop (400 kHz osc), at full rail.
        # Phase transitions have 40 ns of dead time around each chop rise.
        t = [self.point.start + k * 10e-9 for k in range(10001)]
        v = self.point.volts
        self.y = {"time": t, "v(vdd)": [v]*len(t), "i(vld)": [0.2e-6]*len(t),
                  "i(vdd)": [-1.2e-6]*len(t),
                  "v(chop)": [v * (k % 500 < 250) for k in range(len(t))],
                  "v(xdut.osc)": [v * ((k+50) % 250 < 125) for k in range(len(t))]}
        for n, name in enumerate(grade.PHASES):
            self.y[name] = [v * (k//500 % 3 == n and 2 <= k % 500 < 498)
                            for k in range(len(t))]

    def test_counts_order_and_direct_supply_current(self):
        got = grade.grade(self.point, self.y)
        self.assertEqual(got["status"], "pass", got)
        self.assertAlmostEqual(got["chop_kHz"], 200)
        self.assertAlmostEqual(got["osc_kHz"], 400)
        self.assertAlmostEqual(got["min_gap_ns"], 40)
        self.assertAlmostEqual(got["generator_mean_uA"], 1)
        self.assertAlmostEqual(got["supply_mean_uA"], 1.2)

    def test_stopped_clock_and_reversed_rotation_fail(self):
        y = self.y.copy()
        y["v(chop)"] = [0.0]*len(y["time"])
        self.assertEqual(grade.grade(self.point, y)["status"], "fail")
        y = self.y.copy()
        y["v(p2)"], y["v(p3)"] = y["v(p3)"], y["v(p2)"]
        self.assertIn("wrong phase order", grade.grade(self.point, y)["reason"])

    def test_measured_overlap_fails(self):
        for n, name in enumerate(grade.PHASES):
            self.y[name] = [self.point.volts * ((k - 500*n) % 1500 < 510)
                            for k in range(len(self.y["time"]))]
        result = grade.grade(self.point, self.y)
        self.assertEqual(result["nonoverlap"], "overlap")
        self.assertEqual(result["status"], "fail")
        self.assertAlmostEqual(result["worst_overlap_ns"], 100)

    def test_unresolved_handover_is_not_a_pass(self):
        for n, name in enumerate(grade.PHASES):
            self.y[name] = [self.point.volts * (k//500 % 3 == n)
                            for k in range(len(self.y["time"]))]
        result = grade.grade(self.point, self.y)
        self.assertEqual(result["nonoverlap"], "unresolved")
        self.assertEqual(result["status"], "not scored")

    def test_abort_cannot_satisfy_negative_control(self):
        with TemporaryDirectory() as d:
            err = Path(d) / "stderr"
            err.write_text("tran: Timestep too small at time 0.024")
            got = grade_run(self.point, Path(d) / "clock.raw", Path(d) / "stdout",
                            err, exit_code=0, timed_out=False, expected_sha256=None)
            self.assertEqual(got["status"], "not scored")

    def test_provenance_is_per_unit(self):
        job = {"worker_environment": {"pdk": {"stamp_text": "store:abc"}}}
        report = {"units": [{"id": "a"}, {"id": "b", "resumed": True}],
                  "environment": {"remote": job}}
        self.assertEqual(worker_stamps(report), {"a": "store:abc"})
        report["environment"] = {"remote": {"shards": [{"unit_ids": ["a"], "remote": job}]}}
        self.assertEqual(worker_stamps(report), {"a": "store:abc"})
        report["environment"]["remote"]["shards"].append(
            {"unit_ids": ["b"], "remote": {"error": "no capacity"}})
        self.assertEqual(worker_stamps(report), {"a": "store:abc", "b": None})

    def test_a_deck_that_never_ran_says_why(self):
        unit = {"exit_code": None, "status": "error",
                "diagnostics": [{"severity": "error", "code": "batch_no_capacity"}]}
        self.assertEqual(not_run(unit), "deck did not run: batch_no_capacity")
        self.assertIsNone(not_run({"exit_code": 0}))

    def test_negative_control_gate(self):
        row = {"point": {"swap": True}, "status": "fail", "reason": "wrong phase order p1 -> p3"}
        self.assertEqual(exit_status([row]), 0)
        self.assertEqual(exit_status([{**row, "status": "not scored"}]), 2)
        self.assertEqual(exit_status([{**row, "status": "pass"}]), 1)
        self.assertEqual(exit_status([{**row, "reason": "supply did not hold its rail"}]), 1)

    def hold_high(self, name, start, samples):
        self.y[name][start:start+samples] = [self.point.volts] * samples

    def test_overlap_at_the_last_handover_fails(self):
        # Last handover is at sample 9500; hold the outgoing phase 100 ns longer.
        self.hold_high("v(p1)", 9498, 12)
        got = grade.grade(self.point, self.y)
        self.assertEqual((got["status"], got["nonoverlap"]), ("fail", "overlap"), got)
        self.assertGreater(got["worst_overlap_ns"], 70)

    def test_overlap_at_the_first_handover_fails(self):
        self.hold_high("v(p1)", 498, 12)
        got = grade.grade(self.point, self.y)
        self.assertEqual((got["status"], got["nonoverlap"]), ("fail", "overlap"), got)

    def test_overlap_away_from_any_handover_fails(self):
        self.hold_high("v(p3)", 9800, 10)
        got = grade.grade(self.point, self.y)
        self.assertEqual((got["status"], got["nonoverlap"]), ("fail", "overlap"), got)

    def test_first_and_last_handovers_are_in_the_gap_statistics(self):
        baseline = grade.grade(self.point, self.y)
        self.assertEqual(baseline["handovers"], 19)   # chop rises at 500 ... 9500
        for start in (500, 9500):   # delay the incoming phase by 60 ns
            y = {name: list(values) for name, values in self.y.items()}
            name = grade.PHASES[start // 500 % 3]
            y[name][start+2:start+8] = [0.0] * 6
            got = grade.grade(self.point, y)
            self.assertEqual(got["status"], "pass", got)
            self.assertAlmostEqual(got["max_gap_ns"], 100)

    def test_missing_last_handover_fails(self):
        for name in grade.PHASES:
            self.y[name][9498:] = [0.0] * (len(self.y["time"]) - 9498)
        self.assertEqual(grade.grade(self.point, self.y)["status"], "fail")

    def test_handover_without_its_chop_pulse_fails(self):
        # Trim the window so that losing an outer pulse is not a stopped clock.
        window = SimpleNamespace(start=self.y["time"][300], stop=self.y["time"][9700],
                                 step_s=10e-9, volts=self.point.volts)
        whole = {name: values[300:9701] for name, values in self.y.items()}
        self.assertEqual(grade.grade(window, whole)["status"], "pass")
        for pulse in (200, 9200):   # first and last chop rise; phases still hand over
            y = {**whole, "v(chop)": list(whole["v(chop)"])}
            y["v(chop)"][pulse:pulse+250] = [0.0] * len(y["v(chop)"][pulse:pulse+250])
            got = grade.grade(window, y)
            self.assertEqual((got["status"], got.get("reason")),
                             ("fail", "phase handover without an observed chop edge"), got)

    def test_missing_outer_chop_pulses_with_coarse_step_limits(self):
        # Keep the actual 10 ns samples. Both outer rises are 55 ns from a boundary.
        whole = {name: values[494:9506] for name, values in self.y.items()}
        t = whole["time"]
        for step in (100e-9, 1e-6):
            window = SimpleNamespace(start=t[0], stop=t[-1], step_s=step, volts=self.point.volts)
            self.assertEqual(grade.grade(window, whole)["status"], "pass")
            for pulse in (6, 9006):
                with self.subTest(step=step, pulse=pulse):
                    chop = list(whole["v(chop)"])
                    chop[pulse:pulse+250] = [0.0] * len(chop[pulse:pulse+250])
                    got = grade.grade(window, {**whole, "v(chop)": chop})
                    self.assertEqual((got["status"], got.get("reason")),
                                     ("fail", "phase handover without an observed chop edge"), got)

    def test_handover_driven_from_before_the_window_passes(self):
        # Shift the phases 40 samples late, then start the window between the
        # first chop rise and the handover that it drives.
        for name in grade.PHASES:
            self.y[name] = [self.y[name][0]]*40 + self.y[name][:-40]
        y = {name: values[520:] for name, values in self.y.items()}
        t = y["time"]
        window = SimpleNamespace(start=t[0], stop=t[-1], step_s=10e-9, volts=self.point.volts)
        got = grade.grade(window, y)
        self.assertEqual(got["status"], "pass", got)

    def test_incomplete_and_nonfinite_are_unscored(self):
        for y in [{n: v[:-1] for n, v in self.y.items()},
                  {**self.y, "i(vdd)": [float("nan")]*len(self.y["time"])}]:
            self.assertEqual(grade.grade(self.point, y)["status"], "not scored")


class Collector(unittest.TestCase):
    """collect() against a campaign laid out as KLT returns it."""
    PIN = json.loads((HERE.parent / "pdk.json").read_text())["source"]["commit"]

    def campaign(self, directory, names=("nominal",), backend="local-parallel"):
        row = json.loads((HERE / "records/20261229-loaded/record.json").read_text())
        data = gzip.decompress((HERE / "records/20261229-loaded/nominal.raw.gz").read_bytes())
        sha = hashlib.sha256(data).hexdigest()
        (directory / "decks").mkdir()
        units = []
        for name in names:
            (directory / "decks" / f"{name}.spice").write_text(name)
            deck = hashlib.sha256(name.encode()).hexdigest()
            out = directory / "out" / name
            out.mkdir(parents=True)
            (out / "clock.raw").write_bytes(data)
            (out / "stdout.bin").write_bytes(b"")
            (out / "stderr.bin").write_bytes(b"")
            (out / "unit.json").write_text(json.dumps(
                {"key": {"deck_sha256": deck}, "output_sha256": {"clock.raw": sha},
                 "result": {"id": name}}))
            units.append({"id": name, "deck_sha256": deck, "exit_code": 0, "timed_out": False,
                          "status": "pass", "duration_s": 1.0})
        point = row["points"]["nominal"]["point"]
        files = {"points.json": {name: point for name in names},
                 "toolchain.json": {"backend": backend, "submitter_pdk": self.PIN},
                 "report.json": {"backend": backend, "units": units, "environment": {}}}
        for name, content in files.items():
            (directory / name).write_text(json.dumps(content))
        return files["report.json"]

    def test_waveform_must_match_the_completion_record(self):
        with TemporaryDirectory() as d:
            d = Path(d)
            self.campaign(d)
            self.assertEqual(collect(d)["points"]["nominal"]["status"], "pass")
            done = d / "out/nominal/unit.json"
            good = done.read_text()
            for bad in [None, good.replace('"clock.raw": "', '"clock.raw": "0'),
                        good.replace('"id": "nominal"', '"id": "other"'),
                        good.replace('"deck_sha256": "', '"deck_sha256": "0')]:
                done.unlink(missing_ok=True)
                if bad:
                    done.write_text(bad)
                got = collect(d)["points"]["nominal"]
                self.assertEqual(got["status"], "not scored", got)

    def test_resumed_unit_without_provenance_is_not_scored(self):
        job = {"worker_environment": {"pdk": {"stamp_text": f"store:{self.PIN}"}}}
        with TemporaryDirectory() as d:
            d = Path(d)
            report = self.campaign(d, ("nominal", "second"), "batch")
            report["units"][1]["resumed"] = True
            report["environment"] = {"remote": {"shards": [{"unit_ids": ["nominal"],
                                                            "remote": job}]}}
            (d / "report.json").write_text(json.dumps(report))
            rows = collect(d)["points"]
            self.assertEqual(rows["nominal"]["status"], "pass", rows)
            self.assertEqual(rows["second"]["status"], "not scored")
            self.assertEqual(exit_status(rows.values()), 2)

    def test_total_capacity_refusal_is_recorded(self):
        with TemporaryDirectory() as d:
            d = Path(d)
            report = self.campaign(d, backend="batch")
            report["units"][0].update(exit_code=None, status="error", diagnostics=[
                {"severity": "error", "code": "batch_no_capacity"}])
            report["environment"] = {"remote": {"shards": [
                {"unit_ids": ["nominal"], "remote": {"error": "no capacity"}}]}}
            (d / "report.json").write_text(json.dumps(report))
            rows = collect(d)["points"]
            self.assertEqual(rows["nominal"]["reason"], "deck did not run: batch_no_capacity")
            self.assertEqual(exit_status(rows.values()), 2)

    def test_report_backend_must_match_the_campaign(self):
        job = {"worker_environment": {"pdk": {"stamp_text": "store:elsewhere"}}}
        with TemporaryDirectory() as d:
            d = Path(d)
            report = self.campaign(d)
            report.update(backend="batch", environment={"remote": job})
            (d / "report.json").write_text(json.dumps(report))
            rows = collect(d)["points"]
            self.assertEqual(rows["nominal"]["reason"],
                             "report backend batch differs from campaign backend local-parallel")
            self.assertEqual(exit_status(rows.values()), 2)

    def test_recorded_digests_are_of_the_bytes_read(self):
        with TemporaryDirectory() as d:
            d = Path(d)
            self.campaign(d)
            raw, report = d / "out/nominal/clock.raw", d / "report.json"
            graded, parsed = raw.read_bytes(), report.read_bytes()

            def replace_both(point, y):   # a rerun lands while grading
                raw.write_bytes(b"replaced")
                report.write_bytes(b"replaced")
                return {"status": "pass"}

            with mock.patch.object(record, "grade", replace_both):
                got = collect(d)
            self.assertEqual(got["points"]["nominal"]["raw_sha256"],
                             hashlib.sha256(graded).hexdigest())
            self.assertEqual(got["report_sha256"], hashlib.sha256(parsed).hexdigest())

    def test_single_job_capacity_refusal_is_recorded(self):
        with TemporaryDirectory() as d:
            d = Path(d)
            self.campaign(d, backend="batch")
            (d / "report.json").write_text(json.dumps({"schema_version": 1, "error": {
                "command": "sim", "message": "refused", "code": "batch_no_capacity"}}))
            rows = collect(d)["points"]
            self.assertEqual(rows["nominal"]["reason"], "deck did not run: batch_no_capacity")
            self.assertEqual(exit_status(rows.values()), 2)


if __name__ == "__main__":
    unittest.main()
