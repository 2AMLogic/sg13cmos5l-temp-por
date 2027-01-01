#!/usr/bin/env python3
"""The imported reset-path netlist: its source pin, its listed changes, and a check.

    python3 reset-path/port.py check          # exit 1 on an unlisted difference
    python3 reset-path/port.py list           # print every difference

`design/por_reset.spice` is the SG13G2 `por_reset` of 2AMLogic/sg13g2-temp-por
at commit ``SOURCE_COMMIT``, byte for byte in ``design/upstream/``, with its
two MIM capacitors replaced by ``cap_cmomf``, a metal-oxide-metal capacitor
that exists on IHP SG13CMOS5L (issue #4), and its three divider resistors
rescaled for the ``pnpMPA`` reference (issue #25, DR-0003). This module is the
one place that knows the changes: the benches (``run.py``, ``loaded.py``) take
their DUT lines from here, and ``check`` runs without a simulator or a PDK
install, so CI can hold the import to the pin. It fails when any device line
differs from the source without being listed in ``DIFFERENCES``.

Standard library only.
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))

SOURCE_REPO = "2AMLogic/sg13g2-temp-por"
SOURCE_COMMIT = "54c68c2dbed70464f5e2ceb7e510a4cddd760edf"
SOURCE_PATH = "design/por_reset.spice"
SOURCE_SHA256 = "975cc744d65ccdb9f72d39c63d6ada9a883ea4e7b8856830beade6223413780b"
UPSTREAM = ROOT / "design" / "upstream" / "por_reset-54c68c2.spice"
NETLIST = ROOT / "design" / "por_reset.spice"

#: The capacitor that replaces both MIM units: Metal1..Metal4 fringe MoM.
CAPACITOR = "cap_cmomf"
#: ``C = areacap * w * l`` with ``areacap = 0.372 + 3 * 0.305 = 1.287 fF/µm²``
#: for ``mmin=1, mmax=4`` (cap_cmomf.lib). The model adds a small perimeter
#: term; the values below were measured with the model, not from the formula.
AREACAP_FF_UM2 = 1.287
GLEAK_S = 1e-12            # cap_cmomf.va GLEAK: a 1 TΩ parallel leak, a model constant

#: Every difference from the source, in file order: (name, upstream line,
#: imported line, why). The capacitor values were measured with each PDK's
#: model at 27 °C, 1 kHz, 1.2 V.
DIFFERENCES = (
    ("XRTP", "XRTP vdd vsense vss rppd w=1u l=742.4u m=1 b=0",
     "XRTP vdd vsense vss rppd w=1u l=1661.1u m=1 b=0",
     "divider top for a 0.558 V reference: released-state tap 0.6272 of VDD "
     "(was 0.8334 for 0.75 V)"),
    ("XRB", "XRB vsense rb2 vss rppd w=1u l=2321.5u m=1 b=0",
     "XRB vsense rb2 vss rppd w=1u l=2307.1u m=1 b=0",
     "asserted-state tap 1/1.720 = 0.5814 of VDD (was 0.7577): rising trip "
     "1.720 x V_ref, 0.960 V at A's 0.558 V"),
    ("XRB2", "XRB2 rb2 vss vss rppd w=1u l=1391.7u m=1 b=0",
     "XRB2 rb2 vss vss rppd w=1u l=487.4u m=1 b=0",
     "hysteresis leg: falling trip 0.927 of the rising one, 70 mV at 0.960 V "
     "(was 0.909, 90 mV at 0.990 V)"),
    ("XCF", "XCF flt vss cap_cmim w=45u l=45u m=1",
     "XCF flt vss cap_cmomf w=48.63u l=48.63u mmin=1 mmax=4",
     "3.0447 pF MIM, 45 µm square (2025 µm²) -> 3.0436 pF MoM, 48.63 µm square "
     "(2365 µm²), -0.04 %; leakage 1.2 pA at 1.2 V"),
    ("XC2", "XC2 vdd c2 cap_cmim w=36u l=36u m=1",
     "XC2 vdd c2 cap_cmomf w=38.92u l=38.92u mmin=1 mmax=4",
     "1.9498 pF MIM, 36 µm square (1296 µm²) -> 1.9495 pF MoM, 38.92 µm square "
     "(1515 µm²), -0.01 %; leakage 1.2 pA at 1.2 V"),
)
#: Issue #25 (DR-0003): the divider, rescaled from the sibling's 0.75 V
#: reference to candidate A. The released-state total stays 4455.6 µm of 1 µm
#: ``rppd``, so the divider current is unchanged.
DIVIDER_RISE = 1.720       # V_rise / V_ref: DR-0002's factor, centres A's corner spread on 0.99 V
DIVIDER_FALL_RATIO = 0.927  # V_fall / V_rise: 70 mV under the 0.960 V `tt` trip
DIVIDER_LINES = ("XRTP", "XRB", "XRB2")
CAPACITOR_LINES = ("XCF", "XC2")
#: Instance prefix of every part the ``nocap`` control removes: both capacitors
#: and the switch that couples XC2 to the supply.
FILTER_PARTS = ("XCF ", "XC2 ", "XPS ")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def rel(path: Path) -> str:
    """A path as the repo names it, or as it is when it sits outside the repo."""
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def device_lines(text: str) -> list[str]:
    """Lines ngspice reads: comments dropped, whitespace-normalised."""
    out = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(("*", "$")):
            continue
        out.append(" ".join(stripped.split()))
    return out


def capacitor_line(name: str, kc: float = 1.0) -> str:
    """The imported capacitor line with its width, and so its capacitance,
    multiplied by ``kc`` (``C`` is proportional to ``w`` at fixed ``l``)."""
    imported = next(d[2] for d in DIFFERENCES if d[0] == name)
    fields = imported.split()
    width = float(next(f[2:].rstrip("u") for f in fields if f.startswith("w=")))
    at = next(i for i, f in enumerate(fields) if f.startswith("w="))
    fields[at] = f"w={kc * width:.7g}u"
    return " ".join(fields)


def list_differences() -> list[tuple[str, str, str]]:
    """(upstream line, imported line, why) for every device line that differs,
    in file order; a line present on one side only is paired with ``None``."""
    upstream = device_lines(UPSTREAM.read_text())
    imported = device_lines(NETLIST.read_text())
    listed = {d[1]: d for d in DIFFERENCES}
    out = []
    for a, b in zip(upstream, imported):
        if a != b:
            why = listed[a][3] if a in listed and listed[a][2] == b else "NOT LISTED"
            out.append((a, b, why))
    for i in range(min(len(upstream), len(imported)), max(len(upstream), len(imported))):
        a = upstream[i] if i < len(upstream) else None
        b = imported[i] if i < len(imported) else None
        out.append((a, b, "NOT LISTED"))
    return out


def check() -> list[str]:
    """Problems with the import; empty when it is exactly the listed change."""
    problems = []
    data = UPSTREAM.read_bytes()
    if sha256(data) != SOURCE_SHA256:
        problems.append(f"{rel(UPSTREAM)}: SHA-256 {sha256(data)} is not the "
                        f"pinned source {SOURCE_SHA256}")
    upstream, imported = device_lines(UPSTREAM.read_text()), device_lines(NETLIST.read_text())
    if len(upstream) != len(imported):
        problems.append(f"the source has {len(upstream)} device lines and the import "
                        f"{len(imported)}: a line was added or removed")
    differences = list_differences()
    for a, b, why in differences:
        if why == "NOT LISTED":
            problems.append(f"unlisted difference: {a!r} -> {b!r}")
    for d in DIFFERENCES:
        if not any(a == d[1] and b == d[2] for a, b, _ in differences):
            problems.append(f"listed difference not found: {d[1]!r} -> {d[2]!r}")
    text = NETLIST.read_text()
    if SOURCE_COMMIT not in text or SOURCE_SHA256 not in text:
        problems.append(f"{rel(NETLIST)}: header must name the source "
                        "commit and its SHA-256")
    return problems


def dut_lines(variant: str, kc: float = 1.0) -> list[str]:
    """The imported netlist's device lines, for the bench: ``full`` scales both
    capacitors by ``kc``; ``nocap`` removes every filter part (a control that
    must fail the dip test)."""
    lines = device_lines(NETLIST.read_text())
    if variant == "nocap":
        return [ln for ln in lines if not ln.startswith(FILTER_PARTS)]
    if variant != "full":
        raise ValueError(variant)
    return [capacitor_line(ln.split()[0], kc) if ln.startswith(CAPACITOR_LINES) else ln
            for ln in lines]


def main(argv: list[str]) -> int:
    if argv == ["check"]:
        problems = check()
        print("\n".join(problems) if problems else
              f"por_reset import matches {SOURCE_REPO}@{SOURCE_COMMIT[:12]} "
              f"apart from {', '.join(d[0] for d in DIFFERENCES)}")
        return 1 if problems else 0
    if argv == ["list"]:
        for a, b, why in list_differences():
            print(f"- `{a}`\n  -> `{b}`\n  {why}")
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
