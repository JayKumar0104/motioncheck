# Designer example: inspect a FAIL, change the CAD, check it again

> **Preview note.** MotionCheck does not verify repairs. A comparison shows what was recorded before and after, and what is not established. Engineering decisions need the checks rerun and reviewed.

```sh
examples/designer/run.sh [OUT_DIR]     # about 20 s; writes only to OUT_DIR (default: a new temp folder)
```

It runs the walkthrough below with existing commands only, then compares every outcome with `expected.json` and
prints `designer example: as expected` (exit 0). Every dimension, stroke and floor here is a **declared test value**,
not a product requirement.

## The design

`designer_revA.step` (made by `make_designer.py`) has three solids:
- `housing`: a floor, two side walls, and a bridge at Z 26..28 with a 24 x 10 mm opening;
- `cable_clip`: on the +Y edge of the opening, sticking 1.5 mm into it;
- `module`: 22 x 8 x 10 mm, drawn at its installed pose in the bay, 1 mm above the floor.

The project (`designer.toml`) asks one question. Can the module be lowered straight down through the opening into
its bay, staying at least 0.3 mm from everything? The module starts 27 mm above its drawn pose and travels 27 mm
along −Z.

Both ends of that stroke are clear: at the start the module is 2 mm above the bridge, and at the end it is 13 mm
below it. An interference check of the drawn assembly finds nothing. The clip is only in the way in the middle of the
stroke.

## Walkthrough

**1. Check the export.** `motioncheck doctor designer_revA.step` reports `READY to check`: units, named solids and
selectors are usable. `motioncheck project pin designer.toml`, run once, records each part's identity. A later export
that renames or reorders a part is then flagged instead of silently re-matched.

**2. Check revision A.**
```sh
motioncheck project check designer.toml --out revA.json --brief      # exit 1: FAIL
```
```
procedure fit_module: FAIL
  first blocked: lower_module (move, state assembled), pair @1:module / @1:cable_clip,
  first violation at s = -25.2949 mm, worst margin of this pair -0.8000 mm
```
Read it as: the move is blocked by `cable_clip`. The first position below the floor is s = −25.295 mm, measured from
the drawn pose (1.705 mm into the stroke). At its worst, the pair misses the requirement by 0.8 mm.

**3. Read the result.** In `revA.json`, `procedures[0].operations[0].requirement.result.summary` holds the same story
in lines:
- the first clearance violation, 1.705 mm into the stroke;
- first contact, 2.000 mm into the stroke;
- overlap volume up to 6.00 mm³, from 2.0 to 14.0 mm into the stroke;
- the change: `move that cable_clip face by at least 0.800 mm toward +Y (0.500 mm overlap + 0.3 mm requirement)`; that reaches the
  minimum. For a PASS the face has to give way by at least 0.837 mm, because every position of the way has to be proven;
- where to look: `section cable_clip near assembly XYZ (-3.00, 3.50, 28.00) mm`.

The change line calls the moving part "the plug". The wording is carried over from USB mode; here it means the
module.

**4. Open the page.** `motioncheck report revA.json --out revA.html` writes one offline page. Its "Three quantities,
kept apart" section shows:
- the **first failure**: stroke 1.705 mm, pair module / cable_clip;
- the **worst observed margin**: −0.800 mm at stroke 2.000 mm;
- the **proved bound**: none. A FAIL rests on its witness poses, not on a bound.

Below that are the limiting item with its XYZ and section plane, and the **candidate correction**. A correction is a
candidate until a rerun verifies it.

**5. Replay the witnesses.** `motioncheck replay revA.json` re-measures every witness pose from the STEP file with
OCCT directly: 3 of 3 agree. Use `--witness fit_module/lower_module/first_violation` to replay one. The FAIL rests on
these poses, not on an interpolation.

**6. Fix the CAD.** In revision B (`designer_revB.step`), the clip is trimmed back 1.0 mm, more than the 0.837 mm that a
PASS takes. It now sticks 0.5 mm into the opening and stays 0.5 mm from the module. Export it as a new
file. The project file does not change.

**7. Check revision B against A.**
```sh
motioncheck project check designer.toml --input a=designer_revB.step --baseline revA.json --out revB.json --brief  # exit 0
```
- `procedure fit_module: PASS`.
- `part cable_clip: matched, identity changed ... changed shape`: the pin noticed the edit. It is the change you made,
  and the requirement is evaluated on the new shape.
- `against baseline: 0 new failure(s), 1 FAIL before and PASS after, ...`, and what is not established.

**8. Compare.** `motioncheck compare revA.json revB.json --html A_to_B.html` prints
`0 new failure(s), 1 FAIL before and PASS after, 0 reduced margin(s); overall FAIL -> PASS`. It counts the check because both results are of one
project file and of one requirement. The parts are pinned here, so that they are the same is recorded, too. It still says what is **not** established: that the PASS
has a proof (that is in `revB.json`, not in the comparison), and that a change of the design is the reason. No repair is verified.

## What the numbers prove

| number | what it is |
|---|---|
| s = −25.295 mm (1.705 mm into the stroke) | the first verified violation. The module is 0.2949 mm from the clip, below 0.3 mm minus the 0.005 mm band; the boundary is bracketed to 0.002 mm. Derived from the geometry: the clip top is at Z 28, so the gap is −25 − s |
| distance 0 and up to 6 mm³ overlap | the module runs into the clip from 2.0 to 14.0 mm into the stroke. The volumes are sampled at evaluated poses, not a depth |
| margin −0.8 mm | 0.5 mm of overlap plus the 0.3 mm floor: how far the clip face has to move to reach the minimum (0.837 mm for a PASS, step 3) |
| module / housing 1.0 mm (PASS) | the opening edges stay 1 mm from the module; only the clip blocks |
| revision B: lowest 0.5 mm, margin +0.2 mm | the trimmed clip face is 0.5 mm from the module |
| revision B: proved ≥ 0.375 mm (margin ≥ +0.075 mm) | a lower bound certified for **every** position of the 27 mm stroke, not just the evaluated ones. PASS needs it to be at least 0.3 + 0.005 mm |

## What each verdict means

- **PASS** (exit 0): the floor is proved over the whole declared stroke. It is never obtained by sampling or by
  widening the floor.
- **FAIL** (exit 1): at least one witness pose violates the floor. `replay` re-measures it from the STEP file.
- **INCONCLUSIVE** (exit 3): neither could be established, for example a stretch that could not be proved, or a
  distance within the 0.005 mm band of the floor. The result names the stretch and a next step. It is never a PASS.

## What this example does not tell you

- **Declared values.** The 0.3 mm floor, the 27 mm stroke and the drawn pose (1 mm above the floor) are declared
  test values. Nothing here says how the module is held or seated.
- **Motion.** Rigid, straight-line motion only: no rotation, tilt, flex of the clip, force or friction.
- **Tolerances.** None are declared, so the verdicts are for the nominal geometry (`tolerance none applied`).
- **The clip's function.** Whether the trimmed clip still holds its cable is outside the check.

`docs/CAPABILITIES.md` lists what each check covers.

## By hand

Work in a copy, so the pin's lock file stays out of the repository:

```sh
cp -R examples/designer /tmp/designer && cd /tmp/designer
MC=/path/to/app/bin/motioncheck     # wherever this folder is
$MC doctor designer_revA.step
$MC project pin designer.toml
$MC project check designer.toml --out revA.json --brief
$MC report revA.json --out revA.html
$MC replay revA.json
$MC project check designer.toml --input a=designer_revB.step --baseline revA.json --out revB.json --brief
$MC compare revA.json revB.json --html A_to_B.html
```

## Files

| file | role |
|---|---|
| `make_designer.py` | generator for both STEP files (`bin/py examples/designer/make_designer.py --out DIR`; it never overwrites) |
| `designer_revA.step`, `designer_revB.step` | the two revisions. Their sha256 are in `MANIFEST.sha256` and `expected.json`, and `run.sh` checks them first |
| `designer.toml` | the project: one procedure, one `move` operation |
| `expected.json` | outcomes derived from the geometry before any run, with the derivation in `basis` |
| `check_expected.py` | compares a run with `expected.json` (`bin/py check_expected.py OUT_DIR`) |
| `run.sh` | the whole walkthrough, non-interactive |
