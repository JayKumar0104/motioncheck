# motioncheck-core 0.1.4 (experimental)

**Status: experimental, MIT license.** Nothing here is a hardware or manufacturing
approval.

motioncheck-core answers two narrow questions about a millimetre STEP assembly, with a proof or an explicit
"undecided":

- **motion.clearance**: is every named pair of rigid solids at least F mm apart at the CAD pose?
- **motion.move**: does one part, or one fixed rigid group, keep at least F mm from every listed obstacle along a
  prescribed **straight** translation?

plus **step inventory** (read only) and **motion.replay** (re-measure the recorded witnesses, re-derive every recorded
value, and optionally re-run the frozen problem). Everything else (rotation, sliding contact, seats, tolerance
stacks, comparisons between revisions, fasteners, DFMA) is refused. Commands: `version`, `selftest`, `inventory`,
`check`, `replay`, `convert`, `help`.

## Requirements

- macOS on Apple silicon (Darwin arm64) and a CPython **3.13** interpreter (tested: 3.13.9).
- Network access to `pypi.org` once, to install the hash-locked dependencies (`requirements-lock.txt`: build123d
  0.13.0, cadquery-ocp-novtk 8.0.1.1.0, numpy 2.5.5 and their locked dependencies, about 0.5 GB installed).
- Any other platform, interpreter, package version, second OCP provider or changed native library is refused with
  exit 5. Details and troubleshooting: `docs/INSTALL.md`.

## Quick Start (about 2 minutes after the download)

Run from the unpacked `motioncheck-core-0.1.4/` folder. The virtual environment lives **outside** this folder (the
tool verifies every file of its own folder against `MANIFEST.json` before each command, `help` included, and refuses
changed, missing and extra files with exit 5; the only exceptions are Finder's `.DS_Store` files, the `._*` files that macOS
writes on volumes without attributes, and Python bytecode caches `__pycache__/*.pyc`, which are never read. A folder without a valid `MANIFEST.json` is refused, unless
`MCCORE_CHECKER_ROOT` marks it as a development checkout, which then reports build `development`).

<!-- quickstart:begin -->
```sh
python3.13 -m venv "$HOME/mccore-venv"
"$HOME/mccore-venv/bin/python" -m pip install --require-hashes --only-binary=:all: --index-url https://pypi.org/simple -r requirements-lock.txt
export MCCORE_PYTHON="$HOME/mccore-venv/bin/python"
bin/mccore selftest
mkdir -p "$HOME/mccore-results"
bin/mccore check examples/quickstart/quickstart.core.toml --json "$HOME/mccore-results/quickstart.json"   # exit 1
bin/mccore replay "$HOME/mccore-results/quickstart.json" --recheck                                        # exit 0
```
<!-- quickstart:end -->

Expected: `selftest` prints the qualified runtime; `check` prints four checks and exits **1** (FAIL): `card_to_lid`
PASS, `card_to_rails` FAIL (0.1 mm against a 0.2 mm floor), `insert_card` FAIL with its **first event** (the card
first definitely below the FAIL line at the recorded station s = −5.166240759587182 mm, bracket [−5.1662411,
−5.1662407] mm rounded outward, 0.19399997 mm there; an established first entry: every station before its bracket is
excluded) and its **limiting case** (0.1 mm at s = −5.0 mm, between the rails) on
separate lines, and `lift_lid_clear` PASS. `replay --recheck` re-measures 5 witnesses,
re-runs the frozen problem and exits **0** (agree). mccore never overwrites a file: rerunning the same `--json`
destination exits 2; delete or rename the old result first.

## A designer's example: removable sensor cartridge

`examples/cartridge/` is an original keyed enclosure with a removable sensor cartridge in two revisions: revision A
fails (a static keep-out and an extraction that is clear at both ends but blocked in between), revision B fixes it with
one documented CAD edit and passes, and a separate borderline check stays UNDECIDED inside the protected band. Its
README shows the exact edit, the first collision and the limiting pair, an honest clearance budget and the rerun:

```sh
bin/mccore check examples/cartridge/cartridge_revA.core.toml --json "$HOME/mccore-results/revA.json"   # exit 1
bin/mccore check examples/cartridge/cartridge_revB.core.toml --json "$HOME/mccore-results/revB.json"   # exit 0
```

## How a decision is made

For a floor F, a band b ≥ 0.005 mm, the guard g = 0.001 mm and the validated numerical uncertainty u = 1e-5 mm:

- **PASS** only when a conservative lower bound L over every required pair, and over every interval of a stroke,
  satisfies L − u ≥ F + b + g (at F = 0.5: L ≥ 0.50601 mm; exactly 0.506 stays UNDECIDED).
- **FAIL** on positive-volume interference, containment, or a distance measured by the core at a pose of the check that is
  below F − b − g by more than its uncertainty (at F = 0.5: below 0.494 mm; exactly 0.494 is not a FAIL).
- **UNDECIDED** otherwise: inside the protected band, an unproven interval, incomplete evidence, or geometry outside
  the validated domain: |coordinates| ≤ 2000 mm for every solid at every pose of every stroke, no solid thinner than
  0.01 mm (min(box extent, 2·volume/area)), stroke ≤ 500 mm, floor ≤ 50 mm. Outside the domain no PASS is possible;
  a measured violation stays a FAIL. Coordinates are judged on boxes that hold the whole solid and end at least 1e-7 mm outside of
  it, so a solid that ends exactly at 2000 mm counts as outside (`docs/SCOPE.md`).
- The project result is FAIL if any check fails (an undecided or refused check never hides a failure), else
  UNDECIDED if any check is undecided, else PASS.

Every check reports its **proven lower bound** and what it rests on (an exact distance, a bounding-box separation, the
checker's certified bound over the stroke, or, where one of the two solids has a curved face or edge, a search of the core's own that
ends with a proof) separately from its **lowest measured distance** (an exact distance
measured by the core: at the CAD pose, or at both ends of the stroke, at the stations of the stroke nearest to the
checker's closest approaches, and wherever the core's own searches went; a sample, never a bound). Every station lies in
the declared stroke: the checker writes its stations with six decimals, so each one is measured again at a pose of the
stroke before it counts. The distance between two solids is 0 as soon as they share a point, also when one lies wholly
inside the other. Every number in the input is used exactly as written; a number with more digits than a
binary double holds (for example 0.99399000000000001) is refused (exit 2); the stroke span and every moved corner are
checked against the domain on the exact declared values, with one unit direction everywhere. **Interference** is a
common volume above 1e-9 mm³ witnessed by the core at an actual pose, never rounded away; a kernel volume of zero means
"no resolved interpenetration", never "no overlap". For a move the core probes every moving member against every
obstacle over the whole stroke (`mccore/motion.py`) and splits the stroke into intervals, each excluded with a stated
basis: certified distance tracing where the solids are apart (the distance is 1-Lipschitz in the stroke), and a
conservative swept solid where they touch or nearly touch (the region a moving solid covers over an interval bounds
every station's distance from below and its common volume from above; supported for moving solids with planar faces
and cylinders parallel to the motion; elsewhere the stretch stays unresolved). A step size is never a proof. The
result separates three events: the **distance-threshold event** (first station definitely below the FAIL line
floor − band − guard), the **contact event** (first station within the kernel's contact resolution, never a proven
touch) and the **volume event** (first resolved interpenetration). The **first event** is reported only when every
station before its bracket is excluded and the bracket is valid; otherwise the result gives the **earliest witnessed
event**, the earlier **unresolved intervals** (for example a sliding contact within resolution) and "first entry not
established; no completeness claim". A later demonstrated failure stands. The first event is separate from the
**limiting case** (the closest approach found). The kernel's resolution was measured on the pinned platform and is
stated in every result (`policy.resolution`): a distance reading at or below 2e-7 mm is within contact resolution (the
solids touch, overlap by an amount a distance cannot show, or are apart by at most 4e-7 mm); a zero common volume means
no common volume was resolved, never "no overlap", and a small positive volume is disclosed but bounds no depth
(overlaps measured 5e-7 mm deep or more always read a positive volume); a distance away from zero carries ±1e-8 mm. No
decision or printed digit goes beyond these. The probe has budgets (6000 distance, 600 common-volume and 600 swept-solid
evaluations); when one runs out, the result says so and the check cannot PASS; when the core's measurements contradict the checker's
record, nothing is decided from either (UNDECIDED). A STEP file is accepted only when the importer's parsed model assigns
millimetres to every representation context (comments and text cannot), and when nothing in it would be passed over: a file
with a body the importer does not read (a CSG or extruded solid, a broken one) or reads only as a mesh, with a part that is used
without a place or whose place cannot be read, with surface bodies beside the solids of a part, or with references to other files is refused
(exit 2) and says what is missing; a component without any geometry has to be listed in `[ignore]` with a reason, like a
surface body. The guard is a proposed operating restriction validated only inside the declared
domain (`tests/run_c4.py`, 114 controls); it is not a universal precision claim.

## Exit status

| exit | `check` | `replay` |
|---|---|---|
| 0 | PASS: every check proven | every witness agrees (with `--recheck`: the re-run agrees too) |
| 1 | FAIL: a violation demonstrated | a disagreement (a witness, a re-derived value, or the re-run) |
| 2 | input refused before evaluation | input refused (unreadable, malformed, other build or versions, changed files) |
| 3 | UNDECIDED: no violation, not everything proven | not replayable (a witness missing or impossible; a result decided only on bounding boxes has no witness to re-measure, and `--recheck` can confirm it; the re-run could not run) |
| 4 | internal error (never a verdict) | internal error |
| 5 | runtime refused (platform, packages, OCP provider, native libraries, manifest, preflight) | same |

A process that ends by a signal instead (134 or 139 in a shell, for example) was stopped from outside or by a crash of the
geometry kernel: no result is written, and that is never a verdict. Run it again.

Exit 2 also covers an unsafe `--json` destination for `check`, `replay` and `inventory`: an existing file, a
destination that is itself a link (its folder may be reached through one, such as `/tmp` on macOS), or a missing or
unwritable folder. It is refused before anything is evaluated and nothing is created. If the destination appears
while mccore runs, nothing is written and the printed report stays on screen; the exit is then 1 for a FAIL (or a
replay disagreement), which a later refusal never hides, and 2 otherwise, and a last line on stderr says so (the
report's own `overall:` line shows the result's exit, not this one). A STEP file that cannot be read (not STEP, empty,
or holding no shape) is refused input (2), never the FAIL code.

## What replay proves, and what it does not

`replay` re-measures exactly the witness set recorded at check time, re-measures the core's own exact static rows and
compares their distance, common volume, its basis and its location with the record, re-runs the core's move probes and
compares every probe value, and re-derives every public value of the result from the checker record embedded in it.
A result whose measured values are all the core's own needs no checker witness. That catches edited values, removed or
added witnesses, another build and changed inputs; a result with a repeated JSON key is refused (exit 2). The checker's own
record is part of the result (`checker`). Plain replay holds it to its form: it has to name the checks, solids, requirement and
stroke of this input wherever it speaks of them, each pair once, with every field in its place. And it holds it against itself: every bound of a
pair has to follow from the poses that the record lists for it, over the whole stroke, and its closest approach has to be the closest of them. It
does not measure those poses again, so a distance that nothing rests on, or a record that is rewritten in all the places that belong
together, is not seen; `docs/DATA_MODEL.md` section 3 lists what it does not judge. Replay is **not an independent proof**: it is the same kernel and build, so agreement shows
reproducibility, not validation (a wrong answer reproduces too). `replay --recheck` re-runs the exact frozen problem (the
recorded input file and STEP bytes, verified by SHA-256) on this build and runtime and compares the two results as wholes: every
public value **and the checker's whole record**, literally. Excepted are only what each run has of its own (times, date, nonce, the
temporary folder and the digests of what names it), each at its exact places and in its form; the table is in
`docs/DATA_MODEL.md` section 3. The report says apart how many values were compared for identity (names, texts, files,
hashes), how many as numbers, and which were excepted. Any difference exits 1, and a re-run that cannot
complete withholds the claim (exit 3). Rely on a result file as a whole only after `--recheck`, and keep its SHA-256
(`shasum -a 256 result.json`; `replay --json` writes it into its record, as `result.sha256`): a record that another run could have
written cannot be told from the one that was.

The pose that replay measures again is the translation in the record, which the checker rounds to 9 decimals. Replay says for
each one whether it is a pose of the declared stroke: inside, outside, or not to be distinguished at these decimals (0.9999999996 and
1.0 round to the same). Only `inside` is a claim. An agreeing distance does not make a pose one of the check; it says that the
measurement at that pose repeats.

## Input, output and architecture

- Input grammar (`motioncheck.core/1`, closed: unknown keys refused) and the result, replay and inventory records:
  `docs/DATA_MODEL.md`. `mccore convert PROJECT.toml` drafts an input from a MotionCheck checker project with every
  identity left `TODO` (the core refuses `TODO` until a person confirms it).
- How the pieces fit (launcher, manifest, runtime qualification, vendored checker, decision policy, replay):
  `docs/ARCHITECTURE.md`. Scope and limitations in one place: `docs/SCOPE.md`.
- STEP export checklist: millimetres, the assembly's own frame, every rigid part its own named solid, every fixed
  part that could be an obstacle included, identities confirmed against the drawing (`confirmed_by`, an attestation
  the tool cannot authenticate). See `docs/DATA_MODEL.md`.

## Development

```sh
sh tools/ci_local.sh "$MCCORE_PYTHON" "$HOME/mccore-results/ci"   # local CI-equivalent: build, manifest, tests, examples, C4, analytic
"$MCCORE_PYTHON" -B -m unittest discover -s tests          # refusals, exit codes, replay, regressions
python3 tests/run_examples.py "$HOME/mccore-results/ex"    # examples through bin/mccore against sealed answers
"$MCCORE_PYTHON" -B tests/run_c4.py "$HOME/mccore-results/c4"   # 114 numerical-consistency controls
"$MCCORE_PYTHON" -B tests/analytic17/run_analytic17.py "$HOME/mccore-results/a17"   # sealed scenes: strokes, lines, containment
```

The release folder is built reproducibly by `tools/build_release.py` (same build id and zip SHA-256 on rebuild). Changes:
`CHANGELOG.md`.

## Not claimed

Tolerance analysis; fit, contact, friction, force, stress, deformation or fatigue; any path other than the prescribed
straight translation; free-path planning or rotation; verified repair or comparison between revisions; hardware
suitability or manufacturing approval; universal numerical precision outside the declared domain.
