"""The ported ramp and dip graders, on made-up waveforms. No PDK, no ngspice.

The supply is the generator's own PWL sampled in Python and the pin is a
synthetic power-on reset, so each bad case plants exactly one defect and each
is paired with the good waveform that must ``PASS``.
"""

from __future__ import annotations

import dataclasses
import unittest

from testutil import SIM_DIR  # noqa: F401  (puts sim/ on sys.path)

from harness import graders, por_checks, supply

VRISE, VFALL = 1.0, 0.9
LIM = por_checks.load_por_limits()


def sample(stim, coarse: float = 1e-6):
    """``(t, vdd)`` of the PWL: ``coarse`` steps, the window step inside it."""
    times = {t for t, _ in stim.points}
    for (t0, _), (t1, _) in zip(stim.points, stim.points[1:]):
        x = t0
        while x < t1:
            step = coarse
            if stim.window:
                a, b, limit = stim.window
                if a <= x < b:
                    step = limit
                elif x < a:
                    step = min(coarse, max(a - x, limit))
            times.add(x)
            x += step
    if stim.window:
        times.update(stim.window[:2])
    t = []
    for x in sorted(times):
        if not t or x - t[-1] > 1e-12:
            t.append(x)
    vdd, k = [], 0
    for x in t:
        while k < len(stim.points) - 2 and x > stim.points[k + 1][0]:
            k += 1
        (t0, v0), (t1, v1) = stim.points[k], stim.points[k + 1]
        vdd.append(v0 + (v1 - v0) * min(1.0, (x - t0) / (t1 - t0)))
    return t, vdd


def pin(t, vdd, *, t_release=10e-6, deglitch=2e-6, vrise=VRISE, force=()):
    """``rst_n`` of an ideal POR: assert after ``deglitch`` below ``VFALL``,
    release ``t_release`` after the supply reached ``vrise``. ``force`` is
    ``(t0, t1, released)`` overrides."""
    released, below, above, out = False, None, None, []
    for x, v in zip(t, vdd):
        below = (x if below is None else below) if v < VFALL else None
        above = (x if above is None else above) if v >= vrise else None
        if released and (v < 0.4 or (below is not None and x - below >= deglitch)):
            released = False
        elif not released and above is not None and x - above >= t_release:
            released = True
        state = released
        for t0, t1, value in force:
            if t0 <= x < t1:
                state = value
        out.append(v * (1.0 if state else 0.02))
    return out


def grade(stim, t, vdd, rst):
    grades = por_checks.check_supply(t, vdd, rst, vc=stim.vc, vrise=VRISE, vfall=VFALL,
                                     lim=LIM, window=stim.window)
    return {g.grader: g for g in grades}


def fault_dip():
    return supply.dip("4b-od-100us", "fault", 1.2, VFALL - 0.05, 100e-6,
                      return_edge=supply.EDGE_S)


class RampTests(unittest.TestCase):
    def test_good_ramps_pass(self):
        for name in ("W-slow", "W-fast"):
            with self.subTest(name):
                stim = supply.ramp(name, 1.2)
                t, vdd = sample(stim)
                got = grade(stim, t, vdd, pin(t, vdd))
                self.assertEqual(("PASS", "PASS"), (got["P1"].verdict, got["P2"].verdict))

    def test_early_release_fails(self):
        """Released at 0.95 V, below the rising trip, on both ramp extremes."""
        for name in ("W-slow", "W-fast"):
            with self.subTest(name):
                stim = supply.ramp(name, 1.2)
                t, vdd = sample(stim)
                got = grade(stim, t, vdd, pin(t, vdd, vrise=0.95, t_release=0.0))
                self.assertEqual("FAIL", got["P2"].verdict)
                self.assertIn("early_release", got["P2"].codes)

    def test_chatter_fails(self):
        stim = supply.ramp("W-fast", 1.2)
        t, vdd = sample(stim)
        glitch = stim.segments[0].t1 + 500e-6
        got = grade(stim, t, vdd, pin(t, vdd, force=[(glitch, glitch + 5e-6, False)]))
        self.assertEqual("FAIL", got["P2"].verdict)
        self.assertIn("assertion_outside_dip", got["P2"].codes)


class DipTests(unittest.TestCase):
    def test_good_dip_passes(self):
        stim = fault_dip()
        t, vdd = sample(stim)
        got = grade(stim, t, vdd, pin(t, vdd))
        self.assertEqual(["PASS"] * 3, [got[n].verdict for n in ("P1", "P2", "P3")])

    def test_missed_dip_fails(self):
        """The pin stays released through a dip that must reassert it."""
        stim = fault_dip()
        t, vdd = sample(stim)
        got = grade(stim, t, vdd, pin(t, vdd, deglitch=1.0))
        self.assertEqual("FAIL", got["P3"].verdict)
        self.assertIn("missed_assertion", got["P3"].codes)


class MalformedTraceTests(unittest.TestCase):
    """A trace the checks cannot read must never earn a PASS."""

    def setUp(self):
        self.stim = fault_dip()
        self.t, self.vdd = sample(self.stim)
        self.rst = pin(self.t, self.vdd)

    def test_truncated_inside_the_dip_window_is_unresolved(self):
        rst = pin(self.t, self.vdd, deglitch=1.0)
        start, end, _ = self.stim.window
        due = grade(self.stim, self.t, self.vdd, rst)["P3"].measurements["dips"][0]
        cut = next(i for i, x in enumerate(self.t)
                   if x > due["overdrive_entry_s"] + 1e-6)
        self.assertTrue(start < self.t[cut] < end)
        got = grade(self.stim, self.t[:cut], self.vdd[:cut], rst[:cut])
        for name in ("P1", "P2", "P3"):
            self.assertNotEqual("PASS", got[name].verdict, name)
            self.assertIn("dip_window_not_covered", got[name].codes)

    def test_non_finite_sample_is_an_error(self):
        k = next(i for i, v in enumerate(self.vdd) if v >= 0.5)
        for series in range(3):
            for bad in (float("nan"), float("inf")):
                data = [list(self.t), list(self.vdd), list(self.rst)]
                data[series][k] = bad
                got = grade(self.stim, *data)
                self.assertEqual(["ERROR"] * 3, [g.verdict for g in got.values()])

    def test_timestamps_must_increase(self):
        t = list(self.t)
        t[5] = t[4]
        got = grade(self.stim, t, self.vdd, self.rst)
        self.assertEqual(["ERROR"] * 3, [g.verdict for g in got.values()])


class DeadlineClassificationTests(unittest.TestCase):
    def test_rail_collapse_after_the_deadline_does_not_excuse_it(self):
        """The rail holds >= 0.4 V to the 3 us deadline and drops below it
        before the next 10 ns sample: still a fault, and reset was late."""
        t = [i * 10e-9 for i in range(3001)]
        entry = 10e-6
        collapse = entry + LIM.assert_deadline_s - 2e-9

        def rail(x):
            if x < 1e-6:
                return 1.2 * x / 1e-6
            return 1.2 if x < entry else 0.57 if x < collapse else 0.38

        vdd = [rail(x) for x in t]
        rst = [v if 3e-6 <= x < 20e-6 else 0.02 * v for x, v in zip(t, vdd)]
        self.assertGreater(0.38, LIM.valid_low_max_v)
        kinds = [d.kind for d in por_checks.classify_dips(t, vdd, 1.2, VFALL, LIM)]
        self.assertEqual(["fault"], kinds)
        got = {g.grader: g for g in por_checks.check_supply(
            t, vdd, rst, vc=1.2, vrise=VRISE, vfall=VFALL,
            lim=dataclasses.replace(LIM, release_min_s=1e-6))}
        self.assertIn("late_assertion", got["P3"].codes)


class ThresholdAndTemperatureTests(unittest.TestCase):
    def test_threshold_chatter_fails_and_clean_sweep_passes(self):
        lim = graders.load_limits()
        t = [i * 10e-6 for i in range(2001)]
        vdd = [1.2 * min(i, 2000 - i) / 1000 for i in range(2001)]
        good = [v if (v >= 1.0 if i <= 1000 else v > 0.9) else 0.0 for i, v in enumerate(vdd)]
        bad = list(good)
        bad[900] = 0.0
        self.assertEqual("PASS", graders.grade_thresholds(
            graders.waveform(t, vdd=vdd, por_raw=good), lim).verdict)
        got = graders.grade_thresholds(graders.waveform(t, vdd=vdd, por_raw=bad), lim)
        self.assertIn("comparator_chatter", got.codes)

    def test_temperature_error(self):
        lim = graders.load_limits()
        temps = (-40, -15, 10, 25, 55, 85, 110, 125)
        good = [(c, 1e-3 * (c + 273.15)) for c in temps]
        self.assertEqual("PASS", graders.grade_temperature(good, lim).verdict)
        bad = [(c, v + (0.01 if c == 125 else 0.0)) for c, v in good]
        self.assertEqual("FAIL", graders.grade_temperature(bad, lim).verdict)


class LimitsAreProposedTests(unittest.TestCase):
    def test_both_limit_files_say_so(self):
        for rel in ("limits.json", "por-supply/limits.json"):
            with self.subTest(rel):
                text = (SIM_DIR / rel).read_text()
                self.assertIn("PROPOSED", text)
                self.assertIn("NOT RATIFIED", text)


if __name__ == "__main__":
    unittest.main()
