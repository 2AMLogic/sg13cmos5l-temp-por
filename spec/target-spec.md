# Target specification: sg13cmos5l-temp-por

- **Status**: proposed
- **Date**: 2026-12-28
- **Decision record**: [DR-0001](decision-records/DR-0001-target-spec.md) (rationale, sources, evidence gaps)
- **Process**: IHP SG13CMOS5L, [IHP-Open-PDK `f7bca326`](https://github.com/IHP-GmbH/IHP-Open-PDK/tree/f7bca32694fe3d58be0cc7d9df4b9f5db7161a14)
- **Scope**: one analog macro on the 1.2 V core rail. It holds `RST_N` low until the
  supply is high enough and again when the supply dips, and reports die temperature
  on analog outputs.

No row is ratified and no row is claimed as met. No SG13CMOS5L schematic, testbench
or result is committed in this repo. Every number here is a provisional target to
run and grade design experiments against. A result graded against it says
"against a proposed target".

## 1. Target table

This table is the canonical one. [`README.md`](../README.md) reproduces it cell for
cell; edit both together. `n/a` means the field is not a bound of that row. `OPEN`
means no supported value exists yet.

<!-- target-table:begin -->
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
<!-- target-table:end -->

## 2. Common conditions

### 2.1 Loads

| ID | Load |
|---|---|
| L-supply | Ideal voltage source on `VDD`, 0 Ω, no external capacitor |
| L-rst | `RST_N`: 10 pF to `VSS` in parallel with 100 kΩ to `VDD`. Released-high checks are repeated with the 10 pF alone |
| L-ana | Each analog output (`PTAT`, `CTAT`): 10 pF to `VSS` in parallel with 10 MΩ to `VSS` |

All three are connected in every test unless the row says otherwise. No clock or
bias comes from outside: the macro has no external clock. A block bench that uses
an ideal reference, bias or clock says so and is not evidence for the macro.

### 2.2 Corner sets

Sections at the pinned PDK commit. One deck needs several model files.

| Axis | Sections or values |
|---|---|
| MOS (`cornerMOSlv.lib`) | `mos_tt`, `mos_ss`, `mos_ff`, `mos_sf`, `mos_fs` |
| Resistor (`cornerRES.lib`) | `res_typ`, `res_bcs`, `res_wcs` |
| PNP (`cornerPNP.lib`) | `typ`, `bcs`, `wcs` |
| Capacitor (`cornerCAP.lib`) | `cap_typ` only as a section: `cap_bcs` and `cap_wcs` include the same model files and add no spread |
| Capacitor scale `k_C` | 0.794, 1.000, 1.206, multiplying every capacitance. Provisional, see DR-0001 §6 |
| Temperature | −40, 27, 125 °C (25 °C for T10) |
| Steady supply | 1.08, 1.20, 1.32 V |

Nine process corners, written MOS / resistor / PNP:

| Name | MOS | Resistor | PNP |
|---|---|---|---|
| `tt` | `mos_tt` | `res_typ` | `typ` |
| `ss`, `ff`, `sf`, `fs` | `mos_ss`, `mos_ff`, `mos_sf`, `mos_fs` | `res_typ` | `typ` |
| `res_bcs`, `res_wcs` | `mos_tt` | `res_bcs`, `res_wcs` | `typ` |
| `pnp_bcs`, `pnp_wcs` | `mos_tt` | `res_typ` | `bcs`, `wcs` |

- **G81**: 9 process corners × 3 temperatures × 3 supplies at `k_C` = 1.000.
- **T-set** (rows that depend on timing): G81 × `k_C` {0.794, 1.000, 1.206}, which
  is 243 points, plus the 72 joint extremes {`mos_ss`, `mos_ff`} × {`res_bcs`,
  `res_wcs`} × `typ` × `k_C` {0.794, 1.206} × 3 temperatures × 3 supplies. 315
  points in total.

A design that uses a MOS capacitor or another device with its own corner file
adds that axis and records it.

### 2.3 Supply ramps

Linear from 0 V to the corner supply at a constant rate, then held for 2 ms. The
rate is fixed, so the two required ramps take exactly 10 µs and 100 ms to 1.2 V
(9 µs and 90 ms to 1.08 V; 11 µs and 110 ms to 1.32 V).

| ID | Rate | Time to 1.2 V | Required |
|---|---|---|---|
| `W-fast` | 0.12 V/µs | 10 µs | yes |
| `W-100us` | 0.012 V/µs | 100 µs | rate ladder |
| `W-1ms` | 1.2 V/ms | 1 ms | rate ladder |
| `W-10ms` | 120 V/s | 10 ms | rate ladder |
| `W-slow` | 12 V/s | 100 ms | yes |

Every startup begins with `VDD` = 0 V and discharged internal nodes, with no
`.ic`, `.nodeset` or forced bias.

### 2.4 Dips

All edges are linear. An edge time `t_e` is the 10–90 % time, so the whole edge
lasts `t_e`/0.8. "Hold" is the time from the end of the falling edge to the start
of the return. Each dip starts from the released state at the corner supply (at
least 1 ms after release) and is observed for 2 ms after the return.

| ID | Falling edge and bottom | Hold | Return | Required |
|---|---|---|---|---|
| `D-short` | `t_e` 100 ns and 10 ns to 0.60 V. 1 ns is run and reported, not scored | 1 µs | same `t_e` | stays released |
| `D-fault` | `t_e` 100 ns to 0.60 V, and to the sample's `V_fall` − 50 mV | 3 µs, 100 µs | `t_e` 100 ns | asserts within T6, then one release per T8 |
| `D-recover` | `t_e` 100 ns to 0.60 V, `V_fall` − 50 mV, 0.30 V | 1, 3, 100 µs | `W-slow` rate and `W-fast` rate | if the time at or below `V_fall` − 50 mV reaches 3 µs, or `VDD` went below 0.4 V: assert, then one release. Otherwise at most one assertion |
| `D-0v4` | `t_e` 100 ns to 0.4 V | 100 µs | `W-slow` rate | valid low within T6, held until release |
| `D-cold` | startup `W-slow` and `W-fast`, paused at 0.4 V | 100 µs | ramp resumes | valid low through the pause, one release |

Inside the window from 100 ns before a falling edge to 100 ns after its return,
the time step is at most `t_e`/10. The record states the step reached.

### 2.5 Scoring

- Valid low: `RST_N` ≤ 0.20 V. Released high: `RST_N` ≥ 0.5 × `VDD(t)` and above 0.20 V.
- Each startup or asserted-then-recovered waveform has exactly one release. A
  rejected dip has no transition. Extra transitions are chatter and fail.
- A release while `VDD` is below 0.92 V on a startup fails.
- At 1 ms after the supply arrives, every bias current is within ±5 % of its
  operating value and both analog outputs are between 0.10 V and `VDD` − 0.10 V.
  A zero-current solution fails.
- A run that does not finish is `not scored`, never a pass.

Controls that must fail, each recorded with the campaign it guards: the startup
branch removed (startup grading), the filter capacitance removed (`D-short`), and
mismatch switched off (Monte Carlo spread must be zero).

### 2.6 Monte Carlo

MOS devices use the `_mismatch` section of each MOS corner and resistors use the
matching `res_*_mismatch` section. MoM capacitors have no mismatch or process
spread. `pnpMPA` has no local mismatch (§3, T9). Seeds are committed and die
identity is kept across the measurements of one die.

| Stage | Points | Draws per point |
|---|---|---|
| Screen | all of G81 | N ≥ 10 per transient waveform; N ≥ 30 for `V_rise` (`W-slow`, `W-fast`), `V_fall`, temperature error, T5 and T6 timing margins |
| Full depth | the points with the least screened margin at both limits of each metric, every point with a screen failure, and any point that fails with its spread taken as 1.5 σ | N ≥ 100 per transient waveform and timing margin; N ≥ 300 for `V_rise`, `V_fall` and temperature error, with new seeds |

A scalar row passes only if both `mean − 3σ` and `mean + 3σ` are inside its bounds
at every evaluated point. State the draws per point with each result: points not
run at full depth carry weaker confidence. Time the benches and record the
projected compute before launching; narrowing this coverage takes a decision
record. Grids run through `klt sim`.

## 3. Rows

"Corner" means corner analysis, "MC" means Monte Carlo.

### T1 supply

| Field | Value |
|---|---|
| Bounds | 1.08 / 1.20 / 1.32 V operating. The reset rows are exercised from 0 V |
| Test condition | Every row except the reset rows is specified only from 1.08 to 1.32 V. Devices are `sg13_lv`; no terminal is driven beyond the process voltage limits at 1.32 V |
| Load | L-supply, L-rst, L-ana |
| Corner set | G81 |
| Method | Corner analysis (the other rows' benches), plus netlist inspection that only core devices are used |

### T2 temperature range

| Field | Value |
|---|---|
| Bounds | −40 to 125 °C; typical n/a |
| Test condition | Simulated device temperature; every other row holds over this range |
| Load | L-supply, L-rst, L-ana |
| Corner set | G81 (temperature axis) |
| Method | Corner analysis. Silicon measurement is needed to verify the range |

### T3 rising trip

| Field | Value |
|---|---|
| Bounds | 0.92 to 1.06 V; typical n/a. Provisional pending issue #3's reference evidence |
| Test condition | `V_rise` is the lowest level that releases reset: ramp from 0 V at each rate of §2.3 to a level, hold for 1 ms after the ramp, bisect to 5 mV |
| Load | L-supply, L-rst, L-ana |
| Corner set | T-set, all five rates |
| Method | Both |

### T4 hysteresis

| Field | Value |
|---|---|
| Bounds | 50 to 150 mV (stretch minimum 80 mV); typical n/a. Gives `V_fall` between 0.77 and 1.01 V |
| Test condition | `V_fall` from a 12 V/s downward sweep of a released part; paired with the `W-slow` `V_rise` of the same die and point. Chatter is checked on the sweep and on every §2.3 and §2.4 waveform |
| Load | L-supply, L-rst |
| Corner set | G81 |
| Method | Both |

### T5 short dip rejected

| Field | Value |
|---|---|
| Bounds | A dip with hold ≤ 1 µs and bottom ≥ 0.60 V is rejected (rejected width at least 1 µs); maximum and typical n/a |
| Test condition | `D-short`, starting from each corner supply |
| Load | L-supply, L-rst |
| Corner set | T-set |
| Method | Both. MC also finds the widest rejected hold at 0.60 V (lower 3σ limit ≥ 1 µs) |

### T6 reset re-assertion

| Field | Value |
|---|---|
| Bounds | ≤ 3 µs; minimum and typical n/a |
| Test condition | From released, time from `VDD` reaching `V_fall` − 50 mV (and staying at or below it) to `RST_N` ≤ 0.20 V: `D-fault`, `D-recover`, `D-0v4`. `V_fall` is the sample's own |
| Load | L-supply, L-rst |
| Corner set | T-set |
| Method | Both |

### T7 valid asserted output

| Field | Value |
|---|---|
| Bounds | `RST_N` ≤ 0.20 V at every `VDD` from 0.4 V up while reset is asserted; minimum and typical n/a. Below 0.4 V the pin is unspecified |
| Test condition | `D-cold`, `D-0v4` and every startup. After a fall, the check starts at the T6 deadline |
| Load | L-supply, L-rst (the pull-up supplies 2 µA at 0.4 V and 0.20 V out) |
| Corner set | T-set |
| Method | Both |

### T8 release delay

| Field | Value |
|---|---|
| Bounds | 1 to 1000 µs; typical n/a |
| Test condition | From `VDD` crossing the sample's `V_rise` upward, and staying at or above it, to the released-high level. Falling below `V_rise` before release restarts the timer. On slow ramps the `V_rise` bracket and time step are refined until the 1 µs and 1 ms limits are resolved; otherwise the point is inconclusive |
| Load | L-supply, L-rst, and released-high with 10 pF alone |
| Corner set | T-set, all five rates and the returns of `D-fault` and `D-recover` |
| Method | Both |

### T9 temperature error

| Field | Value |
|---|---|
| Bounds | −3.0 to +3.0 °C, 3σ (stretch ±1.5 °C) |
| Test condition | The thermometer is `PTAT`, with a published transfer `V = S_P · T` (`T` in kelvin, `S_P` ≥ 1 mV/K). Indicated `T_ind = V_PTAT/S_P` after trim; error `E(T) = T_ind − T`. Trim once per die: the gain code that minimises \|E\| at 27 °C and 1.20 V, then frozen for all temperatures and supplies. Early experiments may use an ideal continuous gain and must say so. A finite trim has a range of at least ±10 % of `S_P` and a half step of at most 0.25 °C, both inside the ±3 °C budget |
| Load | L-supply, L-ana |
| Corner set | G81 plus 0, 50 and 85 °C at `tt`, 1.20 V. The process-corner die is trimmed at its own 27 °C point |
| Method | Both, plus silicon for the PNP mismatch term |

**Corner error** is `E(T)` of each corner die after its own trim. **The 3σ
contribution** comes from MC with MOS and resistor mismatch, each draw trimmed
once; grade `mean ± 3σ` of `E(T)` at each evaluated point.

**Mismatch coverage.** `sg13_lv` MOS and `rppd` resistors have mismatch models.
`pnpMPA` has none: `cornerPNP.lib` has only `typ`, `bcs`, `wcs` and `stat`, and
`stat` varies parameters shared by all instances, so it says nothing about the
difference between two devices. Local `pnpMPA` mismatch is substantiated only by
(a) silicon measurement of matched pairs at the design's geometry and bias, or
(b) a separately reviewed conservative bound with a documented basis. State the
differential ΔV<sub>BE</sub> spread and its correlation over temperature, carry
it through the same trim, and add it to the 3σ limits as a worst-case envelope.
Until then, report the model-limited result with the ΔV<sub>BE</sub> error that
would use up the remaining budget. **The full 3σ claim stays conditional on
silicon while this term is unquantified.**

### T10 supply current

| Field | Value |
|---|---|
| Bounds | Typical OPEN, maximum OPEN (see DR-0001 §5 for the budget) |
| Test condition | Total current into `VDD`, reset released, both functions enabled, on-die clock running, at least 1 ms after release. Average over whole chop and rotation sequences, doubling the number until averages agree within 1 % |
| Load | L-supply, L-rst, L-ana |
| Corner set | Quoted point `tt`, 25 °C, 1.20 V. G81 reported for information; no corner limit is proposed |
| Method | Corner analysis |

### T11 area

| Field | Value |
|---|---|
| Bounds | ≤ 0.04 mm² (stretch ≤ 0.02 mm²); minimum and typical n/a |
| Test condition | Bounding box of the assembled top-level cell of a DRC-clean, LVS-matched layout, from `klt stats`; pads excluded; guard rings, decoupling, trim structures and floorplan space included |
| Load | n/a |
| Corner set | n/a |
| Method | Post-layout measurement |

## 4. Change control

This table is proposed. Changing a bound or condition takes a decision record.
Ratification follows `CLAUDE.md`: the ratifying PR names the rows being ratified
and updates this status line, the decision record and `README.md` before review;
a change to a row needs an EE review and a market review by two distinct
reviewers who authored neither the PR nor the design, on the same head; the
operator then ratifies and `2am/ratification` turns green. A new push restarts
the reviews. A measured miss is recorded and routed to the design; it does not
move a bound.
