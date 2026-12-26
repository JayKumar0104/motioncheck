# Project file (TOML)

All lengths in millimetres. Relative paths are relative to the project file. A key or a table that is not known, wherever it stands, is a setup
error (exit 3) that names the table, the key and the nearest known one; so is a state that is not declared, and an impossible number: every
`_mm`, `_deg` and `_s` value is a finite number, tolerances, minimums and the band are not negative, and sizes, lengths and reaches are more than
zero. Only coordinates and offsets have a sign (`face_mm`, `lateral_mm`, `center_mm`, `center_height_mm`, `seat_gap_mm`, `engagement_mm`, the
datums of a `[[mate]]`). "All keys" below is the whole list.

A check without a `min_mm` asks for 0 mm (`screw_access`: 0.1 mm): what passes only does not overlap. Every finding of it says so (`no_minimum`).
`perimeter` and `components` also run when the project has no table for them.

A worked example: `examples/original_node/node.toml`.

```toml
[project]
name = "field_node_revA"
design_revision = "A"                  # carried into the result (pairing with Circuitique results)

[inputs]
board = "node.kicad_pcb"
enclosure = "enclosure.step"           # or a list; all files are merged into one assembly
[inputs.paths]                         # optional 3D model path variables (override KiCad's)
KICAD10_3DMODEL_DIR = "/path/to/3dmodels"

[board]
thickness_mm = 1.6                     # override the board file (declared)
seat = "physical"                      # or "kicad_export": seat top parts 0.005 mm lower, as KiCad 10's STEP export
courtyard_height_mm = 5.0              # extrude courtyards of modelless parts to this height (courtyard evidence)
hole_kinds = ["mounting", "tooling", "locating"]   # holes cut into the board solid

[registration]
method = "auto"                        # auto | board_solid | holes | points | explicit
tolerance_mm = 0.05
mount_side = "bottom"                  # which board face rests on the supports (holes method)
holes = ["H1", "H2", "H3"]             # holes used by the holes method (default: all mounting holes)
board_solid = "selector"               # restrict the board_solid method to one solid
pairs = [{board = "H1", assembly = [x, y, z]}, {board = [x_kicad, y_kicad], assembly = [...]}, ...]
transform = {translate = [x, y, z], rotate_deg = [rx, ry, rz], order = "xyz"}   # or matrix = [[...]]
expect = {translate = [...], rotate_deg = [...]}   # cross-check the result against a declared placement
choose = 1                             # resolve an ambiguous registration to alternative 1 (declared)

[roles]                                # selectors: exact path, last name, glob, "@2:" for file 2
board = [...]; board_parts = [...]; modules = [...]; fasteners = [...]; ignore = [...]; enclosure = [...]

[states.service]
absent = ["*/lid"]                     # parts removed in this state
description = "lid off"

[components.BZ1]                       # per-part declarations (override the board file's models)
envelope = [{kind = "cylinder", base = [x, y, z], axis = [0, 0, 1], diameter = 12.0, height = 9.5},
            {kind = "box", min = [x, y, z], max = [x, y, z]}]     # footprint frame, Z away from the board
model = "part.step"                    # exact model; placement = {translate, rotate_deg} in the footprint frame
step = "assembly selector"             # use solids of the assembly as this part's geometry
no_body = true                         # declared: nothing above the copper
height_mm = 11.0                       # courtyard extrusion height for this part
exclude_models = true                  # ignore the board file's models
basis = "datasheet ..."                # recorded with the declaration

[tolerances]
board_position_mm = [0.1, 0.1, 0.0]
enclosure_profile_mm = 0.1
component_profile_mm = 0.0
board_outline_mm = 0.0
board_thickness_mm = 0.0
hole_position_mm = 0.0
hole_diameter_mm = 0.0
mount_position_mm = 0.0
basis = "why these values"

[checks]
band_mm = 0.005
[checks.perimeter]       min_mm = 0.2
[checks.components]      min_mm = 0.2
[checks.lid]             min_mm = 0.3; parts = ["*/lid"]
[checks.underside]       min_mm = 1.0; tht_protrusion_mm = 1.5
[checks.mounting]        screw_diameter_mm = 3.0; min_radial_mm = 0.05; seat_tolerance_mm = 0.05
[checks.support]         min_supports = 3; connectors = ["J1"]
[checks.screw_access]    head_diameter_mm = 5.5; head_height_mm = 2.2; tool_diameter_mm = 6; tool_length_mm = 40; state = "service"
[checks.install]         board_direction = "+z"; travel_mm = 25; state = "service"; min_mm = 0.1
[checks.keepouts]        regions = [{name = "...", polygon = [[x, y], ...], max_height_mm = 7.5}]

[[connector]]
ref = "J1"
axis = "-x"                            # board frame (+x/-x/+y/-y, or [x, y, 0]), or "fp:+y" in the footprint frame; connectors plugged from above are not supported
profile = {kind = "rect", width_mm = 8.94, height_mm = 3.26, center_height_mm = 1.63}   # or kind = "circle", diameter_mm
face_mm = 3.7                          # the mating face from the footprint origin along the axis; needed, like lateral_mm and center_height_mm, without an exact model
min_mm = 0.25
reach_mm = 12.0
plug = {kind = "rect", width_mm = 12.35, height_mm = 6.5, length_mm = 25, seat_gap_mm = 2.9, travel_mm = 20, min_mm = 0.2}

[[mate]]
name = "Pico on J5"
board = "J5"
module = ["assembly selector"]
axis = "+z"                            # board frame, from the board connector toward the module
engagement_mm = [-0.05, 0.05]
lateral_tolerance_mm = 0.2
board_ref = {face = "model" | "pads", axis_offset_mm = 0.0, height_mm = 2.54}
module_ref = {axis_offset_mm = 0.0, height_mm = 2.72}
unverified_datums = "why the datums are unverified (makes the mate INCONCLUSIVE at best)"
```

## All keys

`*` stands for a name of your own; `connector`, `mate`, `adjust`, `registration.pairs`, `components.*.envelope` and `checks.keepouts.regions` are
lists of tables. Notes for people are allowed in every table and no result rests on them: `basis` (copied into the result), `name`, `title`,
`description`, `note`, `notes`, `source`, `provenance`, and `kind` in a `[[connector]]`.

| Table | Keys |
|---|---|
| `(top level)` | `adjust` `board` `checks` `components` `connector` `inputs` `mate` `project` `registration` `roles` `states` `tolerances` |
| `project` | `design_revision` `name` |
| `inputs` | `board` `enclosure` `paths` |
| `board` | `courtyard_height_mm` `hole_kinds` `seat` `thickness_mm` |
| `registration` | `board_solid` `choose` `expect` `holes` `method` `mount_side` `normal` `pairs` `tolerance_mm` `transform` |
| `registration.pairs` | `assembly` `board` |
| `registration.transform` | `kicad_frame` `matrix` `order` `rotate_deg` `translate` |
| `registration.expect` | `kicad_frame` `matrix` `order` `rotate_deg` `translate` |
| `roles` | `board` `board_parts` `enclosure` `fasteners` `ignore` `modules` |
| `states.*` | `absent` |
| `components.*` | `envelope` `exclude_models` `height_mm` `model` `no_body` `placement` `step` |
| `components.*.placement` | `rotate_deg` `translate` |
| `components.*.envelope` | `axis` `base` `diameter` `height` `kind` `max` `min` |
| `tolerances` | `board_outline_mm` `board_position_mm` `board_thickness_mm` `component_profile_mm` `enclosure_profile_mm` `hole_diameter_mm` `hole_position_mm` `mount_position_mm` |
| `checks` | `available_height` `band_mm` `board_interference` `components` `install` `keepouts` `lid` `mcad_board` `mounting` `perimeter` `revision` `screw_access` `support` `underside` |
| `checks.board_interference` | `state` |
| `checks.perimeter` | `min_mm` `search_mm` `state` |
| `checks.components` | `allow_contact` `min_mm` `parts` `state` |
| `checks.lid` | `min_mm` `parts` `state` |
| `checks.underside` | `min_mm` `parts` `state` `tht_protrusion_mm` |
| `checks.available_height` | `max_mm` `refs` `state` |
| `checks.mounting` | `axis_angle_tol_deg` `head_diameter_mm` `holes` `min_radial_mm` `require_seat` `required` `screw_diameter_mm` `search_radius_mm` `seat_tolerance_mm` `state` |
| `checks.support` | `connectors` `extra_supports` `min_supports` `seat_tolerance_mm` |
| `checks.screw_access` | `entry` `head_diameter_mm` `head_height_mm` `holes` `min_mm` `state` `states` `tool_diameter_mm` `tool_length_mm` |
| `checks.install` | `board_direction` `direction` `ignore` `min_mm` `modules_ride` `seat_free_mm` `state` `time_budget_s` `travel_mm` |
| `checks.keepouts` | `regions` |
| `checks.keepouts.regions` | `allow` `circle` `max_height_mm` `polygon` `side` |
| `checks.keepouts.regions.circle` | `around` `radius_mm` `x` `y` |
| `checks.mcad_board` | `position_tolerance_mm` |
| `checks.revision` | none |
| `connector` | `axis` `expect_wall` `face_mm` `inset_mm` `min_mm` `module` `module_body` `plug` `plug_min_mm` `profile` `reach_mm` `ref` `require_plug` `section_depth_mm` `state` `time_budget_s` `wall_probe_mm` |
| `connector.profile` | `center_height_mm` `center_mm` `diameter_mm` `height_mm` `kind` `lateral_mm` `width_mm` |
| `connector.plug` | `diameter_mm` `frame` `height_mm` `kind` `length_mm` `min_mm` `preset` `rotate_deg` `seat_gap_mm` `select` `step` `translate` `travel_mm` `width_mm` |
| `mate` | `axis` `board` `board_ref` `engagement_mm` `lateral_tolerance_mm` `module` `module_ref` `unverified_datums` |
| `mate.board_ref` | `axis_offset_mm` `face` `height_mm` `lateral` `lateral_offset_mm` |
| `mate.module_ref` | `axis_offset_mm` `height_mm` `lateral_offset_mm` |
| `adjust` | `parts` `translate` |
