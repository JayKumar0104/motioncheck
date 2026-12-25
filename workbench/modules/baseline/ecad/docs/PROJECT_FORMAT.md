# Project file (TOML)

All lengths in millimetres. Relative paths are relative to the project file. Unknown top-level keys, unknown `[checks]`
entries, unknown `[tolerances]` keys and negative requirements are setup errors (exit 3), never ignored.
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
axis = "-x"                            # board frame (+x/-x/+y/-y), or "fp:+y" in the footprint frame
profile = {kind = "rect", width_mm = 8.94, height_mm = 3.26, center_height_mm = 1.63}   # or kind = "circle", diameter_mm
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
