"""Grade one loaded campaign (loaded.py) into an append-only record (issue #25).

Writes records/<ID>.md plus records/<ID>/{<variant>-report.json,stdout.json}.gz
and refuses to overwrite either. Pin, trip and release scoring is record.py's,
unchanged; this file adds DR-0003's readiness checks R1 to R5, the comparator
decision beside the pin, and the `bypass` control. Every verdict is within,
outside or unscored against a **proposed** row; a unit without a verified
transcript is listed and never counted.
"""

from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path

import loaded
import record as base
import run
from harness.measurements import read_measurements as parse

HERE = Path(__file__).resolve().parent
R1_V, R2_V = 0.86, 0.955            # DR-0003: not ready below, ready from
BAND = 0.02                         # A's own band, of the same transient's settled value
RISE_MIN = base.RISE_MIN            # section 2.5: no startup release below 0.92 V
NEVER = 9.0                         # loaded.extremes prints 10 for "never"
#: No proposed row lets the comparator read good or the pin stay released below
#: this supply: the lowest T3 rising trip less the widest T4 hysteresis (0.77 V).
GOOD_FLOOR = base.RISE_MIN - base.HYS_MAX
LABEL = base.LABEL
#: (tag, label, bench) of every release edge scored against T8.
RELEASES = (("ramp", "W-slow start", "trips"), ("fast", "W-fast start", "fast"),
            ("rel2", "return from 0.60 V, 3 µs", "dips"),
            ("rel3", "return from V_fall − 50 mV", "dips"),
            ("rel4", "12 V/s return from 0.4 V", "dips"))
#: Half-rail transitions a clean unit shows from 0.4 V on: (key, expected, what).
EDGES = (("m_pin_edges", 2, "W-slow round trip, pin"), ("m_cmp_edges", 2, "W-slow, comparator"),
         ("m_rdy_edges", 2, "W-slow, ready"), ("m_fast_pin_edges", 1, "W-fast, pin"),
         ("m_fast_cmp_edges", 1, "W-fast, comparator"), ("m_fast_rdy_edges", 1, "W-fast, ready"),
         ("m_dip_pin_edges", 7, "dips, pin"), ("m_dip_cmp_edges", 7, "dips, comparator"))


def shard_facts(report: dict) -> list[dict]:
    """One entry per fleet job of a request that klt split (`--max-units-per-job`).
    Such a report carries the worker PDK stamp per shard, not once at the top."""
    shards = ((report.get("environment") or {}).get("remote") or {}).get("shards") or []
    out = []
    for shard in shards:
        remote = shard.get("remote") or {}
        out.append({"job": shard.get("job_id"), "state": shard.get("state"),
                    "units": list(shard.get("unit_ids") or []),
                    "instance": remote.get("instance_type"), "elapsed_s": remote.get("elapsed_seconds"),
                    "pdk_stamp": (shard.get("worker_pdk") or {}).get("stamp_text")})
    return out


def job_lines(jobs: dict) -> list[str]:
    """Provenance of each report; a split request lists every fleet job."""
    out = []
    for label, facts in jobs.items():
        if not facts.get("shards"):
            out += base.job_lines({label: facts})
            continue
        out.append(f"- Job `{label}`: one request that klt split into {len(facts['shards'])} fleet jobs "
                   f"(decks run {base.run.WORKERS} at a time in each). A fleet job is `failed` here when at least one of its "
                   "units exited non-zero; its other units are kept and verified one by one.")
        for shard in facts["shards"]:
            if shard["pdk_stamp"]:
                out.append(f"  - `{shard['job']}`: {shard['instance']}, {shard['elapsed_s']} s, fleet state "
                           f"`{shard['state']}`, worker PDK stamp `{shard['pdk_stamp']}`, {len(shard['units'])} units.")
            else:
                out.append(f"  - `{shard['job']}`: state `{shard['state']}`, returned no worker report; its "
                           f"{len(shard['units'])} units have no result.")
    return out


def collect(out_dir: Path):
    """Accept only a completed transcript named by a unique, matching report entry."""
    pin = json.loads((run.ROOT / "sim" / "pdk.json").read_text())["source"]["commit"]
    results = {u: {} for u in loaded.units()}
    streams, unfinished, jobs, aborted, reports = {}, {}, {}, {}, []
    for group in loaded.VARIANTS:
        directory = out_dir / group
        path = directory / "report.json"
        if not path.is_file():
            continue
        report = json.loads(path.read_text())
        facts = base.job_facts(report)
        backend = report.get("backend", "unknown")
        stamp = facts["pdk_stamp"]
        shards = shard_facts(report) if backend == "batch" else []
        stamped = set()
        if shards:
            # A split request: each fleet job that ran must carry the pin, and a
            # unit is accepted only from a job that does.
            for shard in shards:
                if shard["pdk_stamp"] is None:
                    continue
                if shard["pdk_stamp"] != f"store:{pin}":
                    raise SystemExit(f"{group}, {shard['job']}: expected worker PDK stamp "
                                     f"store:{pin}, got {shard['pdk_stamp']!r}")
                stamped.update(shard["units"])
        elif (backend == "batch" or stamp is not None) and stamp != f"store:{pin}":
            raise SystemExit(f"{group}: expected worker PDK stamp store:{pin}, got {stamp!r}")
        jobs[group] = {**facts, "backend": backend, "shards": shards}
        reports.append((group, path))
        by_id: dict[str, list[dict]] = {}
        for entry in report.get("units", []):
            by_id.setdefault(entry["id"], []).append(entry)
        for u in (u for u in results if u.group == group and u.uid in by_id):
            entry = by_id[u.uid][0]
            data = base.find_stdout(directory, u)
            stream = data.decode("utf-8", errors="replace")
            streams[u.uid] = "\n".join(ln for ln in stream.splitlines()
                                       if not ln.startswith(" Reference value"))
            errors = base.aborted_analyses(directory, u)
            if errors:
                aborted[u.uid] = errors
            if entry.get("status") != "pass":
                unfinished[u.uid] = entry
                continue
            if shards and u.uid not in stamped:
                unfinished[u.uid] = {"status": "unverified",
                                     "diagnostics": [{"code": "no_worker_pdk_stamp"}]}
                continue
            expected = loaded.deck(u)
            marker = next(ln[5:] for ln in expected.splitlines()
                          if ln.startswith(f"echo {loaded.MARKER} "))
            transcript = stream.splitlines()
            digest = entry.get("stdout_sha256")
            if (len(by_id[u.uid]) != 1 or entry.get("deck") != f"{u.uid}.spice"
                    or entry.get("deck_sha256") != hashlib.sha256(expected.encode()).hexdigest()):
                reason = "ambiguous_or_stale_deck"
            elif digest and hashlib.sha256(data).hexdigest() != digest:
                reason = "wrong_stdout"
            elif (f"Circuit: * por_reset loaded {u.uid}" not in transcript
                    or marker not in transcript):
                reason = "incomplete_or_wrong_transcript"
            else:
                results[u] = parse(stream)
                continue
            unfinished[u.uid] = {"status": "unverified", "diagnostics": [{"code": reason}]}
    return results, streams, unfinished, jobs, aborted, reports


# --- readiness (DR-0003) -----------------------------------------------------

def error(v, key, final):
    """A's `vref` at an event, relative to the same transient's settled value."""
    value, ref = v.get(key), v.get(final)
    return None if value is None or not ref else value / ref - 1


def r1_score(v):
    """`ready` low at every VDD below 0.86 V on the W-slow round trip."""
    low = v.get("m_slow_rdy_min_vdd")
    return None if low is None else low >= R1_V


def r2_score(v):
    """`ready` high at every VDD from 0.955 V up on the W-slow round trip."""
    high = v.get("m_slow_nrdy_max_vdd")
    return None if high is None else high <= R2_V


def band_score(v, prefix, final, events=("rdy", "cmp", "pin")):
    """A inside its own band at each event that happened; the pin's release
    is required, so a waveform with no release is unscored, not within."""
    errors = [error(v, f"m_{prefix}_{name}_ref", final) for name in events]
    if any(e is not None and abs(e) > BAND for e in errors):
        return False
    return True if errors[-1] is not None else None


def low_side_score(v, prefix, final, events=("cmp", "pin")):
    """The hazard side of the band alone: A not more than 2 % low at the
    comparator's decision and the pin's release. A reference that is high
    holds the reset; one that is low releases it early. Unscored without a
    release, as in `band_score`."""
    errors = [error(v, f"m_{prefix}_{name}_ref", final) for name in events]
    if any(e is not None and e < -BAND for e in errors):
        return False
    return True if errors[-1] is not None else None


def ready_band_score(v, tag, final):
    """The lowest `vref` while `ready` was high, against the band's lower edge."""
    low, ref = v.get(f"m_{tag}_ref_min_ready"), v.get(final)
    if low is None or not ref or low > NEVER:
        return None
    return low / ref - 1 >= -BAND


def floor_score(v, tag):
    """No release with VDD below 0.92 V on a startup; unscored without a release."""
    at = v.get(f"m_{tag}_pin_vdd")
    return None if at is None else at >= RISE_MIN


def comparator_floor_score(v, tag):
    """The comparator's own first "good", separately from the pin."""
    at = v.get(f"m_{tag}_cmp_vdd")
    return None if at is None else at >= RISE_MIN


def edges_score(v, keys=EDGES):
    present = [(v.get(key), expected) for key, expected, _ in keys]
    if any(count is not None and count != expected for count, expected in present):
        return False
    return True if all(count is not None for count, _ in present) else None


def held_good_score(v):
    """True when the comparator or the pin is high anywhere on the W-slow round
    trip with VDD under GOOD_FLOOR. The first-rise events cannot see a signal
    that is already high when the window opens at 0.4 V, or one that never
    falls on the descent; the extremes can."""
    lows = [v.get("m_slow_cmp_min_vdd"), v.get("m_slow_pin_min_vdd")]
    if all(low is None for low in lows):
        return None
    return any(low is not None and low < GOOD_FLOOR for low in lows)


def control_score(v):
    """The bypassed unit must show an early "good": the comparator or the pin
    rising with VDD below 0.92 V on the cold W-slow start, either of them high
    below GOOD_FLOOR anywhere on the round trip, or a round trip that is not
    one release and one assertion."""
    cmp_at, pin_at = v.get("m_up_cmp_vdd"), v.get("m_up_pin_vdd")
    early = (cmp_at is not None and cmp_at < RISE_MIN) or (pin_at is not None and pin_at < RISE_MIN)
    if early or held_good_score(v) or base.sweep_score(v) is False:
        return True
    if cmp_at is None or base.sweep_score(v) is None:
        return None
    return False


def checks():
    """(label, score(v, vc)) for the count table, in report order."""
    vc_free = [
        ("R1, `ready` low below 0.86 V (W-slow round trip)", r1_score),
        ("R2, `ready` high from 0.955 V (W-slow round trip)", r2_score),
        ("R3, A in its own band at ready, decision and release (W-slow)",
         lambda v: band_score(v, "up", "m_slow_ref_final")),
        ("R3, lowest `vref` while `ready` is high is in band (W-slow round trip)",
         lambda v: ready_band_score(v, "slow", "m_slow_ref_final")),
        ("R4, A in its own band at ready, decision and release (W-fast)",
         lambda v: band_score(v, "fast", "m_fast_ref_final")),
        ("R4, A in band at decision and release, return from 0.60 V",
         lambda v: band_score(v, "rel2", "m_dip_ref_final", ("cmp", "pin"))),
        ("R4, A in band at decision and release, return from V_fall − 50 mV",
         lambda v: band_score(v, "rel3", "m_dip_ref_final", ("cmp", "pin"))),
        ("R4, low side only: A not under its band at decision and release (W-fast)",
         lambda v: low_side_score(v, "fast", "m_fast_ref_final")),
        ("R4, low side only, return from 0.60 V",
         lambda v: low_side_score(v, "rel2", "m_dip_ref_final")),
        ("R4, low side only, return from V_fall − 50 mV",
         lambda v: low_side_score(v, "rel3", "m_dip_ref_final")),
        ("R5, no release below 0.92 V, W-slow start", lambda v: floor_score(v, "up")),
        ("R5, no release below 0.92 V, W-fast start", lambda v: floor_score(v, "fast")),
        ("R5, comparator not good below 0.92 V, W-slow start",
         lambda v: comparator_floor_score(v, "up")),
        ("R5, comparator and pin never high below 0.77 V on the W-slow round trip",
         lambda v: None if held_good_score(v) is None else not held_good_score(v)),
        ("R5, expected transition counts on every waveform", edges_score),
        ("T3, bisected rising trip, W-slow, 0.92 to 1.06 V", base.rising_score),
        ("T3, bisected rising trip, W-fast, 0.92 to 1.06 V",
         lambda v: base.rising_score(v, "vrise_fast")),
        ("T4, one release and one assertion on the 12 V/s round trip", base.sweep_score),
        ("T4, paired hysteresis, 50 to 150 mV",
         lambda v: base.interval_within(base.hysteresis_interval(v), base.HYS_MIN, base.HYS_MAX)),
        ("T5, high through the 1 µs dip to 0.60 V (reported, not a row of this issue)",
         base.immunity_score),
    ]
    listed = [(label, lambda v, vc, f=f: f(v)) for label, f in vc_free]
    listed += [
        ("T6, 3 µs fault at 0.60 V (reported)", lambda v, vc: base.fault_score(v, vc, "4b60")),
        ("T6, 3 µs fault at V_fall − 50 mV (reported)", lambda v, vc: base.fault_score(v, vc, "4bod")),
        ("T6 / T7, step to 0.4 V (reported)", base.step_timing_score),
    ]
    return listed + [(f"T8, {label}", lambda v, vc, tag=tag: base.release_score(v, vc, tag))
                     for tag, label, _ in RELEASES]


def summary(results, variant="loaded"):
    chosen = [(u, v) for u, v in results.items() if u.variant == variant]
    out = ["| Check (proposed) | Within | Outside | Unscored | No verified run |", "|---|---:|---:|---:|---:|"]
    for label, check in checks():
        scores = [check(v, u.vdd) for u, v in chosen if v]
        out.append(f"| {label} | {scores.count(True)} | {scores.count(False)} | "
                   f"{scores.count(None)} | {len(chosen) - len(scores)} |")
    return out


# --- tables ------------------------------------------------------------------

def volts(value, digits=4):
    return "n/a" if value is None else ("never" if value > NEVER else f"{value:.{digits}f}")


def pct(value):
    return "n/a" if value is None else f"{100 * value:+.2f} %"


def micro(value):
    return "n/a" if value is None else f"{value * 1e6:.3f}"


def point(u):
    return f"{u.corner}, {u.temp}"


def interval(pair, scale=1.0, digits=3):
    return "n/a" if pair is None else f"{pair[0] * scale:.{digits}f} to {pair[1] * scale:.{digits}f}"


def readiness_table(rows):
    out = ["## Readiness on W-slow (12 V/s up, 2 ms, 12 V/s down)", "",
           "`ready` is `ready` ≥ 0.5 × `VDD(t)`, read from 0.4 V on. Errors are A's `vref` "
           "against its value at the end of the 2 ms hold at 1.2 V in the same transient.", "",
           "| Point (corner, °C) | `ready` rises at (V) | `ready` falls at (V) | Lowest VDD with `ready` high (V) "
           "| R1 | Highest VDD with `ready` low (V) | R2 | `vref` settled (V) | `vref` error at `ready` rise "
           "| Lowest `vref` error while ready | R3 | `ready` transitions |",
           "|---|---:|---:|---:|---|---:|---|---:|---:|---:|---|---:|"]
    for u, v in rows:
        final = "m_slow_ref_final"
        low = v.get("m_slow_ref_min_ready")
        low_error = None if low is None or low > NEVER or not v.get(final) else low / v[final] - 1
        out.append(f"| {point(u)} | {volts(v.get('m_up_rdy_vdd'))} | {volts(v.get('m_down_rdy_vdd'))} "
                   f"| {volts(v.get('m_slow_rdy_min_vdd'))} | {LABEL[r1_score(v)]} "
                   f"| {volts(v.get('m_slow_nrdy_max_vdd'))} | {LABEL[r2_score(v)]} "
                   f"| {volts(v.get(final))} | {pct(error(v, 'm_up_rdy_ref', final))} | {pct(low_error)} "
                   f"| {LABEL[ready_band_score(v, 'slow', final)]} | {base.fmt(v.get('m_rdy_edges'), digits=0)} |")
    return out


def slow_table(rows):
    out = ["", "## W-slow: comparator decision, pin, trips", "",
           "The comparator's decision is its output crossing half the rail; the pin's release is "
           "`RST_N` leaving 0.20 V. `V_rise` is the bisected lowest level that releases within a "
           "1 ms hold; `V_fall` is the supply at the comparator's falling decision on the descent.", "",
           "| Point | Comparator good at (V) | `vref` error there | Pin leaves 0.20 V at (V) | `vref` error there "
           "| VDD at half-rail (V) | `V_rise` bracket (V) | T3 | `V_fall` (V) | Pin asserts at (V) "
           "| Hysteresis (mV) | T4 | Comparator / pin transitions | T4 count | T8 leaving 0.20 V (µs) "
           "| T8 half-rail (µs) | T8 |",
           "|---|---:|---:|---:|---:|---|---|---|---:|---:|---|---|---|---|---|---|---|"]
    for u, v in rows:
        final = "m_slow_ref_final"
        bounds = base.release_bounds(v, u.vdd, "ramp")
        leaving, high = (None, None) if bounds is None else bounds[:2]
        out.append(
            f"| {point(u)} | {volts(v.get('m_up_cmp_vdd'))} | {pct(error(v, 'm_up_cmp_ref', final))} "
            f"| {volts(v.get('m_up_pin_vdd'))} | {pct(error(v, 'm_up_pin_ref', final))} "
            f"| {interval(base.release_rail(v, u.vdd, 'ramp'))} | {base.trip_bracket(v, 'vrise')} "
            f"| {LABEL[base.rising_score(v)]} | {volts(v.get('m_vfall'))} | {volts(v.get('m_vpin'))} "
            f"| {interval(base.hysteresis_interval(v), 1e3, 1)} "
            f"| {LABEL[base.interval_within(base.hysteresis_interval(v), base.HYS_MIN, base.HYS_MAX)]} "
            f"| {base.fmt(v.get('m_cmp_edges'), digits=0)} / {base.fmt(v.get('m_pin_edges'), digits=0)} "
            f"| {LABEL[base.sweep_score(v)]} | {interval(leaving, 1e6)} | {interval(high, 1e6)} "
            f"| {LABEL[base.release_score(v, u.vdd, 'ramp')]} |")
    return out


def fast_table(rows):
    out = ["", "## W-fast (0.12 V/µs to 1.2 V, 2 ms hold)", "",
           "Times are from the start of the ramp; it ends at 10 µs. Errors are against `vref` at "
           "the end of this transient's hold.", "",
           "| Point | `ready` at (µs) | `vref` error | Comparator good at (µs) | VDD there (V) | `vref` error "
           "| Pin leaves 0.20 V at (µs) | VDD there (V) | `vref` error | R4 | Lowest `vref` error while ready "
           "| `V_rise` bracket (V) | T3 | Pin / comparator / ready transitions | T8 leaving 0.20 V (µs) "
           "| T8 half-rail (µs) | T8 |",
           "|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---|---|---|---|---|---|"]
    for u, v in rows:
        final = "m_fast_ref_final"
        low = v.get("m_fast_ref_min_ready")
        low_error = None if low is None or low > NEVER or not v.get(final) else low / v[final] - 1
        bounds = base.release_bounds(v, u.vdd, "fast")
        leaving, high = (None, None) if bounds is None else bounds[:2]
        counts = " / ".join(base.fmt(v.get(f"m_fast_{k}_edges"), digits=0) for k in ("pin", "cmp", "rdy"))
        out.append(
            f"| {point(u)} | {micro(v.get('m_fast_rdy_at'))} | {pct(error(v, 'm_fast_rdy_ref', final))} "
            f"| {micro(v.get('m_fast_cmp_at'))} | {volts(v.get('m_fast_cmp_vdd'))} "
            f"| {pct(error(v, 'm_fast_cmp_ref', final))} | {micro(v.get('m_fast_pin_at'))} "
            f"| {volts(v.get('m_fast_pin_vdd'))} | {pct(error(v, 'm_fast_pin_ref', final))} "
            f"| {LABEL[band_score(v, 'fast', final)]} | {pct(low_error)} "
            f"| {base.trip_bracket(v, 'vrise_fast')} | {LABEL[base.rising_score(v, 'vrise_fast')]} "
            f"| {counts} | {interval(leaving, 1e6)} | {interval(high, 1e6)} "
            f"| {LABEL[base.release_score(v, u.vdd, 'fast')]} |")
    return out


DIPS = (("4a", 1, "0.60 V, 1 µs"), ("4b60", 2, "0.60 V, 3 µs"),
        ("4bod", 3, "V_fall − 50 mV, 3 µs"), ("4c", 4, "0.40 V, 100 µs, 12 V/s return"))


def dip_table(rows):
    out = ["", "## Dips from a released start", "",
           "One row per point and dip. \"Assertion\" is `RST_N` reaching 0.20 V, timed from the "
           "supply entering `V_fall` − 50 mV (`n/a` when the bottom is above it). The release "
           "columns are the return that follows. A rejected dip has no assertion and no release.", "",
           "| Point | Dip | Bottom (V) | `ready` falls / returns (µs from the fall) | `vref` min / max (V) "
           "| Pin asserts at VDD (V) | Assertion (µs) | Verdict on the dip | Comparator good at VDD (V) "
           "| Pin leaves 0.20 V at VDD (V) | `vref` error at release | T8 leaving 0.20 V (µs) | T8 |",
           "|---|---|---:|---|---|---:|---:|---|---:|---:|---:|---|---|"]
    for u, v in rows:
        marks = run.dips_wave(u.vdd).marks
        for tag, i, name in DIPS:
            start = marks[f"fall{i}"][0]
            times = " / ".join("none" if t is None else f"{(t - start) * 1e6:.3f}"
                               for t in (v.get(f"m_{tag}_rdy_fall"), v.get(f"m_{tag}_rdy_rise")))
            if tag == "4a":
                verdict = f"T5 {LABEL[base.immunity_score(v)]}"
                bottom, delay = v.get("m_4a_min") and run.IMMUNITY_V, None
            elif tag == "4c":
                verdict = f"T6 / T7 {LABEL[base.step_timing_score(v, u.vdd)]}"
                bottom, delay = v.get("m_4c_vdd"), base.assertion_delay(v, u.vdd, tag)
            else:
                verdict = f"T6 {LABEL[base.fault_score(v, u.vdd, tag)]}"
                bottom, delay = v.get(f"m_{tag}_vdd"), base.assertion_delay(v, u.vdd, tag)
            rel = f"rel{i}"
            bounds = base.release_bounds(v, u.vdd, rel) if i > 1 else None
            leaving = None if bounds is None else bounds[0]
            t8 = LABEL[base.release_score(v, u.vdd, rel)] if i > 1 else "n/a"
            out.append(
                f"| {point(u)} | {name} | {volts(bottom)} | {times} "
                f"| {volts(v.get(f'm_{tag}_ref_min'))} / {volts(v.get(f'm_{tag}_ref_max'))} "
                f"| {volts(v.get(f'm_{tag}_assert_vdd'))} | {micro(delay)} | {verdict} "
                f"| {volts(v.get(f'm_{rel}_cmp_vdd'))} | {volts(v.get(f'm_{rel}_pin_vdd'))} "
                f"| {pct(error(v, f'm_{rel}_pin_ref', 'm_dip_ref_final'))} | {interval(leaving, 1e6)} | {t8} |")
    return out


def transition_table(rows):
    out = ["", "## Missing or extra transitions", "",
           "Half-rail crossings from 0.4 V on. Expected: 2 on the W-slow round trip (one release, "
           "one assertion), 1 on W-fast, 7 on the dips (the start's release, then an assertion and "
           "a release for each of the three faults; the 1 µs dip adds none).", ""]
    found = []
    for u, v in rows:
        for key, expected, what in EDGES:
            count = v.get(key)
            if count is not None and count != expected:
                found.append(f"- `{u.uid}`: {what}: {int(count)} (expected {expected}, "
                             f"{'missing' if count < expected else 'extra'}).")
    return out + (found or ["None: every counted waveform has the expected number."])


def control_table(results):
    out = ["", "## Control: the gate bypassed", "",
           "`bypass` wires the comparator to A's `vref` and leaves everything else, the detector "
           "included, in the deck. It must show an early \"good\" on the cold W-slow start: the "
           "comparator or the pin rising with `VDD` below 0.92 V, either of them high anywhere on "
           f"the round trip with `VDD` below {GOOD_FLOOR:.2f} V (0.92 V less the widest hysteresis T4 "
           "allows; this catches a signal that is already high when the window opens at 0.4 V, or "
           "one that never falls on the descent), or a round trip that is not one release and one "
           "assertion. The row below each control is the same point with the qualifier active, "
           "graded by the same functions.", "",
           "| Unit | Comparator first good at (V) | `vref` error there | Pin leaves 0.20 V at (V) "
           "| Lowest VDD with comparator high (V) | Lowest VDD with pin high (V) "
           "| Comparator / pin transitions | Comparator first rises below 0.92 V "
           "| Pin first rises below 0.92 V | Either high below 0.77 V "
           "| T4 count | Control |", "|---|---:|---:|---:|---:|---:|---|---|---|---|---|---|"]
    twins = {(u.corner, u.temp): (u, v) for u, v in results.items() if u.variant == "loaded"}
    tally = []
    for u, v in results.items():
        if u.variant not in loaded.CONTROL_VARIANTS:
            continue
        for unit, values, is_control in ((u, v, True), (*twins[u.corner, u.temp], False)):
            if not values:
                out.append(f"| {unit.uid} | no verified run | | | | | | | | | | |")
                continue
            score = control_score(values)
            if is_control:
                tally.append(score)
            verdict = (base.CONTROL_LABEL[score] if is_control
                       else {True: "early good", False: "clean", None: "unscored"}[score])
            out.append(
                f"| {unit.uid} | {volts(values.get('m_up_cmp_vdd'))} "
                f"| {pct(error(values, 'm_up_cmp_ref', 'm_slow_ref_final'))} "
                f"| {volts(values.get('m_up_pin_vdd'))} | {volts(values.get('m_slow_cmp_min_vdd'))} "
                f"| {volts(values.get('m_slow_pin_min_vdd'))} "
                f"| {base.fmt(values.get('m_cmp_edges'), digits=0)} / {base.fmt(values.get('m_pin_edges'), digits=0)} "
                f"| {LABEL[None if comparator_floor_score(values, 'up') is None else not comparator_floor_score(values, 'up')].replace('within', 'yes').replace('outside', 'no')} "
                f"| {LABEL[None if floor_score(values, 'up') is None else not floor_score(values, 'up')].replace('within', 'yes').replace('outside', 'no')} "
                f"| {({True: 'yes', False: 'no', None: 'unscored'})[held_good_score(values)]} "
                f"| {LABEL[base.sweep_score(values)]} | {verdict} |")
    controls = sum(u.variant in loaded.CONTROL_VARIANTS for u in results)
    out += ["", f"{tally.count(True)} of {len(tally)} verified controls show the early good; "
            f"{tally.count(False)} do not and {tally.count(None)} are unscored; "
            f"{controls - len(tally)} have no verified run."]
    return out


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def markdown(results, unfinished, jobs, aborted, record_id, subset_reason=None) -> str:
    rows = [(u, v) for u, v in results.items() if u.variant == "loaded" and v]
    ran, total = sum(bool(v) for v in results.values()), len(results)
    missing = [u.uid for u, v in results.items() if not v]
    out = [f"# Record {record_id}: por_reset on candidate A with the reference-ready qualifier", ""]
    if ran < total:
        out += [f"> **PARTIAL RECORD: {ran} of {total} units have a verified result.**", ""]
    if subset_reason:
        out += [subset_reason, ""]
    out += [
        "Issue #25, [DR-0003](../../../spec/decision-records/DR-0003-reference-ready-qualifier.md). "
        "The reset path compares against candidate A through the qualifier; there is no ideal "
        "reference and no forced startup. Schematic devices, no mismatch, no layout parasitics. "
        "Every verdict is against a **proposed** row or a DR-0003 check: a miss is a result, and "
        "nothing here claims the T-set or Monte Carlo.", "",
        "## Provenance", "",
        f"- PDK IHP-Open-PDK `{run.PDK['source']['commit']}`; ngspice through `klt sim`: "
        + ", ".join(f"{g} ({f['backend']})" for g, f in jobs.items()) + ".",
        *job_lines(jobs),
        f"- `design/por_ref_pnp.spice` SHA-256 `{sha(loaded.REFERENCE)}` (candidate A, startup branch in).",
        f"- `design/por_ref_ready.spice` SHA-256 `{sha(loaded.QUALIFIER)}` (qualifier).",
        f"- `design/por_reset.spice` SHA-256 `{sha(run.NETLIST)}`: sg13g2-temp-por at "
        f"`{run.port.SOURCE_COMMIT}` (SHA-256 `{run.port.SOURCE_SHA256}`) with "
        f"{', '.join(f'`{d[0]}`' for d in run.port.DIFFERENCES)} changed (`python3 reset-path/port.py check`).",
        "- Commands, from `sim/` after `scripts/setup-env.sh && source .cache/env.sh`: "
        f"`RESET_PATH_FINE_RETURN={'1' if run.FINE_RETURN else '0'} python3 reset-path/loaded.py submit OUT` "
        f"then, with the same setting, `python3 reset-path/loaded.py record OUT {record_id}`.",
        f"- Grid: {len(loaded.CORNERS)} corners (`{'`, `'.join(loaded.CORNERS)}`) × −40 / 27 / 125 °C, "
        f"{sum(u.variant == 'loaded' for u in results)} `loaded` units; the `bypass` control at "
        f"{loaded.CONTROL_TEMP} °C, {sum(u.variant == 'bypass' for u in results)} units. Sections "
        "of `cornerMOSlv.lib`, `cornerRES.lib`, `cornerPNP.lib` and `cornerCAP.lib` (`cap_typ`).",
        f"- Supply: every waveform ends at {loaded.VDD_V:g} V from an ideal source; 1.08 and 1.32 V were not run.",
        f"- Capacitor scale k_C = {loaded.KC:g} only: `XCF` and `XC2` at their committed size. The "
        "qualifier's `XCD` and `XCH` are at their committed size too, and the bench has no scale for them.",
        "- Load: 10 pF to ground and 100 kΩ to the supply on `RST_N`. Nothing loads `vref` but the "
        "qualifier and the comparator.",
        "- Every transient starts discharged (`uic`); no `.ic`, no `.nodeset`.",
        "- Time steps: 10 µs on the W-slow round trip, 20 µs in its bisection; "
        f"{loaded.FAST_STEP.replace('n', ' ns')} on W-fast and its bisection; on the dips 2 µs, "
        "with 10 ns inside each dip window (100 ns before the fall to 10 µs after the return). "
        "Bisection: 8 halvings of 0.60 to 1.30 V (2.7 mV), a 1 ms hold at each level.",
        f"- 12 V/s return from 0.4 V traced at 10 ns with its own 16-halving bracket: "
        f"**{'on' if run.FINE_RETURN else 'off'}**."
        + ("" if run.FINE_RETURN else " That edge ran at the 2 µs step without a bracket, so T8 "
           "on it is unscored for resolution."),
        base.verified_unit_line([u.uid for u, v in results.items() if v]),
        "", "## Counts (`loaded`, 33 points)", "", *summary(results), "",
        *readiness_table(rows), *slow_table(rows), *fast_table(rows), *dip_table(rows),
        *transition_table(rows), *control_table(results),
        "", "## Not covered", "",
        "- Supplies of 1.08 and 1.32 V, k_C 0.794 and 1.206, the joint `ss`/`ff` × resistor "
        "extremes and the `W-100us`, `W-1ms`, `W-10ms` ramps of the T-set: not run. T3, T4 and T8 "
        "are scored on 33 of the T-set's 315 points and two of its five rates.",
        "- Monte Carlo: not run. No mismatch is modelled, and `pnpMPA` has no mismatch model.",
        "- `D-cold` (the pause at 0.4 V), the 10 pF-only load, `D-recover` and the 10 ns and 1 ns "
        "`D-short` edges: not run.",
        "- The control ran at −40 °C only.",
    ]
    if missing:
        out += ["", "## Units without a verified result", "",
                "Unscored everywhere above and absent from every count: "
                + ", ".join(f"`{uid}`" for uid in missing) + "."]
    out += base.unfinished_lines(unfinished)
    out += base.aborted_lines(results, aborted)
    return "\n".join(out) + "\n"


def write_record(out_dir: Path, record_id: str, subset_reason: str | None = None) -> None:
    records = HERE / "records"
    md, bundle = records / f"{record_id}.md", records / record_id
    if md.exists() or bundle.exists():
        raise SystemExit(f"record {record_id} already exists; records are append-only")
    if not out_dir.is_dir():
        raise SystemExit(f"campaign directory does not exist: {out_dir}")
    results, streams, unfinished, jobs, aborted, reports = collect(out_dir)
    ran = sum(bool(v) for v in results.values())
    if not (ran or unfinished):
        raise SystemExit(f"no loaded results or failed runs found in {out_dir}")
    subset_reason = (subset_reason or "").strip()
    if ran < len(results) and not subset_reason:
        raise SystemExit(f"partial campaign ({ran} of {len(results)} units): provide --subset-reason")
    text = markdown(results, unfinished, jobs, aborted, record_id, subset_reason)
    files = {f"{group}-report.json.gz": gzip.compress(path.read_bytes(), mtime=0)
             for group, path in reports}
    files["stdout.json.gz"] = gzip.compress(json.dumps(streams, sort_keys=True).encode(), mtime=0)
    bundle.mkdir(parents=True)
    for name, data in files.items():
        (bundle / name).write_bytes(data)
    md.write_text(text)
    print(md)
