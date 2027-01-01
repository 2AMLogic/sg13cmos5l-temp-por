"""Grade one loaded campaign (loaded.py) into an append-only record (issue #25).

Writes records/<ID>.md plus records/<ID>/{<variant>-report.json,stdout.json}.gz
and refuses to overwrite either. Trip, hysteresis, T5 and T6 scoring is
record.py's; this file adds DR-0003's readiness checks R1 to R5 on each
waveform, the pin's sequence of assertions and releases on each waveform, T8
read at released high for both limits, and the `bypass` control. Every verdict is within,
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
from harness.corners import FAMILIES, resolve_corners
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
#: (window, label, settled `vref`, start of the return if the window holds a dip,
#: the pin's section 2.5 sequence). A is an assertion, R a release.
WAVES = (("up", "W-slow start", "m_slow_ref_final", None, "R"),
         ("down", "12 V/s descent", "m_slow_ref_final", None, "A"),
         ("fast", "W-fast start", "m_fast_ref_final", None, "R"),
         ("start", "100 µs start of the dips", "m_dip_ref_final", None, "R"),
         ("4a", "0.60 V, 1 µs", "m_dip_ref_final", "rise1", ""),
         ("4b60", "0.60 V, 3 µs", "m_dip_ref_final", "rise2", "AR"),
         ("4bod", "V_fall − 50 mV, 3 µs", "m_dip_ref_final", "rise3", "AR"),
         ("4c", "0.40 V, 100 µs, 12 V/s return", "m_4c_ref_final", "rise4", "AR"))
STARTS = ("up", "fast", "start")
FOURTH_WAVE = WAVES[-1]
#: Every measurement of the fourth dip's window: its initial state, hold, event
#: log, steps and return. `m_4c_ref_final` is the baseline `merged` gives it.
FOURTH = ("m_4c_", "m_rel4_", "vrise_rel4")
OTHER = "other_"                    # prefix of the same window in the trace that is not graded
BAND_WAVES = tuple(w for w in WAVES if w[0] != "down")      # nothing is released on the descent
NODES = (("rdy", "`ready`"), ("cmp", "comparator"), ("rel", "release"))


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


def logged(v, w, key):
    """Every crossing of one kind in a window, in time order, as dicts with
    `at`, `vdd` and (not for the pin's low side) `ref`. None when the count is
    missing, exceeds what the deck logs, or an event has no reading."""
    count = v.get(f"m_{w}_n_{key}")
    if count is None or count > loaded.LOGGED:
        return None
    events = [{k: v.get(f"m_{w}_{key}{n}_{k}") for k in ("at", "vdd", "ref")}
              for n in range(1, int(count) + 1)]
    return None if any(e["at"] is None or e["vdd"] is None for e in events) else events


def band_events(v, wave):
    """node -> `vref` errors at each of its rises in the window; a node whose log
    is incomplete maps to the errors that were read, with None for the gap."""
    w, _, final, _, _ = wave
    out = {}
    for key, _ in NODES:
        count = v.get(f"m_{w}_n_{key}")
        errors = [error(v, f"m_{w}_{key}{n}_ref", final) for n in range(1, loaded.LOGGED + 1)]
        seen = [e for e in errors if e is not None]
        out[key] = seen if count is not None and len(seen) == count else [*seen, None]
    return out


def band_required(v, wave):
    """Nodes that owe a rise in this window: all three on a start; the
    comparator and the pin after a fault; otherwise a node that went low, or
    whose minimum is missing."""
    w, _, _, dip, sequence = wave
    owed = set()
    for key, _ in NODES:
        low = v.get(f"m_{w}_{key}_min")
        if dip is None or (sequence == "AR" and key != "rdy") or low is None or low < 0:
            owed.add(key)
    return owed


def band_score(v, wave, low_only=False):
    """R3 and R4: A inside its own band at every rise of `ready`, every "good" of
    the comparator and every release in the window. One reading outside is a
    miss whatever else is missing. Within needs every event the window owes;
    a window that owes none, or lacks one, is unscored.

    `low_only` is the hazard side alone, at the comparator and the pin: a
    reference that is high holds the reset, one that is low releases it early."""
    nodes = ("cmp", "rel") if low_only else ("rdy", "cmp", "rel")
    events = {key: e for key, e in band_events(v, wave).items() if key in nodes}
    read = [e for errors in events.values() for e in errors if e is not None]
    if any(e < -BAND or (e > BAND and not low_only) for e in read):
        return False
    owed = band_required(v, wave) & set(nodes)
    if not owed or any(None in errors for errors in events.values()):
        return None
    return True if all(events[key] for key in owed) else None


def ready_low_score(v, w):
    """R1's limit on one window: `ready` never high with VDD below 0.86 V."""
    low = v.get(f"m_{w}_rdy_min_vdd")
    return None if low is None else low >= R1_V


def ready_high_score(v, w):
    """R2's limit on one window: `ready` never low with VDD above 0.955 V."""
    high = v.get(f"m_{w}_nrdy_max_vdd")
    return None if high is None else high <= R2_V


def pin_state(v, w):
    """The pin when a window opens, under section 2.5: high, low or neither."""
    pin, vdd = v.get(f"m_{w}_pin0"), v.get(f"m_{w}_vdd0")
    if pin is None or vdd is None:
        return None
    if pin > run.VALID_LOW_V and pin >= 0.5 * vdd:
        return "high"
    return "low" if pin <= run.VALID_LOW_V else "neither"


def first_high_score(v, w, key, extreme):
    """Every rise of one node in a startup window at 0.92 V or above, and the
    node not high below it. One reading below is a miss whatever is missing;
    within needs the whole log, the extreme and at least one rise."""
    seen = [v.get(f"m_{w}_{key}{n}_vdd") for n in range(1, loaded.LOGGED + 1)]
    lowest = v.get(f"m_{w}_{extreme}_min_vdd")
    if any(at is not None and at < RISE_MIN for at in (*seen, lowest)):
        return False
    events = logged(v, w, key)
    return True if events and lowest is not None else None


def floor_score(v, w):
    """No release below 0.92 V on a startup, read at section 2.5's released high.
    A pin already released when the window opens at 0.4 V is a release below the
    floor. Leaving 0.20 V early is not a release; `floor_table` lists it apart."""
    state = pin_state(v, w)
    if state == "high":
        return False
    score = first_high_score(v, w, "rel", "pin")
    return None if score and state is None else score


def comparator_floor_score(v, w):
    """The comparator's own "good", separately from the pin; the extreme covers
    an output that is already high when the window opens."""
    return first_high_score(v, w, "cmp", "cmp")


def pin_sequence(v, w):
    """The pin's events in one window under section 2.5, or None without a full log.

    Returns (initial state, [(kind, time, VDD)], excursions). R is a crossing
    into released high, A an arrival at valid low from anywhere but valid low.
    A return to 0.20 V with no release since the last A is the end of an
    excursion out of valid low, listed apart and not a transition."""
    initial = pin_state(v, w)
    asserts, releases = logged(v, w, "ast"), logged(v, w, "rel")
    if initial is None or asserts is None or releases is None:
        return None
    sequence, excursions, low = [], [], initial == "low"
    merged = [("A", e["at"], e["vdd"]) for e in asserts] + [("R", e["at"], e["vdd"]) for e in releases]
    for event in sorted(merged, key=lambda e: e[1]):
        if event[0] == "A" and low:
            excursions.append(event)
            continue
        sequence.append(event)
        low = event[0] == "A"
    return initial, sequence, excursions


def sequence_score(v, wave):
    """Exactly the transitions section 2.5 allows on this waveform, in order.
    A fault's assertion must come before the supply returns and its release
    after. A start already released at 0.4 V fails; a dip that does not begin
    released is unscored."""
    w, _, _, dip, expected = wave
    releases = v.get(f"m_{w}_n_rel")
    if releases is not None and releases > expected.count("R"):
        return False
    found = pin_sequence(v, w)
    if found is None:
        return None
    initial, sequence, _ = found
    if w in STARTS:
        if initial != "low":
            return False
    elif initial != "high":
        return None
    if "".join(kind for kind, _, _ in sequence) != expected:
        return False
    if expected == "AR":
        back = run.dips_wave(loaded.VDD_V).marks[dip][0]
        return sequence[0][1] < back <= sequence[1][1]
    return True


def all_sequences_score(v):
    """Every waveform. A miss in the fourth dip's other trace is a miss here too."""
    other = other_trace(v)
    if other and sequence_score(other, FOURTH_WAVE) is False:
        return False
    scores = [sequence_score(v, wave) for wave in WAVES]
    return False if False in scores else None if None in scores else True


def step_score(v, vc):
    """T6 / T7 on the 0.4 V step. A `return` deck has no V_fall, so it does not
    print the maximum after the deadline; an assertion inside the deadline with
    no rise through 0.20 V before the return is the same statement."""
    return base.step_timing_score(v, vc) if "m_4c_max" in v else base.fault_score(v, vc, "4c")


def excursion_score(v):
    """True when no waveform shows the pin leaving valid low without a release."""
    found = [pin_sequence(v, w) for w, *_ in WAVES]
    other = other_trace(v)
    if other and (pin_sequence(other, "4c") or (None, None, None))[2]:
        return False
    if any(f is not None and f[2] for f in found):
        return False
    return None if None in found else True


def below_floor(v, tag):
    """True when the comparator or the pin is high in a window with VDD under GOOD_FLOOR."""
    lows = [v.get(f"m_{tag}_cmp_min_vdd"), v.get(f"m_{tag}_pin_min_vdd")]
    if any(low is not None and low < GOOD_FLOOR for low in lows):
        return True
    return None if None in lows else False


def held_good_score(v):
    return below_floor(v, "slow")


def descent_good_score(v):
    return below_floor(v, "down")


def control_score(v):
    """The bypassed unit must show an early "good": the comparator or the pin
    measured high on the cold upward ramp, from 0.4 V inclusive, with VDD below
    0.92 V. The extremes cover a signal that is already high when the window
    opens. What the descent or the transition counts show is graded apart and
    never makes a control pass."""
    lows = [v.get("m_up_cmp_min_vdd"), v.get("m_up_pin_min_vdd")]
    if any(low is not None and low < RISE_MIN for low in lows):
        return True
    return None if None in lows else False


# --- T8 at released high -----------------------------------------------------

def t8_view(v, tag):
    """The measurements T8 reads for one edge. On the W-slow start the refined
    trace and bracket replace the coarse ones, each when it finished."""
    view = dict(v)
    if tag == "ramp":
        if v.get("m_refined_high") is not None and v.get("m_refined_step"):
            for key in ("start", "t", "low_again", "high", "again", "end", "step"):
                view.pop(f"m_ramp_{key}", None)
                if f"m_refined_{key}" in v:
                    view[f"m_ramp_{key}"] = v[f"m_refined_{key}"]
        if "vrise_ramp_lo" in v and "vrise_ramp_hi" in v:
            view["vrise_lo"], view["vrise_hi"] = v["vrise_ramp_lo"], v["vrise_ramp_hi"]
    return view


def t8_bounds(v, vc, tag):
    """(leaving valid low, released high): each an interval of delays from the
    rising trip. T8 is the second; the first is reported beside it."""
    bounds = base.release_bounds(t8_view(v, tag), vc, tag)
    return (None, None) if bounds is None else bounds[:2]


def t8_score(v, vc, tag):
    """T8 from the rising trip to released high, for both limits
    (spec/target-spec.md, T8). record.py reads the 1 µs floor where the pin
    leaves 0.20 V (the sibling's spec has the release *begin* after 1 µs), so
    released high stands in for that event here. Leaving
    valid low early is `excursion_score`'s and the tables' business."""
    view = t8_view(v, tag)
    view.pop(f"m_{tag}_low_again", None)
    view.pop(f"m_{tag}_t", None)
    if f"m_{tag}_high" in view:
        view[f"m_{tag}_t"] = view[f"m_{tag}_high"]
    return base.release_score(view, vc, tag)


def checks():
    """(label, score(v, vc)) for the count table, in report order."""
    vc_free = [
        ("R1, `ready` low below 0.86 V (W-slow round trip)", r1_score),
        ("R2, `ready` high from 0.955 V (W-slow round trip)", r2_score),
        *((f"{'R3' if w[0] in ('up', 'start') else 'R3 / R4'}, A in its own band at every `ready` rise, "
           f"comparator good and release: {w[1]}", lambda v, w=w: band_score(v, w)) for w in BAND_WAVES),
        *((f"Low side only, A not under its band at comparator good and release: {w[1]}",
           lambda v, w=w: band_score(v, w, low_only=True)) for w in BAND_WAVES),
        *((f"R5, no release (§2.5 released high) below 0.92 V: {w[1]}", lambda v, w=w: floor_score(v, w[0]))
          for w in WAVES if w[0] in STARTS),
        ("R5, comparator not good below 0.92 V, W-slow start",
         lambda v: comparator_floor_score(v, "up")),
        ("R5, comparator and pin never high below 0.77 V on the W-slow round trip",
         lambda v: None if held_good_score(v) is None else not held_good_score(v)),
        *((f"R5, the pin's transitions: {w[1]}", lambda v, w=w: sequence_score(v, w)) for w in WAVES),
        ("R5, the pin's transitions on every waveform", all_sequences_score),
        ("Pin never leaves valid low without a release (reported)", excursion_score),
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
        ("T6 / T7, step to 0.4 V (reported)", step_score),
    ]
    return listed + [(f"T8, {label}", lambda v, vc, tag=tag: t8_score(v, vc, tag))
                     for tag, label, _ in RELEASES]


def fourth_window(v):
    """One trace's fourth dip, with that trace's own settled `vref`."""
    return {**{k: x for k, x in v.items() if k.startswith(FOURTH)},
            **({"m_4c_ref_final": v["m_dip_ref_final"]} if "m_dip_ref_final" in v else {})}


def merged(results):
    """The `loaded` units, each with one whole trace of the fourth dip.

    The same point's `return` unit replaces the **entire** window when it is
    verified: initial state, hold, relapse, event log, steps, baseline and
    return. Its history differs (the third dip is a flat rail), so nothing of
    the two traces is mixed. The coarse window is kept under `other_`, graded
    by the same functions, and listed by `fourth_table`. `m_vfall`, which only
    the `loaded` deck sweeps, is the sample's and times both."""
    fine = {(u.corner, u.temp): v for u, v in results.items() if u.variant == "return"}
    out = {}
    for u, v in results.items():
        if u.variant != "loaded":
            continue
        better = fine.get((u.corner, u.temp)) if v else None
        if v:
            own = fourth_window(v)
            v = {**{k: x for k, x in v.items() if k not in own}, **(fourth_window(better) if better else own),
                 **({OTHER + k: x for k, x in own.items()} if better else {})}
        out[u] = v
    return out


def other_trace(v):
    """The unit with the ungraded trace of its fourth dip in place, or None
    when only one trace exists."""
    own = {k.removeprefix(OTHER): x for k, x in v.items() if k.startswith(OTHER)}
    if not own:
        return None
    return {**{k: x for k, x in v.items() if not k.startswith((*FOURTH, OTHER))}, **own}


FOURTH_CHECKS = (("transitions", lambda v, vc: sequence_score(v, FOURTH_WAVE)),
                 ("band", lambda v, vc: band_score(v, FOURTH_WAVE)),
                 ("T6 / T7", step_score), ("T8", lambda v, vc: t8_score(v, vc, "rel4")))


def conflicts(v, vc):
    """Checks that one trace of the fourth dip passes and the other fails."""
    other = other_trace(v)
    if other is None:
        return None
    return [name for name, check in FOURTH_CHECKS if {check(v, vc), check(other, vc)} == {True, False}]


def summary(results):
    chosen = list(merged(results).items())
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


def percents(errors):
    return ", ".join(pct(e) for e in errors) or "none"


def readiness_table(rows):
    """One row per point and waveform: both voltage limits, and A's error at
    every event; the extremes while ready are a diagnostic, not the verdict."""
    out = ["## Readiness and A's band, per waveform", "",
           "`ready` is `ready` ≥ 0.5 × `VDD(t)`, read from 0.4 V on. R1's limit is \"never high "
           "below 0.86 V\", R2's \"never low above 0.955 V\"; DR-0003 registers both on the W-slow start "
           "and the descent, and the other waveforms are read against them as a report. Errors are A's "
           "`vref` against its value at the end of the 1.2 V hold of the same transient (on the dips, just "
           "before the first fall), at **every** rise of `ready`, every \"good\" of the comparator and every "
           "release (§2.5 released high) in the window, in time order. The band verdict uses all of them: "
           "one outside ±2 % is a miss, and a missing one leaves the rest unscored. The last column is a "
           "diagnostic over all samples with `ready` high and decides nothing.", "",
           "| Point (corner, °C) | Waveform | Lowest VDD with `ready` high (V) | R1 limit "
           "| Highest VDD with `ready` low (V) | R2 limit | `vref` error at `ready` rises "
           "| at comparator good | at release | Band (R3, R4) | Low side only "
           "| `vref` error while ready, min / max |",
           "|---|---|---:|---|---:|---|---|---|---|---|---|---|"]
    for u, v in rows:
        for wave in WAVES:
            w, name, final, _, _ = wave
            events = band_events(v, wave)
            settled = v.get(final)
            low, high = v.get(f"m_{w}_ref_min_ready"), v.get(f"m_{w}_ref_max_ready")
            span = ("n/a" if low is None or not high or not settled or low > NEVER
                    else f"{pct(low / settled - 1)} / {pct(high / settled - 1)}")
            band, side = (("n/a", "n/a") if w == "down" else
                          (LABEL[band_score(v, wave)], LABEL[band_score(v, wave, low_only=True)]))
            out.append(f"| {point(u)} | {name} | {volts(v.get(f'm_{w}_rdy_min_vdd'))} "
                       f"| {LABEL[ready_low_score(v, w)]} | {volts(v.get(f'm_{w}_nrdy_max_vdd'))} "
                       f"| {LABEL[ready_high_score(v, w)]} | {percents(events['rdy'])} "
                       f"| {percents(events['cmp'])} | {percents(events['rel'])} | {band} | {side} | {span} |")
    return out


def slow_table(rows):
    out = ["", "## W-slow: comparator decision, pin, trips", "",
           "The comparator's decision is its output crossing half the rail; the pin's release is "
           "`RST_N` leaving 0.20 V. `V_rise` is the bisected lowest level that releases within a "
           "1 ms hold; `V_fall` is the supply at the comparator's falling decision on the descent. T8 is "
           "from the rising trip to released high, for both limits, with the refined bracket and the "
           "10 ns trace around the release where they finished; leaving 0.20 V is reported beside it.", "",
           "| Point | Comparator good at (V) | `vref` error there | Pin leaves 0.20 V at (V) | `vref` error there "
           "| VDD at half-rail (V) | `V_rise` bracket (V) | T3 | `V_fall` (V) | Pin asserts at (V) "
           "| Hysteresis (mV) | T4 | Comparator / pin transitions | T4 count | Refined `V_rise` bracket (V) "
           "| Step across the release (µs) | Leaving 0.20 V (µs) | T8 released high (µs) | T8 |",
           "|---|---:|---:|---:|---:|---|---|---|---:|---:|---|---|---|---|---|---:|---|---|---|"]
    for u, v in rows:
        final = "m_slow_ref_final"
        leaving, high = t8_bounds(v, u.vdd, "ramp")
        view = t8_view(v, "ramp")
        out.append(
            f"| {point(u)} | {volts(v.get('m_up_cmp_vdd'))} | {pct(error(v, 'm_up_cmp_ref', final))} "
            f"| {volts(v.get('m_up_pin_vdd'))} | {pct(error(v, 'm_up_pin_ref', final))} "
            f"| {interval(base.release_rail(v, u.vdd, 'ramp'))} | {base.trip_bracket(v, 'vrise')} "
            f"| {LABEL[base.rising_score(v)]} | {volts(v.get('m_vfall'))} | {volts(v.get('m_vpin'))} "
            f"| {interval(base.hysteresis_interval(v), 1e3, 1)} "
            f"| {LABEL[base.interval_within(base.hysteresis_interval(v), base.HYS_MIN, base.HYS_MAX)]} "
            f"| {base.fmt(v.get('m_cmp_edges'), digits=0)} / {base.fmt(v.get('m_pin_edges'), digits=0)} "
            f"| {LABEL[base.sweep_score(v)]} | {interval((v.get('vrise_ramp_lo'), v.get('vrise_ramp_hi')) if 'vrise_ramp_hi' in v else None, digits=6)} "
            f"| {micro(view.get('m_ramp_step', 10e-6))} | {interval(leaving, 1e6)} | {interval(high, 1e6)} "
            f"| {LABEL[t8_score(v, u.vdd, 'ramp')]} |")
    return out


def fast_table(rows):
    out = ["", "## W-fast (0.12 V/µs to 1.2 V, 2 ms hold)", "",
           "Times are from the start of the ramp; it ends at 10 µs. Errors are against `vref` at "
           "the end of this transient's hold.", "",
           "| Point | `ready` at (µs) | `vref` error | Comparator good at (µs) | VDD there (V) | `vref` error "
           "| Pin leaves 0.20 V at (µs) | VDD there (V) | `vref` error | `V_rise` bracket (V) | T3 "
           "| Pin / comparator / ready transitions | Leaving 0.20 V (µs) | T8 released high (µs) | T8 |",
           "|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|---|---|---|"]
    for u, v in rows:
        final = "m_fast_ref_final"
        leaving, high = t8_bounds(v, u.vdd, "fast")
        counts = " / ".join(base.fmt(v.get(f"m_fast_{k}_edges"), digits=0) for k in ("pin", "cmp", "rdy"))
        out.append(
            f"| {point(u)} | {micro(v.get('m_fast_rdy_at'))} | {pct(error(v, 'm_fast_rdy_ref', final))} "
            f"| {micro(v.get('m_fast_cmp_at'))} | {volts(v.get('m_fast_cmp_vdd'))} "
            f"| {pct(error(v, 'm_fast_cmp_ref', final))} | {micro(v.get('m_fast_pin_at'))} "
            f"| {volts(v.get('m_fast_pin_vdd'))} | {pct(error(v, 'm_fast_pin_ref', final))} "
            f"| {base.trip_bracket(v, 'vrise_fast')} | {LABEL[base.rising_score(v, 'vrise_fast')]} "
            f"| {counts} | {interval(leaving, 1e6)} | {interval(high, 1e6)} "
            f"| {LABEL[t8_score(v, u.vdd, 'fast')]} |")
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
           "| Pin leaves 0.20 V at VDD (V) | `vref` error there | Leaving 0.20 V (µs) | T8 released high (µs) | T8 |",
           "|---|---|---:|---|---|---:|---:|---|---:|---:|---:|---|---|---|"]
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
                verdict = f"T6 / T7 {LABEL[step_score(v, u.vdd)]}"
                bottom, delay = v.get("m_4c_vdd"), base.assertion_delay(v, u.vdd, tag)
            else:
                verdict = f"T6 {LABEL[base.fault_score(v, u.vdd, tag)]}"
                bottom, delay = v.get(f"m_{tag}_vdd"), base.assertion_delay(v, u.vdd, tag)
            rel, final = f"rel{i}", next(w[2] for w in WAVES if w[0] == tag)
            leaving, high = t8_bounds(v, u.vdd, rel) if i > 1 else (None, None)
            t8 = LABEL[t8_score(v, u.vdd, rel)] if i > 1 else "n/a"
            out.append(
                f"| {point(u)} | {name} | {volts(bottom)} | {times} "
                f"| {volts(v.get(f'm_{tag}_ref_min'))} / {volts(v.get(f'm_{tag}_ref_max'))} "
                f"| {volts(v.get(f'm_{tag}_assert_vdd'))} | {micro(delay)} | {verdict} "
                f"| {volts(v.get(f'm_{rel}_cmp_vdd'))} | {volts(v.get(f'm_{rel}_pin_vdd'))} "
                f"| {pct(error(v, f'm_{rel}_pin_ref', final))} | {interval(leaving, 1e6)} | {interval(high, 1e6)} | {t8} |")
    return out


def event_text(events, since):
    """`R 0.9638 V @ 12.345 µs` for each event, timed from the window's reference."""
    return ", ".join(f"{kind} {volts(vdd)} V @ {(at - since) * 1e6:.3f} µs"
                     for kind, at, vdd in events) or "none"


def transition_table(rows):
    marks = run.dips_wave(loaded.VDD_V).marks
    since = {"up": 0.0, "fast": 0.0, "start": 0.0, "down": run.trips_wave(loaded.VDD_V).marks["sweep"][0],
             **{tag: marks[f"fall{i}"][0] for tag, i, _ in DIPS}}
    out = ["", "## Pin transitions, per waveform", "",
           "Every assertion (A, `RST_N` ≤ 0.20 V) and every crossing into released high (R, ≥ 0.5 × `VDD` "
           "and above 0.20 V) in each window, holds included, with `VDD` and the time from the start of the "
           "ramp, the descent or the dip's fall. Expected: R on a start, A on the descent, nothing on the "
           "1 µs dip, and on a fault one A before the supply returns and one R after. Each window is graded "
           "alone, so an extra event in one cannot make up for a missing one in another. An excursion is "
           "the pin above 0.20 V and back without a release; it is listed and not counted as a transition. "
           "A window runs to the next dip's fall.", "",
           "| Point | Waveform | Expected | Pin at the window's start | Transitions | Excursions ending at "
           "| `ready` / comparator rises | Verdict |", "|---|---|---|---|---|---|---|---|"]
    for u, v in rows:
        for wave in WAVES:
            w, name, _, _, expected = wave
            found = pin_sequence(v, w)
            initial, sequence, excursions = found or ("n/a", None, None)
            counts = " / ".join(base.fmt(v.get(f"m_{w}_n_{key}"), digits=0) for key in ("rdy", "cmp"))
            listed = ("no complete log" if sequence is None else event_text(sequence, since[w]))
            out.append(f"| {point(u)} | {name} | {' '.join(expected) or 'none'} | {initial} | {listed} "
                       f"| {'n/a' if excursions is None else event_text(excursions, since[w])} | {counts} "
                       f"| {LABEL[sequence_score(v, wave)]} |")
    return out


def floor_table(rows):
    """R5's floor on the three starts, with the pin leaving 0.20 V beside it."""
    out = ["", "## Release floor on the three starts (R5)", "",
           "A release is §2.5's released high (`RST_N` ≥ 0.5 × `VDD` and above 0.20 V). A pin already there "
           "when the window opens at 0.4 V is a release below the 0.92 V floor. The pin first leaving "
           "0.20 V is reported and decides nothing; a missing log or initial state is unscored.", "",
           "| Point | Start | Pin at 0.4 V | First leaves 0.20 V at VDD (V) | Released high at VDD (V) "
           "| Lowest VDD with the pin released (V) | Floor |", "|---|---|---|---:|---|---:|---|"]
    for u, v in rows:
        for w, name, *_ in (wave for wave in WAVES if wave[0] in STARTS):
            events = logged(v, w, "rel")
            listed = "no complete log" if events is None else ", ".join(volts(e["vdd"]) for e in events) or "none"
            out.append(f"| {point(u)} | {name} | {pin_state(v, w) or 'n/a'} | {volts(v.get(f'm_{w}_lv1_vdd'))} "
                       f"| {listed} | {volts(v.get(f'm_{w}_pin_min_vdd'))} | {LABEL[floor_score(v, w)]} |")
    return out


def fourth_table(rows):
    """Both traces of the fourth dip where both exist, each graded whole."""
    fall = run.dips_wave(loaded.VDD_V).marks["fall4"][0]
    pairs = [(u, v, other_trace(v)) for u, v in rows]
    pairs = [(u, v, other) for u, v, other in pairs if other]
    out = ["", "## Fourth dip: the two traces side by side", ""]
    if not pairs:
        return [*out, "No point has both traces: every fourth dip above is the `loaded` unit's own."]
    out += ["Every verdict elsewhere on the 0.40 V dip and its 12 V/s return is the `return` unit's, for the whole "
            "window. The `loaded` unit traced the same dip with a 2 µs return and a real third dip "
            "before it. It is graded here by the same functions and is never mixed in; a wrong sequence "
            "or an excursion in it still fails the all-waveform rows. A conflict is a check one trace "
            "passes and the other fails.", "",
            "| Point | Trace | Pin at the fall | Settled `vref` (V) | Largest step, hold / return (µs) "
            "| Transitions (from the fall) | Transitions | Band | T6 / T7 | T8 | Conflict |",
            "|---|---|---|---:|---|---|---|---|---|---|---|"]
    for u, v, other in pairs:
        differ = ", ".join(conflicts(v, u.vdd)) or "none"
        for name, trace in (("`return`, graded", v), ("`loaded`", other)):
            found = pin_sequence(trace, "4c")
            verdicts = " | ".join(LABEL[check(trace, u.vdd)] for _, check in FOURTH_CHECKS)
            out.append(f"| {point(u)} | {name} | {pin_state(trace, '4c') or 'n/a'} | {volts(trace.get('m_4c_ref_final'))} "
                       f"| {micro(trace.get('m_4c_hold_step'))} / {micro(trace.get('m_rel4_step'))} "
                       f"| {'no complete log' if found is None else event_text(found[1], fall)} | {verdicts} | {differ} |")
    return out


def control_table(results):
    yes = {True: "yes", False: "no", None: "unscored"}
    out = ["", "## Control: the gate bypassed", "",
           "`bypass` wires the comparator to A's `vref` and leaves everything else, the detector "
           "included, in the deck. It fails as required only on positive evidence of an early \"good\": the "
           "comparator or the pin measured high on the cold W-slow **upward** ramp, from 0.4 V inclusive, "
           "with `VDD` below 0.92 V. A control whose signals stay low, or that only chatters, did not fail. "
           f"The descent (either signal high with `VDD` below {GOOD_FLOOR:.2f} V, which is 0.92 V less the widest "
           "hysteresis T4 allows) and the transition count of the round trip are graded in their own "
           "columns and do not enter the control's verdict. The row below each control is the same point "
           "with the qualifier active, graded by the same functions.", "",
           "| Unit | Lowest VDD on the way up with comparator high (V) | with pin high (V) "
           "| Early good on the way up | Comparator first rises at (V) | `vref` error there "
           "| Lowest VDD on the descent with comparator high (V) | with pin high (V) | Descent high below "
           f"{GOOD_FLOOR:.2f} V | Comparator / pin transitions | One release, one assertion | Control |",
           "|---|---:|---:|---|---:|---:|---:|---:|---|---|---|---|"]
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
                       else {True: "early good", False: "no early good", None: "unscored"}[score])
            out.append(
                f"| {unit.uid} | {volts(values.get('m_up_cmp_min_vdd'))} | {volts(values.get('m_up_pin_min_vdd'))} "
                f"| {yes[score]} | {volts(values.get('m_up_cmp_vdd'))} "
                f"| {pct(error(values, 'm_up_cmp_ref', 'm_slow_ref_final'))} "
                f"| {volts(values.get('m_down_cmp_min_vdd'))} | {volts(values.get('m_down_pin_min_vdd'))} "
                f"| {yes[descent_good_score(values)]} "
                f"| {base.fmt(values.get('m_cmp_edges'), digits=0)} / {base.fmt(values.get('m_pin_edges'), digits=0)} "
                f"| {LABEL[base.sweep_score(values)]} | {verdict} |")
    controls = sum(u.variant in loaded.CONTROL_VARIANTS for u in results)
    out += ["", f"{tally.count(True)} of {len(tally)} verified controls show the early good on the way up; "
            f"{tally.count(False)} do not and {tally.count(None)} are unscored; "
            f"{controls - len(tally)} have no verified run."]
    return out


def in_t_set(u) -> bool:
    """Section 2.2's T-set at k_C = 1 is G81: nine corners with at most one
    family off typical, on `cap_typ`. The all-family joints are not in it."""
    sections, typical = (dict(zip(FAMILIES, resolve_corners([name])[0].sections)) for name in (u.corner, "tt"))
    off = [family for family in FAMILIES if sections[family] != typical[family]]
    return loaded.KC == 1.0 and len(off) <= 1 and "cap" not in off


def section_lines() -> list[str]:
    """The model sections each corner of the grid loads, from the corner table."""
    out = []
    for at, family in enumerate(FAMILIES):
        users: dict[str, list[str]] = {}
        for corner in resolve_corners(list(loaded.CORNERS)):
            users.setdefault(corner.sections[at], []).append(corner.name)
        out.append(f"  - `{Path(run.PDK['family_libs'][family]).name}`: "
                   + "; ".join(f"`{section}` at {', '.join(f'`{c}`' for c in names)}"
                               for section, names in users.items()) + ".")
    return out


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def markdown(results, unfinished, jobs, aborted, record_id, subset_reason=None) -> str:
    rows = [(u, v) for u, v in merged(results).items() if v]
    fine = [v for u, v in results.items() if u.variant == "return"]
    ran, total = sum(bool(v) for v in results.values()), len(results)
    points = sum(u.variant == "loaded" for u in results)
    asked = [u for u in results if u.variant == "loaded" and in_t_set(u)]
    extra = [u for u in results if u.variant == "loaded" and not in_t_set(u)]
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
        f"{loaded.CONTROL_TEMP} °C, {sum(u.variant == 'bypass' for u in results)} units. Model sections by corner "
        "(`cap_bcs` and `cap_wcs` include the same model files as `cap_typ` and add no spread, spec section 2.2):",
        *section_lines(),
        f"- Supply: every waveform ends at {loaded.VDD_V:g} V from an ideal source; 1.08 and 1.32 V were not run.",
        f"- Capacitor scale k_C = {loaded.KC:g} only: `XCF` and `XC2` at their committed size. The "
        "qualifier's `XCD` is at its committed size too, and the bench has no scale for it.",
        "- Load: 10 pF to ground and 100 kΩ to the supply on `RST_N`. Nothing loads `vref` but the "
        "qualifier and the comparator.",
        "- Every transient starts discharged (`uic`); no `.ic`, no `.nodeset`.",
        "- Time steps: 10 µs on the W-slow round trip, 20 µs in its bisection; "
        f"{loaded.FAST_STEP.replace('n', ' ns')} on W-fast and its bisection; on the dips 2 µs, "
        "with 10 ns inside each dip window (100 ns before the fall to 10 µs after the return). "
        "Bisection: 8 halvings of 0.60 to 1.30 V (2.7 mV), a 1 ms hold at each level. For T8 on the "
        f"W-slow start: {loaded.REFINE_ITERS} further halvings (10.7 µV, 0.9 µs) and a second trace with 10 ns steps "
        f"within ±{loaded.REFINE_HALF_S * 1e6:.0f} µs of the release.",
        "- 12 V/s return from 0.4 V: 2 µs steps in the `loaded` units. "
        + (f"The `return` units run the same circuit and dips again with that return at 10 ns and its own "
           f"16-halving bracket, in decks of their own because of their length; "
           f"{sum(bool(v) for v in fine)} of {len(fine)} are verified. T8 on that edge reads them, and is "
           "unscored for resolution at a point without one. Their third dip is a flat rail, so the whole fourth "
           "window is read from one trace or the other, never from both." if fine else
           "Fine return **off**: T8 on that edge is unscored for resolution."),
        base.verified_unit_line([u.uid for u, v in results.items() if v]),
        "", f"## Counts (`loaded`, {len(rows)} verified of {points} points)", "", *summary(results), "",
        *readiness_table(rows), *slow_table(rows), *fast_table(rows), *dip_table(rows),
        *floor_table(rows), *transition_table(rows), *fourth_table(rows), *control_table(results),
        "", "## Not covered", "",
        "- Supplies of 1.08 and 1.32 V, k_C 0.794 and 1.206, the joint `ss`/`ff` × resistor "
        "extremes and the `W-100us`, `W-1ms`, `W-10ms` ramps of the T-set: not run. T3, T4 and T8 "
        f"have a verified unit at {sum(in_t_set(u) for u, _ in rows)} of the T-set's 315 points ({len(asked)} were "
        f"asked for) and are read on two of its five rates. The other {points - len(asked)} points asked for "
        f"(`{'`, `'.join(dict.fromkeys(u.corner for u in extra))}`, {sum(not in_t_set(u) for u, _ in rows)} verified) "
        "move every family at once at nominal k_C; they are extra to the T-set.",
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
