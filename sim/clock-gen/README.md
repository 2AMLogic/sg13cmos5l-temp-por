# On-die chopping clock

`design/clock_gen.spice` exposes `vdd vss chop p1 p2 p3`. Five loaded
inverters drive a divide-by-two latch and a three-phase divider. The first
ring stage retains the source's intentional NMOS width asymmetry. There is
no clock input. The upstream export and switch-gate bench are pinned to
[`2AMLogic/sg13g2-temp-por@54c68c2`](https://github.com/2AMLogic/sg13g2-temp-por/tree/54c68c2dbed70464f5e2ceb7e510a4cddd760edf).

Run `python3 sim/clock-gen/check_import.py` to print the complete netlist diff.
It reverses only the listed header, subcircuit parameter and 13 device edits,
then verifies the recovered bytes against the pinned export's SHA-256.
`core-load.spice` is the byte-for-byte section from `Vld` through the last
load transistor in the pinned `sim/clock-gen/testbench/clock_gen_fast10us.spice`.
It loads chop and its complement with eight sets of switch gates, each
phase with three sets, and includes all four complement inverters.

The [loaded-clock record](records/20261229-loaded.md) gives measured frequencies,
phase timing, current, ripple and completed controls. The
[partial corner campaign](records/20261229-corners.md) adds 80 passing fleet
points and states the chop range; 108 of the 189 points have not run.
The [regrade note](records/20261229-regrade.md) limits what both records show:
78 of the 80 corner passes were not checked at the ends of the saved window.
The [corner matrix record](records/20261229-matrix.md) reruns five of the seven
corners: 126 points pass, **all nine `ff` 125 °C points fail** phase order, and
`ss` and `fs` are not scored.

## Capacitor sizing

The Metal1–Metal4 `cap_cmomf` is a two-terminal fringe MoM. Its low-frequency
model gives a linear load across the divider's full voltage swing. The PDK
uses an OpenEMS-derived nominal density of 1.287 fF/µm² and a 1 TΩ leakage
path across each device. The source ring and latch loads were about 235 fF
and 30 fF respectively. [Pinned model and density formula](https://github.com/IHP-GmbH/IHP-Open-PDK/blob/f7bca32694fe3d58be0cc7d9df4b9f5db7161a14/ihp-sg13cmos5l/libs.tech/ngspice/models/cap_cmomf.lib)

| Nodes | Count | Nominal dimensions (µm) | Model C each (fF) | Plate area, group (µm²) |
|---|---:|---:|---:|---:|
| Ring, ro1–ro5 | 5 | 13.25 × 13.25 | 225.95 | 877.81 |
| Divider, tm/ts and r1–r3 master/slave outputs | 8 | 5 × 5 | 32.18 | 200.00 |

The total nominal plate area is 1,077.81 µm² before routing, spacing and
transistors. In sensitivity runs the subcircuit parameter `k_c` scales one
model dimension, hence just the capacitance. The drawn area stays nominal.
All 13 capacitors move together.

The process specification gives min/target/max **54/68/82 aF/µm²** for
CAMET1/2, CAMET2/3 and CAMET3/4. Their ratios give 0.794, 1.000 and 1.206
after rounding. These are adjacent-metal **area** capacitances. Applying
that spread to a fringe MoM is an engineering assumption. The MoM corner
sections share one nominal model and supply no independent spread or mismatch.
[SG13CMOS5L process specification, rev. 0.2, §3.7, printed p. 20](https://github.com/IHP-GmbH/IHP-Open-PDK/blob/f7bca32694fe3d58be0cc7d9df4b9f5db7161a14/ihp-sg13cmos5l/libs.doc/doc/SG13CMOS5L_os_process_spec.pdf#page=21)

## Reproduce

From the repository root on a configured KLT batch submitter, use a fresh
directory for each run. The collector creates a new record exclusively.

```sh
scripts/setup-env.sh
source .cache/env.sh
cd sim/clock-gen
python3 check_import.py
python3 campaign.py startup _build/startup
python3 campaign.py budget _build/budget
python3 campaign.py control _build/control
python3 campaign.py corners _build/corners
python3 record.py _build/corners records/my-corner-run.json
```

Batch submission for `slow-long` is blocked. The fleet's `simlong` image
lacks the pinned `ihp-sg13cmos5l` PDK
([klayout-tools#12105](https://github.com/2AMLogic/klayout-tools/issues/12105)).
The intended route is the fleet: once that gap is closed, remove the guard in
`campaign.py` and submit there.

A local run of the four 100 ms solver variants is only for a dedicated
simulation host with the pinned toolchain. Do **not** run it on a shared
dispatch worker or crew host, including as a fallback after a batch refusal.
From `sim/clock-gen`, use the commands below. Each deck has a 7000 s timeout.
Use the corresponding `fast-match` point for the 10 µs control with the same
options and maximum step. Both groups still lack results.

```sh
python3 campaign.py slow-long _build/slow-long --backend local-parallel
python3 campaign.py fast-match _build/fast-match --backend local-parallel
```

Use `--point cold_slow` with `startup` to replay just the 100 ms deck.
The collector exits 2 for unscored units and 1 for electrical failures or
an ineffective negative control. A reversed rotation is the expected outcome
for the swapped deck. For a saved waveform, `grade.py RECORD POINT WAVEFORM.raw.gz`
checks the recorded digest and regrades the signal. Its exit code is 1 for a
wrong-phase waveform, including the deliberate control.

The `corners` campaign has 189 points. The fleet backend splits them into
7 jobs of at most 27 decks. The five MOS corners and the two
resistor-only corners in `harness/corners.py` cross −40/27/125 °C,
1.08/1.20/1.32 V and all three capacitor scales. Resistor corners exercise
the library selection even though the DUT contains no resistor instance.
Each point ramps for 10 µs and holds for 250 µs. The `startup` bench uses
literal 10 µs and 100 ms ramps to 1.08 V at −40 °C, tt, nominal C as
requested in #6. The macro spec's constant-rate ramps to that rail would
take 9 µs and 90 ms. The startup and budget decks hold the rail for 2 ms.
`budget` measures branch current at tt, 25 °C and 1.20 V. At that same
operating point, `control` runs a matched pair with a 250 µs hold. One deck
interchanges p2 and p3 at the DUT interface. Both loads have the same devices.
The measured rotation must reverse and the grader must fail that completed run.
`resolution` repeats the nominal 250 µs hold at a 5 ns maximum step for
comparison of frequency, handover timing and sampled current ripple.

Every transient starts with a zero-supply operating point. The solver is
first-order Gear with `cshunt=10 fF`, `rshunt=1 TΩ`, `abstol=1 nA` and
`itl4=100`. These shunts load the circuit. The maximum integration step
is 10 ns on the fast ramp and 100 ns on the baseline slow ramp;
`fast-match` instead takes the step of the slow variant it matches.
`campaign.py slow-retry` repeats the slow ramp with a 50 ns limit, the KLU
linear solver, `trtol=1` and `chgtol=1e-17 C` to reduce integration error
when the ring first switches. `--timeout-s` sets the per-deck wall time
limit independently of simulated time. The transient
integrates from zero and saves the actual solver time points in the final
100 µs. Neither the time of the first valid cycle nor recovery after a
brown-out is measured here.

## Read the measurements

- Frequency comes from elapsed time between actual VDD/2 rising crossings.
  The grader checks for sustained edges, 20–80% swings, exactly two oscillator
  rises per chop period, and one ordered one-hot handover per chop rise.
  Every fully observed handover enters the gap statistics; one cut by the end
  of the window does not. A handover inside the window needs an observed chop
  rise unless that rise can lie outside the window. The grader bounds phase
  delays using the samples bracketing each interior chop and phase crossing.
  Two phases high at any saved point is a failure. It
  requires observations of all three handovers.
- The signed handover gap is incoming rise minus outgoing fall at VDD/2.
  Positive values are dead time. `worst_overlap_ns` uses linear interpolation.
  `min_bracket_gap_ns` uses the earliest possible incoming crossing minus
  the latest possible outgoing crossing between adjacent samples. A
  nonnegative lower bound resolves the order at every observed handover.
  A handover with ambiguous time brackets leaves the timing grade unscored.
- The positive total supply current is `-i(Vdd)`. The loaded generator's
  contribution to #1 is `-i(Vdd)-i(Vld)`, excluding the separately sensed
  load-rail current. The mean uses the trapezoidal integral over whole p1
  rotations, comparing one and two rotations and doubling until the means
  agree to 1% or the saved window runs out. Ripple is the sampled maximum
  minus minimum over the entire saved window for each current. The rail is
  ideal. Measuring a reset-path disturbance requires the joined circuit.
- Timeouts, solver aborts, truncated windows and missing waveforms are
  **not scored**. A functional failure requires a completed transient.
  So does a waveform without a matching digest in its `unit.json`.
  A batch unit also requires its own job's worker PDK stamp to match the
  repository pin. The report's backend must match the campaign's, and a refused
  job leaves every deck unscored with the reason. A unit skipped by `klt sim --resume` is not scored unless the
  report keeps the shard that ran it; rerun it in a new directory instead.
