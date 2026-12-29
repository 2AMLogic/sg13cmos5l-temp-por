"""Compose SG13CMOS5L clock-generator decks for klt sim."""
import argparse
from dataclasses import asdict, dataclass
from itertools import product
import hashlib
import json
import os
import platform
import subprocess
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
SIM = HERE.parent
sys.path.insert(0, str(SIM))

from harness.corners import CORNERS, FAMILIES
from harness.pdk import find_pdk
from harness.runner import ngspice_version
from harness import toolchain
from check_import import original

CIRCUIT = SIM.parent / "design/clock_gen.spice"
LOAD = HERE / "core-load.spice"
SOLVER = "method=gear maxord=1 rshunt=1e12 cshunt=1e-14 itl4=100 abstol=1e-9"
SIGNALS = "v(vdd) v(xdut.osc) v(chop) v(p1) v(p2) v(p3) i(vdd) i(vld)"


@dataclass(frozen=True)
class Point:
    corner: str = "tt"
    temp: int = 25
    volts: float = 1.2
    scale: float = 1.0
    ramp_s: float = 10e-6
    step_s: float = 10e-9
    swap: bool = False
    hold_s: float = 2e-3
    refined: bool = False
    options: str = ""   # extra .options for solver-only changes; no element is added

    @property
    def stop(self):
        return self.ramp_s + self.hold_s

    @property
    def start(self):
        # Integrate from zero; store the final 100 us at the settled rail.
        return self.stop - 100e-6


def deck(point, pdk, circuit, load):
    prefix = f"$PDK_ROOT/{pdk.variant}/"
    libraries = [f".lib {prefix}{pdk.family_libs_rel[f]} {s}"
                 for f, s in zip(FAMILIES, CORNERS[point.corner].sections)]
    commands = [f"pre_osdi {prefix}{path}" for path in pdk.osdi_rel]
    phases = "p1 p3 p2" if point.swap else "p1 p2 p3"
    solver = SOLVER
    if point.refined:
        solver += " klu trtol=1 chgtol=1e-17"
    if point.options:
        solver += " " + point.options
    return "\n".join([
        "* Loaded SG13CMOS5L chopping clock",
        *libraries, f".temp {point.temp}", f".options {solver}",
        f"Vdd vdd 0 PWL(0 0 {point.ramp_s:.12g} {point.volts})",
        f"Xdut vdd 0 chop {phases} clock_gen k_c={point.scale}",
        load.rstrip(), circuit.rstrip(),
        ".control", "set num_threads=1", "set filetype=binary", *commands,
        f"save {SIGNALS}",
        f"tran {point.step_s:g} {point.stop:.12g} {point.start:.12g} {point.step_s:g}",
        f"write clock.raw {SIGNALS}", "quit", ".endc", ".end", ""])


def points(group):
    if group == "corners":
        corners = ("tt", "ff", "ss", "fs", "sf", "res_bcs", "res_wcs")
        for corner, temp, volts, scale in product(corners, (-40, 27, 125),
                                                  (1.08, 1.20, 1.32), (0.794, 1.0, 1.206)):
            name = f"{corner}_{temp}c_{volts:.2f}v_k{scale:.3f}".replace("-", "m").replace(".", "p")
            yield name, Point(corner, temp, volts, scale, hold_s=250e-6)
    elif group == "startup":
        yield "cold_fast", Point(temp=-40, volts=1.08)
        yield "cold_slow", Point(temp=-40, volts=1.08, ramp_s=0.1, step_s=100e-9)
    elif group == "slow-retry":
        yield "cold_slow_refined", Point(temp=-40, volts=1.08, ramp_s=0.1,
                                         step_s=50e-9, refined=True)
    elif group in ("slow-long", "fast-match"):
        # One maximum step and solver change per name, on both supply ramps.
        for label, step_s, options in (
                ("klu", 100e-9, "klu"),
                ("klu_chg", 100e-9, "klu chgtol=1e-17"),
                ("klu_chg_1us", 1e-6, "klu chgtol=1e-17"),
                ("klu_tr1", 100e-9, "klu trtol=1 chgtol=1e-17")):
            ramp_s = 0.1 if group == "slow-long" else 10e-6
            yield f"{group.replace('-', '_')}_{label}", Point(
                temp=-40, volts=1.08, ramp_s=ramp_s, step_s=step_s, hold_s=250e-6,
                options=options)
    elif group == "budget":
        yield "budget", Point()
    elif group == "control":
        yield "nominal", Point(hold_s=250e-6)
        yield "swapped", Point(hold_s=250e-6, swap=True)
    elif group == "resolution":
        yield "nominal_half", Point(hold_s=250e-6, step_s=5e-9)
    else:
        raise ValueError(f"unknown campaign group {group!r}")


def build(group, directory, backend, name=None, timeout_s=None):
    # Remove this guard once 2AMLogic/klayout-tools#12105 is closed and verified.
    if group == "slow-long" and backend == "batch":
        raise SystemExit("slow-long batch blocked: simlong lacks ihp-sg13cmos5l "
                         "(2AMLogic/klayout-tools#12105). A local run needs a dedicated "
                         "simulation host, not a shared dispatch worker; see README.md.")
    selected = dict(points(group))
    if name is not None:
        if name not in selected:
            raise ValueError(f"unknown {group} point {name!r}")
        selected = {name: selected[name]}
    circuit, load = CIRCUIT.read_bytes(), LOAD.read_bytes()
    original(circuit.decode())
    pdk = find_pdk(SIM)
    version = ngspice_version()
    drifts = toolchain.check(pdk.version, version, platform.python_version())
    if drifts:
        raise SystemExit(toolchain.format_drifts(drifts))
    directory.mkdir(parents=True)   # a new campaign owns its decks and outputs
    (directory / "decks").mkdir()
    entries, manifest = [], {}
    for name, point in selected.items():
        path = Path("decks") / f"{name}.spice"
        (directory / path).write_text(deck(point, pdk, circuit.decode(), load.decode()))
        # Fast-corner points need about 450 s on one core; leave room for slower workers.
        timeout = 3300 if point.hold_s == 2e-3 else 1800
        if group == "slow-long":
            timeout = 7000
        entries.append({"id": name, "deck": str(path), "outputs": ["clock.raw"],
                        "timeout_s": timeout_s or timeout})
        manifest[name] = asdict(point)
    request = {"models": {"pdk": pdk.variant}, "decks": entries}
    if backend == "batch":
        # Each job holds at most 27 decks (189 points make 7 jobs) on a 16-vCPU worker.
        # Two jobs in flight: launching all seven at once ran out of fleet capacity.
        request["batch"] = {"job_timeout_s": 3500, "max_units_per_job": 27,
                            "max_concurrent_jobs": 2}
        request["options"] = {"max_workers": 8}
    (directory / "request.json").write_text(json.dumps(request, indent=2) + "\n")
    (directory / "points.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (directory / "toolchain.json").write_text(json.dumps(
        {"submitter_pdk": pdk.version, "submitter_ngspice": version, "backend": backend,
         "circuit_sha256": hashlib.sha256(circuit).hexdigest(),
         "load_sha256": hashlib.sha256(load).hexdigest()},
        indent=2) + "\n")
    return pdk


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("group", choices=["corners", "startup", "slow-retry", "slow-long", "fast-match",
                                          "budget", "control", "resolution"])
    parser.add_argument("directory", type=Path, help="new campaign output directory")
    parser.add_argument("--backend", choices=["batch", "local-parallel"], default="batch")
    parser.add_argument("--point", help="run a single named deck, e.g. cold_slow")
    parser.add_argument("--workers", type=int, default=2, help="workers for a local run")
    parser.add_argument("--timeout-s", type=int, help="per-deck wall time limit in seconds")
    args = parser.parse_args()
    if args.timeout_s is not None and args.timeout_s <= 0:
        parser.error("--timeout-s must be positive")
    out = args.directory.resolve()
    pdk = build(args.group, out, args.backend, args.point, args.timeout_s)
    cmd = ["klt", "sim", str(out / "request.json"), "--backend", args.backend,
           "-o", str(out / "out"), "--report-out", str(out / "report.json"), "--format", "json"]
    if args.backend == "batch":
        cmd += ["--wait-for-capacity", "600"]
    else:
        cmd += ["--max-workers", str(args.workers)]
    with (out / "stdout.json").open("w") as stream:
        return subprocess.run(cmd, stdout=stream, env={**os.environ, "PDK_ROOT": str(pdk.path.parent)}).returncode


if __name__ == "__main__":
    sys.exit(main())
