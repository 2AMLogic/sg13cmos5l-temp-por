#!/usr/bin/env python3
"""Reset-reference campaign (issue #3): two candidates, DC supply sweep, startup, dip.

    python3 reset-ref/campaign.py build            # decks and request into reset-ref/_build/
    python3 reset-ref/campaign.py submit           # one klt decks job on the fleet
    python3 reset-ref/campaign.py record           # append-only record from the report

Run from ``sim/`` after ``source ../.cache/env.sh``. Circuits are the fragments
``design/por_ref_{pnp,mos}.spice``; this file owns supplies, corners and
measurements. Nothing here is graded by klt: ``record`` grades, and a point that
did not finish is ``not scored``.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))

from harness import corners as hc  # noqa: E402
from harness.pdk import find_pdk  # noqa: E402

BUILD = HERE / "_build"
CANDIDATES = {"A": "por_ref_pnp", "B": "por_ref_mos"}
CORNERS = ["tt", "ss", "ff", "sf", "fs", "res_bcs", "res_wcs", "pnp_bcs",
           "pnp_wcs", "bcs", "wcs"]
TEMPS = [-40, 27, 125]
SWEEP = [round(0.80 + 0.01 * i, 2) for i in range(53)]  # 0.80 .. 1.32 V
RATES = {"fast": 0.12e6, "slow": 12.0}                  # V/s, spec section 2.3
LEVELS = {"1v20": 1.2, "0v92": 0.92}
AFTER = {"1u": 1e-6, "10u": 1e-5, "100u": 1e-4, "1m": 1e-3, "2m": 2e-3}
CONTROL_DEVICE = "XMSU "                                # the startup branch's output


def fragment(cand: str, control: bool = False) -> str:
    text = (ROOT / "design" / f"{CANDIDATES[cand]}.spice").read_text()
    if control:
        lines = text.splitlines(keepends=True)
        kept = [ln for ln in lines if not ln.startswith(CONTROL_DEVICE)]
        assert len(kept) == len(lines) - 1, "control must remove exactly one device"
        text = "".join(kept)
    return text


def at(name: str, t: float, node: str = "v(vref)") -> dict:
    return {"name": name, "spice": f".meas tran {name} find {node} at={t:.9g}"}


def dc_deck():
    meas = [{"name": f"v{round(v * 100):03d}",
             "spice": f".meas dc v{round(v * 100):03d} find v(vref) at={v}"}
            for v in SWEEP]
    meas.append({"name": "idd", "spice": ".meas dc idd find i(vdd) at=1.2"})
    return "Vdd vdd 0 1.2\n", {"kind": "dc", "args": "Vdd 1.32 0.80 -0.01"}, meas


def ramp_deck(ramp: str, level: str):
    v = LEVELS[level]
    tr = v / RATES[ramp]
    stop = tr + 2e-3
    meas = [at(f"after_{k}", tr + d if d < 2e-3 else stop) for k, d in AFTER.items()]
    meas.append({"name": "peak", "spice": ".meas tran peak max v(vref)"})
    if level == "1v20":
        meas.append({"name": "at_0v92",
                     "spice": ".meas tran at_0v92 find v(vref) when v(vdd)=0.92 rise=1"})
    step = "1u 1u" if ramp == "fast" else "20u 100u"
    tstep, tmax = step.split()
    return (f"Vdd vdd 0 pwl(0 0 {tr:.9g} {v})\n",
            {"kind": "tran", "args": f"{tstep} {stop:.9g} 0 {tmax}"}, meas)


def dip_deck():
    """0.30 V dips: 100 us deep, returning once at W-fast and once at W-slow rate."""
    fall = 125e-9                                     # 100 ns as a 10-90 % edge
    t = [0.0, 1.2 / RATES["fast"]]                    # startup
    t.append(t[-1] + 2e-3)                            # released
    d1_bottom = t[-1] + fall
    d1_return = d1_bottom + 100e-6
    d1_back = d1_return + 0.9 / RATES["fast"]
    d2_start = d1_back + 2e-3
    d2_bottom = d2_start + fall
    d2_return = d2_bottom + 100e-6
    d2_back = d2_return + 0.9 / RATES["slow"]
    stop = d2_back + 2e-3
    pwl = [(0, 0), (t[1], 1.2), (t[2], 1.2), (d1_bottom, 0.3), (d1_return, 0.3),
           (d1_back, 1.2), (d2_start, 1.2), (d2_bottom, 0.3), (d2_return, 0.3),
           (d2_back, 1.2), (stop, 1.2)]
    src = "Vdd vdd 0 pwl(" + " ".join(f"{a:.10g} {b}" for a, b in pwl) + ")\n"
    meas = [at("before", t[2]), at("in_dip1", d1_return), at("in_dip2", d2_return)]
    for n, back in (("1", d1_back), ("2", d2_back)):
        for k in ("10u", "100u", "1m"):
            meas.append(at(f"dip{n}_after_{k}", back + AFTER[k]))
    return src, {"kind": "tran", "args": f"1u {stop:.10g} 0 100u"}, meas


def plan():
    """``name -> (candidate, control, deck)``."""
    out = {}
    for c in CANDIDATES:
        out[f"{c}_dc"] = (c, False, dc_deck())
        out[f"{c}_dip"] = (c, False, dip_deck())
        for ramp in RATES:
            for level in LEVELS:
                out[f"{c}_{ramp}_{level}"] = (c, False, ramp_deck(ramp, level))
            out[f"{c}_ctl_{ramp}"] = (c, True, ramp_deck(ramp, "1v20"))
    return out


def compose(pdk, source: str, circuit: str, analysis: dict, meas: list[dict],
            corner: str, temp: int, title: str) -> str:
    """One self-contained deck; model and OSDI paths are the executing host's $PDK_ROOT."""
    def pdk_path(p: Path) -> str:
        return f"$PDK_ROOT/{pdk.variant}/{p.relative_to(pdk.path).as_posix()}"

    lines = [f"* {title}"]
    lines += [f".lib {pdk_path(pdk.family_lib(f))} {s}"
              for f, s in zip(hc.FAMILIES, hc.CORNERS[corner].sections)]
    lines += [f".temp {temp}", source.rstrip(), circuit.rstrip(), ".control",
              "set num_threads=1"]
    lines += [f"pre_osdi $PDK_ROOT/{pdk.variant}/{r}" for r in pdk.osdi_rel]
    lines.append(f"{analysis['kind']} {analysis['args']}")
    # ".meas <kind> <name> ..." card -> the control-block "meas" command
    lines += [m["spice"].lstrip(".") for m in meas]
    lines += [".endc", ".end", ""]
    return "\n".join(lines)


def units(names: list[str] | None = None):
    """``(unit_id, name, candidate, control, corner, temp, source, analysis, meas)``."""
    for name, (cand, control, (source, analysis, meas)) in plan().items():
        if names and name not in names:
            continue
        for corner in CORNERS:
            for temp in TEMPS:
                uid = f"{name}__{corner}__{'m' if temp < 0 else ''}{abs(temp)}c"
                yield uid, name, cand, control, corner, temp, source, analysis, meas


def build(names: list[str] | None = None) -> Path:
    pdk = find_pdk()
    decks = BUILD / "decks"
    decks.mkdir(parents=True, exist_ok=True)
    entries = []
    for uid, _, cand, control, corner, temp, source, analysis, meas in units(names):
        (decks / f"{uid}.spice").write_text(compose(
            pdk, source, fragment(cand, control), analysis, meas, corner, temp, uid))
        entries.append({"id": uid, "deck": f"decks/{uid}.spice", "timeout_s": 600})
    request = {"backend": "batch", "models": {"pdk": pdk.variant}, "decks": entries,
               "batch": {"job_timeout_s": 3500}}
    path = BUILD / "request.json"
    path.write_text(json.dumps(request, indent=1) + "\n")
    return path


def submit(names: list[str] | None, backend: str) -> int:
    path = build(names)
    cmd = ["klt", "sim", str(path), "--backend", backend, "-o", str(BUILD / "out"),
           "--report-out", str(BUILD / "report.json"), "--format", "json"]
    if backend == "batch":
        cmd += ["--wait-for-capacity", "600"]
    with open(BUILD / "stdout.json", "w") as fh:
        return subprocess.run(cmd, stdout=fh).returncode


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("step", choices=["build", "submit", "record"])
    ap.add_argument("names", nargs="*", help="subset of deck groups, e.g. A_dc")
    args = ap.parse_args()
    if args.step == "build":
        print(build(args.names))
        return 0
    if args.step == "submit":
        return submit(args.names, "batch")
    from record import write_record
    return write_record()


if __name__ == "__main__":
    sys.exit(main())
