# Scope and limitations (motioncheck-core 0.1.4, experimental)

## In scope

| route | question | positive decision needs |
|---|---|---|
| `step.inventory` | which solids, labels and boxes does this STEP hold? | (read only) |
| `motion.clearance` | is every named pair at least F apart at the CAD pose? | a certified lower bound over every required pair |
| `motion.move` | does one part or rigid group keep F from every listed obstacle along a straight translation? | a certified lower bound over every interval of the stroke |
| `motion.replay` | do the recorded witnesses and values still hold? (`--recheck`: does a re-run agree?) | agreement; never an independent proof |

## Validated domain (outside it: no PASS, violations stand)

|coordinate| ≤ 2000 mm for every solid at every pose of every stroke (moving solids at both ends); thinnest solid
≥ 0.01 mm by min(box extent, 2·volume/area); stroke ≤ 500 mm; floor ≤ 50 mm; band ≥ 0.005 mm; guard 0.001 mm;
uncertainty 1e-5 mm; millimetres only.

Coordinates are judged on boxes that hold the whole solid for certain (`docs/DATA_MODEL.md` section 5). Each edge and face adds the
file's tolerance (at least 1e-7 mm), and a moved corner gets another 1e-9 mm. A solid that ends exactly at 2000 mm therefore
shows 2000.0000001 in `inventory` and withholds PASS. That excess is padding, not an excursion of the part. Keep geometry at
least 0.001 mm inside the limit. The box of a free-form solid can be larger than the solid; where it reaches beyond the limit, a second look
finds one that ends within about 1e-6 mm of it, so that a loose box costs no PASS. When nobody can say how far a solid reaches, there is no
PASS either, also when that solid is ignored, and the reason names it.

These limits are the ones that were validated (114 controls, `tests/run_c4.py`) and tested at their boundaries
(`tests/analytic/`); they are not widened.

## Assumptions the tool cannot enforce (always disclosed)

- The STEP file is the design: nominal geometry only, no tolerances, deflection or assembly variation.
- `confirmed_by` is a human attestation that each named solid is the intended part; the tool cannot authenticate it.
- Every obstacle that matters is in the file; a part left out of the file is not an obstacle. (What IS in the file is never
  passed over: a body the importer does not read or reads only as a mesh, a part used without a place, a surface body beside
  solids or a part kept in another file refuses the input, and a component without geometry has to be ignored by name; `docs/DATA_MODEL.md` section 1.)
- Every solid that is checked is a valid one. A part whose solid is seen not to be one (borders of a face that overlap or cross,
  faces that run through each other, or what the kernel's own check rejects) is refused by name: neither a clearance nor a contact
  measured on it is one. That can happen to a sound part, when the importer breaks it: `docs/DATA_MODEL.md` section 1 names the forms
  that are known, and what helps. Not every body that runs through itself is noticed: the core looks beside the middle of each face
  and beside each corner. Where it is not noticed, distances go to the faces as they are drawn, what is inside is counted, and doubt
  withholds.
- Distances between solids with flat faces and straight edges are the kernel's, measured and never proven to be right. For every other pair
  the core proves the closest place itself (`docs/DATA_MODEL.md` section 5). Such a proof can stop short: at once for an offset
  surface (nothing positive is claimed then), and now and then for a fit with a gap below about 0.01 mm that is tilted, turned or
  pushed aside. A margin smaller than what is proven stays UNDECIDED. Common volumes are the kernel's.
- The prescribed straight translation is the motion that happens; no other path is considered.
- Every part is a component with one solid. Of a component with several (`inventory` lists `two` and `two#1`) the core measures the solid that is
  named, and the checker can only take all of them: a check with one of them is a FAIL when a violation was measured, and never a PASS (reasons
  `record_not_conforming`, `not_delivered`). The line `checker` of the report (`checker_note` in the record) names the solid, says that the checker
  took it with all others of its component or did not find it, gives the checker's own verdict, and says that the measurement is the core's.
  Export such bodies as components of their own, or joined to one solid; the `action` of an UNDECIDED check says so, too. `replay` comes to the
  same: it re-derives the FAIL or UNDECIDED from the core's own measurements, says that the checker's record covers all solids of the
  component, or leaves out the one that is not its first, and was not used, or that there is none, and ends with 0. It does so for exactly that record; one with any other pair is a disagreement.
- Replay and recheck run on the same kernel and build; agreement is consistency, not independent geometric truth.
- Plain replay claims that the recorded witnesses measure the same again, that every public value follows from the embedded record, and
  that this record has the form of one for this problem; what it does not judge is a list in `docs/DATA_MODEL.md` section 3. `--recheck`
  compares all of it with a new run, but for the places of the table there. Whether a replayed pose lies in the stroke is said by itself, and not claimed where the 9 recorded
  decimals cannot tell.

## Out of scope (refused or never claimed)

Rotation, sliding or seated contact, contact allowances, path search, comparison between revisions, verified repair,
tolerance stacks, fasteners, DFMA, calculator authority, hardware suitability, manufacturing approval, universal
numerical precision, other platforms or package versions.
