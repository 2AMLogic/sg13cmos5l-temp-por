# DR-0003: reference-ready qualifier for the `pnpMPA` reset reference

- **Status**: proposed
- **Date**: 2027-01-01
- **Issue**: #25
- **Spec rows**: none changed. T3, T4 and T8 are read as proposed targets; this
  record proposes no bound and ratifies nothing.
- **Classification**: process record (no spec row or bound).
- **Depends on**: [DR-0002](DR-0002-reset-reference.md) (candidate A), the
  reset path of issue #4 ([design/por_reset-note.md](../../design/por_reset-note.md)).
- **Written before the simulations it judges.** Sections 1 to 5 were committed
  (`c88cb5c`) before any simulation for this issue, and R1 to R5 have not
  changed since. Section 6 was written after single-corner probes on this
  host: DC sweeps of the unmodified candidate A, then DC sweeps and 12 V/s
  ramps of A with three qualifier drafts, at up to eight corner and
  temperature points. No reset path, no divider and no campaign had run.
  Section 6.3 says what those probes showed. Section 6.6 was written later
  still: it lists what changed after the first runs of the whole circuit,
  each a single corner on this host, and one further change that was
  tried and withdrawn. So the checks were fixed before any simulation,
  and the circuit was not: it was changed in response to what the checks'
  own bench showed, before the campaign. Results are not in this record:
  they are in `sim/reset-path/records/`, and section 7 links them.

## 1. Question

Can the reset path hold `RST_N` low while candidate A starts, then release and
reassert inside the proposed thresholds, when it compares against A itself
instead of an ideal source? DR-0002 left A as a conditional go: it is accurate
once it regulates, and it does not say when it does not.

## 2. What DR-0002 does and does not establish

- A is 0.558 V at `tt`, 27 °C, 1.2 V, and 0.5551 to 0.5961 V over 11 corners and
  3 temperatures (±3.56 % of mid-range). That is a DC value of an **unloaded**
  reference.
- The 0.955 to 1.025 V trip span is **arithmetic**: 1.720 times those DC values,
  an ideal divider and an ideal comparator. It is not a simulated trip.
- The early "good" points come from the same arithmetic on a DC sweep that
  stopped at 0.80 V: `fs` −40 °C up to 0.85 V, `ss` 0.83 V, `wcs` 0.82 V, four
  more cold points at 0.80 V. Nothing below 0.80 V was swept.
- A is inside ±2 % of its own 1.2 V value from 0.90 V up at the worst point
  (`fs`, −40 °C) and from 0.80 V, the lowest swept, at every 27 and 125 °C point.
- On the 10 µs ramp 10 of 33 points are outside ±2 % when `VDD` crosses 0.92 V.
- The startup node `su` shows that current flows. It does not show that the
  loop regulates.
- No mismatch, no load, no comparator, no layout. None of that changes here
  except the load and the comparator.

DR-0002 also names an alternative that replaces A (junctions fed from the
supply through resistors). It is not taken: it would leave the question of
this issue, whether A can be qualified, unanswered.

## 3. Choice

**A regulation detector with built-in margin, and a gate that fails high.**

1. *What is detected.* `ready` is a logic node that is high only while A's loop
   still has margin before it leaves regulation. The detector reads A's own
   internal nodes. It is not a second supply threshold: an accurate threshold
   at 0.86 to 0.955 V needs a valid reference, and the only one is A (DR-0002
   rejected B for that reason).
2. *How it acts.* The comparator of `por_reset` does not see A's `vref` pin.
   It sees `vrefq`: A's `vref` through a switch while `ready` is high, and
   `VDD` through a pull-up while `ready` is low. With `vrefq` at `VDD` the
   divider tap is always below it, so "not ready" reads as "supply low" and
   takes the existing filter, latch and output. `por_reset` itself changes
   only in its divider.
3. *Why fail-high.* A's hazard is a reference that is too **low**. After
   `ready` rises, `vrefq` comes down from `VDD` onto A's value, so the
   comparator approaches its decision from the safe side.
4. *No state at zero supply.* `ready` has a resistive pull-down, so a circuit
   with no current anywhere reads "not ready".

Device-level choice and sizes are in section 6 and in
`design/por_ref_ready.spice`.

## 4. How readiness is observed

Three nodes are saved in every transient, beside the comparator output and
the pin that the existing bench already saves:

| Node | Meaning |
|---|---|
| `ready` | the qualifier's decision; "ready" is `ready` ≥ 0.5 × `VDD(t)` |
| `vref` | A's own output, loaded only by the switch |
| `vrefq` | what the comparator compares against |

A's **own band** at a point is ±2 % of that point's `vref` at the end of the
2 ms hold at 1.2 V in the same transient. Every check below is per corner and
temperature; none is an average.

| ID | Check | Waveform |
|---|---|---|
| R1 | Hold-off: `ready` is low at every `VDD` below 0.86 V. Read as the supply at the first `ready` rise and at the last `ready` fall | `W-slow` up, 12 V/s descent |
| R2 | Ready-by: `ready` is high at every `VDD` from 0.955 V up, same two readings | `W-slow` up, 12 V/s descent |
| R3 | Validity: at the `ready` rise, at the comparator's decision and at the pin's release, `vref` is inside A's own band. Low is the hazard; high is reported as well | every startup and every dip return |
| R4 | Fast-edge settling: R3 on `W-fast` and on the 100 ns dip returns | `W-fast`, dips |
| R5 | Pin: §2.5 levels, one release per startup or recovered fault, no release with `VDD` below 0.92 V on a startup. The comparator's decision is reported separately from `RST_N` | all |

The control removes only the gate (the comparator sees A's `vref` directly;
the detector stays in the deck and is still reported). It must show an early
"good" on a cold `W-slow` ramp, and the same grader must call it.

## 5. Conflicts between these checks, stated before the results

- **R1 against what a regulation detector can know.** R1 is a voltage. The
  detector follows A's real floor, and the #3 record has A inside ±2 % at
  0.80 V at every 27 and 125 °C point. `ready` is therefore expected below
  0.86 V there. Those points will be reported **outside R1** and, separately,
  inside or outside R3. R1 is not relaxed and not redefined.
- **R1 against R2 at −40 °C.** A's highest early-good supply is 0.85 V and its
  ±2 % floor is 0.90 V (`fs`), so the detector's threshold has to land between
  about 0.86 and 0.955 V there, a window of under 100 mV before any mismatch.
- **R2 against T4.** If `ready` falls above the comparator's falling
  threshold, the qualifier asserts the reset on a descent and the hysteresis is
  `V_rise` minus the qualifier's threshold. T4 asks for at least 50 mV.
  DR-0002 already put the room at about 60 mV at `fs`, −40 °C.
- **The gate against T8 and T6.** The switch and the pull-up add a delay on
  both edges.
- **The divider against T3.** The rising ratio is DR-0002's 1.720, which
  centres A's corner spread on 0.99 V (0.955 to 1.025 V by the same
  arithmetic). 0.99 / 0.558 = 1.774 would centre `tt` and put `ff`, 125 °C at
  1.0575 V, 2.5 mV under the proposed ceiling.

A measured miss is recorded and stays a miss. No row of `spec/target-spec.md`
moves.

## 6. Circuit

[`design/por_ref_ready.spice`](../../design/por_ref_ready.spice), 19 MOS
devices, two resistors and one capacitor, all `sg13_lv`, `rhigh` and
`cap_cmomf` (section 6.6 added one of the resistors).
It is a fragment in A's scope and reads four of A's nodes.

### 6.1 Why A leaves regulation (probes of the unmodified A)

- **At −40 °C the loop amplifier runs out of output range.** Its output device
  (`XMB`) needs drain-source voltage `pg − tail`. At `fs`, −40 °C that is
  83 mV at 0.96 V, 47 mV at 0.92 V (`vref` −0.6 %) and 21 mV at 0.88 V
  (−3.9 %). The mirror's own headroom (`VDD − a`) is still 127 mV at 0.90 V.
- **At 125 °C the output mirror runs out of headroom over `vref`.** At `ff`
  the amplifier still has 167 mV at 0.70 V, and `vref` is already 3 % low with
  0.12 V across `XMP3`.
- Node `s` follows the core current linearly; `su` only says it is not zero.

### 6.2 The detector

A series PMOS stack has to source more than a copy of the mirror current
(`XQN`, gate `nb`). Each device is one condition:

| Device | Gate | Condition |
|---|---|---|
| `XQA`, 2.4/2 µm | `tail` | `pg − tail` exceeds about `n·V_t·ln(ratio)`: the amplifier has output range left. The ratio to the 20/2 µm mirror sets the margin, so it tracks both MOS corners and temperature |
| `XQB`, 4 × 20/2 µm | `vref` | `VDD − vref` exceeds the gate drive of a mirror-sized device: the output mirror has headroom. Its 1.4 pF gate also holds `vref` up for microseconds |
| `XQS` | `su` | current flows |

`XQH` adds half a copy to the sink until `ready` is declared (hysteresis, a
ratio). `XQZ` holds the decision low while `su` is high. `XQB` alone would be
unsafe: a collapsing `vref` helps it. It is in series with `XQA`, which a
collapsing loop cannot help.

### 6.3 The gate and the timer, and two drafts that failed

- **Draft 1 and 2, transmission gate: rejected.** With a PMOS in the pass
  switch, `ready` never rose at 7 of 8 probed points: `vref` sat at 0.83 to
  1.03 V at 1.2 V and the supply drew 13 to 27 µA. The PMOS half conducts from
  the pulled-up side into `vref` before the pull-up lets go, `XQB` sees the
  raised `vref`, and the loop settles half-way. Adding hysteresis did not
  remove it.
- **Chosen: an NMOS-only pass device (`XGN`) and a PMOS pull-up (`XGP`) on the
  same `ready` net.** The NMOS conducts only once `ready` is a threshold above
  `vref`; the pull-up is off a threshold below `VDD`. They cannot both conduct
  near the detector's threshold. With it, all eight probed points switched
  once in each direction on a 12 V/s ramp: `ready` rose at 0.922 V (`tt`),
  0.955 V (`ss`, `fs`), 0.893 V (`ff`) and 0.890 V (`sf`) at −40 °C, and at
  0.784 V (`ff`) and 0.831 V (`ss`) at 125 °C. These are probes, not results.
- A 2/0.5 µm pull-up leaked `vref` 1 % high at `ff`, 125 °C. It is 1/1 µm.
- **Settle timer (`XRD`, `XCD`, about 10 µs), not yet simulated.** `XQB`'s gate
  makes `vref` slow (about 1.7 µs), so a fast edge can find the detector
  satisfied while `vref` is still rising. `ready` is therefore the detector
  **and** a low-passed copy of it. A long "not ready" empties the timer; a
  1 µs or 3 µs dip does not, so `ready` can return at once after a short dip
  (T5 needs that) and still fall at once in a fault (T6 needs that).

### 6.4 The divider

`XRTP` 1661.1 µm, `XRB` 2307.1 µm, `XRB2` 487.4 µm of 1 µm `rppd`. The total
in the released state is the pin's 4455.6 µm. Rising ratio 1.720 (section 5).
Falling trip 0.927 of the rising one: 70 mV at 0.960 V. The sibling's 0.909
would put the falling trip at 0.873 V, under A's floor at every cold point.
`sim/reset-path/port.py` lists the three lines with the two capacitors and
still fails on any unlisted change.

### 6.5 Weak points known before the campaign

- R2 has under 1 mV of room at `ss` and `fs`, −40 °C in the probes.
- `XQB`'s threshold is `vref` plus a gate drive that falls with temperature,
  so R1 is expected to be missed above about 27 °C (section 5), and making
  the cold threshold lower would make the 125 °C one too low.
- At `ss` and `fs`, −40 °C `ready` fell at about 0.94 V in the probes, which
  leaves about 20 mV under a 0.962 V trip. T4 is expected to be missed there.
- No mismatch is modelled. The margins are ratios of unmatched devices.
- `XRD` is 2.5 mm of 0.5 µm `rhigh` and `XCD` 1156 µm² of MoM.

### 6.6 Changes after the first runs of the whole circuit

Sections 6.1 to 6.5 describe the netlist of commit `22720cd`. One change
was kept and one was tried and withdrawn before the campaign, each after
single-corner runs on this host. None of those runs is evidence.

- **`XRV` (1.25 mm of 0.5 µm `rhigh`) between `vref` and `XQB`'s gate, and the
  hysteresis keyed to the detector's own buffer (`rqb`) instead of `ready`.**
  With A, the qualifier and the reset path together, the 12 V/s ramp at `tt`,
  27 °C stopped with "timestep too small" at the `ready` transition
  (`VDD` 0.869 V), on every recovery rung. When `XGN` closes, the comparator's
  gate, held at `VDD` until then, is released onto `vref` and lifts it about
  8 mV; `XQB` drops out and `ready` falls again. With the two changes the
  ramp completed with one `ready` rise at `tt` 27 °C, `fs` and `ss` −40 °C
  and `ff` 125 °C.
- **A third draft that failed: a hold on the gated reference (`XRH`, `XCH`,
  commits `148dd6d` to `764bc68`).** The first complete unit (`tt`, 27 °C,
  1.2 V) showed `RST_N` **not asserting in either 3 µs fault**: three pin
  transitions in the dip waveform instead of seven. On a 100 ns fall to
  0.60 V A's `vref` drops from 0.559 V to 0.28 V within 2 µs, `ready` stays
  high (the detector's decision node has nothing pulling it down once the
  mirror current is gone), and the comparator's reference follows `vref`
  down through the closed gate, so the comparator reads "good" in the fault.
  A 2.5 mm `rhigh` resistor after `XGN` and 1156 µm² of MoM on `vrefq` held
  the comparator's reference for about 10 µs. Single runs of the dip
  waveform at `tt` 27 °C, `ff` 125 °C and `fs` −40 °C then showed the pin
  asserting about 2 µs into both faults. It was withdrawn because:
  - **it released the reset early on the 10 µs edge.** The pull-up cannot
    charge the hold capacitor at 0.12 V/µs, the comparator's reference lags
    the supply, and the comparator reads "good". `RST_N` was high from
    `VDD` 0.45 to 0.57 V (`tt`, 27 °C), 0.52 to 0.63 V (`fs`, −40 °C),
    0.57 to 0.65 V (`ss`, −40 °C) and 0.40 to 0.46 V (`ff`, 125 °C), for 0.5
    to 1.0 µs. Without the hold the pin first rose at 13 to 17 µs, at the
    full supply, at the same four points;
  - in the one complete unit run with it (`tt`, 27 °C) `ready` made four
    transitions on the 12 V/s round trip instead of two, and the dip
    transient stopped with "timestep too small" at the `ready` transition of
    the 12 V/s return, on every recovery rung.

  An early release on a fast edge is the hazard the qualifier exists to
  prevent; a missed 3 µs fault is a miss of T6. The netlist is the one
  without the hold.
- **Open, and the campaign is asked to show it: the 3 µs faults.** `ready`
  is slow to fall and the comparator's reference is not held, so the pin is
  expected not to assert in the 3 µs faults at the points where A's `vref`
  collapses with the supply. R3 reads `vref` at every instant `ready` is
  high and is expected to be missed there too. Two ways forward were seen
  and not tried: a hold placed before the pass device, so the pull-up does
  not have to charge it, with `ready` delayed until it has settled; or a
  pull-down on the detector's decision node that does not depend on A's
  current, which moves the `ready` threshold and needs the cold margin of
  R2 (under 1 mV) reworked.
- **Loading.** `XQB`'s gate leaks into `vref`: A alone gives 0.5961 V at `ff`,
  125 °C and 1.2 V, and 0.6003 V with the qualifier (+0.7 %). The pull-up
  accounts for about 0.8 mV of that. Not corrected.
- **The bench, not the circuit.** ngspice forces `trtol = 1` on every
  transient of a deck that contains an XSPICE device, and the sibling's deck
  has one (the `triangle` source that forces time points in the dip
  windows). With A in the deck a cold 12 V/s ramp took about 140 s per trial
  and 104 000 points. `sim/reset-path/loaded.py` forces the same time points
  with four pulse sources that are parked outside every other transient.

## 7. Evidence

### 7.1 Fleet record `20270101-164614-fd7c928`

**Partial: 10 of 33 qualified points and 4 of 11 controls**, from three of seven fleet jobs (the other four never launched for capacity). The corners that ran are `pnp_bcs`, `pnp_wcs`, `bcs` and `wcs`; three units at −40 °C exited non-zero and are unscored. No MOS-only or resistor-only corner ran on the fleet, so R2 at `ss` and `fs`, −40 °C is still unmeasured.

What it shows, worst first:

- **The reset was released under 0.92 V with the qualifier active.** At `wcs`, 27 °C the comparator reads good and the pin releases at 0.8963 V on the 12 V/s start, at the instant `ready` rises (0.8962 V). The bisected rising trip is 0.895 to 0.898 V (T3 outside) and the hysteresis 8 to 11 mV (T4 outside). At `wcs`, 125 °C the trip bisected on the 10 µs edge is 0.887 to 0.890 V (T3 outside) against 0.953 V on the slow ramp. At `pnp_bcs`, −40 °C the bisected trip is 0.920 to 0.923 V, across the bound (unscored), with 10 to 13 mV of hysteresis (outside). In each case the release level is the `ready` threshold, not the divider's trip. A cause was not tested: the likely one is that closing the gate disturbs the comparator, and once the supply is above the falling trip the comparator's own hysteresis keeps the "good".
- **The settle timer did not cover the fast edge at `bcs`, 27 °C.** `ready` rose 10.2 µs into the edge with `vref` 45 % low, and the comparator read good with it 32 % low (three comparator transitions). The pin left 0.20 V at 10.5 µs with `vref` in band, at the full supply. This is the one low-side miss of R4; the other nine are high only.
- **Supply faults are missed.** `RST_N` does not assert in the 3 µs fault at V_fall − 50 mV at 9 of 10 points (one unscored), nor in the 3 µs fault at 0.60 V at the four 27 °C points. The step to 0.4 V asserts within 3 µs at 2 of 10.
- R1 is within at 3 points and outside at 7; R2 is within at all 10.
- **Control.** All four verified controls fail as required: with the gate bypassed the comparator and the pin are high with the supply at 0.40 V. The same point with the qualifier is clean at `pnp_bcs` and `bcs`, −40 °C; the other two twins did not run or exited non-zero.

Counts over the 33 qualified points, copied from [the record](../../sim/reset-path/records/20270101-164614-fd7c928.md), which has every point, waveform and transition:

| Check (proposed) | Within | Outside | Unscored | No verified run |
|---|---:|---:|---:|---:|
| R1, `ready` low below 0.86 V (W-slow round trip) | 3 | 7 | 0 | 23 |
| R2, `ready` high from 0.955 V (W-slow round trip) | 10 | 0 | 0 | 23 |
| R3, A in its own band at ready, decision and release (W-slow) | 5 | 5 | 0 | 23 |
| R3, lowest `vref` while `ready` is high is in band (W-slow round trip) | 9 | 1 | 0 | 23 |
| R4, A in its own band at ready, decision and release (W-fast) | 0 | 10 | 0 | 23 |
| R4, A in band at decision and release, return from 0.60 V | 0 | 6 | 4 | 23 |
| R4, A in band at decision and release, return from V_fall − 50 mV | 0 | 0 | 10 | 23 |
| R4, low side only: A not under its band at decision and release (W-fast) | 9 | 1 | 0 | 23 |
| R4, low side only, return from 0.60 V | 6 | 0 | 4 | 23 |
| R4, low side only, return from V_fall − 50 mV | 0 | 0 | 10 | 23 |
| R5, no release below 0.92 V, W-slow start | 9 | 1 | 0 | 23 |
| R5, no release below 0.92 V, W-fast start | 10 | 0 | 0 | 23 |
| R5, comparator not good below 0.92 V, W-slow start | 9 | 1 | 0 | 23 |
| R5, comparator and pin never high below 0.77 V on the W-slow round trip | 10 | 0 | 0 | 23 |
| R5, expected transition counts on every waveform | 1 | 9 | 0 | 23 |
| T3, bisected rising trip, W-slow, 0.92 to 1.06 V | 8 | 1 | 1 | 23 |
| T3, bisected rising trip, W-fast, 0.92 to 1.06 V | 9 | 1 | 0 | 23 |
| T4, one release and one assertion on the 12 V/s round trip | 10 | 0 | 0 | 23 |
| T4, paired hysteresis, 50 to 150 mV | 8 | 2 | 0 | 23 |
| T5, high through the 1 µs dip to 0.60 V (reported, not a row of this issue) | 9 | 1 | 0 | 23 |
| T6, 3 µs fault at 0.60 V (reported) | 6 | 4 | 0 | 23 |
| T6, 3 µs fault at V_fall − 50 mV (reported) | 0 | 9 | 1 | 23 |
| T6 / T7, step to 0.4 V (reported) | 2 | 8 | 0 | 23 |
| T8, W-slow start | 0 | 2 | 8 | 23 |
| T8, W-fast start | 10 | 0 | 0 | 23 |
| T8, return from 0.60 V, 3 µs | 0 | 6 | 4 | 23 |
| T8, return from V_fall − 50 mV | 0 | 0 | 10 | 23 |
| T8, 12 V/s return from 0.4 V | 0 | 1 | 9 | 23 |

### 7.2 The first record, two units run on the worker host

Written before 7.1 existed and kept as written; where it says nothing else ran, 7.1 now says what did.

**One point of 33, and it is not a campaign.** Record
[`20270101-162753-49e5cf0`](../../sim/reset-path/records/20270101-162753-49e5cf0.md) holds the units that ran on
this host: `tt`, 27 °C, 1.2 V with the qualifier, and the gate-bypassed control at `fs`, −40 °C. The 44-unit
campaign of the same decks was submitted to the batch fleet three times and
has no result: see "What did not run" below. Nothing here supports a
statement about any corner or temperature other than the one recorded.

What that one point shows, against the conflicts section 5 stated in advance:

| Check | `tt`, 27 °C, 1.2 V | Verdict |
|---|---|---|
| R1, `ready` low below 0.86 V | `ready` rises at 0.8687 V and stays high down to 0.8524 V on the descent | **outside**, as section 5 expected at 27 °C |
| R2, `ready` high from 0.955 V | highest supply with `ready` low 0.8687 V | within |
| R3, A in its own ±2 % band on W-slow | +2.72 % at the `ready` rise (the charge the gate returns to `vref`), −0.16 % at the comparator's decision and at the release, −0.67 % at worst while `ready` is high | **outside** on the high side at the `ready` rise; within at decision and release |
| R4, the same on W-fast | `ready` at 14.5 µs, comparator 14.8 µs, pin 15.1 µs, all at the full 1.2 V; `vref` +10.2 %, +18.9 %, +10.7 % | **outside**, high side only. A reference that is high holds the reset; the low-side row is within |
| R5, pin and comparator | comparator good and pin released at 0.9605 V on W-slow; one release on each start; none below 0.92 V | within on both starts; **outside** on the transition count of the dips (next row) |
| 3 µs faults at 0.60 V and at V_fall − 50 mV | `RST_N` does not assert in either; three pin transitions on the dip waveform, seven expected. `ready` does not fall in either fault | **outside** (T6, reported; section 6.6 says why) |
| Step to 0.4 V for 100 µs | `ready` falls 6.9 µs after the step, the pin reaches 0.20 V after 12.8 µs | **outside** (T6 / T7, reported) |
| 1 µs dip to 0.60 V | rejected | within (T5, reported) |
| Control: the gate bypassed, `fs`, −40 °C | the comparator and the pin are high with the supply at 0.40 V on the 12 V/s round trip, and the comparator makes four transitions instead of two. On the 10 µs edge the comparator is high at 0.44 V and the pin at 0.52 V, three transitions each | the grader calls it: **fails as required** |
| T3 | bisected rising trip 0.9582 to 0.9609 V on W-slow and on W-fast | within |
| T4 | V_fall 0.8921 V, paired hysteresis 65.9 to 68.9 mV, one release and one assertion | within |
| T8 | 7.1 to 7.2 µs on W-fast: within. W-slow, both fault returns and the 12 V/s return: unscored (no release to time, or the step is too coarse) | within on one edge, unscored on four |

What did not run:

- **32 of 33 qualified points and 10 of 11 controls.** The fleet refused the
  first submission before launch (`batch_job_ceiling_exceeded`; the request
  now states a whole-job bound). The second ran the draft of section 6.6 that
  was withdrawn, and was cancelled. The third, of the committed netlist, was
  refused at launch for capacity (`batch_no_capacity`, limit
  `shared_vcpu_budget`, 600 s capacity wait exhausted) and had produced no
  result when this was written. The grid was not run on this host: the host
  rules reserve it for the fleet.
- **The cold and hot points, where the conflicts of section 5 bite.** R2 at
  `ss` and `fs`, −40 °C (under 1 mV of room in the probes) and T4 at the same
  points are unmeasured. So is R1 at 125 °C.
- **The same-point comparison for the control.** The qualified unit at the
  control's point did not run.
- The fine 12 V/s return (the record is at `RESET_PATH_FINE_RETURN=0`), 1.08
  and 1.32 V, the capacitor scale, three of the five ramp rates, `D-cold`,
  Monte Carlo and mismatch.

The qualifier as committed is **not fit to drive a reset**: at the one point
measured it misses R1, lets `vref` out of band on the high side when the gate
closes, and does not assert in a 3 µs fault.

### 7.3 Standing of the proposal

With 7.1 the statement is stronger: at `wcs`, 27 °C the qualified path
released the reset at 0.896 V. The circuit of section 6 is a first attempt
that failed its pre-registered checks, recorded as such. This record asks
for no ratification of the circuit; it stays `proposed` so the checks,
the bench and the failures are on file for the next design.

### 7.4 Corrections to how 7.1 and 7.2 were graded

Review of this record's PR found that the recorder which wrote both records
could hide a miss. The records are kept as written and their measured values
stand; these verdicts in them, and in the tables above, should not be used:

- **Transition counts.** They were one total over all four dips. At `bcs`,
  −40 °C the pin falsely asserts and releases on the 1 µs dip and misses the
  V_fall − 50 mV fault; the two cancel, and that is the **only** point counted
  within. No point of 7.1 has the right transitions on every waveform.
- **A release in the 0.40 V hold, not reported.** At `pnp_bcs`, −40 °C the pin
  leaves 0.20 V again 6.8 µs into the 100 µs hold, at `VDD` = 0.40 V
  (`m_4c_relapse` in the archive), after asserting at 3.7 µs. The review's
  replay has it above 0.20 V for 0.386 µs. The record shows only "T6 / T7
  outside" for that dip.
- **R3 and R4.** The fault returns were scored without the `ready` rise, and the
  1 µs dip's and the 12 V/s return were not scored. At `pnp_bcs`, −40 °C `ready` rises
  on the return from the 3 µs, 0.60 V fault with `vref` 22.7 % **low** (0.4331 V
  against 0.5605 V). The R3 column of the W-slow table used only the lowest
  `vref` while ready and read "within" beside +2.07 % at the `ready` rise.
- **The control.** It could pass on chatter or on the descent alone. The verdict
  itself stands for all five verified controls: the archived transcripts have the
  comparator and the pin above half the rail at `VDD` = 0.40 V on the way **up**
  (`cmp_initial` +0.15 to +0.20 V, `pin_initial` +0.20 V). The recorder did not
  require that reading, and now does.
- **T8.** The 1 µs floor was read where the pin leaves 0.20 V, not at released
  high. The W-slow start could not be resolved: its bracket spans 228 µs.
- **R5, no release below 0.92 V.** It was read at the first 0.20 V crossing, not
  at §2.5's released high, and did not look at the pin's state when the window
  opens at 0.4 V. A pin that leaves 0.20 V early and is released above 0.92 V
  would read outside; one already released at 0.4 V that drops and releases again
  would read within. The 100 µs start before the dips had no such row.
- **T-set coverage.** The records count every verified point toward the T-set's
  315. The `bcs` and `wcs` joints at nominal k_C are not in it: 27 of the 33 points
  overlap it, and 5 of the 10 verified fleet points. The joints load
  `cap_bcs` / `cap_wcs`, not `cap_typ` as the records say; those sections add no spread.

The recorder now grades each waveform alone and logs every crossing. The old
transcripts do not hold those logs, so they cannot be graded again in full.

Where a point has both a `loaded` and a `return` unit, the fourth dip (the 0.40 V
hold and its 12 V/s return) is graded on the `return` trace alone: its own initial
state, hold, event log, steps and settled `vref`. The third dip of that trace is a
flat rail, so the two histories differ and are not mixed. The `loaded` trace of the
same dip is graded beside it and every disagreement is listed.

### 7.5 The revised campaign: submitted, refused, no result

The revised decks have **no campaign result**. On 2027-01-01 all 77 units (33
`loaded`, 33 `return`, 11 `bypass`, fine return on) were submitted to the fleet
as 12 jobs. Every launch was refused for capacity after a 600 s wait
(`batch_no_capacity`, limit `shared_vcpu_budget`, and `batch_concurrency_cap`,
limit `instance_cap`). A second launch of the `loaded` and `bypass` jobs had started
none of them after 8 minutes and was stopped, and the queued jobs were cancelled.
The grid was not run on the worker host. So:

- 22 of the 33 points and 6 of the 11 controls have never had a verified run, and the
  other 11 points and 5 controls only under the recorder that 7.4 corrects.
- No transcript of the revised decks exists in the archive, and the graders of 7.4
  are tested on synthetic measurements only.
- Issue #25's matrix is not met and the issue stays open.

To finish, from `sim/`: `RESET_PATH_FINE_RETURN=1 python3 reset-path/loaded.py submit OUT --detach`,
then `collect OUT` and `record OUT ID` with the same setting.
