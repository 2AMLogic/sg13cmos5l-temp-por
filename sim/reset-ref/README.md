# reset-ref

Reset-reference campaign (issue #3): candidates `design/por_ref_pnp.spice` (A)
and `design/por_ref_mos.spice` (B). Decision:
[DR-0002](../../spec/decision-records/DR-0002-reset-reference.md).

```sh
scripts/setup-env.sh && source .cache/env.sh && cd sim
python3 reset-ref/campaign.py submit   # 528 decks as one klt batch job
python3 reset-ref/campaign.py record   # grade it into records/
```

`campaign.py` owns corners, supplies and measurements; `record.py` grades.
`records/` and `netlist-snapshots/` are append-only. It composes its own decks
(one transient per ramp or dip), so it is not a `harness` `testbench/`
experiment. Each deck sets `num_threads=1`; without it ngspice can be about
100 times slower on a loaded host.
