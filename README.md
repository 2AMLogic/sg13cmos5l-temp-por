# sg13cmos5l-temp-por

A temperature sensor and power-on reset on the [IHP SG13CMOS5L](https://github.com/IHP-GmbH/IHP-Open-PDK/tree/dev/ihp-sg13cmos5l) open PDK,
designed by AI agents driving
[klayout-tools](https://github.com/2AMLogic/klayout-tools) and the open-source
flow — xschem + ngspice, with layout, DRC, and LVS through klayout-tools.

It does two jobs on one small macro: it holds a chip in reset until the 1.2 V
supply is high enough and again when the supply dips, and it gives an analog
voltage that rises with die temperature.

## Status

```
Area (measured, post-layout): not yet measured
Design stage: spec
```

<!-- The two fields above are correct as they stand for a repo where nothing is
     built yet, so there is nothing to fill in here — only to keep current. They
     are a fixed-location summary a chip-level integrator reads without parsing
     the prose below, so the keys, their spelling, and their order do not change.

     Area (measured, post-layout): the as-built area of a DRC-clean,
     LVS-matched layout, as a number with units (e.g. 1.059 mm²), taken from
     this repo's own committed measurement. Never a target, a plan, or an
     estimate — the ratified bound is the AREA row of the target-specification
     table below. Until a layout exists, the literal "not yet measured".

     Design stage: exactly one token, from this ladder, in order —
     spec | schematic-sim | layout-DRC-LVS-clean | extracted-verified | silicon
     — describing what this repo has produced and recorded evidence for, never
     what it is aiming at. One token; not a range, not a hedge, not prose. -->

**Specification phase.** Block-level SPICE experiments cover the reset reference
and the on-die chopping clock. The complete macro still awaits integration.

**Not being built yet:**

- **The complete reset path and temperature circuit.** The [reset reference](sim/reset-ref/),
  [reset path](sim/reset-path/) and [chopping clock](sim/clock-gen/) have
  standalone benches. The reset path is the SG13G2 netlist with MoM capacitors
  in place of its MIM ones (issue #4), characterised against an ideal reference.
  A reference-ready qualifier, a rescaled divider and a bench that runs the
  path on the `pnpMPA` reference exist (issue #25). 11 of its 33 corner and
  temperature points have run, and they show misses, one of them a reset
  released under 0.92 V. See [DR-0003](spec/decision-records/DR-0003-reference-ready-qualifier.md), section 7.
  The temperature core has yet to run with the on-die clock. There is no layout,
  and the circuits are SPICE netlists, not drawn in xschem.
- **A digital temperature readout.** The first version has analog outputs only.
  `rtl/`, `flow/` and `verification/` are scaffold folders with no design in
  them, and no synthesized logic is planned.
- **A second supervised rail (3.3 V).** It needs its own decision record.

**Two known gaps.** SG13CMOS5L has no NPN transistor, so the reset reference of
the SG13G2 sibling cannot be used. A `pnpMPA` replacement is proposed in
[DR-0002](spec/decision-records/DR-0002-reset-reference.md). A reference-ready
qualifier for it is proposed in
[DR-0003](spec/decision-records/DR-0003-reference-ready-qualifier.md); at the
points measured it misses its own checks, misses 3 µs supply faults and at one
corner releases the reset early, so the reference cannot drive a reset yet. The PDK also has no
mismatch model for `pnpMPA`, the only bipolar device, so a 3σ temperature
accuracy cannot be shown from the models alone (issue #5).

## Built agent-native

Every specification, decision record, testbench, and line of documentation in
this repo is produced by AI agents working from a ratified spec and an
append-only evidence trail — not human-authored work that agents merely
assisted with. Verification is the product: every claim traces to a recorded
result. Where the agents hit friction with the open-source tooling — most often
[klayout-tools](https://github.com/2AMLogic/klayout-tools) — that friction gets
filed as a public issue against the tool itself, so the fix benefits everyone
using IHP SG13CMOS5L, not just this repo.

## Target specification (PROPOSED, not ratified; see issue #1)

**Status: proposed.** The canonical table, with test conditions, loads, corner
sets and methods, is [spec/target-spec.md](spec/target-spec.md). The reasons and
evidence gaps are in
[DR-0001](spec/decision-records/DR-0001-target-spec.md). No row is met or
ratified.

| ID | Parameter | Unit | Min | Typ | Max | Stretch |
|---|---|---|---|---|---|---|
| T1 | Supervised supply `VDD`, operating (stimulus 0 to 1.32 V) | V | 1.08 | 1.20 | 1.32 | 1.2 V and 3.3 V rails |
| T2 | Temperature range | °C | −40 | n/a | 125 | n/a |
| T3 | Rising trip threshold `V_rise` | V | 0.92 | n/a | 1.06 | n/a |
| T4 | Hysteresis `V_rise − V_fall`, no chatter | mV | 50 | n/a | 150 | min 80 |
| T5 | Width of a dip to 0.60 V that is rejected | µs | 1 | n/a | n/a | n/a |
| T6 | Reset re-assertion time, `VDD` at or below `V_fall` − 50 mV | µs | n/a | n/a | 3 | n/a |
| T7 | Lowest `VDD` with a valid asserted `RST_N` | V | n/a | n/a | 0.4 | n/a |
| T8 | Reset release delay after the rising trip | µs | 1 | n/a | 1000 | n/a |
| T9 | Temperature error, one-point trim at 27 °C, 3σ | °C | −3.0 | n/a | +3.0 | ±1.5 |
| T10 | Supply current (`tt`, 25 °C, 1.2 V) | µA | n/a | OPEN | OPEN | n/a |
| T11 | Area | mm² | n/a | n/a | 0.04 | max 0.02 |

`n/a` means the field is not a bound of that row. `OPEN` means no supported value
exists yet. A value taken from a sibling block is a starting point, not a result
for this process.

Issue #1 takes this target spec through review. A separate EE reviewer and a
separate market reviewer, neither the author of the PR or of the design, read
centrally pinned instructions and record their reviews against the PR's current
head; the operator then ratifies, and the `2am/ratification` status turns green.
The review instructions are not stored in this repo, and a new push to the PR
starts the reviews over.

## Repo layout

```
design/        schematics (xschem)
flow/          scaffold only: no synthesized logic is planned
layout/        physical verification (DRC/LVS) + its tooling; artifact locations set by the adopted flow
measurements/  silicon characterization (empty until tape-out)
rtl/           scaffold only: no RTL is planned
sim/           analog testbenches + PVT corner results
spec/          target spec (proposed) + decision records
verification/  scaffold only: the benches are in sim/
```

## License

Apache License 2.0 — see [LICENSE](LICENSE).
