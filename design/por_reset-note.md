# `por_reset` on IHP SG13CMOS5L: the SG13G2 reset path with MoM capacitors

Issue #4. The reset path of [sg13g2-temp-por](https://github.com/2AMLogic/sg13g2-temp-por/blob/54c68c2dbed70464f5e2ceb7e510a4cddd760edf/design/por_reset-sizing.md)
taken at commit `54c68c2dbed70464f5e2ceb7e510a4cddd760edf`, with its two MIM
capacitors replaced by a capacitor that exists on this process. Nothing else
in the circuit changed. The topology, the sizing and the SG13G2 measurements
are in that sizing note; they are not repeated here. **No schematic exists
here**: `design/por_reset.spice` is a netlist, not an xschem export, and the
xschem symbols this PDK would need are not drawn.

Results are in `sim/reset-path/records/` against **proposed** spec rows T3 to
T8. No row is met or ratified, and no result below is a claim.

## The import

- Source: `design/por_reset.spice` of 2AMLogic/sg13g2-temp-por at `54c68c2`,
  SHA-256 `975cc744d65ccdb9f72d39c63d6ada9a883ea4e7b8856830beade6223413780b`,
  kept byte for byte as `design/upstream/por_reset-54c68c2.spice`.
- Import: `design/por_reset.spice`. Two device lines differed at issue #4,
  `XCF` and `XC2`. Since issue #25 three more differ, the divider lengths
  `XRTP`, `XRB` and `XRB2` (section "The divider for the `pnpMPA`
  reference"). `port.py` lists all five with their reasons.
- Check: `python3 sim/reset-path/port.py check` exits 1 when any other device
  line differs, when a line was added or removed, or when the upstream copy is
  not at the pin. It needs neither a simulator nor a PDK, and CI runs it.
- Fix defects of the shared circuit in sg13g2-temp-por, then move the pin.
  At the pin, the CMOS5L tree takes `cornerMOSlv.lib`, `sg13g2_moslv_mod.lib`,
  `sg13g2_moslv_parm.lib`, `cornerRES.lib` and `resistors_mod.lib` as links
  into the SG13G2 tree, and the PSP103 Verilog-A source is a link as well;
  only the OSDI binary is compiled per install, from that same source. The
  models are therefore the same models, but SG13G2 results were taken on
  PDK 0.3.0 with other resistor corner and model files, so they do not carry
  over and every bench ran again here.

## The capacitors

SG13CMOS5L has no MIM capacitor: `cornerCAP.lib` offers `cap_cmomi` and
`cap_cmomf`, both metal-oxide-metal on the Metal1 to Metal4 stack, both OSDI
models without a characterised spread. The choice is **`cap_cmomf`**, the
metal fringe (finger) capacitor with `mmin=1`, `mmax=4`:

| | SG13G2 `cap_cmim` | Here `cap_cmomf` | Change |
|---|---|---|---|
| `XCF`, filter capacitor to `vss` | 45 µm square, 2025 µm², 3.0447 pF | 48.63 µm square, 2365 µm², 3.0436 pF | −0.04 % |
| `XC2`, switched capacitor to `vdd` | 36 µm square, 1296 µm², 1.9498 pF | 38.92 µm square, 1515 µm², 1.9495 pF | −0.01 % |
| Area, both | 3321 µm² | 3880 µm² | +16.8 % |
| Leakage | none in the MIM model | 1 pS per instance, a fixed model constant | 2.4 pA at 1.2 V |

- **Values** were read from each model (1 kHz, 27 °C, 1.2 V: `C = I / (ωV)`),
  not from the wrapper's formula. The formula gives 1.287 fF/µm² for
  Metal1 to Metal4 (`0.372 + 3 × 0.305`); the model adds a small perimeter
  term (1.297 fF/µm² at 1 µm square). Both are simulation-derived, from a
  3D field solver recalibration of the Magic generator; neither is silicon.
- **Why the fringe capacitor.** It is two-terminal in the model as in the
  symbol, with no substrate node. `cap_cmomi` is three-terminal and its
  wrapper ties the substrate to global ground, which would hang a shunt on
  `XC2`, a capacitor that sits between `vdd` and `c2` and is not
  ground-referenced. `cap_cmomi` also carries a fitted RF equivalent circuit
  the reset path has no use for. A MOS capacitor was not considered: whether
  any MOSCAP device is usable in layout and LVS on this process has not been
  checked, and its value depends on bias, which the issue asks to judge in
  the circuit rather than by one number.
- **Bias dependence.** `cap_cmomf` is linear: no voltage coefficient, no
  temperature coefficient in the model. The SG13G2 MIM had `TC1 = 3.6e-6`,
  which moved it by under 0.1 % over −40 to 125 °C. The circuit sees the same
  capacitance at every bias; the issue's point about `XC2` sitting at a small
  voltage when released is therefore moot for this device.
- **Leakage** is `GLEAK = 1e-12 S` in `cap_cmomf.va`, "a 1 TΩ parallel leak"
  the model carries so an otherwise unconnected instance does not make the
  matrix singular. It is a solver concession, not process data, and nothing
  is known about the real leakage of this stack. At 1.2 V it is 1.2 pA per
  instance, 2.4 pA in all, against the 6.3 µA the path draws at `tt`, 27 °C.
- **Area** is the drawn plate `w × l`, before spacing, contacts or dummies,
  on the same basis as the SG13G2 note. The spec's 0.04 mm² budget (T11)
  already held about 15,000 µm² for this path on SG13G2; the MoM pair adds
  559 µm² of that.

## The capacitor scale `k_C`

The MoM models have no spread, so `cap_bcs` and `cap_wcs` are the nominal
models under other names. The bench applies an explicit scale factor `k_C`
to the width, and so the capacitance, of both instances:

| `k_C` | Source |
|---|---|
| 0.794, 1.000, 1.206 | Spec section 2.2 (proposed): ±20.6 % about the target. **Located and confirmed**: SG13CMOS5L Process Specification Rev. 0.2, §3.7 *Parasitic Capacitances*, `CAMET1/2`, `CAMET2/3`, `CAMET3/4` area capacitance min 54, target 68, max 82 aF/µm² (`(68 − 54) / 68 = 20.6 %`). Plain interlevel metal capacitance is a stand-in for a MoM structure whose fringe dominates; it is the only public spread figure. |

DR-0001 §6 recorded this figure as unverified; issue #4 was to source it or
replace it. It is sourced above. The spec row is unchanged.

## The divider for the `pnpMPA` reference (issue #25)

The sibling's divider is sized for its 0.75 V NPN reference. Candidate A of
[DR-0002](../spec/decision-records/DR-0002-reset-reference.md) gives 0.558 V
at `tt`, 27 °C, so the same divider would trip near 0.71 V. Three lengths of
1 µm `rppd` change and nothing else:

| Line | Pin | Here | Why |
|---|---:|---:|---|
| `XRTP` | 742.4 µm | 1661.1 µm | rising trip = 1.720 × the reference: DR-0002's factor, which centres A's corner spread on 0.99 V and gives 0.960 V at `tt` |
| `XRB` | 2321.5 µm | 2307.1 µm | with `XRB2`, keeps the released-state total at the pin's 4455.6 µm, so the divider current and the filter's source resistance are the pin's |
| `XRB2` | 1391.7 µm | 487.4 µm | falling trip = 0.927 × the rising one (70 mV at 0.960 V). The pin's 0.909 would put the falling trip at 0.873 V, under the supply at which A leaves regulation at every cold point |

`sim/tests/test_reset_path.py` recomputes both ratios from the committed
lengths. The ideal-reference bench (`run.py`) now uses 0.558 V; its record
below was taken at 0.75 V on the pin's divider and **has not been repeated**
on this one. The reset path with A and its qualifier is the loaded bench
(`sim/reset-path/loaded.py`); its record is linked from
[DR-0003](../spec/decision-records/DR-0003-reference-ready-qualifier.md),
section 7.

## What the bench measures

`sim/reset-path/` is the SG13G2 bench at the same commit, with its PDK
wiring, the DUT from `port.py`, the `k_C` axis and no `nohys` control. Every
unit starts from a discharged rail with an ideal reference (0.75 V for the
record below, 0.558 V since issue #25), and runs
the 12 V/s trip sweep with its bisection, four dips (the 1 µs dip to 0.60 V,
3 µs faults at 0.60 V and at the sample's own falling trip − 50 mV, and the
step to 0.4 V with a 12 V/s return), the two cold starts paused at 0.4 V, and
the no-pull-up bench. The `nocap` control removes both capacitors and the
switch and must fail the dip test from a released start.

## Result: record `20261229-045104-a2fad36`

[`sim/reset-path/records/20261229-045104-a2fad36.md`](../sim/reset-path/records/20261229-045104-a2fad36.md):
125 of 132 units on the klt batch fleet (worker PDK stamp at the pin), all
**against proposed rows**. The 12 V/s return from 0.4 V ran at the ordinary
step, so T8 on that one edge is unscored; seven `nocap` controls
(`res_wcs` at 125 °C, `bcs` and `wcs` at all three temperatures) were still
queued when the record was written.

| Proposed row, k_C = 1.000 (81 points) | Within | Outside | Unscored |
|---|---:|---:|---:|
| T3 rising trip, three ways; T4 sweep and hysteresis; T7 cold starts, no pull-up | 81 each | 0 | 0 |
| T5, 1 µs dip to 0.60 V rejected | 81 | 0 | 0 |
| T6, 3 µs fault at 0.60 V | 81 | 0 | 0 |
| T6, 3 µs fault at falling trip − 50 mV | 76 | 0 | 5 |
| T6 / T7, step to 0.4 V: valid low within 3 µs and held | 32 | 49 | 0 |
| T8, fast returns from both faults; 10 µs paused startup | 0 | 81 each | 0 |
| T8, 100 µs paused startup | 0 | 1 | 80 |
| T8, 12 V/s startup; 12 V/s recovery from 0.4 V | 0 | 0 | 81 each |

| Proposed row, k_C = 0.794 and 1.206 (24 points combined) | Within | Outside | Unscored |
|---|---:|---:|---:|
| T3 rising trip (three benches), T4 sweep and hysteresis, T7 cold starts and no pull-up | 24 each | 0 | 0 |
| T5, 1 µs dip to 0.60 V rejected | 23 | 1 | 0 |
| T6, 3 µs fault at 0.60 V | 23 | 0 | 1 |
| T6, 3 µs fault at falling trip − 50 mV | 22 | 0 | 2 |
| T6 / T7, step to 0.4 V within 3 µs and held | 11 | 13 | 0 |
| T8, fast returns from both faults and 10 µs paused startup | 0 | 24 each | 0 |
| T8, 100 µs paused startup | 0 | 1 | 23 |
| T8, 12 V/s startup and 12 V/s recovery from 0.4 V | 0 | 0 | 24 each |

- The path behaves as it did on SG13G2, which is expected: the MOS and
  resistor libraries are the same files. `V_rise` is 0.9896 V at every point
  (an ideal reference against a resistor divider), hysteresis 62 to 89 mV,
  released current 4.6 to 13.5 µA.
- **The 0.4 V step misses at 49 of 81 points**, as it did on SG13G2 (60 of
  99 there): every `ss`, `fs` and `wcs` point at −40 °C takes 29 to 37 µs,
  and `tt`, `res_wcs` and `wcs` miss at most temperatures. Recorded, not
  moved. The circuit defect is the sibling's to fix.
- **The capacitor scale moves every point it touches** (24 of 24). At
  `k_C` = 0.794 the filter is faster and T5 fails at `res_bcs`, −40 °C,
  1.20 V: the pin asserts falsely in the 1 µs dip (margin −0.60 V), the
  same fast-corner failure sg13g2-temp-por#83 traced. At `k_C` = 1.206 the
  filter is slower and the 0.60 V fault at `res_wcs`, 125 °C asserts at
  2.991 µs against the 3 µs deadline, 9 ns of margin; the step is within at
  2 of 12 points against 9 of 12 at 0.794. A run at `cap_bcs` / `cap_wcs`
  alone would have shown none of this.
- **The control fails as required**: 20 of 20 verified `nocap` units started
  released (margin +0.60 V at the fall) and asserted in the dip (−0.60 V).
- T8's fast returns release early everywhere and the 10 µs paused startup
  releases before 1 µs everywhere, again as on SG13G2.
- On the **100 µs paused startup**, two `res_bcs` points at 1.20 V release
  before the proposed 1 µs minimum. The delay from the rising trip to leaving
  0.20 V is −0.282 to 0.946 µs at −40 °C and nominal capacitance
  (`full_res_bcs_m40_120`), and −0.289 to 0.939 µs at 27 °C and
  `k_C` = 0.794 (`full_res_bcs_27_120_kc794`). The other 80 nominal
  points and 23 scale-end points are unscored on this edge.
