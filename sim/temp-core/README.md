# temp-core

The temperature core (issue #5): `design/ptat_ctat_core.spice`, ported from
`2AMLogic/sg13g2-temp-por@54c68c2`. Results are in `records/`, graded against a
**proposed** target (spec T9).

## The port

`source/` is a verbatim copy of the SG13G2 netlist. Every difference in the port
is listed in `design/ptat_ctat_core.port.json`; `check_port.py` fails on any
other (also run by `sim/tests/test_temp_core.py` in CI). The only changes are the
four MIM capacitors, now MoM (`cap_cmomf`, Metal1 to Metal4) of the same nominal
capacitance. There is no xschem schematic here; the netlist is the design file.

Two things to know about `cap_cmomf` at the pinned PDK:

- Loaded after `cornerMOSlv.lib` or `cornerRES.lib`, its default `mmax` is lost
  (`Parameter mmax is out of bounds!`, then an OSDI setup error). The port writes
  `mmin=1 mmax=4` and the decks load `cornerCAP.lib` first.
- `mm_ok` is 0 by default on `sg13_lv` and `rppd`: a `*_mismatch` section alone
  draws nothing. The Monte Carlo decks set `mm_ok=1` on every instance, and the
  record's controls show the spread with mismatch on and off. That includes the
  bias diode `XBD` outside the DUT; the bias current source stays ideal.

## Run

```sh
scripts/setup-env.sh && source .cache/env.sh && cd sim
python3 temp-core/check_port.py
python3 temp-core/campaign.py submit corners controls $(printf 'mc_%s ' tt ss ff sf fs res_bcs res_wcs pnp_bcs pnp_wcs)
python3 temp-core/campaign.py retry      # corners and controls without a result, next solver setting
python3 temp-core/campaign.py retry mc   # the same for the Monte Carlo units
python3 temp-core/record.py
```

`campaign.py` composes one deck per unit (a transient from a discharged supply),
so this is not a `harness` `testbench/` experiment. `records/` and
`netlist-snapshots/` are append-only. `record.py` refuses a report whose decks are
not what the current circuit and bench generate.

## What the bench replaces

Clocks and bias current are ideal, so the result does not depend on issues #3 or
#6 and is not evidence for the macro. `por_vref`, which drives `nbias` in
SG13G2, uses `npn13G2` and does not port.

## Result

Against the proposed ±3 °C (T9) the ported core **misses**, at 125 °C and, in
`fs` at 1.08 V, also at −40 °C. See the summary at the top of the record.

**Do not rely on the Monte Carlo or `pnpMPA` limit sections of
`records/20261229-072232-567c13c.md`.** Its decks left the bias diode `XBD`
without mismatch, its worst-corner budget can drop a corner from every point,
and its mV limits are first-order. No corrected record exists yet: the rerun of
2026-12-29 was refused by the batch fleet for capacity.
