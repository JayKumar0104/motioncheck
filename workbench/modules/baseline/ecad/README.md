# motioncheck-ecad: does this KiCad board fit this enclosure?

`motioncheck-ecad` (command `mcecad`) checks a KiCad PCB against a STEP enclosure assembly before boards are ordered or
enclosures are made. It reads the board file without KiCad, registers the board in the enclosure's frame, and reports
board-to-enclosure interference, perimeter gaps, mounting-hole and standoff fit, support, component height under the
lid, underside clearance, connector access through openings, plug insertion with supplied plug geometry, screw-head
and driver access, installation and extraction along a declared path, keepouts, module mates (a module on its header,
a Pico on its sockets) and whether the enclosure model's copy of the board is still this revision.

It follows MotionCheck's rules: **PASS only with proof, FAIL only with a demonstrated violation, INCONCLUSIVE for
everything unproven**, and setup or internal errors never count as success. A conservative envelope that collides is
not a demonstrated collision; a part without a model is never empty space.

Version 1.0.0 (2026-12-19), with changes of December 23: distances of curved parts are held against a proof (`docs/VERDICTS.md`), which needs
the Workbench's `app/` folder where it lies in this repository and in the package. Python package `mcecad/`, command `bin/mcecad`.

## Run

`bin/mcecad` uses an existing Python with OCP (OpenCASCADE) and numpy; tested with CPython 3.13 and cadquery-ocp 8.0.1 on Apple silicon alone: `MCECAD_PYTHON`,
else `MOTIONCHECK_PYTHON`, else the one that the Workbench's installer remembered. No environment is created.
Optional: KiCad 10 (`kicad-cli` for `crosscheck`, the 3D model library for model files), `trimesh` (GLB), PyYAML
(reading Circuitique YAML).

```sh
bin/mcecad inspect board.kicad_pcb                       # outline, holes, footprints, model coverage, compatibility
bin/mcecad step-info enclosure.step                      # solids, names, declared units
bin/mcecad register project.toml                         # registration only: transform, residuals, alternatives
bin/mcecad check project.toml --out r.json --html r.html --brief
bin/mcecad scene project.toml --out scene.json --glb scene.glb --result r.json     # display geometry for a viewer
bin/mcecad pin project.toml                              # record this revision; later runs report what changed
bin/mcecad crosscheck board.kicad_pcb                    # model placement against kicad-cli's own STEP export
bin/mcecad interchange export board.kicad_pcb --out x.json [--requirements circuitique/requirements.yaml]
bin/mcecad interchange findings r.json --out findings.json
bin/mcecad compat --markdown
```

Exit codes: 0 PASS, 1 FAIL, 2 usage or unreadable input, 3 INCONCLUSIVE or setup error, 4 internal error.

A project file (`docs/PROJECT_FORMAT.md`) names the board and the STEP files, how to register, the requirements
(every one with its basis), the tolerances, declared geometry for parts the board file has no model for, assembly
states (lid off, liner out) and connectors with their plugs.

## What it reads

KiCad 6 to 10 boards (10 with real files, 6 to 9 with hand-written ones only: `docs/COMPATIBILITY.md`): outline with exact arcs, cutouts and footprint Edge.Cuts; thickness
(general, stackup); holes (round and slotted, plated and not, classified mounting / tooling / locating / component
with the rule that classified them); footprints with position, rotation, side and attributes; references; courtyards;
keepout zones; 3D model references with offset, rotation and scale, resolved through KiCad's path variables. The board
frame is KiCad's STEP export frame; model placement equals `kicad-cli`'s export to 0.000 mm in X/Y on 66 parts,
including bottom-side and rotated models. Missing models are listed with their reason and never treated as empty.

## Registration

Board solid in the assembly (holes and outline), mounting holes against enclosure mount axes (support height proved
with the exact board solid), declared point pairs, explicit transforms (always cross-checked). Ambiguous fits
(symmetric hole patterns), mirrored boards, unit errors (25.4, 10, 1000, 2.54) and declared transforms that disagree
with the evidence are detected and block the checks. Residuals, alternatives and the evidence are in every result.

## Results and viewers

`r.json` (`docs/RESULT_FORMAT.md`) has one finding per subject with verdict, reason codes, requirement and basis,
measured values, tolerance analysis (Lipschitz bound, exact witness, Lipschitz cells), evidence class, the four
information classes (measured, declared, inferred, missing), assembly and board coordinates, what to change, and viewer
hints (`component:J1`, `solid:<path>`, segments). `scene.json` / `.glb` carry display meshes with the same identities.

## Example

| Example | Result |
|---|---|
| `examples/original_node` - an original field sensor node: KiCad 10 board written by pcbnew, build123d enclosure in a turned frame | rev A FAILs its USB opening within the declared tolerances (0.2916 mm nominal, 0.1217 mm worst, against 0.25); enclosure rev B passes all 13 checks. Hand values reproduced (`EXPECTED.md`) |

## Circuitique

`docs/INTEROP.md`: a versioned interchange document (`mcecad.ecad_interchange`, schema 1) with the design identity,
components with inferred mechanical roles, mechanical requirements and findings keyed to references. Neither tool
imports the other; the interchange code needs no OpenCASCADE and runs in Circuitique's own Python.

## Tests

`bin/py -m unittest discover -s tests -t .` (about 25 s; the tests that need KiCad's 3D model library skip when it is absent).

## Layout

```
mcecad/kicad/        sexpr (vendored from Circuitique, hash-checked), board (extraction), models3d (paths), compat,
                     kicad_cli (optional, temporary copies only)
mcecad/geom2d.py     exact 2D primitives          mcecad/occ.py         OpenCASCADE helpers, STEP reading
mcecad/geometry.py   board solid, component evidence classes
mcecad/registration.py, assembly.py (roles, selectors), run.py, cli.py, report.py (HTML), scene.py, crosscheck.py
mcecad/checks/       base (verdict policy, tolerance cells), static, mounting, motion (connectors, plugs, install),
                     sweep (certified straight-line sweeps), consistency (MCAD board, revision, mates)
mcecad/interop/      interchange, circuitique (optional reader), schema/
docs/                WORKFLOW, VERDICTS, CHECKS, PROJECT_FORMAT, RESULT_FORMAT, COMPATIBILITY, INTEROP
examples/            original_node
qualification/       fixtures/D05_missing_model: a board whose 3D model is missing (used by the Workbench's tests)
tests/               regression suite and fixtures (KiCad 6-9 syntax, KiCad-written boards, kicad-cli references)
tools/kicad_boardgen.py   fixture boards written by KiCad's own pcbnew
```

## Limits

Rigid parts and straight-line motions only; no rotation tolerances; flexible cables are not obstacles (declare them
`ignore`); no electrical mating, thread, torque or retention claims; embedded KiCad models are reported, not extracted;
VRML-only models are missing evidence; one board per run.
