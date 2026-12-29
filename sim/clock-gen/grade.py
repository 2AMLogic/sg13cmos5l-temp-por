"""Grade the actual ngspice time points at the settled rail (no resampling)."""
from array import array
from bisect import bisect_left
from dataclasses import dataclass
from itertools import combinations, pairwise
import math
import re
from statistics import median

VECTORS = ("time", "v(vdd)", "v(xdut.osc)", "v(chop)", "v(p1)", "v(p2)", "v(p3)",
           "i(vdd)", "i(vld)")
PHASES = ("v(p1)", "v(p2)", "v(p3)")


def read_raw(raw_bytes):
    head, marker, data = raw_bytes.partition(b"\nBinary:\n")
    fields = dict(line.split(":", 1) for line in head.decode().splitlines() if ":" in line)
    if not marker or fields.get("Flags", "").strip() != "real":
        raise ValueError("expected real binary ngspice waveform")
    names = re.findall(r"^\s*\d+\s+(\S+)\s+\S+", head.decode(), re.M)
    if (len(names) != int(fields["No. Variables"]) or set(names) != set(VECTORS)
            or len(data) != 8 * len(names) * int(fields["No. Points"])):
        raise ValueError("missing vectors or incomplete waveform payload")
    values = array("d")
    values.frombytes(data)
    return {name: values[i::len(names)] for i, name in enumerate(names)}


@dataclass(frozen=True)
class Edge:
    t: float       # interpolated crossing
    lo: float      # actual samples bracketing the crossing
    hi: float
    rising: bool


def crossings(t, y, level):
    edges = []
    for i in range(1, len(t)):
        a, b = y[i - 1], y[i]
        if (a < level) != (b < level):
            lo, hi = t[i - 1], t[i]
            edges.append(Edge(lo + (level - a) * (hi - lo) / (b - a), lo, hi, b > a))
    return edges


def at(t, y, when):
    j = bisect_left(t, when, 1)
    fraction = (when - t[j-1]) / (t[j] - t[j-1])
    return y[j-1] + fraction * (y[j] - y[j-1])


def mean_current(t, y, lo, hi):
    """Trapezoidal integral with interpolation at both rotation boundaries."""
    i, j = bisect_left(t, lo), bisect_left(t, hi)
    samples = [(lo, at(t, y, lo)), *zip(t[i:j], y[i:j]), (hi, at(t, y, hi))]
    return sum((b-a) * (u+v) / 2 for (a, u), (b, v) in pairwise(samples)) / (hi-lo)


def currents(t, y, p1_rises):
    total = [-v for v in y["i(vdd)"]]
    generator = [a - b for a, b in zip(total, y["i(vld)"])]
    result = {"generator_pp_uA": (max(generator) - min(generator)) * 1e6,
              "supply_pp_uA": (max(total) - min(total)) * 1e6}
    rotations = 1
    while 2 * rotations < len(p1_rises):
        hi = p1_rises[-1]
        lo = p1_rises[-1 - 2 * rotations]
        half = p1_rises[-1 - rotations]
        a = mean_current(t, generator, half, hi)
        b = mean_current(t, generator, lo, hi)
        a_total = mean_current(t, total, half, hi)
        b_total = mean_current(t, total, lo, hi)
        converged = abs(a - b) <= 0.01 * abs(b) and abs(a_total - b_total) <= 0.01 * abs(b_total)
        result.update(rotations=2 * rotations, generator_mean_uA=b * 1e6,
                      supply_mean_uA=b_total * 1e6,
                      converged_1pct=converged)
        if converged:
            break
        rotations *= 2
    return result


def overlap(t, y, level):
    """Simultaneously high phases over the whole saved trace, not just at handovers.

    Returns the longest interpolated overlap (s) of any phase pair, and whether
    any actual solver point has two phases high.
    """
    sampled = any(sum(v >= level for v in values) > 1 for values in zip(*(y[n] for n in PHASES)))
    longest = 0.0
    for first, second in combinations(PHASES, 2):
        run = 0.0
        for i in range(1, len(t)):
            lo, hi = 0.0, 1.0   # fraction of this interval with both phases high
            for name in (first, second):
                a, b = y[name][i-1], y[name][i]
                if a < level and b < level:
                    hi = lo
                elif a < level:
                    lo = max(lo, (level - a) / (b - a))
                elif b < level:
                    hi = min(hi, (level - a) / (b - a))
            if hi <= lo:
                run = 0.0
                continue
            piece = (hi - lo) * (t[i] - t[i-1])
            run = run + piece if lo == 0 else piece
            longest = max(longest, run)
            if hi < 1:
                run = 0.0
    return longest, sampled


def extrapolate(outer, inner):
    """Extend one period, propagating both crossing brackets."""
    return Edge(2*outer.t - inner.t, 2*outer.lo - inner.hi, 2*outer.hi - inner.lo, True)


def handovers(point, t, y, edges):
    """Every phase handover in the window as (time, new phase, fall, rise).

    Returns (observed, None), or (None, reason) if the rotation is broken. A
    handover cut by either end of the window is left out of the statistics.
    """
    level = point.volts / 2
    # One extrapolated period at each end catches edges beyond the outer chop rises.
    chop = [e for e in edges["v(chop)"] if e.rising]
    clocks = [extrapolate(chop[0], chop[1]), *chop, extrapolate(chop[-1], chop[-2])]
    interior = range(2, len(clocks) - 2)
    ends = (0, 1, len(clocks) - 2, len(clocks) - 1)
    # Interior crossings bound the possible phase delays at the window ends.
    # The solver's maximum step can be much larger than the actual brackets.
    observed = []
    offsets = {False: [], True: []}
    max_gap = 0.0
    for k in (*interior, *ends):
        clk = clocks[k].t
        left = max(t[0], (clocks[k-1].t + clk)/2) if k else t[0]
        right = min(t[-1], (clk + clocks[k+1].t)/2) if k + 1 < len(clocks) else t[-1]
        if right <= left:
            continue
        transitions = sorted(((e, n) for n in PHASES for e in edges[n] if left < e.t <= right),
                             key=lambda item: item[0].t)
        fall = [(e, n) for e, n in transitions if not e.rising]
        rise = [(e, n) for e, n in transitions if e.rising]
        # No chop rise was observed for an extrapolated clock, so its handover is
        # legitimate only if the driving edge can lie outside the saved window.
        if k in (0, len(clocks) - 1):
            for e, _ in transitions:
                delays = offsets[e.rising]
                if k == 0:
                    outside = e.lo - max(hi for lo, hi in delays) < t[0]
                else:
                    outside = e.hi - min(lo for lo, hi in delays) > t[-1]
                if not outside:
                    return None, "phase handover without an observed chop edge"
        if k in interior:
            outgoing = [n for n in PHASES if at(t, y[n], left) >= level]
            incoming = [n for n in PHASES if at(t, y[n], right) >= level]
            if len(outgoing) != 1 or len(incoming) != 1 or len(transitions) != 2:
                return None, "missing one-hot state or extra phase transitions"
        else:
            if len(transitions) > 2 or len(fall) > 1 or len(rise) > 1:
                return None, "extra phase transitions at window end"
            if len(transitions) < 2:
                # Accept a partial handover only if the window can have cut it.
                if fall:
                    cut = fall[0][0].hi + max_gap > t[-1]
                elif rise:
                    cut = rise[0][0].lo - max_gap < t[0]
                else:
                    delays = offsets[False] + offsets[True]
                    cut = (clocks[k].lo + min(lo for lo, hi in delays) < t[0]
                           or clocks[k].hi + max(hi for lo, hi in delays) > t[-1])
                if not cut:
                    return None, "missing handover at window end"
                continue
            outgoing, incoming = [n for _, n in fall], [n for _, n in rise]
            if not fall or not rise:
                return None, "wrong phase edges at handover"
        old, new = PHASES.index(outgoing[0]), PHASES.index(incoming[0])
        if new != (old+1) % 3:
            return None, f"wrong phase order p{old+1} -> p{new+1}"
        if (len(fall) != 1 or len(rise) != 1
                or fall[0][1] != outgoing[0] or rise[0][1] != incoming[0]):
            return None, "wrong phase edges at handover"
        (down, _), (up, _) = fall[0], rise[0]
        if k in interior:
            for edge in (down, up):
                offsets[edge.rising].append((edge.lo - clocks[k].hi, edge.hi - clocks[k].lo))
            max_gap = max(max_gap, up.hi - down.lo, down.hi - up.lo)
        observed.append((clk, new+1, down, up))
    return sorted(observed, key=lambda item: item[0]), None


def grade(point, y):
    t = y["time"]
    if (len(t) < 2 or any(len(v) != len(t) or not all(map(math.isfinite, v)) for v in y.values())
            or any(b <= a for a, b in pairwise(t))):
        return {"status": "not scored", "reason": "invalid time series"}
    if (abs(t[-1] - point.stop) > 1e-13 or abs(t[0] - point.start) > point.step_s * 1.001
            or any(b - a > point.step_s * 1.001 for a, b in pairwise(t))):
        return {"status": "not scored", "reason": "incomplete steady window", "last_s": t[-1]}
    if max(abs(v - point.volts) for v in y["v(vdd)"]) > 0.002:
        return {"status": "fail", "reason": "supply did not hold its rail"}
    edges = {name: crossings(t, y[name], point.volts / 2) for name in ("v(xdut.osc)", "v(chop)", *PHASES)}
    rises = {name: [e.t for e in events if e.rising] for name, events in edges.items()}
    chop, osc = rises["v(chop)"], rises["v(xdut.osc)"]
    result = {"status": "fail", "samples": len(t), "last_s": t[-1],
              **currents(t, y, rises["v(p1)"])}
    for name, events in [("osc", osc), ("chop", chop)]:
        if len(events) < 5:
            return {**result, "reason": f"fewer than five {name} rises"}
        intervals = [b-a for a, b in pairwise(events)]
        result[name + "_kHz"] = (len(events)-1) / (events[-1]-events[0]) / 1e3
        if max(*intervals, events[0]-t[0], t[-1]-events[-1]) > 1.5 * median(intervals):
            return {**result, "reason": f"{name} stopped or missed a period"}
    # A divide-by-two clock, with both inputs swinging at least from 20% to 80%.
    for name, events in edges.items():
        for a, b in pairwise(events):
            i, j = bisect_left(t, a.t), bisect_left(t, b.t)
            pulse = y[name][i:j]
            if not pulse or (max(pulse) < .8 * point.volts if a.rising else min(pulse) > .2 * point.volts):
                return {**result, "reason": f"runt pulse on {name}"}
    if any(bisect_left(osc, b) - bisect_left(osc, a) != 2 for a, b in pairwise(chop)):
        return {**result, "reason": "oscillator does not divide by two"}

    # Each chop rise advances the one-hot phase.
    worst, sampled = overlap(t, y, point.volts / 2)
    result["worst_overlap_ns"] = worst * 1e9
    if sampled:
        result["nonoverlap"] = "overlap"
    observed, broken = handovers(point, t, y, edges)
    if broken:
        return {**result, "reason": broken}
    sequence = [new for _, new, _, _ in observed]
    gaps = [(rise.t - fall.t) * 1e9 for _, _, fall, rise in observed]
    clearance = [(rise.lo - fall.hi) * 1e9 for _, _, fall, rise in observed]
    upper = [(rise.hi - fall.lo) * 1e9 for _, _, fall, rise in observed]
    if len(set(sequence)) < 3:
        return {**result, "reason": "incomplete phase rotation"}
    result.update(status="pass", phase_order=sequence[:3], handovers=len(gaps),
                  min_gap_ns=min(gaps), max_gap_ns=max(gaps),
                  min_bracket_gap_ns=min(clearance),
                  nonoverlap="resolved" if min(clearance) >= 0 else "unresolved")
    if sampled or min(upper) < 0:
        result.update(status="fail", nonoverlap="overlap", reason="overlapping phases at VDD/2")
    elif min(clearance) < 0:
        result.update(status="not scored", reason="unresolved phase handover at VDD/2")
    return result


if __name__ == "__main__":
    # Replay a completed archived waveform without the PDK or simulator.
    import argparse
    import gzip
    import hashlib
    import json
    from pathlib import Path
    from campaign import Point

    parser = argparse.ArgumentParser(description="Regrade one archived clock waveform")
    parser.add_argument("record", type=Path)
    parser.add_argument("point")
    parser.add_argument("waveform", type=Path, help="ngspice binary raw file or raw.gz")
    args = parser.parse_args()
    row = json.loads(args.record.read_text())["points"][args.point]
    if row["status"] == "not scored":
        parser.exit(2, f"not scored: {row['reason']}\n")
    data = args.waveform.read_bytes()
    if args.waveform.suffix == ".gz":
        data = gzip.decompress(data)
    if hashlib.sha256(data).hexdigest() != row["raw_sha256"]:
        parser.exit(2, "waveform does not match the record\n")
    verdict = grade(Point(**row["point"]), read_raw(data))
    print(json.dumps(verdict, indent=2, allow_nan=False))
    raise SystemExit({"pass": 0, "fail": 1, "not scored": 2}[verdict["status"]])
