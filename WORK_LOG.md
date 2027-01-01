# Work Log

Chronological record of completed work in this repository, maintained by the Guide role.

Entries are grouped by date, newest first. Each entry references the merged PR or closed issue.

<!-- Maintained automatically by the Guide triage agent. Manual edits are fine but may be overwritten. -->

## Archives

## Entries

### 2026-12-31

- **Issue #20** (closed): Read reset-path model wiring from the committed PDK manifest
- **PR #23**: sim: read reset-path model wiring from the committed PDK manifest
- **PR #21**: sim: port the 9 um phase-counter clock fix; 189/189 matrix points pass

### 2026-12-30

- **Issue #14** (closed): Share KLT deck submission plumbing between simulation campaigns
- **PR #19**: sim: share KLT deck submission between reset-ref and temp-core campaigns

### 2026-12-29

- **PR #17**: sim: clock corner matrix, ff 125 C phase failure and 100 ms ramp variants
- **Issue #4** (closed): Port the reset path from SG13G2 with capacitors that exist here
- **PR #10**: Port the reset path from SG13G2 with MoM capacitors and record the campaign (#4)
- **PR #12**: Port the on-die chopping clock to SG13CMOS5L and record partial corner and startup evidence (#6)
- **Issue #5** (closed): Port the temperature core from SG13G2 and measure its error after one trim
- **PR #11**: sim: port the temperature core from SG13G2 and measure its error after one trim
- **Issue #3** (closed): Find a reset reference that works at 0.92 V and −40 °C without an NPN
- **PR #9**: Reset reference without an NPN: pnpMPA candidate, evidence and DR-0002

### 2026-12-28

- **Issue #2** (closed): Connect the simulation harness to the open PDK and record one smoke run
- **PR #8**: Connect the sim harness to the pinned SG13CMOS5L PDK and record a smoke run
- **PR #7**: spec: publish proposed SG13CMOS5L target specification (DR-0001)
