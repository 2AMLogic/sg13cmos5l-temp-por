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
  before any simulation for this issue. Section 6 was added after
  operating-point probes of the unmodified candidate A and before any
  simulation of the qualifier or of the loaded reset path. Results are not in
  this record: they are in `sim/reset-path/records/`, and section 7 links them.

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

*To be completed before the first qualifier simulation (see the header).*

## 7. Evidence

*None yet. The campaign record will be linked here.*
