# reset-path

Reset-path campaign (issue #4): `design/por_reset.spice`, the SG13G2 reset path
at `54c68c2` with its two MIM capacitors replaced by `cap_cmomf`. Decision
context: `design/por_reset-note.md`. Nothing here is graded against a ratified
bound: every verdict is within, outside or unscored against a **proposed** row
of `spec/target-spec.md` (T3 to T8).

```sh
python3 reset-path/port.py check               # the import is the pin plus XCF, XC2 (CI runs it)
scripts/setup-env.sh && source .cache/env.sh && cd sim
python3 reset-path/run.py submit _build/campaign-N   # 132 units as 18 batch jobs on the fleet
python3 reset-path/run.py record _build/campaign-N RECORD_ID [--subset-reason TEXT]
```

`port.py` owns the import: the source pin, its SHA-256, the one change, and
the `k_C` scale on both capacitors. `run.py` is `sim/reset-path/run.py` of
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
