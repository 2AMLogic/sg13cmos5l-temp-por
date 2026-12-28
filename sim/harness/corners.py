"""Process / voltage / temperature corner definitions and PVT grid mechanics.

GENERIC CORE:

- SG13CMOS5L corners over four device families (MOS, resistor, capacitor,
  PNP): the five MOS corners, corners where only the resistor, capacitor or PNP
  is extreme, and all-family ``bcs`` / ``wcs``. ``CORNER_SETS["pvt"]`` is the
  default; ``CORNER_SETS["tt"]`` is the reduced smoke-test set (not a valid
  evidence matrix on its own).
- :class:`Corner`, :class:`PvtPoint`, :func:`build_grid`, :func:`supply_points`,
  :func:`resolve_corners` -- the PVT-grid arithmetic itself (a corner ×
  temperature × supply full factorial, in a stable order).
- :func:`select_corner_names` -- which selection a run uses: an explicit
  ``--corners`` override, else the testbench manifest's ``corners``, else
  :data:`DEFAULT_CORNER_SET`. Empty or unknown selections are a
  :class:`CornerSelectionError`, never a silent fallback.
- :func:`sabotage` -- the harness's negative control: forces every corner's
  sections to typical so a corner-runner self-test can prove that switching
  corners actually changes what gets simulated, rather than silently
  simulating typical everywhere no matter what was asked for.

EXTENSION POINT -- call :func:`register_corner` (and optionally
:func:`register_corner_set`) to add block-specific corners.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field

# Default PVT axes. A block's own CLAUDE.md / spec should state its PVT
# requirement explicitly; these are reasonable open-PDK defaults to start
# from, not a substitute for that statement.
DEFAULT_TEMPERATURES_C: tuple[float, ...] = (-40.0, 27.0, 125.0)
DEFAULT_SUPPLY_TOLERANCE: float = 0.10  # +/-10 %
DEFAULT_NOMINAL_SUPPLY_V: float = 1.2  # sg13_lv core supply (README draft spec)

#: Device families in the order their ``.lib`` sections are included in the
#: generated deck (see runner.compose_deck). Each is read from its own corner
#: library (sim/pdk.json ``family_libs``).
FAMILIES: tuple[str, ...] = ("mos_lv", "res", "cap", "pnp")


@dataclass(frozen=True)
class Corner:
    """A named process corner: an ordered list of model ``.lib`` sections,
    one per entry in :data:`FAMILIES`."""

    name: str
    sections: tuple[str, ...]
    description: str = ""


def _corner(name: str, description: str, *, mos: str = "tt", res: str = "typ",
            cap: str = "typ", pnp: str = "typ") -> Corner:
    # The PNP library's section names carry no prefix.
    return Corner(name, (f"mos_{mos}", f"res_{res}", f"cap_{cap}", pnp), description)


CORNERS: dict[str, Corner] = {
    corner.name: corner
    for corner in (
        _corner("tt", "all typical"),
        _corner("ff", "fast MOS only", mos="ff"),
        _corner("ss", "slow MOS only", mos="ss"),
        _corner("fs", "fast NMOS / slow PMOS only", mos="fs"),
        _corner("sf", "slow NMOS / fast PMOS only", mos="sf"),
        _corner("res_bcs", "resistor only, best case", res="bcs"),
        _corner("res_wcs", "resistor only, worst case", res="wcs"),
        _corner("cap_bcs", "capacitor only, best case", cap="bcs"),
        _corner("cap_wcs", "capacitor only, worst case", cap="wcs"),
        _corner("pnp_bcs", "PNP only, best case", pnp="bcs"),
        _corner("pnp_wcs", "PNP only, worst case", pnp="wcs"),
        _corner("bcs", "every family fast / best case", mos="ff", res="bcs", cap="bcs", pnp="bcs"),
        _corner("wcs", "every family slow / worst case", mos="ss", res="wcs", cap="wcs",
                pnp="wcs"),
        # Negative control, in no corner set: a section no library defines. A
        # run of it must fail (sim/tests/test_smoke.py).
        _corner("control_bad_section", "CONTROL: nonexistent MOS section", mos="no_such_section"),
    )
}

CORNER_SETS: dict[str, tuple[str, ...]] = {
    # Minimum bar for a quick smoke run. Not a valid evidence matrix on its own.
    "tt": ("tt",),
    # The five classic MOS corners, everything else typical.
    "mos": ("tt", "ff", "ss", "fs", "sf"),
    # Every corner above except the control. Not a ratified matrix (issue #1).
    "pvt": tuple(name for name in CORNERS if not name.startswith("control_")),
}
DEFAULT_CORNER_SET = "pvt"


def register_corner(
    name: str, sections: tuple[str, ...], description: str = "", *, sets: tuple[str, ...] = ()
) -> None:
    """Extension point: add a block-specific corner (and optionally the
    corner set(s) it belongs to) on top of the generic core.

    ``sections`` must have one entry per :data:`FAMILIES` in order -- add to
    ``FAMILIES`` first if this corner needs a device family the core does not
    already sweep (e.g. a capacitor or resistor family).
    """
    if len(sections) != len(FAMILIES):
        raise ValueError(
            f"corner {name!r}: {len(sections)} section(s) given, "
            f"expected one per family {FAMILIES!r}"
        )
    CORNERS[name] = Corner(name=name, sections=sections, description=description)
    for set_name in sets:
        CORNER_SETS[set_name] = CORNER_SETS.get(set_name, ()) + (name,)


def register_corner_set(name: str, corner_names: tuple[str, ...]) -> None:
    """Extension point: name a group of (already-registered) corners."""
    unknown = [c for c in corner_names if c not in CORNERS]
    if unknown:
        raise KeyError(f"corner set {name!r} references unknown corner(s): {unknown}")
    CORNER_SETS[name] = tuple(corner_names)


class CornerSelectionError(KeyError, ValueError):
    """A corner selection that cannot be resolved: empty, blank, or naming a
    corner / corner set that is not registered.

    Subclasses ``KeyError`` (what :func:`resolve_corners` raised for unknown
    names before) and ``ValueError`` (what manifest validation raises), so
    existing ``except`` clauses keep working. ``str()`` is the plain message,
    not ``KeyError``'s quoted repr, so a CLI can print it as-is.
    """

    def __str__(self) -> str:
        return str(self.args[0]) if self.args else ""


def parse_corner_list(text: str) -> list[str]:
    """Split a comma-separated ``--corners`` value into names.

    Surrounding whitespace is ignored; an empty value or an empty element
    (``""``, ``"mos,"``, ``" , "``) is a :class:`CornerSelectionError` rather
    than silently meaning "the default".
    """
    names = [part.strip() for part in text.split(",")]
    if not any(names):
        raise CornerSelectionError("empty corner selection; name at least one corner or corner set")
    if not all(names):
        raise CornerSelectionError(f"corner selection {text!r} contains an empty name")
    return names


def select_corner_names(
    cli_names: list[str] | tuple[str, ...] | None,
    manifest_names: list[str] | tuple[str, ...] | None,
) -> list[str]:
    """Which corner / corner-set names a run should use.

    Precedence: an explicit CLI selection (``cli_names`` not ``None``) wins;
    otherwise the testbench manifest's ``corners`` selection; otherwise the
    generic :data:`DEFAULT_CORNER_SET`. A selection that is present but
    empty is an error, never a fallback to the next source.
    """
    for source, names in (("--corners", cli_names), ("manifest 'corners'", manifest_names)):
        if names is None:
            continue
        names = list(names)
        if not names:
            raise CornerSelectionError(f"{source}: empty corner selection")
        return names
    return [DEFAULT_CORNER_SET]


def resolve_corners(names: list[str] | tuple[str, ...] | None) -> list[Corner]:
    """Turn a list of corner *or* corner-set names into Corner objects.

    ``None`` means the generic :data:`DEFAULT_CORNER_SET`. An empty list, a
    blank name, or a name that is neither a registered corner nor a
    registered corner set raises :class:`CornerSelectionError`.
    """
    if names is None:
        names = [DEFAULT_CORNER_SET]
    names = list(names)
    if not names:
        raise CornerSelectionError("empty corner selection; name at least one corner or corner set")
    resolved: list[Corner] = []
    seen: set[str] = set()
    for name in names:
        if not isinstance(name, str) or not name.strip():
            raise CornerSelectionError(f"invalid corner name {name!r}")
        expanded = CORNER_SETS.get(name, (name,))
        for corner_name in expanded:
            if corner_name in seen:
                continue
            if corner_name not in CORNERS:
                raise CornerSelectionError(
                    f"unknown corner {corner_name!r}; "
                    f"known corners: {', '.join(sorted(CORNERS))}; "
                    f"known sets: {', '.join(sorted(CORNER_SETS))}"
                )
            seen.add(corner_name)
            resolved.append(CORNERS[corner_name])
    return resolved


def sabotage(corner_list: list[Corner]) -> list[Corner]:
    """Return the same corner *names* with every section forced to typical.

    This is the harness's negative control, not a feature: it reproduces the
    exact silent failure mode a corner sweep is most exposed to -- a runner
    that appears to sweep process corners but actually simulates typical
    everywhere (wrong model include, ignored parameter, wrong section name).
    A self-test should run once normally and once sabotaged; the sabotaged
    run's per-axis sensitivity checks (see report.axis_sensitivity) MUST
    fail. If they pass, corner switching is not taking effect and every
    downstream evidence record is worthless. Force ``--no-write`` whenever
    this is used -- a sabotaged run must never enter the evidence tree.
    """
    typical = CORNERS["tt"].sections
    return [
        Corner(name=corner.name, sections=typical, description=f"SABOTAGED ({corner.description})")
        for corner in corner_list
    ]


def supply_points(
    nominal_v: float = DEFAULT_NOMINAL_SUPPLY_V,
    tolerance: float = DEFAULT_SUPPLY_TOLERANCE,
) -> list[float]:
    """Nominal supply and its +/- tolerance rails, low to high."""
    if tolerance <= 0:
        return [round(nominal_v, 6)]
    return [
        round(nominal_v * (1.0 - tolerance), 6),
        round(nominal_v, 6),
        round(nominal_v * (1.0 + tolerance), 6),
    ]


def _format_supply(vdd: float) -> str:
    """Shortest fixed-point text of ``vdd`` with >= 2 and <= 6 decimals."""
    text = f"{vdd:.6f}".rstrip("0")
    whole, _, frac = text.partition(".")
    return f"{whole}.{frac.ljust(2, '0')}"


class DuplicateArtifactError(ValueError):
    """Two grid points map to the same per-point artifact id."""


def check_unique_artifact_ids(points: "list[PvtPoint]") -> None:
    """Raise :class:`DuplicateArtifactError` if any two points share a
    ``corner_id`` (and so would overwrite each other's deck and log)."""
    seen: dict[str, PvtPoint] = {}
    dupes: list[str] = []
    for point in points:
        cid = point.corner_id
        if cid in seen:
            dupes.append(cid)
        seen[cid] = point
    if dupes:
        raise DuplicateArtifactError(
            "duplicate PVT artifact id(s) in grid: "
            + ", ".join(sorted(set(dupes)))
            + "; remove duplicate corners/temperatures/supplies"
        )


@dataclass(frozen=True)
class PvtPoint:
    """One point in the PVT grid -- exactly one ngspice invocation."""

    corner: Corner
    temp_c: float
    vdd: float
    index: int = field(default=0, compare=False)

    @property
    def corner_id(self) -> str:
        """``<process>_<temp>c_<supply>v`` -- the per-corner log/evidence id.

        The supply keeps at least two decimals (``1.80``) and grows to as many
        as needed (up to 6, matching :func:`supply_points` rounding) so close
        supplies such as 1.801 and 1.804 get distinct ids. Grids whose
        supplies are exact to two decimals (the defaults) keep their
        historical ids.
        """
        return f"{self.corner.name}_{self.temp_c:g}c_{_format_supply(self.vdd)}v"

    def as_dict(self) -> dict:
        return {
            "corner": self.corner.name,
            "corner_sections": list(self.corner.sections),
            "temp_c": self.temp_c,
            "vdd": self.vdd,
            "corner_id": self.corner_id,
        }


def build_grid(
    corners: list[Corner],
    temperatures: list[float] | tuple[float, ...],
    supplies: list[float],
) -> list[PvtPoint]:
    """Full factorial P x V x T grid, in a stable, reproducible order."""
    return [
        PvtPoint(corner=corner, temp_c=float(temp), vdd=float(vdd), index=i)
        for i, (corner, temp, vdd) in enumerate(
            itertools.product(corners, temperatures, supplies)
        )
    ]
