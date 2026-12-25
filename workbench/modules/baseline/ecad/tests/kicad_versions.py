"""Hand-written boards in the KiCad 6, 7, 8 and 9 s-expression syntax (the compatibility matrix's synthetic rows).

The same mechanical board is written in each syntax: a 50 x 30 mm outline with one three-point arc corner, a circular
cutout, a top-side resistor with a model, a bottom-side capacitor rotated 90 degrees with an offset and rotated model, a
non-plated M3 mounting hole and (from KiCad 7 on) a footprint keepout zone. Only the syntax differs.
"""

HEAD = {
    6: '(kicad_pcb (version 20211014) (generator pcbnew)\n',
    7: '(kicad_pcb (version 20221018) (generator pcbnew)\n',
    8: '(kicad_pcb (version 20240108) (generator "pcbnew") (generator_version "8.0")\n',
    9: '(kicad_pcb (version 20241229) (generator "pcbnew") (generator_version "9.0")\n',
}


def _id(v, n):
    return f'(tstamp 0000000{n}-0000-0000-0000-000000000000)' if v <= 7 else f'(uuid "0000000{n}-0000-0000-0000-000000000000")'


def _ref(v, ref, value, layer_silk):
    if v <= 7:
        return (f'    (fp_text reference "{ref}" (at 0 -1.5) (layer "{layer_silk}") (effects (font (size 1 1) (thickness 0.15))))\n'
                f'    (fp_text value "{value}" (at 0 1.5) (layer "F.Fab") (effects (font (size 1 1) (thickness 0.15))))\n')
    return (f'    (property "Reference" "{ref}" (at 0 -1.5 0) (layer "{layer_silk}") (uuid "aaaa{ref}"))\n'
            f'    (property "Value" "{value}" (at 0 1.5 0) (layer "F.Fab") (uuid "bbbb{ref}"))\n')


def _stroke(v):
    return "(width 0.1)" if v == 6 else "(stroke (width 0.1) (type solid))"


def board(v: int, legacy_model_at: bool = False) -> str:
    s = HEAD[v]
    s += '  (general (thickness 1.6))\n  (paper "A4")\n'
    s += '  (layers (0 "F.Cu" signal) (31 "B.Cu" signal) (44 "Edge.Cuts" user) (46 "B.CrtYd" user) (47 "F.CrtYd" user) (49 "F.Fab" user))\n'
    s += '  (setup (aux_axis_origin 10 10) (grid_origin 0 0))\n'
    if v == 9:
        s += '  (net 0 "")\n  (net 1 "GND")\n'
    st = _stroke(v)
    # outline: (10,10)-(60,10)-(60,35) arc to (55,40) - (10,40) closed; the arc is a quarter circle of radius 5
    s += f'  (gr_line (start 10 10) (end 60 10) (layer "Edge.Cuts") {st} {_id(v, 1)})\n'
    s += f'  (gr_line (start 60 10) (end 60 35) (layer "Edge.Cuts") {st} {_id(v, 2)})\n'
    s += f'  (gr_arc (start 60 35) (mid 58.535534 38.535534) (end 55 40) (layer "Edge.Cuts") {st} {_id(v, 3)})\n'
    s += f'  (gr_line (start 55 40) (end 10 40) (layer "Edge.Cuts") {st} {_id(v, 4)})\n'
    s += f'  (gr_line (start 10 40) (end 10 10) (layer "Edge.Cuts") {st} {_id(v, 5)})\n'
    s += f'  (gr_circle (center 40 25) (end 42 25) (layer "Edge.Cuts") {st} {_id(v, 6)})\n'
    model_off = '(at (xyz 0.1 0 0))' if legacy_model_at else '(offset (xyz 0 0 0))'
    # R1 top
    s += f'  (footprint "Resistor_SMD:R_0805_2012Metric" (layer "F.Cu") {_id(v, 7)}\n    (at 20 20 0)\n'
    s += _ref(v, "R1", "10k", "F.SilkS")
    s += '    (attr smd)\n'
    s += f'    (fp_rect (start -1.68 -0.95) (end 1.68 0.95) (layer "F.CrtYd") {st} {_id(v, 8)})\n'
    s += ('    (pad "1" smd roundrect (at -0.9125 0 0) (size 1.025 1.4) (layers "F.Cu" "F.Paste" "F.Mask") (roundrect_rratio 0.24)'
          + (' (net 1 "GND")' if v == 9 else '') + ')\n')
    s += '    (pad "2" smd roundrect (at 0.9125 0 0) (size 1.025 1.4) (layers "F.Cu" "F.Paste" "F.Mask") (roundrect_rratio 0.24))\n'
    s += f'    (model "${{KICAD{max(v, 6)}_3DMODEL_DIR}}/Resistor_SMD.3dshapes/R_0805_2012Metric.wrl" {model_off} (scale (xyz 1 1 1)) (rotate (xyz 0 0 0)))\n'
    s += '  )\n'
    # C1 bottom, rotated 90, model offset and rotated
    s += f'  (footprint "Capacitor_SMD:C_0603_1608Metric" (layer "B.Cu") {_id(v, 9)}\n    (at 30 30 90)\n'
    s += _ref(v, "C1", "100n", "B.SilkS")
    s += '    (attr smd)\n'
    s += f'    (fp_line (start -1.48 0.73) (end 1.48 0.73) (layer "B.CrtYd") {st} {_id(v, 10)})\n'
    s += f'    (fp_line (start 1.48 0.73) (end 1.48 -0.73) (layer "B.CrtYd") {st} {_id(v, 11)})\n'
    s += f'    (fp_line (start 1.48 -0.73) (end -1.48 -0.73) (layer "B.CrtYd") {st} {_id(v, 12)})\n'
    s += f'    (fp_line (start -1.48 -0.73) (end -1.48 0.73) (layer "B.CrtYd") {st} {_id(v, 13)})\n'
    s += '    (pad "1" smd roundrect (at -0.775 0 90) (size 0.9 0.95) (layers "B.Cu" "B.Paste" "B.Mask") (roundrect_rratio 0.25))\n'
    s += '    (pad "2" smd roundrect (at 0.775 0 90) (size 0.9 0.95) (layers "B.Cu" "B.Paste" "B.Mask") (roundrect_rratio 0.25))\n'
    s += f'    (model "${{KICAD{max(v, 6)}_3DMODEL_DIR}}/Capacitor_SMD.3dshapes/C_0603_1608Metric.wrl" (offset (xyz 0.5 0.25 0)) (scale (xyz 1 1 1)) (rotate (xyz 0 0 30)))\n'
    s += '  )\n'
    # H1 mounting hole
    s += f'  (footprint "MountingHole:MountingHole_3.2mm_M3" (layer "F.Cu") {_id(v, 14)}\n    (at 15 35)\n'
    s += _ref(v, "H1", "MountingHole", "F.SilkS")
    s += '    (attr exclude_from_pos_files exclude_from_bom)\n' if v >= 7 else '    (attr virtual)\n'
    s += '    (pad "" np_thru_hole circle (at 0 0) (size 3.2 3.2) (drill 3.2) (layers "*.Cu" "*.Mask"))\n'
    if v >= 7:
        s += ('    (zone (net 0) (net_name "") (layers "F.Cu" "B.Cu") (name "screw head") (hatch edge 0.5)'
              ' (connect_pads (clearance 0)) (min_thickness 0.25)'
              ' (keepout (tracks not_allowed) (vias not_allowed) (pads not_allowed) (copperpour not_allowed) (footprints not_allowed))'
              ' (fill (thermal_gap 0.5) (thermal_bridge_width 0.5))'
              ' (polygon (pts (xy 12 32) (xy 18 32) (xy 18 38) (xy 12 38))))\n')
    s += '  )\n)\n'
    return s
