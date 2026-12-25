# Integration

## Read-only reuse of MotionCheck

| reused (imported unchanged) | for |
|---|---|
| `motioncheck.step_loader.load_steps` | loading: solid keys, selectors, placements, the placement cross-check |
| `motioncheck.project_types.solid_key` | the `@slot:path` key |
| `motioncheck.doctor.StepText`, `classify` | STEP header, schema, originating system, declared units, raw extents |
| `motioncheck.project.load_project` | validating every proposed and confirmed project |
| `workbench.server.features.recognize` | holes, screws, hole groups, PCB patterns; AutoScan registers its loaded assembly in the Workbench's model cache under a private id (no tessellation) |
| `workbench.server.workspace.READ_ONLY_ROOTS` | where `confirm` must never write (plus the MotionCheck repository and AutoScan's own source) |

`bin/autoscan` puts AutoScan first and the MotionCheck repository second on `PYTHONPATH`, runs Python with `-B -P`
and `PYTHONDONTWRITEBYTECODE=1`, so nothing (not even bytecode) is written into the repository. The test suite checks
that the repository's `motioncheck/` and `workbench/server/` trees are byte-identical before and after.

## In-process adapter

```python
from autoscan.adapter import scan_for_workbench
result = scan_for_workbench(["model.step"], profile="screening", intent_path=None, budget_s=None,
                            on_event=lambda ev: ...,           # stage_begin / progress / stage_end / stage_skipped
                            cancel=threading_event)            # set() -> result status "partial"
result["workbench"]["findings"][finding_id]   # focus, primary, secondary, faces, marker_mm, section, dimension, badge
result["workbench"]["proposals"][proposal_id] # form (clearance, move, tool_access, pcb_mounting, rigid_group,
                                              # acknowledge), prefill, fields, validated
```

The Workbench must hold its OCCT lock around the call (the adapter runs OCCT in the calling thread), or run it in a
worker process (recommended: the job system below).

## Job contract (subprocess)

```
bin/autoscan scan FILE... --out RESULT.json [--html RESULT.html] --progress jsonl --cancel-file RESULT.cancel \
        [--profile NAME|FILE] [--intent INTENT.toml] [--budget-s N]
```

- stderr: one JSON object per line: `{"t", "event": "stage_begin"|"progress"|"stage_end"|"stage_skipped", "stage",
  "title", "planned", "done", "unresolved", "skipped", "status", "seconds"}`.
- creating `RESULT.cancel` (or SIGINT / SIGTERM) stops the scan; `RESULT.json` is still written, status `partial`.
- exit codes: 0 complete; 5 partial (a result exists, incomplete); 3 input error (setup-error JSON written); 4 internal
  error (no valid result); 2 usage; 1 only with `--fail-on`.

## From findings to verdicts

```
bin/autoscan proposals RESULT.json
bin/autoscan confirm RESULT.json --accept P-...,P-... --project my_checks.toml --reason "why" [--set P-....field=value]
bin/autoscan confirm RESULT.json --accept P-... --intent autoscan.intent.toml --reason "why"
bin/motioncheck project check my_checks.toml --out verdicts.json        # verdicts: only here
bin/autoscan scan FILE --intent autoscan.intent.toml                     # acknowledged findings: P4, labelled
bin/autoscan diff before.json after.json                                 # new / resolved / persisting (not fixes)
```

`confirm` writes only accepted ids, refuses read-only roots and files it did not create, validates the whole project
with the checker's loader before writing it (atomically), and keeps an audit record `my_checks.toml.autoscan.json`
(proposal, values and their sources, who, when, why, the scan file's SHA-256, and the STEP files with theirs).
The project names the scanned files, or with `--input SLOT=FILE` a project's own copies of them. Each has to hold the bytes that were
scanned (SHA-256), else nothing is written; a file in the project's folder is named relative to it. Requirements of a scan of other files are
not merged into a project that holds confirmed ones. `--place DIR` writes a draft elsewhere as it would be written in DIR.
