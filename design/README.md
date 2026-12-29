# design

Schematics and netlists.

The [chopping clock](clock_gen.spice) is a pinned SG13G2 netlist port. Its
[bench and import check](../sim/clock-gen/) document capacitor sizing and startup.
The [reset-reference campaign](../sim/reset-ref/) compares the two reference candidates.

`ptat_ctat_core.spice` is the temperature core, ported from SG13G2 by pinned
commit (issue #5); `ptat_ctat_core.port.json` lists every difference.
