"""Grade the campaign's klt report and write an append-only record (issue #3).

Called by ``campaign.py record``. A measurement that is absent makes its point
``not scored``; it is never counted as a pass.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import re
import subprocess

import campaign as c

TOL = 0.02                     # reference error allowed against its own 1.2 V value
WINDOW = (0.92, 1.06)          # spec T3, proposed
MEAS_RE = re.compile(r"^(\w+)\s*=\s*([-+]?\d\.\d+[eE][-+]?\d+)", re.M)


def collect() -> tuple[dict, dict]:
    report = json.loads((c.BUILD / "report.json").read_text())
    by_id = {u["id"]: u for u in report["units"]}
    out_root = c.BUILD / "out"
    # The worker's own PDK stamp must name the pinned commit, or nothing is scored.
    pin = json.loads((c.HERE.parent / "pdk.json").read_text())["source"]["commit"]
    worker = report["environment"]["remote"]["worker_environment"]["pdk"]["stamp_text"]
    if worker != f"store:{pin}":
        raise SystemExit(f"worker PDK stamp {worker!r} is not the pin {pin}")
    points = {}
    for uid, name, cand, control, corner, temp, _, _, meas in c.units():
        unit = by_id.get(uid)
        values, status = {}, "absent from report"
        if unit:
            # Judged on the engine's own exit: klt's --require-pdk-match cannot
            # compare without a client stamp and marks every unit "error"; the
            # stamp is checked above instead.
            ran = unit["exit_code"] == 0 and not unit["timed_out"]
            status = "pass" if ran else (
                f"ngspice exit {unit['exit_code']}, timed out {unit['timed_out']}")
            stream = out_root / uid / "stdout.bin"
            if status == "pass" and stream.is_file():
                found = dict(MEAS_RE.findall(stream.read_text(errors="replace")))
                wanted = [m["name"] for m in meas]
                values = {k: float(found[k]) for k in wanted if k in found}
                if len(values) != len(wanted):
                    status = "missing: " + " ".join(k for k in wanted if k not in found)
        points[uid] = {
            "group": name, "candidate": cand, "control": control, "corner": corner,
            "temp_c": temp, "status": status, "values": values,
            "deck_sha256": unit.get("deck_sha256") if unit else None,
            "stdout_sha256": unit.get("stdout_sha256") if unit else None,
        }
    return report, points


def dc_rows(points: dict, cand: str) -> dict:
    """``(corner, temp) -> {ref, lowest_v, idd}`` or ``None`` when not scored."""
    rows = {}
    for corner in c.CORNERS:
        for temp in c.TEMPS:
            p = next(p for p in points.values() if p["group"] == f"{cand}_dc"
                     and p["corner"] == corner and p["temp_c"] == temp)
            if p["status"] != "pass":
                rows[corner, temp] = None
                continue
            v = p["values"]
            ref = v["v120"]
            lowest = None
            for s in reversed(c.SWEEP):            # contiguous from the top down
                if abs(v[f"v{round(s * 100):03d}"] / ref - 1) > TOL:
                    break
                lowest = s
            rows[corner, temp] = {
                "ref": ref, "lowest_v": lowest, "idd_ua": -v["idd"] * 1e6,
                "err": {s: v[f"v{round(s * 100):03d}"] / ref - 1
                        for s in (0.80, 0.84, 0.88, 0.92, 1.00, 1.08, 1.32)}}
    return rows


def judge(p: dict, ref: float | None, keys: list[str]) -> str:
    if p["status"] != "pass" or ref is None:
        return "not scored"
    return "pass" if all(abs(p["values"][k] / ref - 1) <= TOL for k in keys) else "fail"


def startup_table(points: dict, rows: dict, cand: str) -> list[str]:
    out = ["| Run | pass | fail | not scored | worst error at the graded times | "
           "worst error at the VDD = 0.92 V crossing |", "|---|---|---|---|---|---|"]
    groups = [f"{cand}_{r}_{lv}" for r in c.RATES for lv in c.LEVELS]
    groups += [f"{cand}_dip"] + [f"{cand}_ctl_{r}" for r in c.RATES]
    for g in groups:
        keys = (["before", "dip1_after_1m", "dip2_after_1m"] if g.endswith("dip")
                else ["after_1m", "after_2m"])
        tally = {"pass": 0, "fail": 0, "not scored": 0}
        worst, cross = [], []
        for p in points.values():
            if p["group"] != g:
                continue
            row = rows[p["corner"], p["temp_c"]]
            ref = row["ref"] if row else None
            tally[judge(p, ref, keys)] += 1
            if p["status"] == "pass" and ref:
                where = f"{p['corner']} {p['temp_c']} °C"
                worst.append(max((p["values"][k] / ref - 1, where) for k in keys))
                worst.append(min((p["values"][k] / ref - 1, where) for k in keys))
                if "at_0v92" in p["values"]:
                    cross.append((p["values"]["at_0v92"] / ref - 1, where))

        def fmt(items):
            if not items:
                return "n/a"
            e, where = max(items, key=lambda i: abs(i[0]))
            return f"{100 * e:+.2f} % ({where})"

        label = g[2:] + (" (control: startup removed)" if "_ctl_" in g else "")
        out.append(f"| {label} | {tally['pass']} | {tally['fail']} | "
                   f"{tally['not scored']} | {fmt(worst)} | {fmt(cross)} |")
    return out


def summary(rows: dict) -> list[str]:
    good = {k: r for k, r in rows.items() if r}
    lo = min(good, key=lambda k: good[k]["ref"])
    hi = max(good, key=lambda k: good[k]["ref"])
    vlo, vhi = good[lo]["ref"], good[hi]["ref"]
    half = (vhi - vlo) / (vhi + vlo)
    allowed = (WINDOW[1] - WINDOW[0]) / (WINDOW[1] + WINDOW[0])
    ratio = (WINDOW[0] + WINDOW[1]) / (vlo + vhi)
    floor = [r["lowest_v"] for r in good.values()]
    worst_floor = None if None in floor else max(floor)
    typ = good.get(("tt", 27))
    return [
        f"- Scored DC points: {len(good)} of {len(rows)}.",
        f"- Reference at 1.2 V, `tt` 27 °C: {typ['ref']:.4f} V." if typ else
        "- `tt` 27 °C not scored.",
        f"- Spread at 1.2 V: {vlo:.4f} V ({lo[0]}, {lo[1]} °C) to {vhi:.4f} V "
        f"({hi[0]}, {hi[1]} °C), ±{100 * half:.2f} % of mid-range.",
        f"- Highest 'lowest in-tolerance supply' over the points: "
        f"{'not reached' if worst_floor is None else f'{worst_floor:.2f} V'}.",
        f"- With an ideal divider of {ratio:.4f} × V_ref the trip would span "
        f"{ratio * vlo:.3f} to {ratio * vhi:.3f} V; window {WINDOW[0]} to {WINDOW[1]} V "
        f"(±{100 * allowed:.2f} %), leaving ±{100 * (allowed - half):.2f} % for the "
        f"comparator, divider and mismatch.",
        f"- Supply current at 1.2 V: {min(r['idd_ua'] for r in good.values()):.2f} to "
        f"{max(r['idd_ua'] for r in good.values()):.2f} µA.",
    ]


def behaviour(points: dict, rows: dict, cand: str) -> list[str]:
    """What a reset path would see: early "good" below the trip, settling, controls."""
    good = {k: r for k, r in rows.items() if r}
    refs = [r["ref"] for r in good.values()]
    k = (WINDOW[0] + WINDOW[1]) / (min(refs) + max(refs))
    early = []
    for (corner, temp), r in good.items():
        v = next(p for p in points.values() if p["group"] == f"{cand}_dc"
                 and p["corner"] == corner and p["temp_c"] == temp)["values"]
        # supplies an ideal comparator calls good although this die's own trip is higher
        false = [s for s in c.SWEEP
                 if s < k * r["ref"] - 0.015 and s >= k * v[f"v{round(s * 100):03d}"]]
        if false:
            early.append((max(false), corner, temp))
    out = ["", "### Ideal divider and ideal comparator against this reference (DC)", "",
           f"Comparator says good when `VDD >= {k:.4f} * V_ref(VDD)`. Own trip = that "
           "factor times the 1.2 V value. Points where it also says good at a swept supply "
           f"more than 15 mV below the own trip: {len(early)} of {len(good)}. "
           "Supplies below 0.80 V were not swept."]
    if early:
        out += ["", "| Corner | °C | highest early-good supply (V) |", "|---|---|---|"]
        out += [f"| {cn} | {t} | {s:.2f} |" for s, cn, t in sorted(early, reverse=True)]
    out += ["", "### Settling on the fast ramp (error against the 1.2 V value)", "",
            "| Run | time | most negative | most positive | points beyond tolerance |",
            "|---|---|---|---|---|"]
    for level, keys in (("1v20", ["at_0v92", "after_1u", "after_10u"]),
                        ("0v92", ["after_1u", "after_10u"])):
        for key in keys:
            errs = [p["values"][key] / rows[p["corner"], p["temp_c"]]["ref"] - 1
                    for p in points.values()
                    if p["group"] == f"{cand}_fast_{level}" and p["status"] == "pass"
                    and rows[p["corner"], p["temp_c"]]]
            when = ("VDD crosses 0.92 V" if key == "at_0v92"
                    else f"{key[6:-1]} µs after ramp end")
            out.append(f"| fast_{level} | {when} | {100 * min(errs):+.1f} % | "
                       f"{100 * max(errs):+.1f} % | "
                       f"{sum(abs(e) > TOL for e in errs)} of {len(errs)} |")
    out += ["", "### Where the control fails", ""]
    for ramp in c.RATES:
        failed = [f"{p['corner']} {p['temp_c']} °C" for p in points.values()
                  if p["group"] == f"{cand}_ctl_{ramp}"
                  and judge(p, (rows[p["corner"], p["temp_c"]] or {}).get("ref"),
                            ["after_1m", "after_2m"]) == "fail"]
        out.append(f"- `{ramp}`: {', '.join(failed) or 'nowhere'}. Elsewhere the "
                   "simulated circuit starts without the branch.")
    return out


def write_record() -> int:
    report, points = collect()
    env = report.get("environment", {})
    remote = env.get("remote", {})
    pdk = json.loads((c.HERE.parent / "pdk.json").read_text())["source"]["commit"]
    sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=c.ROOT,
                         capture_output=True, text=True, check=True).stdout.strip()
    now = datetime.datetime.now(datetime.timezone.utc)
    rid = f"{now:%Y%m%d-%H%M%S}-{sha}"

    snapshot = "".join(f"* ===== design/{n}.spice =====\n{c.fragment(k)}"
                       for k, n in c.CANDIDATES.items())
    hashes = {f"design/{n}.spice": hashlib.sha256(c.fragment(k).encode()).hexdigest()
              for k, n in c.CANDIDATES.items()}
    hashes.update({f"design/{n}.spice without the startup output device":
                   hashlib.sha256(c.fragment(k, True).encode()).hexdigest()
                   for k, n in c.CANDIDATES.items()})

    md = [f"# Reset-reference campaign {rid}", "",
          "Issue #3. Graded against a **proposed** target (spec T3); nothing here is "
          "ratified.", "",
          "## Provenance", "",
          f"- PDK: IHP-Open-PDK `{pdk}`",
          f"- Simulator: ngspice {env.get('engine_version')} on the klt batch fleet, job "
          f"`{remote.get('job_id')}`, klt {env.get('klt_version')}",
          f"- Worker PDK stamp: "
          f"`{remote['worker_environment']['pdk']['stamp_text']}` (checked against the pin "
          "by `record.py`)",
          f"- Units: {report.get('unit_count')} run; "
          f"{sum(p['status'] == 'pass' for p in points.values())} finished with every "
          "measurement",
        "- Netlist SHA-256:"]
    md += [f"  - `{k}`: `{v}`" for k, v in hashes.items()]
    md += [f"- Circuits: `netlist-snapshots/{rid}.spice`. Testbench: `campaign.py`. "
           f"Every value and per-deck hash: `records/{rid}.json`.",
           "- `klt`'s own report marks every unit `error` "
           "(`pdk_stamp_not_comparable`): the job was submitted with "
           "`--require-pdk-match` and this checkout has no client PDK stamp.",
           "- Regenerate: `python3 reset-ref/campaign.py submit && "
           "python3 reset-ref/campaign.py record` from `sim/`.", "",
           "## Conditions", "",
           "Sections run, written MOS / resistor / PNP (capacitor `cap_typ` throughout; "
           "no capacitor model is instantiated):", "",
           "| Corner | MOS | Resistor | PNP |", "|---|---|---|---|"]
    md += [f"| {n} | {s[0]} | {s[1]} | {s[3]} |"
           for n in c.CORNERS for s in [c.hc.CORNERS[n].sections]]
    md += ["",
           "Temperatures −40, 27, 125 °C. **No mismatch is modelled**: these are "
           "non-mismatch sections, and `pnpMPA` has no mismatch model at all.", "",
           f"Tolerance: ±{100 * TOL:.0f} % of the same corner and temperature's value at "
           "1.2 V. DC: supply swept down from 1.32 to 0.80 V in 10 mV steps. Ramps: "
           "0.12 V/µs (`fast`) and 12 V/s (`slow`) from 0 V to 1.2 V or 0.92 V, held "
           "2 ms, graded at 1 ms and 2 ms after the ramp ends. Dip: two 100 µs dips to "
           "0.30 V with 125 ns falls, returning at the fast and then the slow rate; "
           "graded before the dips and 1 ms after each return. No `.ic` or `.nodeset`."]
    for cand, label in (("A", "pnpMPA PTAT core plus divided junction"),
                        ("B", "MOS weak-inversion threshold reference")):
        rows = dc_rows(points, cand)
        md += ["", f"## Candidate {cand}: {label}", ""] + summary(rows)
        md += ["", "### Error against supply (DC), per corner and temperature", "",
               "V_ref is the value at 1.2 V. Errors are relative to it. `lowest` is the "
               "lowest supply from which every swept point up to 1.32 V is in tolerance.",
               "",
               "| Corner | °C | V_ref (V) | 0.80 | 0.84 | 0.88 | 0.92 | 1.00 | 1.08 | "
               "1.32 | lowest (V) |", "|---" * 11 + "|"]
        for (corner, temp), r in rows.items():
            if not r:
                md.append(f"| {corner} | {temp} | not scored " + "| " * 8 + "|")
                continue
            errs = " | ".join(f"{100 * e:+.1f} %" for e in r["err"].values())
            low = "none" if r["lowest_v"] is None else f"{r['lowest_v']:.2f}"
            md.append(f"| {corner} | {temp} | {r['ref']:.4f} | {errs} | {low} |")
        md += ["", "### Startup and dip", ""] + startup_table(points, rows, cand)
        md += behaviour(points, rows, cand)
    bad = {u: p["status"] for u, p in points.items() if p["status"] != "pass"}
    md += ["", "## Points not scored", ""]
    md += [f"- `{u}`: {s}" for u, s in bad.items()] or ["None."]

    for sub in ("records", "netlist-snapshots"):
        (c.HERE / sub).mkdir(exist_ok=True)
    with open(c.HERE / "records" / f"{rid}.md", "x") as fh:
        fh.write("\n".join(md) + "\n")
    with open(c.HERE / "records" / f"{rid}.json", "x") as fh:
        json.dump({"record": rid, "pdk_commit": pdk, "netlist_sha256": hashes,
                   "environment": {
                       "engine_version": env.get("engine_version"),
                       "klt_version": env.get("klt_version"),
                       "job_id": remote.get("job_id"),
                       "worker_pdk_stamp": remote["worker_environment"]["pdk"]["stamp_text"]},
                   "points": points}, fh, separators=(",", ":"))
        fh.write("\n")
    with open(c.HERE / "netlist-snapshots" / f"{rid}.spice", "x") as fh:
        fh.write(snapshot)
    print(f"record {rid}: {len(points) - len(bad)} scored, {len(bad)} not scored")
    return 0
