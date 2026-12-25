# Workflow: KiCad board + STEP enclosure

1. **Export the enclosure** from your MCAD tool as STEP (AP214 or AP242), in millimetres, with named parts, in the
   assembly's own frame. Include the board if you have placed it (KiCad's STEP export inside the assembly gives an exact
   registration); include screws and standoffs as separate parts if you want them checked.
2. **Inspect the board**: `bin/mcecad inspect board.kicad_pcb`. Check the outline (usable, cutouts), the mounting
   holes (and how they were recognised), and the model coverage: every `MISSING` part needs either a STEP model in its
   footprint, or a declaration in the project (`[components.REF]`: an envelope from the datasheet, a model file, or the
   part's solids from the enclosure assembly with `step = [...]`). Nothing missing is ever treated as empty space.
3. **Inspect the assembly**: `bin/mcecad step-info enclosure.step` lists every solid path for the selectors.
4. **Write the project** (`docs/PROJECT_FORMAT.md`; start from `examples/original_node/node.toml`): inputs, roles
   (modules, parts to ignore such as flexible cables), assembly states (lid off, liner out), requirements with their
   basis, tolerances, connectors (axis, profile, plug), mates for plug-in modules.
5. **Register**: `bin/mcecad register project.toml`. Expect `registered` with a residual near 0 when the board is in
   the assembly or the mounts are exact. `ambiguous` (a symmetric hole pattern) needs a datum: declared points, an
   explicit transform, or `choose = k` after looking at the alternatives. `mirrored` or `unit_mismatch` means the MCAD
   model was built from KiCad's y-down coordinates or in the wrong unit: fix the export.
6. **Check**: `bin/mcecad check project.toml --out r.json --html r.html --brief`. Read FAILs first (each says where, and all but
   a failed connector access say what to change), then INCONCLUSIVEs (each says what is missing: a model, a tolerance range, a datum).
7. **Pin and iterate**: `bin/mcecad pin project.toml` records the board's mechanical fingerprint; after a new board or
   enclosure revision, `revision` lists what moved, and the same project re-checks everything.
8. **Share**: `bin/mcecad interchange findings r.json --out findings.json` gives an ECAD tool the findings keyed to
   references; `bin/mcecad scene project.toml --out scene.json --glb scene.glb --result r.json` gives a viewer the
   geometry (display only).

KiCad is not needed for 1-7 (the 3D model library is, for library models). `bin/mcecad crosscheck board.kicad_pcb`
compares this package's model placement with `kicad-cli`'s own export when KiCad is installed.
