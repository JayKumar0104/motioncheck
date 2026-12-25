# Architecture (motioncheck-core 0.1.4)

```
bin/mccore (POSIX sh) ── MCCORE_PYTHON (explicit; no fallback) ── python -B -P -I -X pycache_prefix=<inert>
   └─ mccore/cli.py ── bootstrap.install() ── MANIFEST.json: every shipped file's SHA-256; changed, missing or extra
        │                                      file -> exit 5; bytecode caches are ignored and never read from
        │                                      the folder; import guard: only the 21 allowlisted checker modules, and every
        │                                      module only from bytes with the digest that was verified (else exit 5)
        ├─ runtime.qualify()  platform, CPython 3.13, pinned packages, the whole locked set, one OCP provider,
        │                     pinned native libraries; numerical_preflight() (15 known answers); NoChildren()
        ├─ schema.parse()     closed motioncheck.core/1 grammar -> typed Core (exit 2 on any problem)
        ├─ engine.evaluate()  copies inputs (read-only) -> accounts for everything in them (contents.py) -> resolves
        │                     solids -> domain_check -> checker project text ->
        │                     vendored checker run_project (no tolerance, no comparison) -> exactly the requested
        │                     checks -> public_fields() -> policy.decide() per check -> result record
        ├─ replay.replay()    witness set and digest -> the form of the embedded record (form.py) -> re-derive every public value from it ->
        │                     re-measure witnesses, each pose held against its stroke; --recheck: evaluate() again on
        │                     the frozen problem and compare the two results as wholes (record.py: every value, but for
        │                     the exact places of its table)
        └─ cli text_report    one report per check: decision, thresholds, bound and its basis, measurement and its
                              basis, first event, limiting case, reasons, action
```

- **One decision policy** (`mccore/policy.py`): PASS needs a conservative lower bound clear of floor + band + guard
  + uncertainty; FAIL needs interference, containment or a measurement below floor − band − guard; everything else is
  UNDECIDED. The checker's own verdict words are never used (progress lines are stripped of them, and of its
  rounded distances and stations).
- **One stroke, one comparison, one distance**. `motion.Stroke` is the only gate through which a station reaches a
  measurement, and the only mapping of the checker's 6-decimal stations; `policy.Lines` holds the only copy of the decision
  lines, compared as exact decimals; `motion.kernel_distance` is the only function that takes a distance from the kernel, between
  solids as sets of points (0 when one lies inside the other), and only for solids with flat faces and straight edges, where its answer
  is a closed form. `mccore/closest.py` finds and proves the closest place of every other pair, for a pose or a whole stroke, and tells
  inside from outside there; what it does not prove is not claimed, and two real points that the kernel names closer than a proof
  refute it (`closest.witness`). `motion.record_problems` checks the finished record, in
  `check` and in `replay`; evidence that contradicts itself decides nothing.
- **One box, one form**. `mccore/extent.py` says how far a solid reaches, never less than it does; no decision rests on the kernel's own box
  of a curved solid. `mccore/form.py` says whether the checker's record is one that it writes for this problem; `check` and `replay` take
  nothing from any other.
- **Vendored checker** (`vendor/motioncheck/`): 21 modules of the MotionCheck checker, byte-pinned
  (`release/CHECKER_PINS.json`). The routes use its STEP loader, its static clearance and its straight-translation sweep
  with certified interval bounds; no other module may be imported (`mccore/allowlist.py`).
- **Identity binding**: every result names the input file and every STEP by SHA-256; inputs are hashed again after the
  run (a change during the run refuses the result); replay requires the same build, package versions and file hashes.
- **Distribution**: `tools/build_release.py` writes the release folder and zip from an explicit selection, with
  `MANIFEST.json` (build id = first 16 hex of the SHA-256 of the canonical file map) and a reproducible zip.
- **What is not here**: no network, no child processes during a run, no writes except the explicit `--json` file
  (exclusive create, never through a link), no Workbench or DFMA code.
