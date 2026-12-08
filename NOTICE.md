# Third-party code in vendor/proteus_lib

Parts of this directory are vendored from **Xedygen/proteus-mcp**
(https://github.com/Xedygen/proteus-mcp), Copyright (c) 2026 Xedygen,
distributed under the **MIT License** (see LICENSE in that repository).

Vendored modules: `dsn.py`, `pdsprj.py`, `devices.py`, `route.py`,
`schematic.py`, `cdb.py` — the Proteus 8.6 ROOT.DSN/ROOT.CDB binary format
reader/writer and routing logic. Used unmodified via `cli.py`.

Key format facts proven on this install (Proteus 8.04–8.6, CrossOver/wine):

- parse→build is byte-exact for real user files.
- connectivity = component pointer slots → wire records (absolute file
  offsets, relocated by build()); geometric touching does NOT create nets
  (junctions are explicit objects).
- Size-preserving edits (rewriting wire coordinates, same point counts) load
  cleanly.
- Size-changing edits load cleanly IF AND ONLY IF every wire record has exactly
  two holders (components/terminals referencing it) and the object list is
  passed through `Sheet.reschedule()` before saving (wires placed after their
  second holder, in pointer order). **Single-holder stub wires crash ISIS on
  load** with a garbled "Device ... used but not in library" dialog — verified
  across placement and label variants.
- Automated load oracle: Proteus writes `<project>.<user>.crossover.workspace`
  only after a successful design load.
- Terminal devices `$TERDEFAULT/$TERGROUND/$TERPOWER/$TERBUS` are present in
  every design's embedded library section, so terminals can always be added.
