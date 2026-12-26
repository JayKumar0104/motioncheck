# Checks

All checks run in the assembly (STEP) frame after registration. Distances are taken between the B-rep solids (OpenCASCADE `BRepExtrema`),
never on a mesh, and where a part is curved they are held against a search that proves the closest place ([VERDICTS.md](VERDICTS.md),
"Distances"). Overlaps are the kernel's Boolean common volumes above 0.001 mm³. "Exact" below means computed on these solids.

| Check | Project table | What is measured | Requirement keys |
|---|---|---|---|
| `board_interference` | `[checks.board_interference]` | the exact board solid (outline, cutouts, mounting/tooling/locating holes, thickness) against every enclosure, fastener and module solid; contact is allowed, shared volume is interference; judged as drawn, without the float | `state` |
| `perimeter` | `[checks.perimeter]` | each outline primitive's edge face (and cutout faces) to the enclosure material inside the board's thickness band, wherever the float across the board and the tolerances can bring that band (what lies behind a face that the board rests on does not count, nor what reaches less than 0.001 mm into the band, or less than 0.02 mm while it is under or over the board) | `min_mm`, `search_mm`, `state` |
| `components` | `[checks.components]` | every part's bodies to every enclosure, fastener and module solid (tall parts against ribs, bosses, walls, keys) | `min_mm`, `state`, `allow_contact = [[ref_glob, solid], ...]` |
| `lid` | `[checks.lid]` | the part of each body **above** the board's top face to the selected parts (usually the lid) | `min_mm`, `state`, `parts = [selectors]` |
| `underside` | `[checks.underside]` | the part of each body **below** the board's bottom face (bottom-side parts, leads) to every obstacle; `tht_protrusion_mm` adds declared lead cylinders under through-hole parts without an exact model | `min_mm`, `state`, `tht_protrusion_mm` |
| `available_height` | `[checks.available_height]` | exact headroom over each listed part's region (default: parts that are missing or approximate) from a Boolean with the enclosure | `refs`, `max_mm`, `state` |
| `mounting` | `[checks.mounting]` | per mounting hole: the coaxial mount (boss, standoff, pilot, screw cylinders) within `search_radius_mm`, axis offset, radial clearance `(hole - screw)/2 - offset`, seating gap of the board's bottom face to the support face (no support face found: INCONCLUSIVE unless `require_seat = false`) | `screw_diameter_mm`, `min_radial_mm`, `seat_tolerance_mm`, `holes`, `required` |
| `support` | `[checks.support]` | seated supports (from `mounting`), at least `min_supports`, the outline centroid inside the support polygon, farthest board point from a support, connector lever arms | `min_supports`, `connectors`, `extra_supports` |
| `screw_access` | `[checks.screw_access]` | a declared head cylinder on the board face at each mounting hole and a declared driver cylinder above it, against parts and the enclosure in a declared state | `head_diameter_mm`, `head_height_mm`, `tool_diameter_mm`, `tool_length_mm`, `entry`, `state`, `min_mm` |
| `connector_access` | `[[connector]]` | an access prism: the connector's profile (declared, or the box of an exact section 0.3 mm behind its mating face) extruded from the mating face outward along the axis for `reach_mm`, against the enclosure; plus exact ray measurements of the opening's side margins (information) | `ref`, `axis` (`+x`/`-y`/`fp:+y`), `profile`, `face_mm`, `min_mm`, `reach_mm`; the axis lies in the plane of the board |
| `plug_insertion` | `plug = {...}` in a `[[connector]]` | a certified straight-line sweep of the declared plug overmold (box, cylinder or STEP) from its seated pose (`seat_gap_mm` from the mating face) outward for `travel_mm` | `width_mm`/`height_mm` or `diameter_mm`, `length_mm`, `seat_gap_mm`, `travel_mm`, `min_mm` |
| `install` | `[checks.install]` | a certified straight-line sweep of the populated board (board solid, all bodies, riding modules) along a declared direction against the enclosure in a declared state (fasteners are out for the path); the first `seat_free_mm` (default requirement + 0.05) from the seat are not checked; parts without geometry are listed and make the result INCONCLUSIVE | `board_direction` or `direction`, `travel_mm`, `state`, `min_mm`, `modules_ride`, `ignore` |
| `keepouts` | `[checks.keepouts]` | KiCad rule areas that forbid footprints against courtyards; declared regions (polygon in KiCad coordinates, or a circle around a footprint) with a maximum height, against exact bodies (Boolean) | `regions = [{name, polygon or circle, side, max_height_mm, allow}]` |
| `module_mate` | `[[mate]]` | a plug-in module's datum (its solids' extent toward the board connector) against the board connector's datum (its model's extreme along the axis, or its pads plus a declared offset): axial engagement and lateral offsets | `board`, `module`, `axis`, `engagement_mm`, `lateral_tolerance_mm`, `board_ref`, `module_ref`, `unverified_datums` |
| `mcad_board` | `[checks.mcad_board]` | when the assembly contains a board: whether its solid matches this KiCad board's holes and outline, and whether its component solids sit where this board's models are | `position_tolerance_mm` |
| `revision` | (always) | the board's mechanical fingerprint against the project's lock file (`mcecad pin`): changed categories and the list of moved parts and holes | |

## Tolerances per check

| Check | Declared tolerances applied |
|---|---|
| perimeter | board outline, enclosure profile, board float; the board thickness widens the band |
| components, lid, underside | enclosure profile, component profile, board thickness, board float |
| connector_access | enclosure profile, board thickness, board float (the prism moves with the board) |
| plug_insertion | enclosure profile, board thickness, board float: a nominal sweep (a violation is FAIL) and a sweep at the requirement plus the stack (PASS) |
| screw_access | enclosure limits: enclosure profile, board thickness and board float; part limits: component profile |
| mounting | hole position, hole diameter, mount position |
| board_interference | none: as drawn |
| install | none: the sweep is evaluated at the nominal installed pose (supports touch at the seat, so surface offsets there are meaningless); the reported minimum is nominal |

Details: a declared access profile is centred (laterally and in height) on the exact section of
the connector 0.3 mm behind its mating face (the declared one, with `face_mm`), else on its body box, else on the footprint anchor, unless `center_mm`,
`lateral_mm` or `center_height_mm` is declared. Only an exact model says where the opening is. For a part with less (an envelope, a courtyard,
no model) the check proves nothing until `face_mm`, the profile's size, its place beside the axis (`lateral_mm`) and its height over the board
(`center_height_mm`, or `center_mm` for both) are declared: INCONCLUSIVE `opening_not_located` names what is missing. A mounting seat gap beyond `seat_tolerance_mm` on exact faces is FAIL
`not_seated`. A board whose fingerprint differs from the pin is INCONCLUSIVE `board_revision_changed` in the revision
check (the other checks still run, on the current board). Fasteners are obstacles for board interference, component,
lid and underside clearances and connector access; not for perimeter (the band at the board's edge holds only enclosure
and module material), screw access (the screw is the subject) or installation (fasteners go in afterwards).

A finding of these checks names every solid of the assembly that it did not look at, with the reason, under `information.not_checked`:
absent in the state, left out by `ignore`, not among the `parts` of the check, a declared contact, a role the check does not look at, or no closed
solid. The terminal and the page repeat it. The board, the parts on it and what moves with it are the subject and are not named there.

The board float uses the Lipschitz bound first, then the closest place that a search over the float finds, measured exactly (FAIL
`fails_within_tolerance` when it violates), then Lipschitz cells over every obstacle the tolerances could bring within the requirement.

How far a check looks for obstacles follows from what it asks for: the minimum, the band, the float and every tolerance that applies, and some
millimetres more. "Nothing within X mm" is about the parts as drawn. A `proved_bound_mm` holds for everything, also for what was too far away to be measured.

The search looks at every nearby face of an obstacle by itself, so it knows the walls of an enclosure that is one solid. A finding that is
no PASS names the wall that comes closest: the points, the shift of the board, the margin, the direction and the amount are those of that
wall at that shift, and every other wall that is too close somewhere in the float is named after it with its own amount. A wall that keeps the minimum at every
shift that was looked at, while the cells could not prove it, is said to be that, not too close. A direction and an amount are given only where a flat plane
across that direction is measured to lie between the whole part and the wall as drawn. Around a corner, in a bore or between two legs of a
part there is none: the wall, the place and the gap are named, and that nothing sure is known. It is the closest
place that was *found*: nothing proves that no shift brings the parts closer, and no PASS rests on it.

## Straight-line sweeps

A sweep certifies clearance along a whole stroke: distances at evaluated poses bound every pose between them
(distance changes by at most 1 mm per mm of travel), and intervals are refined until the bound proves the requirement,
an evaluated pose violates it (FAIL with a violating pose), or the budget runs out (INCONCLUSIVE `coverage_gap`). A pair with a curved part is
then asked once more, over the whole stroke at once, and only that answer counts. `min_distance_mm` is the smallest evaluated distance;
`proved_lower_bound_mm` holds at every pose, and is null when a stretch was not settled. Obstacles are cropped to the swept region plus a margin; the cropped distance, capped at the margin,
is a valid lower bound and equals the true distance below the margin.

## Registration

`[registration] method`: `auto` (board solid, then mounting holes), `board_solid`, `holes`, `points`, `explicit`. The
board-solid and hole methods always run as cross-checks: a declared placement (explicit or points) that matches none of
the evidence's placements (within 5 x `tolerance_mm`, at least 0.1 mm) is a `conflict` (`explicit_contradicted`) and
blocks the checks; one that matches one placement of an ambiguous fit selects it.

* `holes`: the board's mounting holes against coaxial cylinder groups of the enclosure; candidate support heights come
  from planar faces facing the board with a circular edge coaxial with the axis (boss, standoff or pilot faces), and a
  height is accepted only if the exact board solid rests there without sharing volume with an enclosure solid.
  Fasteners never constrain the board. Symmetric hole patterns give several placements: `ambiguous`. With four or more
  holes, a single mount out of place is reported (`hole_outlier`) and the board is registered on the others when they
  agree within 0.05 mm. A pattern that fits only mirrored is `mirrored`; one that fits only after a unit factor
  (25.4, 10, 1000, 2.54 or their inverses) is `unit_mismatch`.
* `board_solid`: a thin plate-like solid matched by its round holes and outline; reports the thickness difference
  (KiCad 10's STEP export models a 1.51 mm substrate for a 1.6 mm stackup).
* `points`: three or more declared pairs; similarity fit reports a scale (unit errors) and reflections.
* `explicit`: `transform = {translate, rotate_deg, order}` or `matrix`; reflections and scales are rejected.
* `choose = k` resolves an ambiguous registration to alternative k (declared).
* A whole-enclosure size check flags an enclosure 5x smaller or 20x larger than the board as `unit_mismatch`.

## Roles

Solids are `enclosure` (default), `board`, `board_parts`, `modules`, `fasteners` or `ignore`. Declared roles come first
(`[roles]`). Otherwise: the registered board solid is `board`; solids whose names say screw/bolt/nut/washer/rivet/insert
are `fasteners` (standoffs, spacers and bosses stay `enclosure`); solids on the board that match a KiCad component's
model box, or sit over a modelless component's region on its side, are `board_parts`. Every role is listed with its
basis in the result (`roles`).
