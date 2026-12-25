# Sensor-cartridge example: an obstruction in the middle of the stroke, one CAD edit, an honest borderline

A removable sensor cartridge slides out of a keyed enclosure. In revision A it cannot come out: it runs into a latch
boss halfway along the stroke, although the installed pose and the fully extracted pose are both clear. Revision B
shortens the boss by 0.80 mm and the same extraction is proven clear. A third input asks a question whose honest
answer is "undecided". Every dimension, stroke and floor here is a **declared test value**, not a product requirement.

```sh
# from the motioncheck-core folder, with MCCORE_PYTHON set (see the main README: Install)
bin/mccore check examples/cartridge/cartridge_revA.core.toml --json /tmp/cartA.json        # exit 1: FAIL
bin/mccore replay /tmp/cartA.json                                                         # exit 0: 5 of 5 witnesses agree
bin/mccore check examples/cartridge/cartridge_revB.core.toml --json /tmp/cartB.json        # exit 0: PASS
bin/mccore replay /tmp/cartB.json                                                         # exit 0: 2 of 2 agree
bin/mccore check examples/cartridge/cartridge_borderline.core.toml --json /tmp/cartU.json  # exit 3: UNDECIDED
```

`mccore` never overwrites a file: pick new `--json` names (or delete the old results) before a rerun. Each check takes a
few seconds.

## The design

`make_cartridge.py` writes both revisions from one dimension table (every feature is named there). Frame: +X leaves
the bay through its open front, Z is up, the bay floor's top face is Z = 2.

| solid | what it is |
|---|---|
| `housing` | the bay: floor, rear wall and two side walls in one solid, open at the front |
| `bezel` | the top cover, with the sensor aperture (6 x 8 mm) |
| `latch_boss` | a 2 x 3 mm boss pressed into the bezel, hanging down over the cartridge's right-hand lane |
| `key_rail` | an off-centre rail on the floor; it runs in the sled's keyway, so the cartridge only fits one way round, and the cartridge rides on it |
| `sled` | the cartridge body (40 x 23 x 2 mm) with the keyway along its underside |
| `sensor`, `window` | the sensor module and its optical window, in the centre lane, under the aperture |
| `connector` | a low part in the right-hand lane, 2 mm behind the boss |
| `shield_can` | a taller part in the same lane, 10 mm behind the boss |

The cartridge is the group `sled + sensor + window + connector + shield_can`; it moves as one rigid body.

## The three questions

| input | check | question | floor |
|---|---|---|---|
| revA, revB | `keepout` (motion.clearance) | at the installed pose, does the sensor window keep 0.5 mm from the bezel? | 0.5 mm |
| revA, revB | `extract` (motion.move) | pulled straight out 50 mm along +X, does every part of the cartridge keep 0.3 mm from the housing, the bezel and the latch boss? | 0.3 mm |
| borderline | `rear_gap` (motion.clearance) | at the installed pose, does the cartridge stop 0.5 mm short of the rear wall? | 0.5 mm |

The key rail is listed under `excluded` in the move, with its reason: the cartridge rests on it by design (sliding
contact is outside this first cut). That is a statement about scope, not a clearance result (see the budget below).

## Revision A: FAIL, and two different things to look at

```
extract  [motion.move]  FAIL
  floor 0.300 mm, band 0.005 mm, guard 0.001 mm
  proven lower bound: 0.000000 mm (certified lower bound over every interval of the stroke, less the checker's rounding)
  lowest measured:    within contact resolution (kernel distance 1.0e-08 mm <= 2e-07 mm: the solids touch, overlap by an amount a distance cannot show, or are apart by at most 4e-07 mm; not a proven touch) (...)
  first event:    connector / latch_boss first station definitely below the FAIL line at s = 1.7845099662921982 mm (recorded station), 0.29399992 mm (bracket [1.7845094, 1.78451] mm, rounded outward); first entry established (every station before the bracket is excluded)
  distance-threshold event: connector / latch_boss at s = 1.7845099662921982 mm (bracket [1.7845094, 1.78451] mm rounded outward, established): 0.29399992 mm
  contact event:            shield_can / latch_boss at s = 9.99999999 mm (bracket [9.9999995, 10.0] mm rounded outward, established): within contact resolution (...)
  volume event:             shield_can / latch_boss at s = 10.000000943674493 mm (bracket [9.9999999, 10.000001] mm rounded outward, established): kernel common volume 8.49e-07 mm3, above the 1e-09 mm3 cutoff
  interference:   shield_can / latch_boss witnessed at s = 10.000000943674493 mm (recorded station; entry bracket [9.9999999, 10.000001] mm rounded outward, apart by distance before its lower end), kernel common volume 8.49e-07 mm3 there, above the 1e-09 mm3 cutoff around (34.0000, 8.5000, 10.4500)
  limiting case:  shield_can / latch_boss within contact resolution (...) at s = 9.99999999 mm
```

- **First event**: the first station of the stroke whose exact distance is below the FAIL line, floor - band - guard =
  0.3 - 0.005 - 0.001 = 0.294 mm, found by certified tracing (every station before the bracket is at or above the
  line). Here the connector passes 0.20 mm under the boss tip. From the drawing: s = 2 - sqrt(0.294^2 - 0.2^2) =
  1.784510 mm; the tool records s = 1.7845099662921982 mm (bracket [1.7845094, 1.78451] mm, rounded outward). Nothing
  touches yet. This is where the stroke first goes wrong.
- **Contact and volume events**: the shield can meets the boss head-on at s = 10.0 mm. The contact event is the first
  station within the kernel's contact resolution (never a proven touch); the volume event is the first station with a
  resolved common volume above the interference cutoff (1e-9 mm3), bracketed from the last station proven clear. The
  interference line names that witness and where it lies.
- **Limiting case**: the worst pair anywhere on the stroke. Here the shield can, which is 0.30 mm taller than the boss
  tip, meets the boss head-on at s = 10.0 mm and overlaps it until s = 18 mm. This is what the fix has to clear.

They are different pairs at different poses. Fixing only the first event (for example lowering the connector) would
leave the shield can colliding; the boss is the common cause. The ends of the stroke are both clear: 0.503 mm at the
installed pose, about 4 mm when the cartridge is out. An interference check of the drawn assembly finds nothing.

The static `keepout` passes in both revisions: the window is 1.000 mm below the bezel, which covers the window's rim.

## The CAD edit (A -> B)

One dimension: **`latch_boss` height 3.20 mm -> 2.40 mm** (`LATCH_BOSS_HEIGHT` in `make_cartridge.py`). The boss tip
moves up 0.80 mm, from Z 10.30 to Z 11.10. Nothing else changes; the two STEP files differ only in that solid.

## Revision B: PASS

```
extract  [motion.move]  PASS
  floor 0.300 mm, band 0.005 mm, guard 0.001 mm
  proven lower bound: 0.40234350 mm (certified lower bound over every interval of the stroke, less the checker's rounding)
  lowest measured:    0.500000 mm (+/- 1e-08 mm; lowest distance measured by the core, unrounded, over both stroke ends of every pair, the checker's closest approaches (measured again at stations of the stroke) and the stations of the core's searches: a sample, not a bound)
  limiting case:  shield_can / latch_boss 0.500000 mm at s = 10.15625 mm
```

- The shield can now passes 0.50 mm under the boss (connector: 1.00 mm). From the drawing the true minimum is
  0.500 mm, on the stretch s = 10..18 mm; the next closest pair is the sled to the rear wall, 0.503 mm at s = 0.
- **Proven lower bound vs lowest measured.** 0.500 mm is a measurement at evaluated poses. 0.402 mm is a bound that
  holds for every pose of the 50 mm stroke, including those between the evaluated ones (the clearance can change by at
  most 1 mm per mm of travel). PASS rests on the bound: 0.40234350 - 0.00001 >= 0.3 + 0.005 + 0.001.
- There is no first event in B: no pose drops below the FAIL line (0.294 mm).

The tool does not compare A with B. Revision B is judged on its own result; "the edit fixed it" is your reading of
two independent runs on two files.

## The borderline: UNDECIDED (exit 3)

```
rear_gap  [motion.clearance]  UNDECIDED
  proven lower bound: 0.503000 mm (measured distance at the CAD pose)
  - lower bound 0.503000 mm is below the 0.506010 mm a PASS needs (floor 0.500 + band 0.005 + guard 0.001 + uncertainty 1e-05): undecided, not a violation
```

The cartridge's rear face is drawn 0.503 mm from the rear wall against a 0.5 mm keep-out. A PASS needs at least
0.50601 mm; a FAIL needs less than 0.494 mm. 0.503 mm is neither, so the answer is undecided: decide in CAD whether to
open the gap. Lowering the floor to get a PASS would hide the question. This check is in its own input
(`cartridge_borderline.core.toml`, reading revision B) so that revision B's headline result stays a clear PASS with
exit 0; the rear gap is identical in both revisions.

## Replay

`bin/mccore replay RESULT.json` re-measures every recorded witness pose from the STEP bytes: 5 of 5 agree for A
(the keep-out, two first-event poses, the interference and the limiting pose), 2 of 2 for B, 1 of 1 for the
borderline. Agreement means the recorded witnesses re-measure the same; it is not an independent proof of the whole
result. `mccore replay --recheck` re-runs the exact frozen problem and compares every public value.

## Clearance budget: what the nominal PASS covers and what it does not

The PASS in revision B says: **on the nominal (drawn) geometry, moved rigidly along the declared straight line, no
pose comes closer than 0.402 mm (proven) to the housing, the bezel or the boss.** It says nothing about:

| effect | in this check? | what to do |
|---|---|---|
| part tolerances (boss height, shield-can height, sled thickness, bezel seat) | no: nominal CAD only | stack them yourself. For example, +/-0.10 mm on the boss height, +/-0.10 mm on the can height and +/-0.05 mm on the bezel seat can consume 0.25 mm of the 0.50 mm gap in the worst case, leaving 0.25 mm: below the 0.3 mm floor. The nominal PASS does not cover that |
| assembly variation: how the cartridge sits on the key rail (lift, tilt, side play of 0.6 mm in the keyway) | no: the cartridge is checked at its drawn pose only, and the rail is excluded | check the extreme poses separately, or add margin |
| deflection (a user pressing the bezel, the cartridge sagging, the boss bending) | no: rigid bodies only | analysis or test |
| the extraction path | only the straight +X line from the drawn pose; no rotation, no wiggle | a different path is a different question |
| contact and friction on the rail, latching force, wear | no | outside motion clearance |
| geometry not in the STEP file (cables, labels, a finger) | no: a part that is not in the file is not an obstacle | add it to the export |

## Determinism

`make_cartridge.py` writes byte-identical files on every run (fixed STEP header timestamp, same build123d 0.13.0 / OCP
8.0.1.1). SHA-256 of the committed files, also recorded in each core input:

| file | SHA-256 |
|---|---|
| `cartridge_revA.step` | `56a365114be99c027032d6b34ac01c1f1c897060487078ae60a05aa8da8733ae` |
| `cartridge_revB.step` | `d53c24b55c0a212ab88260179957e54e905d8b53b11673b1d4a9d3414f3e090c` |

To regenerate into a scratch folder (it never overwrites): `"$MCCORE_PYTHON" examples/cartridge/make_cartridge.py
--out /tmp/cartridge`, then compare the hashes. If you change a dimension, the SHA-256 in the `.core.toml` files must
be confirmed again: the core refuses a STEP file whose bytes differ from the confirmed hash.

## Expected answers

The expected results (decisions, exit codes, the first-event station s = 1.7831 mm, which was derived for an older
threshold floor - band = 0.295 mm and is mapped to the FAIL line by the documented adjudication D-L11 in
`tests/analytic/ADJUDICATIONS.md`, the limiting pair and its
distance, the 0.500 mm minimum in B, the 0.503 mm borderline) were derived by hand from the dimension table and sealed
before the first run: `tests/analytic/answers.json` (section `cartridge`) and `tests/analytic/ANSWERS.md` (section 6),
sealed in `tests/analytic/SEAL.txt`. `tests/analytic/run_analytic.py` reruns this example and grades it against them.

## Files

| file | role |
|---|---|
| `make_cartridge.py` | the generator: one dimension table, both revisions and the three core inputs |
| `cartridge_revA.step`, `cartridge_revB.step` | the two revisions (they differ only in `latch_boss`) |
| `cartridge_revA.core.toml`, `cartridge_revB.core.toml` | keep-out and extraction for each revision (`motioncheck.core/1`) |
| `cartridge_borderline.core.toml` | the separate borderline rear-gap check (reads revision B) |
