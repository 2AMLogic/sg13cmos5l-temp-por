# design

Schematics and netlists. Nothing is drawn in xschem yet: the PDK has no symbol
set for these blocks, so the circuits here are SPICE netlists.

The [chopping clock](clock_gen.spice) is a pinned SG13G2 netlist port. Its
[bench and import check](../sim/clock-gen/) document capacitor sizing and startup.
The [reset-reference campaign](../sim/reset-ref/) compares the two reference candidates.

| File | Content |
|---|---|
| `por_ref_pnp.spice`, `por_ref_mos.spice` | Reset-reference candidates (issue #3) |
| `por_ref_ready.spice` | Reference-ready qualifier for `por_ref_pnp.spice` (issue #25): a fragment in that reference's scope that adds `ready` and the gated, held reference `vrefq`. [DR-0003](../spec/decision-records/DR-0003-reference-ready-qualifier.md) |
| `por_reset.spice` | The SG13G2 reset path at `54c68c2` with `cap_cmomf` in place of its two MIM capacitors (issue #4) and its three divider lengths rescaled for the 0.558 V `pnpMPA` reference (issue #25); see `por_reset-note.md` |
| `upstream/por_reset-54c68c2.spice` | That SG13G2 netlist, byte for byte; `sim/reset-path/port.py check` holds the import to it |
| `ptat_ctat_core.spice` | The temperature core, ported from SG13G2 by pinned commit (issue #5); `ptat_ctat_core.port.json` lists every difference |
