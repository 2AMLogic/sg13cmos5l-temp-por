#!/usr/bin/env python3
"""Temperature-core campaign (issue #5): corners, Monte Carlo, controls.

    python3 temp-core/campaign.py build  GROUP...   # decks and requests into temp-core/_build/
    python3 temp-core/campaign.py submit GROUP...   # one klt decks job per group, on the fleet
    python3 temp-core/record.py                     # append-only record from the reports

Run from ``sim/`` after ``source ../.cache/env.sh``. The circuit is
``design/ptat_ctat_core.spice``; this file owns sources, loads, clocks, bias,
corners and measurements. Every unit is one transient from a discharged supply
(``uic``; no ``.ic`` or ``.nodeset``). Nothing is graded here.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))

from harness import corners as hc  # noqa: E402
from harness.pdk import find_pdk  # noqa: E402

BUILD = HERE / "_build"
DUT = ROOT / "design" / "ptat_ctat_core.spice"

# The nine process corners of spec section 2.2 (proposed).
CORNERS = ["tt", "ss", "ff", "sf", "fs", "res_bcs", "res_wcs", "pnp_bcs", "pnp_wcs"]
TEMPS = [-40, 0, 27, 50, 85, 125]
SUPPLIES = [1.08, 1.2, 1.32]
TRIM = (27, 1.2)

RAMP_S = 10e-6          # to 1.2 V; the rate (0.12 V/us) is fixed
HOLD_S = 2e-3
CHOP_S = 5e-6           # ideal clocks, as in the source bench
SEQ_S = 3 * CHOP_S      # one full chop and rotation sequence
EDGE_S = 10e-9
AVG_SEQS = 4
IBIAS_A = 0.6e-6        # source note: nbias is "about 0.6 uA through a 4u/2u diode"
COMPLIANCE_V = 0.1

# ngspice options and largest step; a unit that aborts is rerun with the next.
SOLVERS = [("rshunt=1e12 cshunt=1e-15 itl4=100 method=gear", "500n"),
           ("rshunt=1e12 cshunt=1e-14 itl4=100", "50n"),
           ("rshunt=1e11 cshunt=2e-15 itl4=100 method=gear", "200n")]

MC_POINTS = [(t, v) for t in (-40, 27, 125) for v in SUPPLIES]
MC_DRAWS = 30           # spec section 2.6 screen depth
MC_SEED0 = 5001         # die k uses seed MC_SEED0 + k at every temperature and supply

# Inserted dVBE error, in series with Q2's emitter, to check the hand limit.
DVBE_PROBE_V = 1e-3


class Unit(NamedTuple):
    uid: str
    group: str
    corner: str
    temp: int
    vdd: float
    seed: int | None = None     # mismatch die, or None for the corner models
    mm: bool = False            # mismatch sections and mm_ok=1
    ibias: float = IBIAS_A
    dvbe: float = 0.0           # inserted dVBE error at this temperature, V


def _u(group: str, corner: str, temp: int, vdd: float, tag: str = "", **kw) -> Unit:
    t = f"{'m' if temp < 0 else ''}{abs(temp)}c"
    uid = f"{group}{tag}__{corner}__{t}__{round(vdd * 100)}"
    return Unit(uid, group, corner, temp, vdd, **kw)


def units(group: str) -> list[Unit]:
    if group == "corners":
        return [_u(group, c, t, v) for c in CORNERS for t in TEMPS for v in SUPPLIES]
    if group.startswith("mc_") and group[3:] in CORNERS:
        # One job per process corner; die k has the same seed at all nine points.
        return [_u(group, group[3:], t, v, f"_d{k:02d}", seed=MC_SEED0 + k, mm=True)
                for k in range(MC_DRAWS) for t, v in MC_POINTS]
    if group == "controls":
        out = []
        # Mismatch switched off: different seeds must give one result.
        out += [_u(group, "tt", 27, 1.2, f"_mmoff{k}", seed=MC_SEED0 + k) for k in range(3)]
        # Same seed twice at one point, to show a die is reproducible.
        out += [_u(group, "tt", 27, 1.2, "_repeat", seed=MC_SEED0, mm=True)]
        # Bias-current sensitivity (the bias is an assumption of this bench).
        for name, i in (("_ibias042", 0.42e-6), ("_ibias084", 0.84e-6)):
            out += [_u(group, "tt", t, 1.2, name, ibias=i) for t in (-40, 27, 125)]
        # dVBE error: constant over temperature, and proportional to T.
        for t in (-40, 27, 125):
            out.append(_u(group, "tt", t, 1.2, "_dvbeconst", dvbe=DVBE_PROBE_V))
            out.append(_u(group, "tt", t, 1.2, "_dvbeptat",
                          dvbe=DVBE_PROBE_V * (t + 273.15) / 300.15))
        return out
    raise SystemExit(f"unknown group {group!r}")


GROUPS = ("corners", "controls", *(f"mc_{c}" for c in CORNERS))


# The diode that sets the mirrors' gate voltage; outside the DUT, but a device on the die.
BIAS_DIODE = "XBD nbias nbias 0 0 sg13_lv_nmos w=4u l=2u ng=1 m=1"


def circuit(text: str, mm: bool, dvbe: float) -> str:
    """The netlist, with mismatch enabled and an inserted dVBE error if asked."""
    out = []
    edited = 0
    for line in text.splitlines():
        words = line.split()
        # mm_ok defaults to 0 in both models: a *_mismatch section alone draws nothing.
        if mm and words and words[0].startswith("X") and (
                {"sg13_lv_nmos", "sg13_lv_pmos", "rppd"} & set(words)):
            line += " mm_ok=1"
        if dvbe and words[:1] == ["XQ2"]:
            assert words[3] == "e2", "Q2 emitter is not where expected"
            line = line.replace(" e2 ", " e2x ", 1) + f"\nVdvbe e2 e2x {dvbe:.9g}"
            edited += 1
        out.append(line)
    assert edited == (1 if dvbe else 0)
    return "\n".join(out)


def sources(u: Unit) -> str:
    """Everything around the DUT; the bias source is ideal, its diode draws mismatch."""
    ramp = RAMP_S * u.vdd / 1.2
    e = f"{EDGE_S:g}"
    pulses = {
        "chop": f"PULSE(0 1 0 {e} {e} {CHOP_S / 2 - EDGE_S:.9g} {CHOP_S:g})",
        "p1": f"PULSE(1 0 {CHOP_S:.9g} {e} {e} {2 * CHOP_S - EDGE_S:.9g} {SEQ_S:g})",
        "p2": f"PULSE(0 1 {CHOP_S:.9g} {e} {e} {CHOP_S:g} {SEQ_S:g})",
        "p3": f"PULSE(0 1 {2 * CHOP_S:.9g} {e} {e} {CHOP_S:g} {SEQ_S:g})",
    }
    lines = [f"Vdd vdd 0 PWL(0 0 {ramp:.9g} {u.vdd:g})"]
    for name, src in pulses.items():
        lines += [f"V{name} {name}_raw 0 {src}", f"B{name} {name} 0 V=v(vdd)*v({name}_raw)"]
    lines += [
        "* analog load L-ana (spec section 2.1)",
        "Clp ptat 0 10p", "Rlp ptat 0 10meg", "Clc ctat 0 10p", "Rlc ctat 0 10meg",
        "* ideal bias into the diode that por_vref provides in SG13G2; no current",
        "* flows without supply headroom",
        f"Bbias vdd nbias I={u.ibias:.6g}*min(1,max(0,(v(vdd)-v(nbias))/{COMPLIANCE_V:g}))",
        circuit(BIAS_DIODE, u.mm, 0),
        "Xdut vdd 0 ptat ctat chop p1 p2 p3 nbias ptat_ctat_core",
    ]
    return "\n".join(lines)


def measures(u: Unit) -> list[tuple[str, str, str, float, float]]:
    """``(name, kind, vector, from, to)``."""
    end = RAMP_S * u.vdd / 1.2 + HOLD_S
    lo, lo2 = end - AVG_SEQS * SEQ_S, end - 2 * AVG_SEQS * SEQ_S
    out = [(n, "AVG", v, lo, end) for n, v in (
        ("ptat", "v(ptat)"), ("ctat", "v(ctat)"), ("idd", "idd"), ("nbias", "v(nbias)"),
        ("pt", "v(xdut.pt)"), ("ab", "ab"))]
    out += [("ptat_x2", "AVG", "v(ptat)", lo2, end),
            ("ptat_pp", "PP", "v(ptat)", lo, end),
            ("ptat_mid", "AVG", "v(ptat)", end / 2, end / 2 + AVG_SEQS * SEQ_S)]
    return out


def deck(pdk, u: Unit, attempt: int = 0, netlist: str | None = None) -> str:
    """One self-contained deck; model and OSDI paths are the executing host's $PDK_ROOT."""
    def path(p: Path) -> str:
        return f"$PDK_ROOT/{pdk.variant}/{p.relative_to(pdk.path).as_posix()}"

    sections = dict(zip(hc.FAMILIES, hc.CORNERS[u.corner].sections))
    if u.mm:
        sections["mos_lv"] += "_mismatch"
        sections["res"] += "_mismatch"
    options, tmax = SOLVERS[attempt]
    end = RAMP_S * u.vdd / 1.2 + HOLD_S
    lines = [f"* temp-core {u.uid}"]
    # The capacitor library goes first: loaded after the MOS or resistor library,
    # cap_cmomf loses its default mmax and ngspice stops in OSDI setup.
    lines += [f".lib {path(pdk.family_lib(f))} {sections[f]}"
              for f in sorted(hc.FAMILIES, key=lambda f: f != "cap")]
    lines.append(f".temp {u.temp}")
    if u.seed is not None:
        lines.append(f".option seed={u.seed}")
    lines += [f".options {options}", sources(u), circuit(DUT.read_text() if netlist is None else netlist, u.mm, u.dvbe),
              ".control", "set num_threads=1", "set numdgt=10", "set measureprec=10"]
    lines += [f"pre_osdi $PDK_ROOT/{pdk.variant}/{r}" for r in pdk.osdi_rel]
    lines += ["save v(ptat) v(ctat) v(nbias) v(xdut.pt) v(xdut.a) v(xdut.b) i(vdd)",
              f"tran {tmax} {end:.9g} 0 {tmax} uic",
              "let idd = -i(vdd)", "let ab = v(xdut.a)-v(xdut.b)"]
    lines += [f"meas tran m_{n} {k} {v} from={a:.9g} to={b:.9g}"
              for n, k, v, a, b in measures(u)]
    lines += [".endc", ".end", ""]
    return "\n".join(lines)


def build(name: str, members: list[Unit], attempt: int = 0) -> Path:
    pdk = find_pdk()
    directory = BUILD / name
    (directory / "decks").mkdir(parents=True, exist_ok=True)
    entries = []
    for u in members:
        (directory / "decks" / f"{u.uid}.spice").write_text(deck(pdk, u, attempt))
        entries.append({"id": u.uid, "deck": f"decks/{u.uid}.spice", "timeout_s": 1500})
    request = {"backend": "batch", "models": {"pdk": pdk.variant}, "decks": entries,
               "batch": {"job_timeout_s": 3500}}
    path = directory / "request.json"
    path.write_text(json.dumps(request, indent=1) + "\n")
    return path


def submit(name: str, request: Path, backend: str = "batch") -> subprocess.Popen:
    d = request.parent
    cmd = ["klt", "sim", str(request), "--backend", backend, "-o", str(d / "out"),
           "--report-out", str(d / "report.json"), "--format", "json"]
    if backend == "batch":
        cmd += ["--wait-for-capacity", "600"]
    with open(d / "stdout.json", "w") as fh:
        return subprocess.Popen(cmd, stdout=fh)


RETRY_SCOPES = {"": ("corners", "controls"), "_mc": tuple(f"mc_{c}" for c in CORNERS)}


def retry(suffix: str) -> int:
    """Resubmit the units of one scope that ran without a complete result, next solver setting."""
    from record import collect
    points, _ = collect()
    status = 0
    for attempt in range(1, len(SOLVERS)):
        name = f"retry{attempt}{suffix}"
        lost = [u for g in RETRY_SCOPES[suffix] for u in units(g)
                if points[u.uid]["status"] not in ("ok", "not run")]
        if not lost:
            break
        if (BUILD / name / "report.json").is_file():
            continue
        code = submit(name, build(name, lost, attempt)).wait()
        print(f"{name}: {len(lost)} unit(s), klt exit {code}")
        status = status or code
        points, _ = collect()
    return status


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("step", choices=["build", "submit", "retry"])
    ap.add_argument("groups", nargs="*", metavar="GROUP",
                    help=f"one of {', '.join(GROUPS)}; retry takes nothing or 'mc'")
    args = ap.parse_args()
    if args.step == "retry":
        if args.groups not in ([], ["mc"]):
            ap.error("retry takes nothing (corners and controls) or 'mc'")
        return retry("_mc" if args.groups else "")
    if not args.groups or set(args.groups) - set(GROUPS):
        ap.error(f"name groups from: {', '.join(GROUPS)}")
    requests = {g: build(g, units(g)) for g in args.groups}
    if args.step == "build":
        print("\n".join(map(str, requests.values())))
        return 0
    jobs = {g: submit(g, r) for g, r in requests.items()}
    status = 0
    for group, job in jobs.items():
        code = job.wait()
        print(f"{group}: klt exit {code}")
        status = status or code
    return status


if __name__ == "__main__":
    sys.exit(main())
