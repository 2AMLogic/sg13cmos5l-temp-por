# sim

Testbenches and PVT corner results (ngspice). `harness/` is the runner (see
`harness/README.md`); each other directory with a `testbench/` is an experiment.

## Set up and run

```sh
scripts/setup-env.sh          # PDK, ngspice, OSDI models into this checkout
source .cache/env.sh
cd sim
python3 -m harness.cli run smoke-devices --no-write
cd .. && python3 -m unittest discover -s sim/tests
```

`setup-env.sh` takes `ihp-sg13g2/` and `ihp-sg13cmos5l/` from the one commit
`pdk.json` pins. It builds the pinned ngspice only when PATH has none at or
above 44. A PDK install whose two trees are not both at the pin (such as a
shared store with SG13G2 0.3.0) is refused by the toolchain check. An exported
`PDK_ROOT` takes precedence over `pdks/`.

Without the PDK the smoke tests are skipped and say why; the other tests need
neither PDK nor ngspice, and CI runs them.

## Controls

The smoke bench must fail on a section no library defines:

```sh
python3 -m harness.cli run smoke-devices --corners control_bad_section --no-write   # exit 1
```

## Status of limits

`limits.json` and `por-supply/limits.json` are **proposed placeholders carried
from SG13G2**, not ratified values of this block (issue #1). The smoke record
applies only its own sanity bounds.

## Notes for later benches

- `pnpMPA` decks sometimes stop with "timestep too small". Report such a point
  as not scored, never as a pass.
- Run corner grids through `klt sim`, not as many local ngspice jobs.
