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

**Just opened, specification phase.** Nothing is designed yet, nothing has been
taped out, and nothing has been measured.

**Not being built yet:**

- **Everything in the circuit.** There is no schematic, no testbench and no
  layout. The simulation harness is connected to the PDK and has one bring-up
  run of three devices (`sim/smoke-devices/`); that is not a result about a
  design.
- **A digital temperature readout.** The first version has analog outputs only.
  `rtl/`, `flow/` and `verification/` are scaffold folders with no design in
  them, and no synthesized logic is planned.
- **A second supervised rail (3.3 V).** It needs its own decision record.

**Two known gaps.** SG13CMOS5L has no NPN transistor, so the reset reference of
the SG13G2 sibling cannot be used and a new one has to be found (issue #3). The
PDK also has no mismatch model for `pnpMPA`, the only bipolar device, so a 3σ
temperature accuracy cannot be shown from the models alone (issue #5).

## Built agent-native

Every specification, decision record, testbench, and line of documentation in
this repo is produced by AI agents working from a ratified spec and an
append-only evidence trail — not human-authored work that agents merely
assisted with. Verification is the product: every claim traces to a recorded
result. Where the agents hit friction with the open-source tooling — most often
[klayout-tools](https://github.com/2AMLogic/klayout-tools) — that friction gets
filed as a public issue against the tool itself, so the fix benefits everyone
using IHP SG13CMOS5L, not just this repo.

## Target specification (DRAFT — engineering to ratify, see issue #1)

| Parameter | Target | Stretch | Source, and what must be re-derived here |
|---|---|---|---|
| Supervised supply (`VDD`) | 1.2 V nominal, 0 to 1.32 V stimulus range, `sg13_lv` devices | 1.2 V and 3.3 V rails | [sg13g2-temp-por](https://github.com/2AMLogic/sg13g2-temp-por) row 1. Issue #1 confirms the rail: [sg13cmos5l-bandgap](https://github.com/2AMLogic/sg13cmos5l-bandgap) runs from 3.3 V instead. |
| Temperature range | −40 to 125 °C | — | Range of the PDK process specification |
| Rising trip threshold | 0.92–1.06 V over process, temperature and 10 µs to 100 ms ramps | — | sg13g2-temp-por proposed target. **Re-derive:** that block's reference uses an NPN. Here a `pnpMPA` junction needs about 0.83 V at −40 °C, which leaves about 0.09 V at 0.92 V. |
| Hysteresis | ≥ 50 mV, no chatter | ≥ 80 mV | sg13g2-temp-por proposed target; re-derive with the new reference |
| Short dip rejected | Bottom ≥ 0.60 V, width ≤ 1 µs | — | sg13g2-temp-por proposed target; re-derive the filter with MoM or MOS capacitors |
| Reset re-asserted | ≤ 3 µs after `VDD` falls 50 mV below the falling trip | — | sg13g2-temp-por proposed target |
| Reset output valid down to | 0.4 V | — | sg13g2-temp-por proposed target. That design still misses 3 µs on a step to 0.4 V at 60 of 99 simulated points. |
| Reset release delay | 1 µs to 1 ms after the rising trip | — | sg13g2-temp-por proposed target |
| Temperature error, one-point trim at 27 °C | ±3.0 °C, 3σ | ±1.5 °C | sg13g2-temp-por proposed target. The 3σ part needs a `pnpMPA` mismatch figure the PDK does not provide. |
| Supply current (`tt`, 25 °C, 1.2 V) | OPEN | — | sg13g2-temp-por proposes ≤ 10 µA, and its own design notes add up to about 18 µA. Set from a current budget in issue #1. |
| Area | ≤ 0.04 mm² | ≤ 0.02 mm² | sg13g2-temp-por proposed target. Re-derive: its MIM capacitors must become MoM or MOS capacitors. |

Every row is a draft. `OPEN` means no number is proposed yet. A value taken from
a sibling block is a starting point, not a result for this process.

Issue #1 takes this target spec through review. A separate EE reviewer and a
separate market reviewer, neither the author of the PR or of the design, read centrally pinned
instructions and record their reviews against the PR's current head; the
operator then ratifies, and the `2am/ratification` status turns green. The
review instructions are not stored in this repo, and a new push to the PR
starts the reviews over.

## Repo layout

```
design/        schematics (xschem)
flow/          scaffold only: no synthesized logic is planned
layout/        physical verification (DRC/LVS) + its tooling; artifact locations set by the adopted flow
measurements/  silicon characterization (empty until tape-out)
rtl/           scaffold only: no RTL is planned
sim/           analog testbenches + PVT corner results
spec/          ratified spec + decision records
verification/  scaffold only: the benches are in sim/
```

## License

Apache License 2.0 — see [LICENSE](LICENSE).
