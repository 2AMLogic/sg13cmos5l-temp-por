# design

Schematics (xschem). Nothing is drawn yet: the PDK has no xschem symbol set
for these blocks, so the circuits here are SPICE netlists.

| File | Content |
|---|---|
| `por_ref_pnp.spice`, `por_ref_mos.spice` | Reset-reference candidates (issue #3) |
| `por_reset.spice` | The SG13G2 reset path at `54c68c2` with `cap_cmomf` in place of its two MIM capacitors (issue #4); see `por_reset-note.md` |
| `upstream/por_reset-54c68c2.spice` | That SG13G2 netlist, byte for byte; `sim/reset-path/port.py check` holds the import to it |
| `ptat_ctat_core.spice` | The temperature core, ported from SG13G2 by pinned commit (issue #5); `ptat_ctat_core.port.json` lists every difference |
