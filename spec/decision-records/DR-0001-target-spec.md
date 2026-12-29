# DR-0001: Proposed target specification

- **Status**: proposed
- **Date**: 2026-12-28
- **Decided by**: Builder agent, issue #1
- **Changes**: [`spec/target-spec.md`](../target-spec.md) (new), `spec/README.md`,
  and the target table in `README.md`
- **Issue**: #1 stays open after this record lands; ratification is a later event.

## 1. Context

`README.md` carried a draft table. Design issues #3 to #6 need explicit targets to
grade experiments against before the evidence for ratifying them exists. This
record publishes provisional targets and says what supports each one. It ratifies
nothing and reports no SG13CMOS5L result, because none is committed: `design/`,
`sim/` and `layout/` hold scaffolds, the generic harness and a tool pin.

## 2. Sources

| Key | Source |
|---|---|
| G2-spec | [sg13g2-temp-por `spec/target-spec.md` at `54c68c2`](https://github.com/2AMLogic/sg13g2-temp-por/blob/54c68c2dbed70464f5e2ceb7e510a4cddd760edf/spec/target-spec.md). Its rows 2–8 are themselves **proposed** |
| G2-DR1 | [sg13g2-temp-por DR-0001](https://github.com/2AMLogic/sg13g2-temp-por/blob/54c68c2dbed70464f5e2ceb7e510a4cddd760edf/spec/decision-records/DR-0001-target-spec.md) |
| PDK | [IHP-Open-PDK `f7bca326`](https://github.com/IHP-GmbH/IHP-Open-PDK/tree/f7bca32694fe3d58be0cc7d9df4b9f5db7161a14): SG13CMOS5L Process Specification Rev. 0.2 and `ihp-sg13cmos5l/libs.tech/` |

## 3. Supervised rail

**Proposed: the 1.2 V core rail, built from `sg13_lv` devices, specified from 0 to
1.32 V with operation from 1.08 to 1.32 V.**

- The block's purpose is to reset the core domain. A supervisor must work from
  0 V on the rail it watches.
- Core devices are rated `VGS` ≤ 1.65 V at 125 °C in the SG13CMOS5L process
  specification, so 1.32 V is inside the rating.
- G2-spec row 1 ratifies the same rail on SG13G2. That ratification does not
  carry over.
- [sg13cmos5l-bandgap](https://github.com/2AMLogic/sg13cmos5l-bandgap/blob/8eb0227795c5c33d5b3d1b174757968b6b037618/README.md)
  runs from 3.3 V, so it cannot supply this reset circuit.
- A 3.3 V rail stays a stretch. Opening it takes its own record.
- **Cost:** a 1.06 V upper trip leaves 20 mV to the 1.08 V minimum operating
  supply. Protected logic must start at 0.92 V and tolerate the falling rail
  until reset is valid low, including rejected 0.60 V dips and the 3 µs
  assertion delay.

## 4. Rows: evidence and what is re-derived

"Re-derived" means checked against SG13CMOS5L material. No row has a simulation
of this block.

| Row | Cites | Re-derived for SG13CMOS5L | Still needs evidence |
|---|---|---|---|
| T1 supply | G2-spec row 1; PDK | Core-device voltage rating | Circuit operation over the range (#3, #4) |
| T2 temperature | PDK: coefficients extracted for −40 to 125 °C | Range of the process specification | Per-model validity; silicon |
| T3 rising trip 0.92–1.06 V | G2-spec row 2 | Nothing. **No −40 °C startup or headroom record exists** | #3 (reference), which waits on #2 |
| T4 hysteresis 50–150 mV | G2-spec row 3; datasheets §7. The 150 mV cap is new against the `README.md` draft | Nothing | #3, #4 |
| T5 dip rejection 1 µs at 0.60 V | G2-spec row 4a | Nothing. MIM filter capacitors do not exist here | #4 |
| T6 re-assertion 3 µs | G2-spec row 4b | Nothing | #4. G2 has misses (below) |
| T7 valid from 0.4 V | G2-spec row 4c | Nothing | #4 |
| T8 release 1 µs–1 ms | G2-spec row 4d | Nothing | #4. G2 has early releases (below) |
| T9 ±3.0 °C, 3σ | G2-spec row 5; datasheets §7 | PNP mismatch coverage read from the pinned library (no local term) | #5; silicon or a reviewed bound for `pnpMPA` |
| T10 current | Budget in §5 | Nothing | #3, #4, #5, #6 |
| T11 area ≤ 0.04 mm² | G2-spec row 7 | Nothing | #3 to #6, then layout |

**Rising trip.** The window stays at 0.92–1.06 V, unchanged and provisional. The
`README.md` draft's "about 0.83 V" junction voltage at −40 °C, and the trial
figures in issue #3, are not backed by a record here, so they neither support nor
refute the window. If #3 measures a miss, it is recorded as a result and any
change of bound comes through a new record with that evidence.

**Known results on the sibling.** These are SG13G2 results with an ideal
reference, not SG13CMOS5L evidence.
[sg13g2-temp-por#83](https://github.com/2AMLogic/sg13g2-temp-por/issues/83), read
2026-12-28, reports on its export `975cc744`: the released-to-0.4 V step misses
the 3 µs limit at 60 of 99 points (39 within), and both fast fault returns release
early at all 99. The targets are kept; a single RC filter may not meet T5, T6 and
T8 together over corners.

**Temperature.** The SG13G2 core's partial
[model-evidence record](https://github.com/2AMLogic/sg13g2-temp-por/blob/54c68c2dbed70464f5e2ceb7e510a4cddd760edf/sim/temp-core/records/2026-12-28-second-cut-model-evidence.md),
on a diagnostic reference model, gives −4.9 K at `tt`, 125 °C, 1.08 V after trim
([core note](https://github.com/2AMLogic/sg13g2-temp-por/blob/54c68c2dbed70464f5e2ceb7e510a4cddd760edf/design/ptat_ctat_core-note.md)).
±3 °C is therefore a target the source circuit has not met.

**Test conditions.** Loads, ramps, dips, scoring and the staged Monte
Carlo come from G2-spec §§1, 3 and 4. Changed for this process: PNP section names
in place of the HBT ones; no capacitor process corner, replaced by the `k_C` scale
and joint extremes (§6); G2's all-point transient draws summarised as one screen
and one full-depth stage.

## 5. Current budget (T10)

Operating mode: `tt`, 25 °C, 1.2 V, reset released, both functions enabled, clock
running, settled, loads of spec §2.1. The released `RST_N` pull-up draws no DC
current; buffer current into the analog loads counts.

**SG13CMOS5L: every contribution is unknown.** No circuit exists here, and nothing
is measured. The SG13G2 figures below are simulations of another process, PDK
release and temperature (27 °C, not 25 °C). They are **estimates** for this block.

| Branch | SG13CMOS5L | SG13G2 estimate at 1.2 V, `tt`, 27 °C | Source |
|---|---|---|---|
| Reference and bias | unknown (#3; different circuit, no NPN) | about 6.5 µA, first cut | [reference note](https://github.com/2AMLogic/sg13g2-temp-por/blob/54c68c2dbed70464f5e2ceb7e510a4cddd760edf/design/por_vref-sizing.md) |
| Temperature core, buffers, bias copies | unknown (#5) | about 4.5–5 µA | [core note](https://github.com/2AMLogic/sg13g2-temp-por/blob/54c68c2dbed70464f5e2ceb7e510a4cddd760edf/design/ptat_ctat_core-note.md#current-and-oscillator-budget) |
| Reference plus core, simulated together | unknown | 11.01 µA (diagnostic model; replaces the two lines above in the sum) | same |
| Reset path: divider 1.0, comparator tail 2.7, bias 1.4, second stage 1.4, `RPD` 0.33 | unknown (#4) | 6.35 µA released (branch figures are rounded) | [reset sizing](https://github.com/2AMLogic/sg13g2-temp-por/blob/54c68c2dbed70464f5e2ceb7e510a4cddd760edf/design/por_reset-sizing.md) |
| On-die oscillator and phase generator | unknown (#6) | 1.11 µA, one completed fast ramp; the slow ramp did not finish | [clock note](https://github.com/2AMLogic/sg13g2-temp-por/blob/54c68c2dbed70464f5e2ceb7e510a4cddd760edf/design/clock_gen-note.md#current) |
| Capacitor leakage, trim, output stage switching | unknown | unknown | — |
| Sum of transferred figures | — | about 18.5 µA (11.01 + 6.35 + 1.11) | not a bound |

**T10 stays OPEN.** The budget is incomplete for this process. G2-spec proposes
10 µA, which its own figures exceed by a wide margin, so it is not inherited. The
next step is measured contributions from #3 to #6 at the quoted point, followed
by a record that proposes a number.

## 6. Evidence gaps and choices to revisit at ratification

1. **Rising trip window** (#3), and with it whether `pnpMPA` headroom allows any
   reference.
2. **Capacitor spread.** The MoM `cap_bcs` and `cap_wcs` sections give none.
   `k_C` = 1 ± 0.206 is a stand-in: issue #4 attributes ±20.6 % to plain
   interlevel metal capacitance in the process specification. This record could
   not locate the figure in the Rev. 0.2 text, so it is **unverified**. #4 must
   source it or replace it. MoM leakage is a fixed model constant (1e-12 S), not
   process data. *Located by #4: Rev. 0.2 §3.7, CAMET1/2–3/4 area capacitance
   54 / 68 / 82 aF/µm² (`design/por_reset-note.md`); the row is unchanged.*
3. **Local `pnpMPA` mismatch** (spec T9). No model; T9 stays conditional.
4. **Supply current** (§5).
5. **Area.** SG13G2 pre-layout capacitor and device figures are already large
   against 0.04 mm²: about 12,600 µm² of core capacitors and about 15,000 µm² for
   the reset path, before the reference, clock and routing. MoM density in this
   PDK is below SG13G2 MIM density, so the same capacitance takes more area.
6. **Hysteresis cap of 150 mV** and the **1 µs minimum release delay**: confirm
   against the intended receiver.
7. **Edge rates.** Dip rejection is claimed only at 100 ns and 10 ns edges, and
   ramp behaviour only at the five rates.
8. **Corner current limit.** None is proposed.

## 7. Public comparison

Read from the manufacturers' datasheets on 2026-12-28. These are packaged parts,
with conditions that differ from this block. "Guaranteed" means a min or max limit
in the electrical characteristics.

| Row | Part and variant | Figure | Kind and conditions |
|---|---|---|---|
| T3 | [TPS3899DL09](https://www.ti.com/lit/ds/symlink/tps3899.pdf), open drain, separate sense pin | 0.90 V falling, ±2.5 %; hysteresis 3 / 5 / 7 % | Guaranteed limits (5 % typical), −40 to 125 °C. Derived rising range about 0.904–0.987 V, narrower than T3 |
| T3, T4 | [TPS3839A09](https://www.ti.com/lit/ds/symlink/tps3839.pdf) | Falling 0.874 / 0.900 / 0.914 V; hysteresis 54 mV | Threshold guaranteed, −40 to 85 °C; hysteresis typical |
| T4 | [TPS3840](https://www.ti.com/lit/ds/symlink/tps3840.pdf), 1.6–3.0 V threshold options | Hysteresis 75 / 100 / 125 mV | Guaranteed, −40 to 125 °C |
| T5 | TPS3840 | Glitch immunity 10 µs at 5 % overdrive | Typical; far shallower dip than 0.60 V |
| T5 | [STM809](https://www.st.com/resource/en/datasheet/stm809.pdf) | About 20 µs at 100 mV below threshold not causing reset | Typical; application text |
| T6, T8 | TPS3899DL09, `CTS`/`CTR` open | Detect 30 µs typ, 50 µs max; release 40 µs typ, 80 µs max | 10 % overdrive for detect; 100 kΩ, 10 pF |
| T6, T8 | TPS3839A09 | Fall propagation 20 µs; release 120 / 200 / 350 ms | Fall figure typical; release guaranteed, −40 to 85 °C |
| T7 | TPS3840PL, push-pull active low | `V_OL` ≤ 0.2 V from 0.3 V at 200 nA sink | Guaranteed; `VDD` slew ≤ 100 mV/µs. T7 sinks 2 µA at 0.4 V |
| T9 | [TMP235A2](https://www.ti.com/lit/ds/symlink/tmp235.pdf) | ±2 °C max (±0.5 °C typ) | Guaranteed limit, −40 to 125 °C, `VDD` 2.3–5.5 V, no load. A vendor limit and a model 3σ are not the same guarantee |
| T10 | TMP235 | 9 µA typ; 14.5 µA max | Typ at 25 °C, 2.3 V; max over −40 to 125 °C; sensor only |
| T10 | TPS3839 | 0.15 µA typ; 0.5 µA max | Output not connected, −40 to 85 °C; supervisor only |

**Area.** The sibling GF180 block is the nearest layout of both functions. Its
[DR-022](https://github.com/2AMLogic/gf180-temp-por/blob/af0151118c0dcded3eab855e8d410b8af4b2fbd0/spec/decision-records/DR-022-area-post-layout-measurement.md)
measured the assembled top-level bounding box at 1.059 mm² against a 0.05 mm²
planning budget. The
[spec at the same commit](https://github.com/2AMLogic/gf180-temp-por/blob/af0151118c0dcded3eab855e8d410b8af4b2fbd0/spec/target-spec.md)
records that a later compaction (its DR-033) reduced the same measure to
0.575 mm², still 11.5 times its budget. T11 uses that footprint convention. It is
a different process, and it shows the risk in 0.04 mm², not a value for it.

## 8. Alternatives considered

- **Wait to publish until #3 to #6 report.** Rejected: those issues need targets
  to grade against.
- **Mark unsupported rows `OPEN` only.** Rejected for rows with a cited sibling
  target: a labelled provisional number lets an experiment miss it visibly.
- **Inherit the 10 µA current target.** Rejected (§5).
- **Widen T3 or relax T6 in advance.** Rejected: no SG13CMOS5L evidence, and
  agents do not relax a target to make a result pass.
