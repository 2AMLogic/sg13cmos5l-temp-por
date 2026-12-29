#!/usr/bin/env python3
"""Read the campaign's klt reports and write an append-only record (issue #5).

    python3 temp-core/record.py      # from sim/

A unit without every measurement is ``not scored``; it is never counted as a
pass. The draft bound (spec T9, proposed) is applied for information only.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import math
import re
import statistics
import subprocess
import sys

import campaign as c

BOUND_K = 3.0                  # spec T9, proposed
T0 = 300.15
# nf (1.015) * k/q * ln 8: dVBE per kelvin of the 1:8 pair.
SLOPE = 1.015 * 1.380649e-23 / 1.602176634e-19 * math.log(8)
SUPERSEDED = "20261229-072232-567c13c"
ALIVE_PTAT_V = 0.1             # below this the core did not start
MIM_AREA_UM2 = 3 * 58.0**2 + 50.0**2
MOM_DENSITY = 1.287e-15        # F/um2, cap_cmomf.va Metal1..Metal4
MEAS_RE = re.compile(r"^m_(\w+)\s*=\s*([-+]?\d\.\d+[eE][-+]?\d+)", re.M)


def collect(netlist: str | None = None) -> tuple[dict, dict]:
    """``uid -> point`` over every report present; a later attempt replaces only a failure.

    Every contributing deck must be the one the current inputs (``netlist``, this
    bench, the solver settings) generate, so a record cannot publish old results
    under a changed circuit.
    """
    netlist = c.DUT.read_text() if netlist is None else netlist
    pdk = c.find_pdk()
    pin = json.loads((c.HERE.parent / "pdk.json").read_text())["source"]["commit"]
    points, jobs = {}, {}
    names = [(g, 0) for g in c.GROUPS]
    names += [(f"retry{a}{x}", a) for a in range(1, len(c.SOLVERS)) for x in c.RETRY_SCOPES]
    for name, attempt in names:
        directory = c.BUILD / name
        if not (directory / "report.json").is_file():
            continue
        report = json.loads((directory / "report.json").read_text())
        if not report.get("units"):
            continue  # refused or interrupted before anything ran
        env = report["environment"]
        remote = env["remote"]
        stamp = remote["worker_environment"]["pdk"]["stamp_text"]
        # klt cannot compare PDK stamps without a client one; checked here instead.
        if stamp != f"store:{pin}":
            raise SystemExit(f"{name}: worker PDK stamp {stamp!r} is not the pin {pin}")
        jobs[name] = {"job_id": remote.get("job_id"), "ngspice": env.get("engine_version"),
                      "klt": env.get("klt_version"), "worker_pdk_stamp": stamp,
                      "units": len(report["units"])}
        for unit in report["units"]:
            uid = unit["id"]
            if points.get(uid, {}).get("status") == "ok":
                continue
            deck = (directory / "decks" / f"{uid}.spice").read_bytes()
            sha = hashlib.sha256(deck).hexdigest()
            if unit.get("deck_sha256") not in (None, sha):
                raise SystemExit(f"{name}/{uid}: the deck on disk is not the deck that ran")
            if deck != c.deck(pdk, _unit(uid), attempt, netlist).encode():
                raise SystemExit(f"{name}/{uid}: the deck that ran is not what the current "
                                 "circuit and bench generate; rebuild and resubmit")
            values = {}
            stream = directory / "out" / uid / "stdout.bin"
            if unit["exit_code"] != 0 or unit["timed_out"]:
                status = f"ngspice exit {unit['exit_code']}, timed out {unit['timed_out']}"
            elif not stream.is_file():
                status = "no output"
            else:
                values = {k: float(v) for k, v in
                          MEAS_RE.findall(stream.read_text(errors="replace"))}
                missing = [m[0] for m in c.measures(_unit(uid)) if m[0] not in values]
                status = "missing: " + " ".join(missing) if missing else "ok"
            points[uid] = {"status": status, "attempt": attempt, "values": values,
                           "deck_sha256": sha, "stdout_sha256": unit.get("stdout_sha256")}
    for g in c.GROUPS:
        for u in c.units(g):
            points.setdefault(u.uid, {"status": "not run", "attempt": None, "values": {}})
    return points, jobs


_UNITS: dict = {}


def _unit(uid: str):
    if not _UNITS:
        _UNITS.update({u.uid: u for g in c.GROUPS for u in c.units(g)})
    return _UNITS[uid]


def value(points: dict, uid: str, name: str = "ptat") -> float | None:
    p = points[uid]
    return p["values"].get(name) if p["status"] == "ok" else None


def error_k(v: float | None, v_trim: float | None, temp: int) -> float | None:
    """One ideal continuous gain trim at 27 C / 1.20 V: E = T_ind - T."""
    if v is None or v_trim is None or v_trim < ALIVE_PTAT_V:
        return None
    return T0 * v / v_trim - (temp + 273.15)


def fmt(x: float | None, digits: int = 2) -> str:
    return "not scored" if x is None else f"{x:+.{digits}f}"


def grade(errors: list[float | None]) -> str:
    """Never ``pass`` while any point is unscored."""
    if any(e is not None and abs(e) > BOUND_K for e in errors):
        return "fail"
    return "not scored" if any(e is None for e in errors) else "within"


def uid_at(group: str, corner: str, temp: int, vdd: float, tag: str = "") -> str:
    return c._u(group, corner, temp, vdd, tag).uid


# --- corners -----------------------------------------------------------------

def corner_errors(points: dict, name: str = "ptat") -> dict:
    """``(corner, temp, vdd) -> E`` with each corner die trimmed at its own 27 C / 1.20 V."""
    out = {}
    for corner in c.CORNERS:
        trim = value(points, uid_at("corners", corner, *c.TRIM), name)
        for t in c.TEMPS:
            for v in c.SUPPLIES:
                out[corner, t, v] = error_k(
                    value(points, uid_at("corners", corner, t, v), name), trim, t)
    return out


def corner_section(points: dict) -> list[str]:
    errs, unbuffered = corner_errors(points), corner_errors(points, "pt")
    head = "| Corner | VDD (V) | " + " | ".join(f"{t} °C" for t in c.TEMPS) + " | grade |"
    rule = "|---" * (len(c.TEMPS) + 3) + "|"
    out = ["## Error after one trim, process corners (no mismatch)", "",
           "`E(T) = 300.15 K * V_PTAT(T) / V_PTAT(27 °C, 1.20 V) − T`, in kelvin. "
           "`within` / `fail` is against the draft ±3 °C of spec T9 (**proposed target**).",
           "", head, rule]
    for corner in c.CORNERS:
        for v in c.SUPPLIES:
            row = [errs[corner, t, v] for t in c.TEMPS]
            out.append(f"| {corner} | {v:.2f} | " + " | ".join(map(fmt, row))
                       + f" | {grade(row)} |")
    scored = {k: e for k, e in errs.items() if e is not None}
    over = [k for k, e in scored.items() if abs(e) > BOUND_K]
    worst = max(scored, key=lambda k: abs(scored[k]), default=None)
    out += ["", f"- Scored: {len(scored)} of {len(errs)}. Outside ±{BOUND_K:g} K: {len(over)}.",
            "- Worst: not scored." if worst is None else
            f"- Worst: {scored[worst]:+.2f} K at `{worst[0]}`, {worst[1]} °C, {worst[2]:.2f} V."]
    for t in (125, -40):
        for v in c.SUPPLIES:
            es = [e for (cn, tt, vv), e in scored.items() if tt == t and vv == v]
            out.append(f"- {t} °C, {v:.2f} V: "
                       + (f"{min(es):+.2f} to {max(es):+.2f} K over {len(es)} corners."
                          if es else "not scored."))

    out += ["", "### Where the error is", "",
            "The same trim applied to the internal node `pt`, ahead of the PTAT output "
            "buffer (`tt`). Pin minus `pt` is the buffer's own error; `a−b` is the core "
            "amplifier's loop residual.", "",
            "| °C | VDD (V) | E at pin (K) | E at `pt` (K) | pin − pt (mV) | a − b (mV) | "
            "I_DD (µA) |", "|---" * 7 + "|"]
    for t in c.TEMPS:
        for v in c.SUPPLIES:
            uid = uid_at("corners", "tt", t, v)
            if points[uid]["status"] != "ok":
                continue
            x = points[uid]["values"]
            out.append(f"| {t} | {v:.2f} | {fmt(errs['tt', t, v])} | "
                       f"{fmt(unbuffered['tt', t, v])} | {1e3 * (x['ptat'] - x['pt']):+.2f} | "
                       f"{1e3 * x['ab']:+.2f} | {1e6 * x['idd']:.2f} |")
    trims = [value(points, uid_at("corners", cn, *c.TRIM)) for cn in c.CORNERS]
    trims = [x for x in trims if x is not None]
    out += ["", "- Untrimmed PTAT at 27 °C, 1.20 V: not scored." if not trims else
            f"- Untrimmed PTAT at 27 °C, 1.20 V: {min(trims):.4f} to {max(trims):.4f} V "
            f"over the corners, {1e3 * min(trims) / T0:.3f} to {1e3 * max(trims) / T0:.3f} "
            "mV/K."]
    ok = [p["values"] for u, p in points.items()
          if _unit(u).group == "corners" and p["status"] == "ok"]
    if not ok:
        return out + ["- Averaging check and start-up count: not scored."]
    drift = max(abs(x["ptat_x2"] / x["ptat"] - 1) * T0 for x in ok)
    settle = max(abs(x["ptat_mid"] / x["ptat"] - 1) * T0 for x in ok)
    out += [f"- Averaging check: doubling the window from {c.AVG_SEQS} to "
            f"{2 * c.AVG_SEQS} sequences moves PTAT by at most {drift:.3f} K (at 27 °C "
            f"scale); the mean at mid-hold differs from the final one by at most "
            f"{settle:.3f} K. Peak-to-peak ripple on the pin is at most "
            f"{1e3 * max(x['ptat_pp'] for x in ok):.2f} mV and is not part of E.",
            f"- Core started (PTAT > {ALIVE_PTAT_V} V) in "
            f"{sum(x['ptat'] > ALIVE_PTAT_V for x in ok)} of {len(ok)} finished units."]
    return out


# --- Monte Carlo -------------------------------------------------------------

def mc_stats(points: dict) -> dict:
    """``(corner, temp, vdd) -> (n, mean, sigma)``; each die is trimmed once."""
    out = {}
    for corner in c.CORNERS:
        group = f"mc_{corner}"
        trims = [value(points, uid_at(group, corner, *c.TRIM, f"_d{k:02d}"))
                 for k in range(c.MC_DRAWS)]
        for t, v in c.MC_POINTS:
            es = [error_k(value(points, uid_at(group, corner, t, v, f"_d{k:02d}")),
                          trims[k], t) for k in range(c.MC_DRAWS)]
            es = [e for e in es if e is not None]
            out[corner, t, v] = ((len(es), statistics.fmean(es), statistics.stdev(es))
                                 if len(es) > 1 else (len(es), None, None))
    return out


def extreme(stat: tuple) -> float | None:
    """The larger magnitude of mean ± 3 sigma."""
    _, mean, sigma = stat
    return None if mean is None else abs(mean) + 3 * sigma


def mc_section(stats: dict) -> list[str]:
    out = ["## Monte Carlo, MOS and resistor mismatch", "",
           "**`pnpMPA` mismatch is not included**: the PDK has no model for it. MoM "
           f"capacitors have none either. N = {c.MC_DRAWS} dies per process corner "
           "(the screen depth of spec §2.6; its N ≥ 300 full depth was run at no point), each trimmed "
           "once at its own 27 °C, 1.20 V, where E is zero by definition. Die k uses seed "
           f"{c.MC_SEED0} + k at every temperature and supply.", "",
           "N below that is a die whose unit, or trim unit, stopped in ngspice (mostly the "
           "`pnpMPA` \"timestep too small\" abort) at every solver setting tried, or a corner not run "
           "(N = 0: the batch fleet refused it for capacity, or there was no time to submit "
           "it). If stopping correlates with a die's mismatch, mean and σ are biased.", "",
           "`mean ± 3σ` of E in kelvin. A point is `within` only if both limits are inside "
           "±3 K (**proposed target**).", "",
           "| Corner | °C | VDD (V) | N | mean | σ | mean − 3σ | mean + 3σ | grade |",
           "|---" * 9 + "|"]
    for (corner, t, v), (n, mean, sigma) in stats.items():
        if (t, v) == c.TRIM:
            continue
        lims = [None, None] if mean is None else [mean - 3 * sigma, mean + 3 * sigma]
        g = grade(lims if n == c.MC_DRAWS else lims + [None])
        out.append(f"| {corner} | {t} | {v:.2f} | {n} | {fmt(mean)} | "
                   f"{'n/a' if sigma is None else f'{sigma:.2f}'} | {fmt(lims[0])} | "
                   f"{fmt(lims[1])} | {g} |")
    return out


# --- pnpMPA limit ------------------------------------------------------------

def per_mv(temp: int) -> tuple[float, float]:
    """K of error per mV of dVBE error: (constant over T, uncorrelated worst case)."""
    t = temp + 273.15
    return (T0 - t) / (SLOPE * T0) * 1e-3, (1 + t / T0) / SLOPE * 1e-3


def dvbe_limit_mv(left: float, temp: int) -> tuple[float | None, float]:
    """Largest |dVBE error| in mV that keeps |E| within ``left`` K: (constant, uncorrelated).

    Exact for either sign: the trim gives E = (d(T) - d(27) T/T0) / (s + d(27)/T0),
    and the adverse sign shrinks the denominator. ``None``: a constant error cancels
    at the trim temperature.
    """
    t = temp + 273.15

    def limit(k: float) -> float:
        return 1e3 * left * SLOPE * T0 / (k + left)

    return (None if abs(T0 - t) < 1e-9 else limit(abs(T0 - t))), limit(T0 + t)


def limit_section(stats: dict, points: dict) -> list[str]:
    out = ["## Limit on the unmodelled `pnpMPA` mismatch", "",
           "An error δ(T) on the pair's ΔVBE, through the same trim, gives "
           "`E = (δ(T) − δ(27 °C) · T / 300.15 K) / s`, with "
           f"s = {1e6 * SLOPE:.1f} µV/K. So:", "",
           "- δ proportional to absolute temperature (a saturation-current or area mismatch "
           "in an ideal junction) is **removed by the trim** and sets no limit;",
           "- δ constant over temperature leaves `δ · (300.15 K − T) / (s · 300.15 K)`;",
           "- δ uncorrelated between T and the trim temperature is bounded by "
           "`|δ| · (1 + T / 300.15 K) / s`.", "",
            "Those three are first order in δ(27 °C), which also moves the trim gain: exactly, "
            "the denominator is `s + δ(27 °C) / 300.15 K`. The mV limits below use the exact "
            "form with the adverse sign, `left · s · 300.15 K / (k + left)`, where k is "
            "`|300.15 K − T|` (constant) or `300.15 K + T` (uncorrelated).", "",
           "The PDK gives no basis for which of these `pnpMPA` follows. Sensitivities "
           "checked by inserting 1 mV in series with Q2's emitter (`tt`, 1.20 V):", "",
           "| °C | hand, constant δ, first order (K/mV) | simulated (K/mV) | simulated, δ ∝ T (K/mV) |",
           "|---|---|---|---|"]
    trim0 = value(points, uid_at("corners", "tt", *c.TRIM))
    assert c.DVBE_PROBE_V == 1e-3          # the table is per millivolt
    sim = {}
    for tag in ("_dvbeconst", "_dvbeptat"):
        trim = value(points, uid_at("controls", "tt", 27, 1.2, tag))
        for t in (-40, 27, 125):
            e = error_k(value(points, uid_at("controls", "tt", t, 1.2, tag)), trim, t)
            e0 = error_k(value(points, uid_at("corners", "tt", t, 1.2)), trim0, t)
            # The source sits so that +1 mV lowers dVBE: negate to get K per mV of +delta.
            sim[tag, t] = None if e is None or e0 is None else e0 - e
    for t in (-40, 125):
        out.append(f"| {t} | {per_mv(t)[0]:+.2f} | {fmt(sim['_dvbeconst', t])} | "
                   f"{fmt(sim['_dvbeptat', t])} |")
    out += ["", "What is left of ±3 K after the simulated terms is "
            "`3 − max over the Monte Carlo corners of (|mean| + 3σ)`, taken at each point over "
            "the corners that have a spread there. The last two columns are the "
            "3σ ΔVBE error that would use it up.", ""]
    points_used = [(t, v) for t, v in c.MC_POINTS if (t, v) != c.TRIM]
    used_at = {(t, v): {cn: extreme(stats[cn, t, v]) for cn in c.CORNERS
                        if stats[cn, t, v][2] is not None} for t, v in points_used}
    if any(len(u) < len(c.CORNERS) for u in used_at.values()):
        out += ["**Some process corners have no Monte Carlo spread at some points** (see the "
                "corners column). `used` is the largest over those present, so each limit on "
                "such a row is an upper bound on what is left.", ""]
    out += ["| °C | VDD (V) | corners | used (K) | worst corner | left (K) | "
            "limit, constant δ (mV) | limit, uncorrelated δ (mV) |", "|---" * 8 + "|"]
    lefts = {}
    for (t, v), used in used_at.items():
        if not used:
            out.append(f"| {t} | {v:.2f} | 0 | not scored | | | | |")
            lefts[t, v] = None
            continue
        worst = max(used, key=used.get)
        left = lefts[t, v] = BOUND_K - used[worst]
        lim = ["none", "none"] if left <= 0 else [
            "not bounded here" if x is None else f"{x:.2f}" for x in dvbe_limit_mv(left, t)]
        out.append(f"| {t} | {v:.2f} | {len(used)} | {used[worst]:.2f} | {worst} | "
                   f"{left:+.2f} | {lim[0]} | {lim[1]} |")
    spent = [k for k, x in lefts.items() if x is not None and x <= 0]
    if spent:
        out += ["", f"**Nothing is left** for `pnpMPA` mismatch at {len(spent)} of "
                f"{len(lefts)} points: the simulated terms alone exceed ±3 K there ("
                + ", ".join(f"{t} °C {v:.2f} V" for t, v in spent) + "). Over the whole "
                "temperature and supply range the allowed ΔVBE error is therefore zero; the "
                "other rows show what a point would allow once those misses are fixed only "
                "as far as this design's present errors there."]
    elif all(x is not None for x in lefts.values()):
        k = min(lefts, key=lambda k: dvbe_limit_mv(lefts[k], k[0])[1])
        out += ["", f"Over all points the tightest uncorrelated limit is "
                f"{dvbe_limit_mv(lefts[k], k[0])[1]:.2f} mV ({k[0]} °C, {k[1]:.2f} V)."]
    out += ["", "A layout or silicon figure for `pnpMPA` ΔVBE spread is still needed; the "
            "full 3σ claim stays conditional on it (spec T9)."]
    return out


# --- controls, capacitors ----------------------------------------------------

def control_section(points: dict) -> list[str]:
    def v(uid):
        return value(points, uid)

    off = [v(uid_at("controls", "tt", 27, 1.2, f"_mmoff{k}")) for k in range(3)]
    nominal = v(uid_at("corners", "tt", 27, 1.2))
    same = (v(uid_at("controls", "tt", 27, 1.2, "_repeat")),
            v(uid_at("mc_tt", "tt", 27, 1.2, "_d00")))
    dies = [v(uid_at("mc_tt", "tt", 27, 1.2, f"_d{k:02d}")) for k in range(c.MC_DRAWS)]
    dies = [x for x in dies if x is not None]
    out = ["## Controls", "",
           "- Mismatch off, three seeds: "
           + (f"PTAT spread {1e6 * (max(off) - min(off)):.3f} µV; nominal "
              f"{1e6 * (off[0] - nominal):+.3f} µV away."
              if None not in off and nominal else "not scored."),
           f"- Mismatch on, {len(dies)} dies at the same point: PTAT spread "
           + (f"{1e3 * (max(dies) - min(dies)):.3f} mV (so `mm_ok=1` draws)."
              if len(dies) > 1 else "not scored."),
           "- Same seed run twice: "
           + (f"difference {1e6 * (same[0] - same[1]):+.3f} µV."
              if None not in same else "not scored."),
           "", "Sensitivity to the ideal bias current (`tt`, 1.20 V, each trimmed at its own "
           "27 °C). The 125 °C error depends on it, so the figures above hold for the assumed "
           "bias only:", "", "| I_bias (µA) | E at −40 °C (K) | E at 125 °C (K) | PTAT 27 °C (V) |",
           "|---|---|---|---|"]
    for label, group, tag, corner_ib in (("0.42", "controls", "_ibias042", 0),
                                         ("0.60", "corners", "", 0),
                                         ("0.84", "controls", "_ibias084", 0)):
        trim = v(uid_at(group, "tt", 27, 1.2, tag))
        es = [error_k(v(uid_at(group, "tt", t, 1.2, tag)), trim, t) for t in (-40, 125)]
        out.append(f"| {label} | {fmt(es[0])} | {fmt(es[1])} | "
                   f"{'n/a' if trim is None else f'{trim:.4f}'} |")
    return out


def capacitor_section(netlist: str) -> list[str]:
    sides = [(ln.split()[0], float(re.search(r" w=(\S+)", ln).group(1)) * 1e6,
              float(re.search(r" l=(\S+)", ln).group(1)) * 1e6)
             for ln in netlist.splitlines() if " cap_cmomf " in ln]
    out = ["## Capacitors", "",
           "| Instance | side (µm) | area (µm²) | nominal C (pF) |", "|---|---|---|---|"]
    out += [f"| {n} | {w:.2f} | {w * l:.0f} | {MOM_DENSITY * w * l * 1e12:.3f} |"
            for n, w, l in sides]
    total = sum(w * l for _, w, l in sides)
    out += ["", f"- MoM plate area: **{total:.0f} µm²**, against {MIM_AREA_UM2:.0f} µm² of MIM "
            f"in the source ({total / MIM_AREA_UM2:.2f} times). That is "
            f"{100 * total / 40000:.0f} % of the proposed 0.04 mm² (spec T11). Plate area "
            "only: not laid out, and MoM on Metal1–Metal4 blocks routing under it.",
            "- Leakage at 125 °C: **not modelled**. `cap_cmomf.va` (pinned PDK) has a fixed "
            "`GLEAK = 1e-12` S, a 1 TΩ numerical anchor with no temperature dependence "
            "(1.2 pA at 1.2 V per capacitor). It is not a process figure.",
            "- `cap_cmomf` has no corner or mismatch variation and is marked in the PDK as not "
            "validated on silicon. Spec §2.2's capacitor scale k_C was not swept: the "
            "capacitors set settling and ripple, not the averaged DC value."]
    return out


def summary_section(points: dict, stats: dict) -> list[str]:
    errs = corner_errors(points)
    scored = {k: e for k, e in errs.items() if e is not None}
    over = {k: e for k, e in scored.items() if abs(e) > BOUND_K}
    out = ["## Summary", "",
           f"- **Against the draft ±{BOUND_K:g} °C (spec T9, proposed target): "
           f"{'miss' if over else 'not shown'}.** "
           f"{len(over)} of {len(scored)} scored corner points are outside it, before any "
           "mismatch."]
    if over:
        temps = sorted({k[1] for k in over})
        worst = max(over, key=lambda k: abs(over[k]))
        out.append(f"- Misses are at {', '.join(f'{t} °C' for t in temps)}; the worst is "
                   f"{over[worst]:+.2f} K at `{worst[0]}`, {worst[1]} °C, {worst[2]:.2f} V.")
    out.append("- 125 °C, 1.08 V (where the SG13G2 core was worst): "
               + ", ".join(f"`{cn}` {fmt(errs[cn, 125, 1.08])} K" for cn in ("tt", "ss", "ff"))
               + ". The SG13G2 note reads −4.9, −6.7 and −1.9 K (its bench differs: real "
               "reference, `selft=0`).")
    done = [k for k, st in stats.items() if st[0] == c.MC_DRAWS]
    some = sorted({k[0] for k, st in stats.items() if st[2] is not None},
                  key=c.CORNERS.index)
    failing = [(extreme(st), k) for k, st in stats.items() if (extreme(st) or 0) > BOUND_K]
    out.append(f"- Monte Carlo (no `pnpMPA` mismatch): results for {len(some)} of "
               f"{len(c.CORNERS)} process corners ({', '.join(some) or 'none'}); "
               f"{len(done)} of {len(stats)} points have all {c.MC_DRAWS} dies. "
               f"{len(failing)} points exceed ±{BOUND_K:g} K at mean ± 3σ.")
    return out


def write_record() -> int:
    netlist = c.DUT.read_text()
    points, jobs = collect(netlist)
    sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=c.ROOT,
                         capture_output=True, text=True, check=True).stdout.strip()
    now = datetime.datetime.now(datetime.timezone.utc)
    rid = f"{now:%Y%m%d-%H%M%S}-{sha}"
    manifest = json.loads((c.ROOT / "design" / "ptat_ctat_core.port.json").read_text())
    digest = hashlib.sha256(netlist.encode()).hexdigest()
    pdk = json.loads((c.HERE.parent / "pdk.json").read_text())["source"]["commit"]
    bad = {u: p["status"] for u, p in points.items() if p["status"] != "ok"}
    stats = mc_stats(points)
    md = [f"# Temperature-core campaign {rid}", "",
          "Issue #5. Graded against the **draft / proposed** row T9 of "
          "`spec/target-spec.md`; nothing is ratified and no bound is changed here.", "",
          f"Supersedes `{SUPERSEDED}`, which is kept with its withdrawal note. Its Monte Carlo decks left "
          "the bias diode `XBD` without `mm_ok=1`, so the mirrors' gate voltage was nominal "
          "on every die; its worst-corner budget also dropped a corner from every point when "
          "one point lacked a spread, and its ΔVBE limits were first-order estimates.", "",
          "## Provenance", "",
          f"- Circuit: `design/ptat_ctat_core.spice`, SHA-256 `{digest}`, ported from "
          f"`{manifest['source']['repository']}@{manifest['source']['commit']}` "
          f"({len(manifest['differences'])} listed differences, all capacitors). Snapshot: "
          f"`netlist-snapshots/{rid}.spice`.",
          f"- PDK: IHP-Open-PDK `{pdk}`; worker PDK stamp checked against it.",
          "- klt batch jobs (ngspice / klt version per job): "]
    md += [f"  - `{n}`: `{j['job_id']}`, {j['units']} units, ngspice {j['ngspice']}, "
           f"klt {j['klt']}" for n, j in jobs.items()]
    md += [f"- Units: {len(points)} planned, {len(points) - len(bad)} finished with every "
           f"measurement, {len(bad)} not scored; "
           f"{sum(p['attempt'] not in (None, 0) and p['status'] == 'ok' for p in points.values())} "
           "needed a second solver setting.",
           f"- Every value, deck hash and solver attempt: `records/{rid}.json`.",
           "- `klt`'s own report marks units `error` (`pdk_stamp_not_comparable`, no client "
           "stamp in this checkout); the grading here reads the engine output.", "",
           "## Conditions", "",
           "- **Trim: ideal continuous gain**, one per die, at 27 °C and 1.20 V, frozen for "
           "all temperatures and supplies. No finite trim code; a finite trim adds up to its "
           "half step (≤ 0.25 K allowed by T9).",
           f"- One transient per unit from a discharged supply (`uic`), 10 µs ramp "
           f"(0.12 V/µs), {1e3 * c.HOLD_S:g} ms hold; PTAT averaged over the last "
           f"{c.AVG_SEQS} chop/rotation sequences. No slow ramp and no dip: startup is not "
           "verified by this record.",
           f"- **Ideal clocks** (200 kHz chop) and an **ideal {1e6 * c.IBIAS_A:g} µA bias** "
           "into a diode-connected 4u/2u `sg13_lv_nmos`, constant over temperature. The "
           "reference block is not in the deck (issues #3, #6).",
           "- Load L-ana (10 pF, 10 MΩ) on `ptat` and `ctat`.",
           "- Corners, MOS / resistor / PNP: spec §2.2's nine; `cap_typ`.",
           f"- Solver settings by attempt: "
           + "; ".join(f"{i}: `{o}`, step ≤ {s}" for i, (o, s) in enumerate(c.SOLVERS)) + ".",
           ""]
    for section in (summary_section(points, stats), corner_section(points), mc_section(stats), limit_section(stats, points),
                    capacitor_section(netlist), control_section(points)):
        md += section + [""]
    md += ["## Points not scored", ""]
    md += [f"- `{u}`: {s}" for u, s in bad.items()] or ["None."]

    for sub in ("records", "netlist-snapshots"):
        (c.HERE / sub).mkdir(exist_ok=True)
    with open(c.HERE / "records" / f"{rid}.md", "x") as fh:
        fh.write("\n".join(md) + "\n")
    with open(c.HERE / "records" / f"{rid}.json", "x") as fh:
        json.dump({"record": rid, "pdk_commit": pdk, "netlist_sha256": digest, "jobs": jobs,
                   "points": points}, fh, separators=(",", ":"))
        fh.write("\n")
    with open(c.HERE / "netlist-snapshots" / f"{rid}.spice", "x") as fh:
        fh.write(netlist)
    print(f"record {rid}: {len(points) - len(bad)} scored, {len(bad)} not scored")
    return 0


if __name__ == "__main__":
    sys.exit(write_record())
