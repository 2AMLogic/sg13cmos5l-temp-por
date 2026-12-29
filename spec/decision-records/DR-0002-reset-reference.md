# DR-0002: reset reference without an NPN

- **Status**: proposed
- **Date**: 2026-12-29
- **Issue**: #3
- **Spec rows**: none changed. T3 and T4 are read as proposed targets.
- **Evidence**: [record 20261229-013902-9400e9f](../../sim/reset-ref/records/20261229-013902-9400e9f.md)
  (values in the `.json` beside it). PDK `f7bca326`, ngspice 47, netlist hashes in the record.

## Decision

Take **candidate A**, a `pnpMPA` PTAT core plus a divided junction voltage
([design/por_ref_pnp.spice](../../design/por_ref_pnp.spice)), as the reset
reference. It gives **0.558 V** (`tt`, 27 °C, 1.2 V).

This is a **conditional go**. A is accurate enough for the 0.92 to 1.06 V window
once the supply is high enough and the circuit has settled. It does **not** say
when it is not yet valid. A reset path that compares against it needs a
reference-ready qualifier, which is not designed or simulated.

## Candidates

| | A: `pnpMPA` | B: MOS weak inversion |
|---|---|---|
| Reference, `tt` 27 °C | 0.558 V | 0.312 V |
| Spread over 11 corners × 3 temperatures | ±3.56 % | ±11.29 % |
| Lowest supply within ±2 %, worst point | 0.90 V (`fs`, −40 °C) | 1.08 V |
| Trip span with one ideal divider | 0.955 to 1.025 V | 0.878 to 1.102 V |
| Window left for comparator, divider, mismatch | ±3.51 % | none (−4.22 %) |
| Supply current at 1.2 V | 1.9 to 4.2 µA | 1.6 to 3.0 µA |

B is rejected: its corner spread alone is wider than the window (±7.07 %).

## Tolerance

±2 % of the same corner and temperature's value at 1.2 V. The window is
0.99 V ± 7.07 %. A 2 % supply-dependent error is about 20 mV at the trip and
leaves about ±5 % for corner and temperature spread, divider ratio, comparator
offset and mismatch. A uses 3.56 % of that for spread.

## Trip window supported

With an **ideal** divider (1.720) and comparator, A's own trip is 0.955 to
1.025 V, inside 0.92 to 1.06 V. This is arithmetic on the DC reference values,
not a simulated trip. No comparator, hysteresis or release delay exists yet.

## What the reference does not do

1. **Early "good" on a slowly rising supply.** Below its floor A falls faster
   than the supply. The ideal comparator above reads good at supplies up to
   0.85 V (`fs`, −40 °C), 0.83 V (`ss`) and 0.82 V (`wcs`), and at 0.80 V, the
   lowest swept, in four more cold points. Supplies below 0.80 V were not swept.
2. **Not valid during a 10 µs ramp.** When `VDD` crosses 0.92 V, 10 of 33 points
   are outside ±2 %, the worst near zero. All points are inside 10 µs after the
   ramp ends. T8 allows up to 1000 µs of release delay.

So the qualifier must hold "not ready" below at least 0.86 V, say "ready" by
0.955 V at every corner, and cover the settling time on fast edges. Options,
none simulated:

- a separate ready detector on the mirror headroom or on settled core current
  (the startup node `su` shows only that current flows, which is not enough);
- a comparator that feeds the junctions from the supply through resistors, so
  there is no separate reference to collapse. This would replace A.

Candidate B is too spread to serve as the qualifier: its threshold cannot be
placed between those two limits.

**For the reset path (#4)**: the reference leaves ±2 % below 0.90 V at `fs`,
−40 °C, where the ideal trip is 0.962 V. A falling threshold more than about
60 mV under the rising one is therefore outside the reference's stated range
there. T4 allows 50 to 150 mV (stretch minimum 80 mV). The sibling's reset path
expects 0.75 V, so its divider must be re-scaled for 0.558 V.

## Startup

A has no resistor across its core junctions, so the mirror current is the
junction current and the Banba resistor-only state does not exist. The startup
branch mirrors that current and releases once it flows. With the branch, every
scored ramp and dip point ends in tolerance. With its output device removed,
11 of 33 points fail on the fast ramp and 8 on the slow ramp; the rest start in
simulation without it. The branch is shown to be needed, not shown to be
sufficient on silicon.

## Why sg13cmos5l-bandgap is not reused

[sg13cmos5l-bandgap](https://github.com/2AMLogic/sg13cmos5l-bandgap/blob/8eb0227795c5c33d5b3d1b174757968b6b037618/README.md)
runs from 3.3 V. The reset supervises the 1.2 V rail and must be right at
0.92 V on it; a 3.3 V rail may be absent or late at that moment, and T1 has no
3.3 V supply.

## Limits of the evidence

- **No mismatch.** The sections run are non-mismatch; `pnpMPA` has no mismatch
  model at all. By design arithmetic (not simulated), 1 mV of amplifier offset
  moves A by about 0.8 %, so mismatch could use much of the ±3.51 %.
- Three points are not scored (simulator "timestep too small"): the dip at
  −40 °C in `res_wcs` and `pnp_wcs`, and one control run.
- No load on the reference, no comparator, no layout or parasitics. Dips are to
  0.30 V only, not the §2.4 set. Corners are 9 named process corners plus the
  joint `bcs` and `wcs`.
- A's resistors total about 6.1 mm of 1 µm `rhigh`, plus 40 PNP units. Area is
  not measured.
