# MotionCheck AutoScan

Automatic mechanical design review of a STEP assembly: import, scan, and get a prioritised list of findings with
evidence measured on the solids (not proven where parts are curved: `docs/CHECKS.md`), plus editable proposed MotionCheck requirements. **AutoScan never issues PASS**: findings
are review items; verdicts come only from the MotionCheck checker, on requirements a designer has confirmed.

```
bin/autoscan scan assembly.step --out scan.json --html scan.html     # the review (default profile: screening)
bin/autoscan show scan.json --max-priority 2                         # filter: --check, --kind, --component, --finding
bin/autoscan proposals scan.json [--id P-...]                        # proposed requirements (drafts)
bin/autoscan confirm scan.json --accept P-..,P-.. --project my.toml --reason "why"   # explicit confirmation
../../../app/bin/motioncheck project check my.toml                                  # verdicts, with proof
bin/autoscan replay scan.json                                        # re-measure every witness from the files
bin/autoscan diff before.json after.json                             # new / resolved / persisting findings
bin/autoscan profiles [--show NAME]
```

Requirements: the Python with build123d 0.13.0 and OCP 8.0.1.1 that the Workbench uses (`MOTIONCHECK_PYTHON`, else the one that its
installer remembered) and the MotionCheck checker, imported read-only (`MOTIONCHECK_REPO`, default: the Workbench's `app/` folder).

## What it checks

| | |
|---|---|
| Inventory (M1) | files, units and their conversion, hierarchy, components, solids, exact volume/area/boxes, validity, tolerances, definitions (repeated parts), features (holes, screws, hole groups, PCB patterns), contacts and fits |
| C00-C03 | identity, invalid geometry, units and coordinates, duplicate or coincident components |
| C04 | interference, classified: thread engagement, press fit, fastener overrun (remainder measured), shallow planar overlap, nested insertion (connector in a solid receptacle), contained, unexplained |
| C05, C06 | clearance below the profile's screening value; near-coincident faces (intended contact modelled with a gap) |
| C07-C09 | covered or obstructed openings; hole misalignment between stacked parts; fastener tool access |
| C10, C11 | obstructed insertion/removal directions; potentially trapped parts (restricted straight-line analysis with measured witnesses) |
| C12, C13 | floating or disconnected parts; inconsistent repeated features (hole sizes, near-identical parts, siblings mounted differently) |

Every finding has an explanation, components and faces, a location, a reproducible witness, measured values,
thresholds with their profile and basis, assumptions, an evidence class and confidence, a priority, an action and
whether your input is needed. Repeated and systematic conditions are grouped. Partial scans (budget, cancel, a failed
stage) say PARTIAL everywhere and exit 5.

## Documents

- `docs/CHECKS.md` (methods, classes, limits), `docs/RESULTS_SCHEMA.md` (the JSON), `docs/PROFILES.md`,
  `docs/INTEGRATION.md` (read-only reuse, adapter, job contract)

Comments in the sources cite `SPEC` sections and corrections `E1` to `E14`. They are labels of the development record, which is not part of
this repository; the documents above describe the module as it is.

## Layout

```
bin/autoscan            launcher (read-only interpreter and checker, no bytecode written)
bin/py                  the same interpreter and paths for scripts
autoscan/               the engine: occ (exact kernel helpers), inventory, pairs, intent, motion, checks/, findings,
                        proposals, engine, cli, adapter, replay, report_html, profiles/
tests/                  unit and workflow tests (synthetic geometry built in the tests)
```

Run the tests: `tests/run_tests.sh` (53 tests, about 40 s).
