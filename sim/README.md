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
`PDK_ROOT` takes precedence over `pdks/`. The check follows the model links
from the resolved variant directory, so it judges the files ngspice reads.

Without the PDK the smoke tests are skipped and say why; the other tests need
neither PDK nor ngspice, and CI runs them.

## Controls

The smoke bench must fail on a section no library defines:

```sh
python3 -m harness.cli run smoke-devices --corners control_bad_section --no-write   # exit 1
```

The reset-path import must be the pinned SG13G2 netlist plus its two
capacitor lines (no simulator or PDK needed; CI runs it):

```sh
python3 reset-path/port.py check   # exit 1 on any other difference
```

## Experiments

| Directory | What it holds |
|---|---|
| `smoke-devices/` | One typical point of three PDK devices (`harness` experiment) |
| `reset-ref/` | Reset-reference candidates, DC and transients (issue #3) |
| `reset-path/` | The SG13G2 reset path with MoM capacitors: trips, dips, cold starts and the `nocap` control over MOS, resistor and `k_C` axes (issue #4) |

## Status of limits

`limits.json` and `por-supply/limits.json` are **proposed placeholders carried
from SG13G2**, not ratified values of this block (issue #1). The smoke record
applies only its own sanity bounds.

## Notes for later benches

- `pnpMPA` decks sometimes stop with "timestep too small". Report such a point
  as not scored, never as a pass.
- `run` and `selftest` refuse more than one point unless given `--local-grid`
  (for a machine with no fleet). Submit a grid with:

  ```sh
  python3 -m harness.cli klt-request smoke-devices --corners pvt -o /tmp/req
  klt sim /tmp/req/request.json --backend batch --wait-for-capacity 600 -o /tmp/req/out
  ```

  The report is `klt`'s own; it is not turned into a record here, and the
  runner reads its own PDK install, which the pin check does not cover.
