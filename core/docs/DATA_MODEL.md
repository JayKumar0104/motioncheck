# Data model (motioncheck-core 0.1.4)

Four records: the input you write (`motioncheck.core/1`, TOML), the result `check` writes, the record `replay`
writes, and the inventory. All lengths are millimetres. Files are never overwritten.

## 1. Input: `motioncheck.core/1` (closed grammar)

```toml
schema = "motioncheck.core/1"
[project]
name = "Cartridge rev B"
units = "mm"                       # only mm
[inputs.a]
file = "cartridge_revB.step"       # relative to this file
sha256 = "<64 hex>"                # the exact bytes you confirmed; checked at load and again after the run
[parts.sled]
input = "a"
select = "sled"                    # exact solid path or label; must match exactly one solid (no wildcards). A part that is
                                   # used several times has an index in its path: "post[2]", as `inventory` prints it. A solid of a
                                   # component with several ("two", "two#1") gets no PASS: SCOPE.md
confirmed_by = "who checked it against which drawing"   # an attestation; "TODO" is refused
[groups.cartridge]
members = ["sled", "sensor"]       # moves rigidly; a part is in at most one group
confirmed_by = "..."
[ignore]
"some/solid" = "why this solid is not modelled"         # every solid must be a part or ignored with a reason: its exact
                                   # path, or a label that nothing else has; with several inputs "@2:some/solid"
[[clearance]]
id = "window_keepout"
parts = ["sensor"]
against = ["bezel"]
min_clearance_mm = 0.5             # positive floor (≤ 50 mm)
band_mm = 0.005                    # >= 0.005
basis = "drawing note or requirement"
[[move]]
id = "extract"
moving = "cartridge"               # a part or a group
direction = [0.0, 0.0, 1.0]        # unit vector
from_mm = 0.0                      # from_mm < to_mm; stroke ≤ 500 mm
to_mm = 40.0
min_clearance_mm = 0.3
band_mm = 0.005
obstacles = ["housing", "latch"]   # every declared part is a mover, an obstacle or excluded
excluded = { cable = "flexible, routed separately" }
basis = "..."
```

Refused before any evaluation (exit 2, every problem listed with its path): unknown keys anywhere (including
checker constructs such as `[[requirement]]`, `baseline` and contact allowances), a missing or other schema, wrong
types, booleans, non-finite or out-of-range numbers (more than 1e6), units other than mm, duplicate ids, dangling or
orphan names, a band under 0.005 mm, a non-unit direction, unordered stations, a mover listed as an obstacle, an
omitted obstacle, an unconfirmed identity (`confirmed_by` empty, "TODO", "TBD", "unconfirmed", "inferred" or "auto",
on a part or a group), a missing STEP, a STEP that cannot be read or declares a length unit other than millimetre, a
STEP with anything in it that would be passed over (below), a hash mismatch, an ambiguous or missing solid, solids neither
declared nor ignored, `[ignore]` entries naming a missing or claimed solid, and deeply nested documents. Part, group and check names (`[parts.NAME]`, `[groups.NAME]`, `id`) are
lowercase letters, digits and `_` (so are `[inputs.NAME]` roles). `[ignore]` may also name a surface body (no solid) or a
component without a body (no geometry, or curves and points alone) that `mccore inventory` lists, by its exact path. **Each line
is about one thing in all inputs**: what has exactly that path, else the only solid with that label, if nothing else has it.

**Nothing in a STEP file is passed over silently.** The checker's loader lists the solids that the kernel's importer
hands over, and says nothing about the rest. What the importer cannot read as it is written it leaves out or replaces: a part
whose place is a broken reference comes out at the origin. So the core reads every file once more with the same kernel
(`mccore/contents.py`) and accounts for everything in it: every body, and every use of a part with its place. Refused, with
exit 2 and what is missing:

| code | the file | what to do |
|---|---|---|
| `external_files` | refers to other files (STEP external references): a part may be in one of them, and their content would be in no digest of the result. That one of them is only a drawing cannot be told for certain | export the assembly as one STEP file, without references to other files or documents |
| `unread_geometry` | holds records that cannot be read as they are written, of anything a shape or its place rests on: a reference to nothing, a number used twice, a missing or infinite coordinate, a type nobody knows, a shape or an assembly that contains itself. Also more of a file (a record, a section) behind its end mark, where the importer stops. Such a file is not imported at all, and `inventory` lists no solids of it | export the file again |
| `unread_geometry` | has a body that is only a mesh (tessellated geometry): it has no exact surface that could be measured | export exact solids, and no tessellated geometry beside them |
| `unread_geometry` | holds a body the importer does not read (CSG, extruded, revolved or broken solids, a bare block, ball or shell), or one that no component has, for example when only a colour or a layer refers to it | export the body as an ordinary (boundary-representation) solid, or leave it out |
| `unplaced_parts` | uses a part without saying where, or at two places, or with axes that mean nothing; or uses a part or a solid more often than the importer handed it over; or holds a copy of a body that no shape lists | export the assembly again, every part with its place |
| `loose_surfaces` | holds surface bodies beside the solids of a component, unless every solid of that component is ignored | leave them out of the export |
| `non_solid`, `no_geometry` | holds a component of surfaces alone, or one without any geometry or of curves and points alone (a part exported as a wireframe), also a part that the assembly only lists | name it in `[ignore]` with a reason |
| `unread_geometry` | has a solid whose boundary is written as one shell but is in several pieces (a cavity that is not written as a void, two bodies in one): the importer turns the pieces against each other as it sees fit | export every body with one connected shell, and its cavities as voids |
| `invalid_solid` | gives a part of the input a solid that is no valid one: borders of a face that overlap, cross or go round the wrong way, faces that run through each other or are inside out, or anything the kernel's own check rejects. What of such a solid is there depends on who counts. (Looked for beside the middle of each face and beside each corner. A body that runs through itself only far from these places, like a bar swept through its own middle, is not noticed: then distances go to its faces as they are drawn, and what is inside is counted where it is asked.) Also a face that runs through its own axis: the importer takes both parts of a ring that crosses itself when its borders do not say which is meant (the crowned side of a roller, written with two circles and no seam). The file itself may be sound, and the kernel may even have written it: of a turned face whose profile ends on its axis (a dished end made of an ellipse, an ogive nose) the importer keeps the rim and loses the seam and the tip; and it cuts a ball with several flats or holes in two when none of them is at a pole and no meridian is free. None of the solids in 599 STEP files found on the development Mac (1224 different ones with 52 415 faces) is refused, but nearly all of these were written through Open CASCADE | repair the solid in the CAD system, or export it in another form: the profile of such a turned face as a spline, a face on a ball or a ring closed by a seam |

Axes, points and curves beside a body or in an assembly's own shape, unbounded planes, dimensions and views (a view shows bodies, it
has none) need nothing; a shell
or a face that nothing refers to is a left-over building block. Everything else in a shape must have given a body, whatever kind
it is. Tried on 600 different STEP files with 9439 uses of parts (575 of them written through Open CASCADE, about seven by other CAD
systems): none was refused for the first six except two that are broken on purpose, 4 have components without geometry.

STEP export checklist: export the assembly in millimetres in its own frame (AP214 or AP242); make every rigid part its
own solid with a stable name; export at the pose you mean (the CAD pose starts every check); include every fixed part
that could be an obstacle (a part left out of the file is not an obstacle); run `mccore inventory` and copy each
solid's exact path or label; record the file's SHA-256; confirm each identity against the drawing.

## 2. Result: `motioncheck.core.result/1` (`check --json`)

| field | meaning | replay |
|---|---|---|
| `schema`, `created_at`, `nonce`, `seconds` | provenance and timing | recorded only; `--recheck` holds them to their form (section 3) |
| `tool` | name, version, build id, manifest SHA-256, status | re-derived (same build required) |
| `runtime` | observed interpreter and packages, pinned and loaded native artifacts, preflight, `kernel_threads` (always 1), `children: none` | recorded (packages must match); compared by `--recheck` |
| `policy` | guard, uncertainty, domain, minimum band, rule text | re-derived |
| `routes`, `input`, `inputs`, `parts`, `groups`, `ignored` | scope: input file and SHA-256, STEP inputs and SHA-256, resolved solids and confirmations | re-derived |
| `domain` | `inside` and the reasons when outside | re-derived |
| `checks[]` | one record per check (below) | re-derived |
| `overall` | PASS / FAIL / UNDECIDED roll-up | re-derived |
| `setup_reasons`, `not_claimed` | checker setup notes; the fixed list of what is not claimed | re-derived |
| `witnesses` | the expected witness set (`expected`), count per check, digest of the raw records, rule | compared exactly |
| `checker` | `project_text`, the checker's raw `result`, `slot_roles`, `exact` (what the core measured itself) | the source of every re-derivation; held against itself (section 6); compared as a whole by `--recheck` |

A check record: `id`, `route`, `floor_mm`, `band_mm`, `guard_mm`, `basis`, `decision`, `reasons[]` (code and message
with the effective thresholds), `lower_bound_mm` and **`lower_bound_basis`** (`measured distance at the CAD pose`,
`bounding-box separation (certified bound; no distance measured)`, `certified lower bound over every interval of the
stroke`, or the bounding-box pruning bound of a move), `measured_mm`, **`measured_source`** (`core`: an unrounded reading of
the core's own; `checker`: the vendored checker's 6-decimal record, used only where the core has no reading; null) and
`measured_basis` (the same in words; no program reads it), both null when nothing was measured (a value
measured by the core is a kernel reading with the uncertainty of section 5), `first_event`, `first_event_note`,
`earliest_event`, `events`, `unresolved_intervals` (moves, below), `interference_events` (static: members, CAD pose,
exact `overlap_mm3`; moves: members, `first_interpenetrating_s_mm` (the witness station), `entry_bracket_mm` (the pair
is proven apart by distance at and before its lower end; the witness is its upper end),
`no_resolved_interpenetration_before_mm` (a boundary, not a bracket end: before it the swept solid's common volume is
not above the cutoff; it bounds no overlap depth and can lie inside an overlap), `common_volume_mm3`,
`location_mm` (centroid of the common volume at the witness), **`volume_source`** (`kernel`, `translated_copy` or
`checker`) and `volume_basis` (in words), `basis`; only when the kernel failed the core's probe, the checker's own record:
`source: checker` with `violation_interval_mm`, the part of the stroke its rounded stations can stand for), `limiting_event`
(`kind: limiting`, members, pose, points, `distance_mm`, `source`, `distance_source`, `tied_pairs`; for moves also
`certified_lower_bound_mm` (this pair's own bound), `search_distance_mm`, `closest_pose_established` and a `note`; section 6),
`coverage` (the checker's counts; the lower bound of the pairs it ruled out by their boxes, `pruned_pairs_lower_bound_mm`, is null as soon as
one of them has a curved solid, section 5;
clearance also `pairs_measured_exactly_by_core`; moves also `core_probe` with its `status` (`ok`, `budget`, `no_reading`: the
kernel gave no usable answer at some pose, `error`, `inconsistent`), `evaluations` (`distance`, `common_volume`, `sweep`, `stroke_ends`), `budgets`, `checker_record`
(`delivered`, `problems`: why the checker's record is not one of this check, `search_distance_mm`), `searched`, `sweep_support` (per
moving member: `supported` or why the swept solid is withheld) and `pairs` (per pair: `skipped` when the checker
certified it apart over the whole stroke, `separated_to_mm`, `analyzed_to_mm`, `contact_s_mm`, `witness_s_mm`,
`above_fail_line_to_mm`, `below_fail_line_s_mm`) and `boolean_failures_detected`), `pairs` (clearance: per pair also `contact_within_resolution` and
`interpenetration`: `resolved`, `none resolved` (the Boolean reads 0) or `below the volume cutoff` (a measured
positive volume, disclosed; reason `sub_cutoff_volume`)), for moves `moving`, `direction`,
`stroke_mm`, `obstacles`, `excluded`, then `domain_reasons` when outside the domain, `checker_note` and an `action`. `checker_note` is null when the
checker's record of the check is used, otherwise a text for every decision, FAIL included: that there is no record or that nothing in it is used,
and why; each solid that the checker did not find or took with all others of its component, with the alias of its part; the checker's own verdict with
its reason codes; and whose measurement the decision rests on. It is words about the fields beside it: nothing is decided from it. (Evidence that
contradicts itself is a reason of its own, `evidence_inconsistent` or `probe_inconsistent`, and nothing is decided.) A static
pair's row carries `source` (`core`, `checker`) and `overlap_source`; its common volume can carry `common_volume_source` and
`common_volume_basis`, and its interference event `volume_source` and `volume_basis` (section 5).

**Three events, never conflated.** `events` holds `distance_threshold`, `contact` and `volume` (each null
when it does not occur):

| event | meaning | static (CAD pose) | move |
|---|---|---|---|
| `distance_threshold` | first pose definitely below the FAIL line floor - band - guard: the kernel reading plus its uncertainty is below it, in exact decimals. Present exactly when some reading of the check is (section 6) | `distance_mm`, `fail_line_mm`, `fail_line_exact_mm` | `pose.s_mm` (witness), `pose.bracket_mm`, `established`, `distance_mm`, `fail_line_mm`, `fail_line_exact_mm` |
| `contact` | first pose within the distance resolution of contact (a touch, an overlap or a gap of a few 1e-7 mm cannot be told apart: a distance of 0 bounds no overlap depth; never a proven touch). Every evaluated station qualifies, both stroke ends included; the earliest is the witness | `distance_mm` | `pose`, `established`, `distance_mm` |
| `volume` | first resolved interpenetration: an actual common volume above the 1e-9 mm3 cutoff (static: also a measured volume at or below it, with `counts_as_interference` false: disclosed, not counted) | `common_volume_mm3`, `location_mm`, `volume_basis`, `counts_as_interference` | `pose`, `established`, `common_volume_mm3`, `location_mm`, `volume_basis`, `no_resolved_interpenetration_before_mm` (a boundary, not a bracket end: before it the swept solid's common volume is not above the cutoff; it bounds no overlap depth) |

Every event names its `source` and its `tied_pairs`: the other pairs that cannot be ordered against it (at the same
station, witnessed within 1e-5 mm after it with a bracket that reaches back to it, or with a certified cover that ends just
before it and no decision there, `s_mm` null; static: readings within the uncertainty of each other). The event itself goes
to the first pair by name. The order of obstacles, members, parts and tables in the input changes nothing.

A move event's bracket `[lo, hi]`: `hi` is the witnessed station; every station of every pair before `lo` is excluded
with the basis in `lower_end_basis`, by certified distance tracing or by the swept solid (section 5): for the volume
event a positive distance; for the threshold event a distance certified at or above the FAIL line; for the contact
event a true distance certified above `contact_out_mm` = 4e-7 mm (the contact resolution plus its uncertainty), so that
no reading before `lo` can lie within the contact resolution (a merely positive distance is not enough). `established`
is true only when that holds and the bracket is no wider than 1e-5 mm (a wider bracket hides an unresolved stretch,
e.g. sliding contact).

Text display of events (`check`): a witness station is printed exactly as recorded ("recorded station"), never with an
exponent; a bracket or a range is rounded OUTWARD to 1e-7 mm (lower end down, upper end up) but never beyond the stroke's own
ends, which are printed exactly, so the printed bracket always contains the recorded
one and every crossing it contains, and stays in the stroke; only an established first entry is worded "first ..."; an earliest event or an event
that is not established uses witnessed language ("interpenetration witnessed at", "station definitely below the FAIL
line witnessed at"). Every line names the volume's source (`kernel common volume`, or `common volume at
least ...` proven from a translated copy while the kernel's Boolean reads 0 at that pose) and its strict relation to the
cutoff ("above the 1e-09 mm3 cutoff", or "not above ...: disclosed, not counted"); a volume is printed with three
significant digits, more where needed so that the printed value lies on the same side of the cutoff as the value
(1.00091e-9 prints as 1.001e-9, never as 1e-09), and a lower bound is rounded down. A within-resolution reading is
printed as "within contact resolution (... the solids touch, overlap by an amount a distance cannot show, or are apart
by at most 4e-07 mm ...)": no depth is stated for an overlap. The action follows the reason the decision gave and quotes
the band's lines as exact decimals and the measurement with its uncertainty (as `lowest measured`). A reading or a bound is
printed with as many digits as it takes to stand to every line stated with it as the value itself does (below it, or at
or above it): 0.493999995 against a FAIL line of 0.494 is not printed as 0.49400000.

**First entry and earliest event (moves, FAIL).** `earliest_event` is the earliest witnessed definite event of the
stroke (`kind: first_below_fail_line` or `first_interference`, members, `pose.s_mm`, `pose.bracket_mm`,
`distance_mm` or `common_volume_mm3` and `location_mm`, `established`). `first_event` (same fields) is reported ONLY
when that event is established: then the true first entry lies in its bracket. Otherwise `first_event` is null and
`first_event_note` starts with "first entry not established; no completeness claim" and names the earlier unresolved
interval(s) or the bracket width. A later demonstrated failure stands (FAIL is FAIL) whether or not the first entry is
established.

**`unresolved_intervals`** (moves): `[{member_a, member_b, range_mm, why, analysis, note}]`, every stretch the core
could not resolve; never reported as clear. `why`: `contact_within_resolution` (within the distance resolution of
contact and the swept solid's common volume is not above the cutoff: an overlap the kernel does not resolve, or one at
or below the cutoff, can neither be confirmed nor excluded as interference; a contact within resolution at a stroke end
is a stretch of zero length there; a measured positive volume at or below the cutoff is disclosed in
`sub_cutoff_station_volume_mm3` with `sub_cutoff_station_s_mm`, and `sub_cutoff_swept_volume_mm3` for the swept solid:
neither bounds a depth), `sweep_unsupported` (the moving solid has a face that is neither planar nor a
cylinder parallel to the motion; stations were sampled for a witness, which never excludes), `sweep_failed` (the kernel
could not build the swept solid), `unwitnessed_sweep_volume` (the swept solid shares a volume above the cutoff that no
evaluated station resolves), `near_fail_line` (the distance is within its uncertainty of the FAIL line), `budget`
(the evaluation budget ran out), `no_reading` (the kernel gave no usable answer), `checker_volume_not_confirmed` (the
checker sampled a common volume, `checker_volume_mm3`, at a station of this range, and the core's own measurement at the
legitimate station does not show one above the cutoff). `analysis`: `contact` (contact / volume analysis) or `fail_line`
(the FAIL-line march). An unresolved interval withholds PASS (reasons `unresolved_contact`, `unresolved_fail_line`).

## 3. Replay: `motioncheck.core.replay/1` (`replay --json`)

`result` (file and SHA-256 of the replayed result), `summary` (`witnesses`, `agree`, `disagree`, `not_replayable`),
`witnesses[]` (id, status, message, expected and replayed measurement, and `station`, below), `poses` (how many witnesses are
`static`, and how many replayed poses are `inside`, `outside`, `cannot be distinguished`), `provenance` (`run_folder`, the temporary
folder of the recorded run, and the number of `places` that name it or the digest of the project text, which were all held to this one
folder), `problems[]`, `notes[]` (what a replay that agrees has to add: no witness to measure, a record of the checker that was not used, or
none, section 6), `scope` (`witnesses+rederivation`, or `witnesses+rederivation+recheck`), `reproducibility_note` (same
kernel: reproducibility, not validation; a result with a number that is not finite, or that no double holds as it is written, such as
`0.100000000000000009`, `-1e-999`, `-0` or a whole number of 350 digits, is refused with exit 2, and a recorded probe or checker record that is not sound, section 6, is a disagreement), `recheck` (below), and `exit`. A replay that stopped before the witnesses
were measured (a disagreement found earlier, or a witness set that is not the recorded one) has no `poses` and no `provenance`.

**The pose that is measured again.** The checker records two things of a witness of a move, and rounds them differently. Neither
answers for the other, so `station` has a decision for each, against the stroke as it was declared, both ends included, with
nothing allowed for:

| field | meaning |
|---|---|
| `stroke_mm` | the ends as declared |
| `recorded_station_mm`, `in_stroke` | the station, rounded to 6 decimals; does this number lie in the stroke? If not, the text says "RECORDED STATION NOT A POSE OF THE CHECK" |
| `replayed_pose_in_stroke` | is the recorded translation, rounded to 9 decimals, which is the pose that is measured again, one of the stroke? `inside`, `outside` or `cannot be distinguished` |
| `replayed_station_mm`, `replayed_off_line_mm`, `replayed_beyond_mm` | that translation: its projection on the direction, its distance beside the line of motion, and how far the projection lies beyond the stroke (0: not at all) |
| `replayed_range_mm` | the stations of the line whose translation rounds to the recorded one; null when there is none |

A coordinate written with 9 decimals stands for every one within 5e-10 mm of it, half a unit of the last decimal. `outside`: no
station of the stroke has a translation that rounds to the recorded one, because the range lies beyond an end, or because the
translation lies farther beside the line than rounding can put it. `inside`: the recorded translation is exactly that of a
station of the stroke (an end counts); or, beside the line by its rounding alone, as in most oblique directions, its projection
and the whole range lie in the stroke. `cannot be distinguished`: everything else. For example, a stroke that ends at 0.99999999951 mm
and a translation of 1.000000000 mm: the replayed pose lies 4.9e-10 mm beyond the end, but the end itself rounds to it. The text says
"REPLAYED POSE NOT DECIDED" or "REPLAYED POSE OUTSIDE THE STROKE", and that it is not claimed to be a pose of the check. The status and
the exit code are of the measurement: it can agree at a pose that is none of the check, and the core decides nothing on such a
pose (section 6). The comparison is made on exact decimals. A pose with a rotation or an offset of its own is `outside`; one that cannot be read is not
distinguished.

**What `--recheck` compares.** `recheck` has `status` (`agree`, `disagree` or `not run`), `problems[]`, `overall_recorded`,
`overall_rerun` and `comparison`. The recorded result and the result of the re-run are compared as wholes: every field of both,
the checker's raw record and the runtime included, has to be there on both sides, of the same kind, with the same value. A
text is compared character by character, whatever it looks like. `comparison` says apart:

- `identity`: how many names, texts, files, hashes, flags and fields were `compared`, and how many `differ`;
- `numbers`: how many numbers were compared (same kind, same value to the last digit), and how many differ;
- `excepted`: how many values were not compared (`count`), each with its `place` and `rule`, and the reason of each rule;
- `run_folder`: the temporary folder of the recorded run and that of the re-run.

A value is excepted only at a place of this table (`mccore/record.py`, `EXCEPTED`), and only if it has the form of its rule in both
records; otherwise it is a difference. *raw* is `checker.result`, *op* a requirement of a move
(`checker.result.procedures[].operations[].requirement`), *req* the same or one of `checker.result.requirements[]`.

| rule | places | the value has to be | why it differs from run to run |
|---|---|---|---|
| time | `seconds`; *raw*`.seconds`; *req*`.seconds`, `.sections[].seconds`; *op*`.result.seconds`, `.result.pairs[].seconds`; `checker.exact.<id>.probe_seconds` | a number, not negative | how long it took |
| date | `created_at` | a date and time in UTC, as `check` writes it | when the check ran |
| nonce | `nonce` | 32 hex digits | a random number for each run |
| project file | *raw*`.project.file`; *op*`.result.rule.file` | the run's folder + `/project.toml` | the project text is written into the run's temporary folder |
| lock file | *raw*`.lock.file` | the run's folder + `/project.lock.json` | the checker looks for a lock file beside the project file |
| input copy | *raw*`.inputs[].file`; *req*`.record.frame.inputs[].file`, `.witnesses[].inputs[].file`; *op*`.result.selection.moving[].file`, `.result.assembly.files[].file`, `.result.assembly.placement_cross_check.files[].file` | the run's folder + `/` + the same file name in both | the inputs are copied to that folder; their SHA-256 is compared |
| input copies | *op*`.result.assembly.file` | the files of all copies, joined by ` + ` | the same, for a scene of several files |
| hint | *raw*`.parts[].next_step`; *req*`.reasons[].next_step`, `.reasons[].candidate_rebind.command`, `.record.dependencies[].candidate_rebind.command`, `.record.gate.blocking[].next_step`, `.record.gate.blocking[].candidate_rebind.command` | the folder where a command of the checker (`motioncheck project pin ...` or `... rebind ...`) names the project file; the rest is compared, and a text without such a command as a whole | the command names the project file |
| hint line | *raw*`.summary.lines[]`; *req*`.summary.lines[]` | the same, in a line `candidate rebind: motioncheck project rebind ...`; every other line is compared as a whole | the command names the project file |
| project text | `checker.project_text` | the table `[inputs]` names exactly the copies in the run's folder; all other lines are compared | the text names the copies |
| project digest | *raw*`.project.sha256`; *op*`.result.rule.sha256` | the SHA-256 of the record's own `project_text` | that text names the folder |
| witness digest | `witnesses.digest` | the digest of the record's own witnesses | they name the copies; they are compared themselves |
| library | `runtime.native_loaded.<name>`, when only one of the two records has it | the name of a `.so` or `.dylib` file without a folder, and its SHA-256 (64 lowercase hex digits); not of OCP or numpy | what else a process has loaded is not part of the check; a library that both have is compared |

The run's folder is the one of *raw*`.project.file`: a whole path, named `mccore-...`. It is not looked for in any text. All places of the
record that name it have to name this same one, in plain replay too, and plain replay writes the project text again for this folder
and compares it as it stands. A record in which the folder was exchanged at all of these places, and both digests made anew,
is what a run in another folder writes: nothing in it can tell the two apart, and it says nothing about the design. Whoever needs to know that the
file is the one that was written keeps its SHA-256.

**What plain replay judges, and what it does not.** Plain replay runs nothing of the checker again, so it cannot tell a coherent forgery of the
checker's own numbers from the numbers. But a single value that was changed is seen nearly everywhere: every public value is derived again, what
the core measured is measured again, the witnesses are held to their digest and measured again, and the checker's raw record has to be one that the checker
writes for this problem: exactly the checks, parts, groups and solids of the input, each once and under its own name, the requirement, the direction and
the stroke at every place that repeats them, every table with its own fields, and every word, count and margin that follows from the
distances beside it (`mccore/form.py`; section 6). Anything else is a disagreement (exit 1), or the record cannot be replayed (3) or read (2).

**What plain replay does not judge.** These places, on purpose; no decision rests on them. It holds them to their kind at most, and `--recheck` compares them all
but for the exceptions above. *raw*, *op* and *req* as in that table:

| what | places | why |
|---|---|---|
| texts | the project's name in *raw*`.project`; every `summary`, `label`, `correction`, `dimension` (but for the requirement in it), `note`, `message` and `next_step`; the notes on a method; `basis`, `assumptions` and `not_claimed` of the checker's procedure; the words around `first_blocked` and `first_unresolved` | written for a reader of the checker's own output; the core writes its own |
| drawings | the sections in *req*`.sections[]`, but for the pair and the requirement that each names | sections through the closest places, for a page |
| places | where something is: `items[].where`, `first_blocked` and `first_unresolved` beside the operation they name, the checker's two points of a pair that is not the closest one, contacts inside of a group | the core measures its own points |
| poses | a station or a distance in the middle of a pair's `profile`, when no bound, no stretch and no closest approach rests on it | replay does not measure these poses again |
| boxes | the boxes `bbox_moving` and `bbox_obstacle`, *raw*`.parts[].fingerprint`, `.candidates`, and the labels in `.nodes[]` | what the solids look like to the checker; the solids are identified by file, SHA-256 and name |
| libraries | what `runtime.native_loaded` says of anything but the kernel and numpy, or an entry that is missing; the patch level of Python; the numbers of the preflight | another process loads others; the pinned files, one kernel thread and a passed preflight are held |
| times | every `seconds`, `created_at`, `nonce` | each run has its own; they have to have their form |

## 4. Inventory: `motioncheck.core.inventory/1` (`inventory --json`)

`file`, `sha256`, `solids[]` (`slot`, `path`, `label`, `bbox` [[xmin, ymin, zmin], [xmax, ymax, zmax]], a box that holds the solid for
certain (section 5), or null with the reason in `no_bbox`, and
`thickness_mm`, the rotation-invariant estimate min(box extent, 2·volume/area) the domain check uses, null when the kernel gives no volume) and
`non_solid[]` (surface bodies, which must be listed in `[ignore]` to be checked around), `without_geometry[]` (components
without any geometry that could be read, the same), `not_accounted_for[]` (what else is in the file and would be passed
over, section 1), `length_units` (the length unit of each representation context, read from the importer's parsed STEP
model) and `unit_problems`. A file whose units are not all millimetres (the importer converts its geometry to mm), or that is
not accounted for, is listed and refused for checking: inventory then exits 2.

## 5. Resolution model and exclusion methods

Measured on the pinned kernel (BRepExtrema distance and BRepAlgoAPI_Common volume, the calls the core uses) for solids
read through the STEP loader: face, edge, vertex and curved contacts, contact areas 1e-4 to 1e4 mm2, coordinates up to
+/-1998 mm, axis-aligned and rotated about one, two and three axes (6630 measurements; the script and
its data are not part of this repository). Observed: true gaps up to 1e-7 mm can read as 0 (or as noise up to 9e-10 mm);
readings of true gaps in (1e-7, 2e-7] mm err by up to 4.2e-8 mm; no true gap above 2e-7 mm ever read at or below
2e-7 mm; away from zero the largest error is 7.6e-10 mm; the common volume is exactly 0 for every penetration up to
4.87e-7 mm and positive for every penetration of 5e-7 mm or more (any area, coordinate and orientation measured), and
never positive at a touch; near that resolution a resolved volume can read low by tens of percent. The policy
(`policy.resolution`, recorded in every result under `policy.resolution`) keeps a margin:

| constant | value | meaning |
|---|---|---|
| `distance_resolution_mm` | 2e-7 | a kernel distance at or below it is contact within resolution, never a proven touch or overlap |
| `distance_uncertainty_near_zero_mm` | 2e-7 | uncertainty of readings below 1e-6 mm |
| `distance_uncertainty_mm` | 1e-8 | uncertainty of readings of 1e-6 mm or more inside the domain |
| `penetration_resolution_mm` | 1e-6 | descriptive only: slab and corner overlaps measured at least 5e-7 mm deep always read a positive volume. No result states a depth bound from it: a zero volume means no common volume resolved (never "no overlap"), and a small positive volume bounds no depth (a long thin overlap has a small volume) |
| `volume_cutoff_mm3` | 1e-9 | the rule's interference cutoff (unchanged); a smaller measured overlap is disclosed, not counted |
| `entry_resolution_mm` | 1e-5 | widest bracket of an established first entry |
| `contact_out_mm` | 4e-7 | a true distance above this cannot read within the contact resolution: the contact event's lower end |

**Where the kernel only looks for the closest place.** These numbers hold between flat faces and straight edges: there the
kernel's distance call solves closed forms. For everything else, cylinders and circles included, it starts from a grid of
samples and follows the best one, and another place can be closer. It also stops early, or says 0 with a point that is on neither solid.
Measured against closed forms and against the proven search below:

| pair | the kernel is wrong | by up to |
|---|---|---|
| flat faces and straight edges, 9651 pairs, also tilted by 1e-10 to 1e-2 rad and 3600 mm long | 0 | 4.3e-10 mm |
| rods and bores in random places | 0 of 16116 | - |
| two rods 3.6 and 3.1 m long, almost parallel | 181 of 43606 pairs by more than 0.0075 mm | 0.037 mm |
| a pin in a tube, almost coaxial | 4 of 767 say 0 | the whole gap |
| cones, cut | 13 of 520 | 1.85 mm |
| rings (tori) | 14 of 1000 pairs of rings; one ring beside a rod | 1.7 mm; 2.7 mm |
| a bump of 4 to 10 mm on a free-form cover, under a flat lid | 8 to 11 of 12 | the whole bump |

So a pair of solids is measured by the core itself as soon as one of the two is curved: has a face that is not flat, or an edge that is
not straight (`mccore/closest.py`, whose text says why each step is sound). Every face is written as rational Bezier pieces, exactly; a
piece lies in the convex hull of its control points; pieces, and the stroke, are halved until every pair of them is proven farther
apart than the closest two real points found. A round piece is also bounded by its axis or centre line, and by the radii and heights of
its points, which are exact for a pin in its bore, a ball in its socket or a cone in its seat. Edges, and creases inside a face, are
pieces of their own; what a face's edges cut away does not count. Only between solids with flat faces and straight edges does the
kernel's distance stand. The record says so: `curved` in a static pair (`checks[].pairs[]`) and in `coverage.core_probe.curved[]` of a move
holds the number of curved `faces` and `edges` of both solids, `proven_mm` (no two points of the solids are closer, over the whole
stroke), `complete` (the proof and the closest two points found agree as far as said below) and `cannot_bound` (why there is no bound: an
offset surface, or the case of the next paragraph). The distance of these two points is the measured one: `distance_mm` of a static
pair, and in a move `found_mm` with its station `s_mm`. For such a pair nothing of the checker's record is used: not its distances,
bounds, boxes or containment, which rest on what the kernel found. A stretch of a stroke that is not proven outside the contact
resolution, or above the FAIL line, is unresolved (`curved`), so nothing before it counts as excluded. A reason `curved` names a pair that was measured clear and not proven clear.

A proof is held against a second method. The kernel is asked for its closest points, too: at a pose, and at both ends, half way and at the
closest place of a stroke. It may miss a closer place, so it confirms nothing. But when its two points lie on the two solids and are
closer than what was proven, by more than 0.0001 mm, the proof is wrong, whatever the reason. Then nothing is proven for that pair
(`cannot_bound` says so), and the kernel's points count as a reading that can show a violation.

Measured on 594 random machine fits (pins, stepped pins, keys, washers, cones, balls, rings, slots, shafts with a flat; gaps of 0.003 to
1 mm; at rest, tilted, turned, pushed along and across), on more than 400 pairs of random free-form solids (spline tops with and without
creases, lofts, pipes, extruded and turned splines, rounded blocks), and on 227 pairs of turned solids on one axis (tips, rims, cones, steps,
tubes, rings; in random and in round placements) whose distance is that of their plane profiles. Each was also searched with the part that
finds places switched off, so that a bound can only come from the proof: none was above a real distance, but for one that was so by
0.000000005 mm, which is how far an edge of that model lies off its face. In 300 STEP files found on the development Mac (most written by
build123d, some as tests of this product; only a few come from other CAD systems) all 1881 solids could be bounded, and on 3267 pairs
of neighbours the result is the kernel's within 1e-6 mm; every search ended, in 0.07 s (median). Where the two bounds differ, they do
so by at most 1e-5 mm or a thousandth of the distance, unless the work ran out (`complete` false; 3 of the 594 fits).

An edge may lie off its faces by the tolerance of the model (up to 0.014 mm in 954 solids of such files; 1e-7 mm in most). Up to
2e-7 mm that is not taken off a proof: the 1e-5 mm that every PASS allows for uncertainty cover it. More lowers every proof by as much.

Two Boolean behaviours were measured and are handled. (1) In its default mode the kernel's Boolean may raise the
tolerance of its arguments' edges (a pin's edges 1e-7 -> 1.1e-6 mm after near-touch calls), after which every later
Boolean on that solid returned 0 even 1e-2 mm deep: the core runs every Boolean non-destructively, so no result
depends on earlier calls. (2) With a pair of parallel faces nearly flush (about 3e-7 to 5e-7 mm apart; 24 of 276
measured configurations), Common, Cut and Fuse all returned 0 for a 1.8 mm3 overlap. A zero is therefore checked with
three copies translated by 1e-5 mm along x, y and z before it excludes anything. For a translation t,
V(X n O) >= V((X + t) n O) - V((X + t) minus X), and a point of (X + t) minus X lies in the prism `q + [0, 1] t` of a
face of X that a ray along t leaves through, so V((X + t) minus X) <= |t| W(X, t), W = the sum over planar faces of
area * max(0, n . t/|t|) plus the full area of every face that is not planar. W counts every face a ray can leave
through, so the bound holds for non-convex solids (a bounding-box projection counted the four fingers of
two combs once and produced a false lower bound). With the copy's own kernel volume taken 2e-3 low (the largest
relative volume error measured), a copy whose bound exceeds the cutoff proves the zero false and gives a proven lower
bound, used instead (a static pair's `common_volume_basis`, a move's `volume_basis`, `core_probe.boolean_failures_detected`). The
same bound resolves some interpenetrations below the kernel's own resolution: slice0 (3e-7 mm between unit cubes) is
reported as a common volume of at least 3.0e-7 mm3 (FAIL); with a larger projection (e.g. the same pair rotated) the
bound is too weak and the case stays UNDECIDED with `interpenetration_unresolved`. The check catches gross failures, not
every possible one: an exclusion by a zero volume is as good as the kernel's Boolean with that check.

**What the uncertainty covers.** `u(d)` (1e-8 mm, 2e-7 mm below 1e-6 mm) encloses every difference between a reading and the
true distance at the declared station:

| source | largest | how known |
|---|---|---|
| kernel distance away from zero | 7.6e-10 mm | measured (above), on solids read through the STEP loader |
| the pose: `s * u` and its sum with a coordinate, in binary | 3.5e-13 mm | arithmetic: half units in the last place at 500 and 2000 mm, three components |
| the direction: each component rounded once (relative 1.1e-16), its length off 1 by at most 2.3e-16 | 1.2e-13 mm at 500 mm | arithmetic |
| the declared station against its binary value | 2.9e-14 mm | half a unit in the last place at 500 mm |
| the checker's own station arithmetic (`from + (to - from) * i / n` can miss the declared end by a unit in the last place, inside or outside) | 1.2e-13 mm | arithmetic; 5.7e-14 mm seen in 200 000 random strokes |

All of it together, measured on moved boxes read through the STEP loader against exact fractions (450 pairs, stations up to
+/-500 mm, five directions, three frames): 2.2e-10 mm at most. The sum of the rows stays 10 times below 1e-8.

FAIL on a distance needs the reading plus its uncertainty below the FAIL line (0.4939999999999145 against 0.494 is
UNDECIDED, reason `within_distance_uncertainty`; 0.4939999 FAILs); a reading within the contact resolution against a
FAIL line inside that resolution is UNDECIDED (`contact_within_resolution`); a static pair within the contact
resolution whose Boolean reads 0 states `interpenetration_unresolved` (no common volume resolved, not proof of no
overlap), and one with a measured positive volume at or below the cutoff states `sub_cutoff_volume` (disclosed, not
counted by the rule; no depth is inferred from either). PASS is unchanged
(L - u >= F + b + g, u = 1e-5 mm, far above these uncertainties). Text output prints no digit beyond the uncertainty,
except where the printed value would otherwise change sides of a line it is compared with (section 2).

**Distance between solids, not between boundaries.** The kernel's distance call measures between boundaries. It
looks for one solid inside the other only when the outer shape is a single plain solid, and even then not when the two are
less than 0.001 mm apart. Measured: 3.0 mm for a peg 3 mm inside a fused solid, 0.0005 mm for a block 0.0005 mm inside another
one. Read as a separation, that is false: such solids share material. Every distance of the core therefore goes through one
function (poses, swept solids, static pairs): a reading above the contact resolution stands only when neither shape has a
piece inside the other, otherwise the distance is 0. While the boundaries are apart, each connected piece of boundary (shell)
of one shape lies wholly inside or wholly outside the material of the other, and if the solids meet at all, some shell lies
inside; so up to three points of every shell of each shape, voids included, are classified against the other shape. A body in a
tunnel, a cup or a closed void is outside the material and stays clear. When a point is on the boundary, the points of one
shell disagree or the kernel cannot tell, nothing is concluded: a swept solid excludes nothing, a pose stops the probe
(`status: no_reading`), a static pair gets no PASS (reason `no_reading`; the checker's record can still show a violation).
Measured on 6000 random pairs, and with the count of the next paragraph on 6000 others (six body shapes beside, inside the material,
in a void or in a bore of a block; random frames; clearances 2.1e-7 to 2 mm; plain and compound shapes): no wrong and no inconclusive
answer.

On turned and extruded faces the kernel's classification is itself wrong now and then, and neighbouring points are wrong together:
beside a turned profile with kinks (one face) up to 7 % of the points. The distance call uses it, too, and then says 0 for solids
that are 40 mm apart. So for a pair with a curved solid the core counts the side of a point itself: the crossings of a ray with the
faces, each with its sign, add up to 1 inside and to 0 outside. A ray that passes an edge or runs in the plane of a circle says nothing; two
rays have to agree, and of every shell up to six corners far apart are asked. For flat solids the kernel's word is taken only where
this count says the same: of a bar that is swept through itself the kernel calls a whole leg "outside".

**How far a solid reaches.** The kernel's bounding box, by which the checker rules a pair out without a distance, is an estimate for a curved
face: up to 2 % too small for a tilted ring (2.9 mm for radii of 100 and 40 mm). So a pair with a curved solid is never decided by its
box, and the domain (SCOPE.md) is judged on a box of the core's own (`mccore/extent.py`), which no point of the solid exceeds. A flat face, a
cylinder, a cone or an extruded face reaches as far as its edges; a line and an arc as far as their ends or the place where the arc is
level; a ball or a ring as far as the place whose normal shows that way, when it can be on the face; a B-spline no farther than its poles, a
turned face no farther than the arcs its poles go through, an offset face no farther from its basis than its offset. Every edge and
face adds its own tolerance, 1e-7 mm at least. For flat solids, and for cylinders, cones, balls and rings, that is exact. Where such a
box reaches beyond the limit, at rest or at an end of a stroke, a second one is made by halving the pieces of the solid until its
greatest coordinate is known to 1e-8 mm (and the tolerance of its edges); the smaller one counts. A face of another kind has no bound:
then the domain is not proven, and the reason says of which solid and why. Compared with closed forms for rings, rods, cones, balls and
ellipsoids in random positions (`tests/test_phase20_extent.py`): never too small, and at most 2e-6 mm too large where it decides.
The boxes in the checker's raw record are the kernel's; nothing is decided from them for a curved solid.

For the same reason a pair the checker certified apart over the whole stroke needs only the core's own test at the two ends of
the stroke: the checker's bound keeps the boundaries apart at every station, and then nothing can get in or out in between.

Exclusion methods of a move (stations s, unit direction u, moving solid A, obstacle O):
1. certified distance tracing: the distance is 1-Lipschitz in s, so a station whose reading d is above the contact
   resolution proves a positive distance within d - unc(d) of it (and a distance at or above a line L within
   d - unc(d) - L);
2. the swept solid S(a, b) = A(a) united with the prism of every face of A whose outward normal has n . u > 0, swept
   by (b - a) u: for a solid bounded by planar faces it contains every A(s), s in [a, b], so dist(S, O) is a lower
   bound of every station's distance and vol(S n O) an upper bound of every station's common volume on [a, b].
   Faces parallel to u (and cylinders parallel to u) sweep within their own surface and add nothing. Any other face
   (a cylinder across the motion, a cone, a sphere, a free-form face) withholds the sweep for that member
   (`sweep_support`, `sweep_unsupported`). Intervals shorter than 1e-6 mm are not swept.
Both belong to pairs with flat faces and straight edges. A pair with a curved solid is searched over the whole stroke at once, so it needs
neither. A step size is never a proof: every excluded interval comes from a station distance, a swept solid or that search. A witness is an
actual station whose kernel common volume exceeds the cutoff (station, volume, location). Budgets: 6000 distance,
600 common-volume and 600 swept-solid evaluations per move; an exhausted budget is reported (`core_probe.status`
`budget`) with the unresolved remainder, never as clear. Both stroke ends of every pair are measured as well (two readings
per pair, counted as `stroke_ends`). The checker's own certified pair bound, lowered by its rounding and the kernel's
uncertainty, skips a pair it proves apart over the whole stroke (`pairs[].skipped`).

**Search budget of the checker, a limit of PASS.** The checker proves a stroke by evaluated poses: between two poses w apart,
both at distance d, at least d - w/2 is proven. It spends at most 300 poses per pair on this and up to 40 more to sharpen the
closest approach. A long pass nearly parallel to an obstacle therefore stays UNDECIDED (reasons `incomplete`, `no_lower_bound`)
when its margin above the PASS line is less than about 1/500 to 1/600 of its length, although it is clear. Measured on passes
of 60, 200 and 450 mm: a margin of length/480 or length/500 passes, length/520 or length/560 does not; on 20 mm: length/520 passes,
length/700 does not. This is a limit, not a wrong answer: split the stroke into shorter moves, or open the gap. It holds for solids with flat
faces and straight edges; a pair with a curved solid is searched by the core and has no such limit.

Replay and `replay --recheck` re-run the same kernel on the same bytes and compare every probe value (events, earliest
and first event, unresolved intervals, interference witnesses, evaluation counts): agreement shows reproducibility,
not validation (a wrong answer reproduces too). Plain replay also re-measures every static pair the core measured and
compares the distance, the two points and what is proven of a pair with curved parts (1e-9 mm), the pair set and
the common volume (relative 1e-9), its basis and its location (1e-9 mm) against the recorded exact rows, so a coherent edit of a static common volume in the record and its
public views disagrees (exit 1). What plain replay does not re-verify: checker values outside the recorded witness set are held
against each other (section 6) and re-derived, not re-measured, so a record that is
rewritten in all the places that belong together is not seen, nor what the list in section 3 names. `--recheck` runs the whole frozen problem again and compares all
of the record, but for the places of the table in section 3.

## 6. Evidence rules

**One stroke.** The stroke is the closed interval [`from_mm`, `to_mm`] of the declared values. A station is evidence only if
it is finite, lies in the stroke, and the core itself measured the pose at exactly that station. One gate enforces it (every
measuring function of the probe refuses anything else), and the finished record is checked again, by the same function in
`check` and in `replay`: right move (direction, stroke, FAIL line, every required pair once), finite numbers, every station,
bracket and range ordered and inside the stroke, every bracket ending at its witness, events that say what the readings
say. A record that breaks this decides nothing: UNDECIDED, reason `invalid_evidence_record`; replay: a disagreement.

**A bound follows from its poses.** The checker's record lists the poses it evaluated for a pair (`profile`: station and distance,
6 decimals) and states a bound. The bound has to be what these poses prove: between two that follow each other at least half of
what their distances, counted up to the search radius (floor + band + margin), exceed the way between them. Rounding can put the two
1.5e-6 mm apart, not more. The closest approach has to be the least of these distances, the poses in order and from end to end. A
record that breaks this is not one of the check (`record_not_conforming`, and in `replay` a disagreement).

**The checker's stations are hints.** The vendored checker writes stations, distances and volumes with six decimals. A station
written as x stands for one within 5e-7 mm of x: the core measures at the point of the stroke nearest to x if that is within
5e-7 mm, and otherwise treats the record as impossible. It never adjusts a distance. The nearest point of the stroke is not
farther from the true station than x is, so the core's reading there and the record may differ by at most
5e-7 (station) + 5e-7 (rounding of the distance) + 2 u(d). A larger difference, or a reading below the bound the checker
certified, makes the evidence contradict itself: UNDECIDED, reason `probe_inconsistent` (static pairs, and a lower bound of the
whole stroke above a measured distance: `evidence_inconsistent`).
A volume the checker sampled counts only when the core measures one above the cutoff at such a station. Only when the
kernel fails the core's probe may the checker's own record still show a violation, with directed rounding; its station is then
a range of the stroke (`pose.station_range_mm`), never a pose.

**The record must be of this check, and in form.** The checker's record must carry this direction, this stroke (to the last place, in the
checker's own arithmetic), this requirement, also in every row, finite numbers, and exactly the required ordered pairs, each once (a repeated
pair never hides a missing one) and under the names of their solids (the alias of a part is no name of a solid). Every table in it has its
own fields and no other, each of its kind, and what follows from the distances follows from them: the word and the reasons of a pair, the
stretches of contact and of too little distance, the gaps of the proof, the closest pair, the counts (`mccore/form.py`; where rounding to 6
decimals leaves two words possible, both are in form). Otherwise nothing in it is used and there is no positive claim: reason
`record_not_conforming`; the core's own search still runs and can still show a violation. In `replay` such a record is a disagreement, but
for the two that `check` itself writes for a component with several solids (SCOPE.md): the checker takes such a component whole.
Beside the pair of the named solid its record then holds one for each of the others. Replay accepts it only when it is a record of
the same check for all solids of the component: the pairs of all of them, each once and no other, and every rule of this section kept
by each of them. The result still has to be what follows without that record: decision, distance and reasons are re-derived and compared
like any other; for a move the probe has to carry the same problem in `checker_record`. `notes` names the checks and the solids, and repeats the
`checker_note` of every other check without a record that was used. When the
check names a later solid (`two#1`) the checker finds nothing, and there is no record (`not_delivered`; for a static check "it holds no
pair"); or, when a pair of other solids of the same check fails, a record without that solid, which replay accepts in the same way. A pair's bound counts only when no
distance query of the pair failed and the poses behind it run from one end of the stroke to the other; an evaluated pair without
such a bound leaves the whole move without one (the bound of the pruned pairs never stands in for it).

**The core's own record** is kept in `checker.exact`: for a static check one row per pair (`distance_mm`, both points, the
common volume and its source), for a move the finished probe record: `stroke_mm`, `direction`, `fail_line_exact_mm`,
`checker_record`, `events`, `first_event`, `earliest_event`, `interference`, `limiting`, `searched`, `unresolved`, `pairs`,
`evaluations`, `budgets`, and `consistency`: for every station of the checker that was measured again the `field` it came from,
`recorded_station_mm` and `recorded_distance_mm` as the checker wrote them (not a pose of the check), `s_mm` and `distance_mm` as
the core measured them, and `agrees`.

**One exact comparison.** A reading, its uncertainty and the lines are the exact decimals of their shortest representations.
With L = floor - band - guard:

| statement | comparison |
|---|---|
| definitely below the FAIL line | d + u(d) < L (strict; equality is not below) |
| certified at or above it | d - u(d) >= L |
| PASS | lower bound - 1e-5 >= floor + band + guard |

These are used everywhere: static checks, the search along a stroke, the checker's bounds, reasons, actions, replay. Certified
steps and lower bounds are rounded down when they become binary numbers. `fail_line_mm` is a rounded copy for display;
`fail_line_exact_mm` is the line. u(d) steps at 1e-6 mm, so the lowest reading may decide nothing while another one does (0.99e-6 and
1.05e-6 against 1.1e-6): a check fails on a distance exactly when *some* reading is definitely below L, and that reading is
the `distance_threshold` event. With L at or below 0 there is none.

**The limiting case.** `limiting_event` is the lowest distance the core measured, at the station shown with it: both stroke ends
of every pair, the checker's closest approaches measured again, and every station the searches reached. The checker measures
only faces near the swept box: up to `search_distance_mm` (floor + the band handed to it + 1 mm) its distances are exact, above
it they are upper bounds. `closest_pose_established` is true when the lowest reading is at or below that distance: then no
station the checker sampled is closer. It is false when every reading lies above it: the closest pose of the stroke is then
not established, and the note gives the proven bound. In both cases it is a sample, not a bound: the field says that the search
looked closely there (to 0.005 mm), not that no pose is closer by less. What is proven is `lower_bound_mm`.
