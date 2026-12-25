# Sensor-cartridge example: find the obstruction, make one CAD edit, rerun, and see an honest borderline

```sh
examples/cartridge/run.sh [OUT_DIR]     # about 20 s; writes only to OUT_DIR (default: a new temp folder)
```

It runs the walkthrough below with existing commands only, then compares every outcome with `expected.json` and prints
`cartridge example: as expected` (exit 0). Every dimension, stroke and floor here is a **declared test value**, not a
product requirement. The same assembly is the motioncheck-core example `examples/cartridge` (generator
`make_cartridge.py` there; the STEP files here are byte-identical copies, SHA-256 in `MANIFEST.sha256`).

## The design

A removable sensor cartridge (sled, sensor, window, connector, shield can: the group `cartridge`) sits in a keyed
bay (`housing`) under a `bezel` with a sensor aperture. A `latch_boss` hangs from the bezel over the cartridge's
right-hand lane. The cartridge rides on an off-centre `key_rail` that runs in a keyway under the sled.

`cartridge.toml` asks two questions:
- **keepout**: at the installed pose, does the sensor window keep 0.5 mm from the bezel? (It is 1.00 mm below it.)
- **extract**: pulled straight out 50 mm along +X, does the cartridge keep 0.3 mm from everything? The key rail is
  excluded (`exclude = ["key_rail"]`): the cartridge rests on it by design, and sliding contact is not a clearance.

`cartridge_borderline.toml` asks a third, kept separate so that revision B's headline stays a clear PASS:
- **rear_gap**: does the cartridge stop 0.5 mm short of the rear wall? (It is drawn 0.503 mm away.)

## Walkthrough

**1. Check the export.** `motioncheck doctor cartridge_revA.step` reports `READY to check`. `motioncheck project pin
cartridge.toml` records each part's identity, so a later export that renames or reorders a part is flagged.

**2. Check revision A** (`project check cartridge.toml --out revA.json --brief`, exit 1):
```
procedure service: FAIL
  first blocked: extract (move, state assembled), pair @1:connector / @1:latch_boss, first violation at s = 1.78375 mm, worst margin of this pair -0.1000 mm
```
Two different things happen on this stroke, and the result keeps them apart:
- the **first violation** is the connector passing 0.20 mm under the boss tip, from s = 1.783 mm (nothing touches);
- the **limiting case** (closest approach, `revA.json` `...result.closest_approach`) is the taller shield can running
  into the boss head-on at s = 10.0 mm: distance 0, overlap until s = 18 mm.
Both ends of the stroke are clear. The boss is the common cause.

**3. Replay** (`replay revA.json`): 5 of 5 witness poses re-measured from the STEP file agree.

**4. Make one CAD edit and rerun.** Revision B (`cartridge_revB.step`): `latch_boss` height 3.20 -> 2.40 mm, nothing
else. `project check cartridge.toml --input a=cartridge_revB.step --out revB.json --brief` (exit 0):
`part latch_boss: matched, identity changed ... extents changed by (+0.000, +0.000, -0.800) mm` (the pin noticed the
edit you made) and `procedure service: PASS`. The shield can now passes 0.50 mm under the boss; every position of the
stroke is proved at least 0.402 mm from it (the floor plus band is 0.305 mm). Replay: 2 of 2 agree.

No comparison is run between A and B: verified-fix claims are switched off in this preview. Revision B is judged on
its own result.

**5. The borderline** (`project check cartridge_borderline.toml`, exit 3): `rear_gap ... INCONCLUSIVE ...
near_threshold: clearance 0.5030 mm is inside the +/-0.005 mm band around 0.5 mm`. Decide in CAD whether to open the
gap; lowering the requirement only to get a PASS hides the question.

## What the numbers prove, and what they do not

- A PASS is proved over the whole declared stroke on the **nominal** geometry. Tolerances (boss height, can height,
  bezel seat), how the cartridge sits on its rail, deflection, other paths and parts missing from the export are not
  checked. A worst-case tolerance stack can easily consume half of the 0.50 mm gap; do that stack separately. The core
  example's README (`examples/cartridge/README.md` in motioncheck-core) has the full clearance budget.
- This copy runs the Workbench checker, whose words follow its own rule (PASS needs the bound to reach floor + band;
  no guard). motioncheck-core applies the stricter release rule (floor + band + 0.001 mm guard + 1e-5 mm); both say
  FAIL / PASS / undecided for these three questions.

## Files

| file | role |
|---|---|
| `cartridge_revA.step`, `cartridge_revB.step` | the two revisions (byte-identical to motioncheck-core `examples/cartridge`); SHA-256 in `MANIFEST.sha256` and `expected.json` |
| `cartridge.toml` | keepout requirement and the extraction procedure (revision B via `--input a=cartridge_revB.step`) |
| `cartridge_borderline.toml` | the separate rear-gap question (reads revision B) |
| `expected.json` | outcomes derived from the geometry and sealed before any run, with the derivation in `basis` |
| `check_expected.py` | compares a run with `expected.json` (`bin/py check_expected.py OUT_DIR`; `--inputs` checks the STEP hashes) |
| `run.sh` | the whole walkthrough, non-interactive; copies (never links) the inputs into OUT_DIR |
