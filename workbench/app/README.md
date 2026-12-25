# motioncheck: the checker behind the Workbench

`motioncheck` checks clearances and prescribed motions in a STEP assembly and answers PASS, FAIL or INCONCLUSIVE. The Workbench runs it and
shows its results; it can also be used directly from Terminal. Version 0.7.0rc1, experimental.

- [docs/WORKBENCH.md](docs/WORKBENCH.md): the application, screen by screen.
- [docs/INSTALL.md](docs/INSTALL.md): installation and the first check.
- [docs/CAPABILITIES.md](docs/CAPABILITIES.md): what each verdict covers, and what is never covered.
- [docs/EXPORT_INSTRUCTIONS.md](docs/EXPORT_INSTRUCTIONS.md): exporting STEP files from Fusion and Onshape.
- [docs/HOST_CHECK.md](docs/HOST_CHECK.md): does the whole job path work on this Mac?

## The Workbench at a glance

The start screen, a finding with its dimension on the model, the check form, the comparison and the report are shown step by step, on
synthetic examples, in the repository's `docs/WALKTHROUGH.md`. The guide to every part of the window is [docs/WORKBENCH.md](docs/WORKBENCH.md).

## Projects

A project is one TOML file, every length in mm. It names the inputs (STEP files, by role), the parts (aliases for solids or groups of
solids), every requirement (`clearance`, `insertion`, `usb_mating`, `pcb_mounting`), procedures with states and operations (`move`,
`tool_approach`, `lift_off`, `slide`, `swing`), and the tolerances that apply. The Workbench writes such files; they run unchanged here:

```sh
MC=/path/to/app/bin/motioncheck
$MC project check bracket.toml --out revA.json --brief                                   # every requirement
$MC project pin   bracket.toml                                                           # once: record each part's identity
$MC project check bracket.toml --input enclosure=revB.step --baseline revA.json --out revB.json --brief
$MC compare revA.json revB.json --html A_to_B.html                                       # new failures, resolved ones, reduced margins
$MC report revB.json --out revB.html                                                     # one offline page
$MC replay revB.json                                                                     # measure every recorded witness again
```

- **Part identities.** `pin` records each part's volume, box and centroid in `NAME.lock.json`. A renamed part, a duplicated name, a selector
  that now names another occurrence, or another number of parts is INCONCLUSIVE in a later export, never matched again in silence.
- **Tolerances.** `placement` (a part anywhere in a box), `profile` (every surface within +/-t), `position` (an axis within a zone),
  `diameter`, and rotations about a declared datum. Every tolerance takes any value of its range independently: a worst-case stack, no
  statistics. The *worst checked scenario* is a real combination of values with its margin; the *proved bound* holds for every combination.
- `examples/` holds synthetic projects with known answers; each has a `run.sh` or `run_demo.sh`.

## A single rule without a project

`motioncheck check RULE.toml` moves one part in a straight line and compares its clearance with a minimum. `motioncheck init` drafts such
a rule from two STEP files, the enclosure and the plug or boot, both exported in the same frame:

```sh
$MC doctor enclosure.step usb_plug.step                    # units, bodies that are no solids, names, a shared frame
$MC parts  enclosure.step usb_plug.step --filter usb       # one selector per solid, to copy
$MC init --usb enclosure.step usb_plug.step --floor 0.25 --basis "why this value" --out usb.toml
$MC check usb.toml --out rev_a.json --brief
$MC report rev_a.json --out rev_a.html
```

- **USB mode** (`--usb`, a `[usb]` table in the rule): the plug's shell enters the receptacle's cavity. Contact with the receptacle is
  allowed, interference never is, and every other part keeps the minimum. The approach has to be along X, Y or Z.
- **General mode** (without `--usb`): any straight stroke, with an optional end stop that the moving part seats against
  (`[[allowed_contact]]`, `scope = "end_of_travel"`). A shell that enters a cavity cannot be certified in this mode.
- `init` never invents the minimum clearance, never guesses an ambiguous stop, and refuses instead. Read what it writes.

```toml
[check]
name = "dial push"
assembly = "assembly.step"         # or a list of STEP files, merged into one scene; relative to this file
[motion]
moving = ["knob"]                  # exactly one part or assembly node, copied from `parts`
direction = [0, 0, -1]
travel = 0.8                       # mm; optional start = offset of the first pose from the drawn pose
[clearance]
min = 0.25                         # mm
obstacles = ["lid", "M7"]          # or ["*"]; exclude = [...] for parts that move along
```

Selectors: `@N:` restricts to input file N; then an exact path, an exact name, or a pattern with `*`.

## PCB mounting

`motioncheck holes` pairs each mounting hole of a board with its boss, standoff or screw, from cylinders and not from names, and reports the
axis offset, the radial clearance for the stated screw and the seating gap.

```sh
$MC holes init enclosure.step --out mounts.toml            # board, holes, mating parts and screw; limits are labelled example values
$MC holes check mounts.toml --brief --out mounts.json
$MC holes report mounts.json --out mounts.html
```

A hole without a partner, with two partners, or of an unsupported shape such as a slot is INCONCLUSIVE.

## Reading a result

| verdict | exit | meaning |
|---|---|---|
| PASS | 0 | every judged pair is proven to keep at least minimum + band over the whole motion, and a declared stop is seated without overlap |
| FAIL | 1 | there is a witness: a pose below minimum - band, or an overlap |
| INCONCLUSIVE | 3 | no witness, but something is unproven or not supported; each reason has a code, the stretch and a next step. So is every check that rests on a curved part and found no violation (`not_proven`): there the kernel's answer is no proof, and parts that collide can look clear (below) |
| - | 2 | the command line was misused |
| - | 4 | an internal error: no verdict, no result file |

`travel` counts from the drawn pose, `stroke` from the start of the motion. A clearance is measured at a pose; only what is printed as
"proven >=" holds between poses. This program alone can't prove a check with a curved part. (A progress line may still claim it, a known error; `--brief` leaves those lines out.) For such a check the output begins with NOT PROVEN, names the curved parts, and says "not proven" in
the place of their bounds. Every number behind "proven >=" is rounded down, after what rounding may have added was taken off: on the terminal, on every
page and in the texts of the result file. The numbers in the fields of that file (`margin_proved_mm`) are the checker's own, rounded to nearest. The verdict of such a check is INCONCLUSIVE in the
result file, too, and so is that of the project. What the checker itself said stands beside it: `checker_verdict` ("PASS"), `checker_margin_proved_mm` and the like. The field `not_proven` has a sentence `why` and
the list `checks`, each with `id`, `verdict`, `checker_verdict` and the curved `parts`; it is absent when everything is proven. A result that is read from a file (`report`, `compare`, `pair`, `--baseline`) is stated in
the same way, one of the Workbench, whose second run is not at hand here, included. The file itself is not changed. A comparison takes the field over
from both results (`before`, `after`), and ends with 3 when nothing failed newly and the newer result has something that is not proven. A hole pattern is told from the
axes and radii of its cylinders and is not concerned. `replay` ends with 0 when every witness measures the same again; that is no verdict, and it repeats
the note. A FAIL names what to change: which face, along which axis, by how much; only a failed lift-off, slide or hinge names the place and gives no advice. For a gap at rest and
for a straight motion the printed amount is the one that a PASS takes, not the minimum alone (where a part passes another at an angle it can be too small, a known error): it contains the band, and what the proof between two measured
positions takes off, which depends on how far two parts slide past each other (`motioncheck/enough.py`). Where two parts overlap it holds
for a flat face at right angles, and says so. It is always for the one face that is named: a result knows the closest place of two parts and no second one.
In a slot the other side can be just as close (the card in `examples/quickstart`), so every such sentence says "if no other face ... is too close". In the result file `correction` keeps the checker's own amount, which reaches the minimum.
Nothing of it is tested until the check runs again.

## How it decides

- A part that moves by 1 mm changes a distance by at most 1 mm. Two measured poses therefore bound everything between them; the search refines
  only where that bound does not decide, brackets every violation to 0.002 mm, and reports what is left as unproven.
- A declared stop is certified by a plane between the two parts, not by sampling: touching and overlapping cannot be told apart by a distance.
- Distances come from the geometry kernel: closed forms between flat faces and straight edges, a search for everything else. That search
  can miss the closest place, by millimetres at cones, rings and free-form faces, and the kernel's box around a tilted ring can be too small, so
  that a pair is passed over that touches. The Workbench runs every check a second time with a proof (docs/CAPABILITIES.md, "What a verdict
  rests on"). **A run from this command line has no such second run**: for parts with curved faces use the Workbench or motioncheck-core.
- No repair is verified. `compare` sets two recorded verdicts side by side, check by check, and says of every PASS that failed before what is **not**
  established: that both results are of one project, that the requirement is the same, that the parts are the same in both files (when they were not
  pinned), that the PASS has a proof, and that a change of the design is the reason. FAIL and PASS of two project files, or of two requirements,
  count nothing as resolved. The file of a comparison holds no credit: `transition` in the place of the earlier `fix`, and `verified_fixes` is 0.
- The band (0.005 mm unless declared) is a setting, not an estimate of the error of a file.

## Limits

- Motions are prescribed: straight translation, guided sliding, rotation about one fixed axis. No path is searched, nothing bends, nothing
  is pushed, and nothing is said about forces, friction or strength.
- Tolerances are worst-case ranges. Rotations of a USB plug or receptacle, of both parts of a moving pair, or of a board or its mounts are
  INCONCLUSIVE, and so is a size tolerance on a connector's own mating faces. Proofs over wide ranges can run out of cells and end
  INCONCLUSIVE.
- Names with `#`, `/`, `[` or `]` can collide or fail as selectors.
- A model is not the part: cable dimensions, print accuracy and flexing need a physical check.

## Layout and tests

```
bin/           launchers: motioncheck, motioncheck-app (the Workbench), py (the same Python for scripts)
motioncheck/   the checker
workbench/     the application: server/ (Python standard library), web/ (sources and built client), examples/ (recorded results), tests/
examples/      synthetic projects with expected answers
tests/         the checker's tests (`bin/py -m unittest tests.test_project`, for example)
tools/         host_check.py
```

Comments in the sources and some messages of the checker cite `phaseN/SPEC.md`, `P10-E1`, lanes and gates. They are labels of the
development record, which is not part of this distribution; nothing needs them. (The checker's files are pinned and were not edited for it.)
