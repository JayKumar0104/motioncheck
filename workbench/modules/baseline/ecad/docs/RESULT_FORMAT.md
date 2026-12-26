# Result JSON (`mcecad check --out RESULT.json`)

`kind = "mcecad.result"`, `schema = 1`. Every number is in millimetres. The JSON is strict (no NaN or Infinity).

| Field | Content |
|---|---|
| `status` | `ok`, `setup_error`, `input_error`, `internal_error` |
| `verdict` | `PASS`, `FAIL`, `INCONCLUSIVE`, `ERROR`; `exit_code` alongside |
| `blocked` | present when checks did not run or a PASS was withheld: `{code, message}` |
| `versions` | tool, Python, OCP, kicad-cli (when found) |
| `project` | file, name, design_revision |
| `inputs` | `[{role: board / enclosure, path, sha256, bytes}]` |
| `board` | identity (file hash, title, revision, KiCad series and format, mechanical fingerprint), thickness and basis, outline (exact primitives plus a display polyline), holes by kind, notes |
| `compatibility` | the board's row of the compatibility matrix and the features it uses |
| `enclosure` | STEP files: sha256, solids, declared units, schema, originating system |
| `registration` | method, status, `transform_board_to_assembly` (4x4), axes, residuals per feature, rms, max, uncertainty, alternatives, problems, evidence, cross-checks |
| `registration_methods` | the other methods' results |
| `roles` | every solid: path, role, basis, box, volume |
| `coverage` | footprints by evidence class, missing parts with reasons |
| `components` | per footprint: evidence, basis, information class, bodies (source, box in the board frame), model resolution |
| `checks` | per check: `check`, `title`, `verdict`, `counts`, `requirement`, `summary`, `notes`, `findings` |
| `information_summary` | measured / declared / inferred / missing items over all findings, and `not_checked` where a check left solids out: "PATH: why" (CHECKS.md) |
| `holes_brief`, `footprints_brief` | board-frame data for viewers |
| `viewer` | frame description and the board-to-assembly transform |

A finding:

```json
{"id": "connector_access/J1", "check": "connector_access", "verdict": "FAIL", "title": "J1: access through the enclosure",
 "reasons": [{"code": "fails_within_tolerance", "message": "nominal clearance 0.2916 mm meets the requirement, but the worst checked tolerance scenario measures 0.1217 mm"}],
 "subjects": {"components": ["J1"], "assembly_solids": ["field_node_enclosure/base"]},
 "requirement": {"kind": "min_clearance", "value_mm": 0.25, "basis": "..."},
 "measured": {"clearance_mm": 0.291622, "limit": "field_node_enclosure/base", "opening": {"side_margins_mm": {"...": "..."}}},
 "margin_mm": -0.128332,
 "tolerance": {"stack": [{"tolerance": "enclosure_profile", "value_mm": 0.1}, {"tolerance": "board_position", "value_mm": [0.1, 0.1, 0.0]}],
               "proved_bound_mm": 0.0502, "worst_checked_mm": 0.121668, "registration_uncertainty_mm": 0.0},
 "evidence": {"class": "exact", "geometry": ["access prism of J1", "field_node_enclosure/base (STEP B-rep)"]},
 "information": {"measured": ["..."], "declared": ["access profile rect 8.94 x 3.26 mm (...)", "tolerance enclosure_profile 0.1"], "inferred": [], "missing": []},
 "location": {"points": [[x, y, z], [x, y, z]], "board_xy_frame": [x, y, z]},
 "action": "enlarge or move the opening in base so that the 8.94 x 3.26 mm profile clears it by 0.25 mm",
 "viewer": {"highlight": ["component:J1", "solid:field_node_enclosure/base"], "segments": [[[x, y, z], [x, y, z]]]}}
```

`location.points` are in the assembly frame; `board_xy_frame` is the first point in the board frame (KiCad x, -y).
`margin_mm` is a clearance minus the requirement: of a PASS the clearance as drawn; of a finding that is no PASS on a board with float, the
one at the closest place that was found in the float, less the exact offsets. That place is `measured.at_shift` (`shift_mm` of the board in
the assembly frame, `value_mm` there, `same_place_as_drawn_mm`) and `location.shift_mm`; `measured.value_mm` stays the closest place as drawn,
which can be at another wall. `same_place_as_drawn_mm` is null where that is not known, and `measured.value_mm` of a `perimeter` finding is
null when nothing is beside the edge as drawn and only the float brings it there. `tolerance.proved_bound_mm` is no more than what is proven of
all obstacles, those that were too far away to be measured included, and null where nothing is proven. Nothing proves that no shift of the float brings the parts closer.
