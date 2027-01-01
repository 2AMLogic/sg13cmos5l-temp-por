# reset-path

Reset-path campaign (issue #4): `design/por_reset.spice`, the SG13G2 reset path
at `54c68c2` with its two MIM capacitors replaced by `cap_cmomf`. Decision
context: `design/por_reset-note.md`. Nothing here is graded against a ratified
bound: every verdict is within, outside or unscored against a **proposed** row
of `spec/target-spec.md` (T3 to T8).

```sh
python3 reset-path/port.py check               # the import is the pin plus the five listed lines (CI runs it)
scripts/setup-env.sh && source .cache/env.sh && cd sim
python3 reset-path/run.py submit _build/campaign-N   # 132 units as 18 batch jobs on the fleet
python3 reset-path/run.py record _build/campaign-N RECORD_ID [--subset-reason TEXT]
```

`port.py` owns the import: the source pin, its SHA-256, the listed changes
(two capacitors, and since issue #25 three divider lengths), and the `k_C`
scale on both capacitors. The ideal reference of `run.py` is 0.558 V since
issue #25, to match that divider; record `20261229-045104-a2fad36` was taken
at 0.75 V on the sibling's divider and is not comparable with a later run. `run.py` is `sim/reset-path/run.py` of
sg13g2-temp-por at the same commit, changed only for this process (PDK wiring,
DUT from `port.py`, the `k_C` axis, no `nohys`, and no fine 12 V/s return on
the `nocap` control, which owes only the dip test). `record.py` is its
scorer with "unscored" for "inconclusive", the control judged on the issue's
terms and a capacitor-scale section. The 0.4 V step is scored against T6 and
T7 together. This first CMOS5L campaign has no earlier record to compare
with, so the port omits the sibling's cross-campaign coverage report. The
record stores the verified unit IDs for future comparisons.
The request's variant and the decks' library and OSDI cards are read from the
committed `sim/pdk.json`; a local PDK override does not reach them.
`harness/measurements.py` is a byte-identical copy from that commit. Report
defects in the bench or scorer on that repository.

## The loaded bench (issue #25)

`loaded.py` runs the same reset path with no ideal reference: candidate A
(`design/por_ref_pnp.spice`, startup branch included, nothing forced) and the
qualifier (`design/por_ref_ready.spice`) supply the comparator. Checks R1 to
R5 are those of DR-0003, fixed before any simulation.

```sh
RESET_PATH_FINE_RETURN=0 python3 reset-path/loaded.py submit _build/loaded-N   # 44 units, 7 batch jobs
RESET_PATH_FINE_RETURN=0 python3 reset-path/loaded.py record _build/loaded-N RECORD_ID
python3 reset-path/loaded.py local _build/probe '^loaded_tt_27_120$'           # one unit on this host
python3 reset-path/loaded.py submit _build/fine-N --detach    # 77 units, 12 jobs; launch and come back
python3 reset-path/loaded.py collect _build/fine-N            # its finished jobs; launches nothing
```

- **33 `loaded` units**: the 11 corners of `sim/reset-ref/campaign.py` at −40,
  27 and 125 °C, 1.2 V, `k_C` 1. Each runs the 12 V/s round trip with its
  bisection (`W-slow`), the 10 µs edge with its own bisection (`W-fast`) and
  the four dips of `dips_wave`, all from a discharged rail.
- **33 `return` units**, with the fine return on (the default): the same circuit
  on the dips alone, with the 12 V/s return from 0.4 V at 10 ns and its own
  bracket. At the archived throughput that trace takes 40 minutes or more a
  unit and can hit the unit timeout at the cold points, so it has decks of its
  own: a `return` unit that times out leaves one T8 edge unscored, not a point.
  Where it finished, the recorder grades the **whole** fourth dip on it (initial
  state, hold, log, steps, settled `vref`, return); its third dip is a flat rail,
  so nothing is mixed with the `loaded` trace. That trace's fourth dip is graded
  beside it, and a check that one passes and the other fails is listed.
- **11 `bypass` units**, −40 °C: the comparator reads A's `vref` directly, so
  only the qualifier is removed. The recorder must find an early "good" there.
- `ready`, the comparator's decision (`xdut.cmp`) and `RST_N` are measured
  separately at every event, with `VDD` and A's `vref` at that instant.
- Every crossing of `ready`, the comparator and the pin is counted and logged
  with its `VDD` in each window (the start, the descent, `W-fast`, and each dip
  from its fall to the next dip, hold included). The recorder grades each
  window alone against the one sequence §2.5 allows there.
- T8 runs from the rising trip to **released high** for both limits
  (`spec/target-spec.md`, T8). On the W-slow start a second trace steps 10 ns
  around the release and the bisection continues to 10.7 µV, since 2.7 mV is
  228 µs at 12 V/s. `record.py` is the sibling's scorer and reads the 1 µs
  floor where the pin leaves 0.20 V, as that repository's row 4d words it.
- R5's 0.92 V floor is read at released high on all three starts, and a pin
  already released at 0.4 V fails it. Leaving 0.20 V early is reported apart.
- The `bypass` control passes only on a comparator or pin measured high on the
  way up with `VDD` below 0.92 V, 0.4 V included.
- Records `20270101-162753-49e5cf0` and `20270101-164614-fd7c928` predate these
  rules; DR-0003 section 7.4 says which of their verdicts not to use.
- The sibling's deck forces time points in the dip windows with an XSPICE
  `triangle` source. ngspice then runs **every** transient of the deck at
  `trtol = 1`, which made a cold 12 V/s ramp with A about twenty times
  slower. `loaded.py` uses four pulse sources instead, parked outside the
  dip transient. The decks contain no XSPICE device; a test holds that.
- The request states `batch.job_timeout_s` (`run.JOB_TIMEOUT_S`). Without it
  klt bounds a job by the serial sum of its decks' timeouts and the fleet
  refuses the submit (`batch_job_ceiling_exceeded`).
- `loaded_record.py` writes `records/<ID>.md` and
  `records/<ID>/{<variant>-report,stdout}.json.gz`.

`records/` is append-only (`<ID>.md` plus `<ID>/{report,stdout}.json.gz`).
Every batch report must carry the worker PDK stamp for the pinned commit.
A local probe may omit the stamp. Any supplied stamp must match the pin.
The recorder also checks each deck against the hash the fleet ran. `_build/`
is scratch.

Each deck sets `num_threads=1`; without it ngspice can be about 100 times
slower on a loaded host. By default a `full` unit traces the 12 V/s return
from 0.4 V at 10 ns for 57 ms and takes about 40 minutes; the `nocap` control
about 2. `RESET_PATH_FINE_RETURN=0` keeps the return at the ordinary step
(about 10 minutes a unit) and leaves that one T8 edge unscored; the deck
header and the record say which ran, and `record` must run with the same
setting as `submit`. `--split-by-klt` hands the split to klt
(`--max-units-per-job`, `--max-concurrent-jobs`) so one provisioner client
queues the slices instead of one per slice, which the fleet's launch budget
refuses (`batch_launch_unknown` after 900 s) when many launch at once.
