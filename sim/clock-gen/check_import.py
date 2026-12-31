"""List the complete allowed clock_gen diff and verify it against the pinned bytes."""
import difflib
import hashlib
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PIN = "378f33ed8fcd086dd9e8121be932a0a563b7b85f"
UPSTREAM_SHA256 = "7d50aeb8b729d33fe0c411dfd72606c22ac9e0f279de3033f877a9c71edc8268"
PORT_HEADER = f"* Port of 2AMLogic/sg13g2-temp-por design/clock_gen.spice @ {PIN}\n"
SOURCE_HEADER = ('** klt-netlist-inputs: {"pdk_variant": "ihp-sg13g2", "rcfile": '
                 '"xschemrc", "xschem_version": "3.4.7"}\n** sch_path: design/clock_gen.sch\n')
PORTS = ".subckt clock_gen vdd vss chop p1 p2 p3"
RING = dict(zip(("XRC1", "XRC2", "XRC3", "XRC4", "XRC5"), ("ro2", "ro3", "ro4", "ro5", "ro1")))
TOGGLE = {"XTMC": "tm", "XTSC": "ts"}
HOLD = {"XR1MC": "r1m", "XR2MC": "r2m", "XR3MC": "r3m",
        "XR1SC": "r1q", "XR2SC": "r2q", "XR3SC": "r3q"}


def original(port: str) -> str:
    """Undo only the listed, exact replacements; authenticate everything else by hash."""
    edits = [(PORT_HEADER, SOURCE_HEADER), (PORTS + " params: k_c=1\n", PORTS + "\n")]
    for devices, size, old in [(RING, "13.25u", "12.5e-6"), (TOGGLE, "5u", "4.5e-6"),
                               (HOLD, "10u", "9e-6")]:
        for name, node in devices.items():
            prefix = f"{name} {node} vss "
            edits.append((prefix + f"cap_cmomf w={{{size}*k_c}} l={size} mmin=1 mmax=4\n",
                          prefix + f"cap_cmim w={old} l={old} m=1\n"))
    source = port
    for new, old in edits:
        if source.count(new) != 1:
            raise ValueError(f"missing or duplicated port line: {new.rstrip()}")
        source = source.replace(new, old)
    if hashlib.sha256(source.encode()).hexdigest() != UPSTREAM_SHA256:
        raise ValueError(f"unlisted change relative to {PIN}:design/clock_gen.spice")
    return source


def main():
    port = (HERE.parents[1] / "design/clock_gen.spice").read_bytes().decode()
    src = original(port)
    sys.stdout.writelines(difflib.unified_diff(src.splitlines(True), port.splitlines(True),
                                               f"{PIN}/design/clock_gen.spice", "design/clock_gen.spice"))


if __name__ == "__main__":
    main()
