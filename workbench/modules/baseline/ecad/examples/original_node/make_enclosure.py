"""Enclosure for the original field sensor node (an unrelated, original electronics assembly).

Run with the checker's Python (build123d):  bin/py examples/original_node/make_enclosure.py [--variant NAME] [--out DIR]

The enclosure is built in the board frame (KiCad x, -y; z up from the board's bottom face shifted to ZB) from the
parameters below and the connector boxes of KiCad's own STEP export of the board (kicad_parts.json, written by
kicad-cli, so the enclosure does not depend on motioncheck-ecad's reading of the board). The whole assembly is then
turned 90 degrees about Z and moved so that the cavity centre is at the origin: the expected board-to-assembly
transform is T(p) = (-y - 23, x - 36, z + ZB).

Variants (controlled defects for qualification) change one parameter each; see qualification/DEFECTS.md.
"""
import argparse
import json
import os

import build123d as bd

HERE = os.path.dirname(os.path.abspath(__file__))

P = {
    "ZB": 6.0,                 # board bottom above the enclosure's bottom face
    "board_t": 1.6,
    "floor": 2.0,
    "wall": 2.0,
    "gap": 0.5,                # board edge to the inner wall (right, top, bottom edges)
    "gap_usb": 1.0,            # left edge (USB side)
    "corner_r_in": 3.5,
    "standoff_od": 6.0,
    "pilot_d": 2.5,
    "pilot_depth": 5.0,
    "holes": {"H1": [4, -4], "H2": [68, -4], "H3": [4, -42], "H4": [60, -42]},
    "usb_open": [10.0, 4.2, 1.0],          # width (along the board), height, corner radius
    "usb_center_h": 1.63,                  # above the board top (GCT USB4105 drawing: 3.26 mm tall shell)
    "jack_hole_d": 9.0,                    # round hole in the right wall for the 3.5 mm plug
    "jack_axis_h": 3.05,                   # socket axis above the board top: centre of the jack's front face (declared)
    "split_above_top": 6.7,                # base wall top above the board top
    "lid_inner_above_top": 10.5,           # lid underside above the board top
    "lid_t": 2.0,
    "rib": [42.5, 43.5, -44.0, -2.0, 2.5],  # x0, x1, y0, y1 (board frame), depth below the lid underside
    "button": [20.15, -11.25, 4.0],         # centre (board frame) and diameter of the hole over SW1
    "screw": {"d": 3.0, "len": 5.0, "head_d": 5.5, "head_h": 2.2},
    "assembly_rotation_deg": 90.0,
    "assembly_offset": [-23.0, -36.0],
}

VARIANTS = {
    "nominal": {},
    "standoff_shift": {"shift_standoff": ["H2", 0.8, 0.0]},      # H2 standoff moved +0.8 mm in board x
    "usb_opening_shift": {"usb_shift": [0.0, 0.8]},             # USB opening moved 0.8 mm up (normal to the board)
    "thick_wall_usb": {"wall_usb": 3.2},                        # left wall 3.2 mm thick (outward)
    "jack_hole_small": {"jack_hole_d": 6.0},                    # plug hole 6 mm instead of 9 mm
    "jack_hole_base_only": {"jack_hole_base_only": True},       # the plug hole is not continued into the lid
    "low_lid": {"lid_inner_above_top": 8.4},                    # lid underside 8.4 mm above the board
    "inch_units": {"scale": 1 / 25.4},                          # geometry drawn in inches but written as mm
    "symmetric_holes": {"holes": {"H1": [4, -4], "H2": [68, -4], "H3": [4, -42], "H4": [68, -42]}},
    "mirrored_holes": {"holes": {"H1": [4, -42], "H2": [68, -42], "H3": [4, -4], "H4": [60, -4]}},   # y mirrored
    "revB": {"usb_open": [10.6, 4.8, 1.0]},                     # rev B: USB opening enlarged after the rev A tolerance FAIL
}


def rrect(x0, y0, x1, y1, r):
    return bd.Pos((x0 + x1) / 2, (y0 + y1) / 2) * bd.RectangleRounded(x1 - x0, y1 - y0, r)


def build(v):
    p = json.loads(json.dumps(P))
    p.update({k: val for k, val in v.items() if k in p})
    with open(os.path.join(HERE, "kicad_parts.json")) as fh:
        kp = json.load(fh)
    ZB, t = p["ZB"], p["board_t"]
    top = ZB + t
    g, gu, w = p["gap"], p["gap_usb"], p["wall"]
    wu = v.get("wall_usb", w)
    xi0, xi1, yi0, yi1 = -gu, 72 + g, -46 - g, g
    xo0, xo1, yo0, yo1 = xi0 - wu, xi1 + w, yi0 - w, yi1 + w
    split = top + p["split_above_top"]
    lid_in = top + v.get("lid_inner_above_top", p["lid_inner_above_top"])
    # base
    outer = bd.extrude(rrect(xo0, yo0, xo1, yo1, p["corner_r_in"] + w), amount=split)
    cav = bd.Pos(0, 0, p["floor"]) * bd.extrude(rrect(xi0, yi0, xi1, yi1, p["corner_r_in"]), amount=split)
    base = outer - cav
    holes = v.get("holes", p["holes"])
    for name, (hx, hy) in holes.items():
        dx, dy = 0.0, 0.0
        if v.get("shift_standoff") and v["shift_standoff"][0] == name:
            dx, dy = v["shift_standoff"][1], v["shift_standoff"][2]
        so = bd.Pos(hx + dx, hy + dy, p["floor"]) * bd.Cylinder(p["standoff_od"] / 2, ZB - p["floor"],
                                                                align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
        pilot = bd.Pos(hx + dx, hy + dy, ZB - p["pilot_depth"]) * bd.Cylinder(p["pilot_d"] / 2, p["pilot_depth"] + 0.01,
                                                                               align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
        base = base + so - pilot
    # USB opening through the left wall, centred on the receptacle (from KiCad's export) plus any declared shift
    j1 = kp["J1"]
    yc = (j1[1] + j1[4]) / 2
    sh = v.get("usb_shift", [0.0, 0.0])
    zc = top + p["usb_center_h"] + sh[1]
    ow, oh, orr = p["usb_open"]
    cut = bd.Pos(xo0 - 1, yc + sh[0], zc) * bd.Rot(0, 90, 0) * bd.extrude(bd.RectangleRounded(oh, ow, orr), amount=wu + 2)
    base = base - cut
    # round hole in the right wall on the jack's socket axis (centre of its front face in KiCad's export)
    j2 = kp["J2"]
    jd = v.get("jack_hole_d", p["jack_hole_d"])
    jy = (j2[1] + j2[4]) / 2 if "J2_front" not in kp else kp["J2_front"][0]
    jz = top + p["jack_axis_h"] + v.get("jack_shift_z", 0.0)
    hole = bd.Pos(xi1 - 1, jy, jz) * bd.Rot(0, 90, 0) * bd.Cylinder(jd / 2, w + 2, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    base = base - hole                     # the hole straddles the parting line: it is cut in the lid below too
    # lid: skirt from the split to the lid underside, plate on top, rib under it, hole over SW1
    lid_outer = bd.Pos(0, 0, split) * bd.extrude(rrect(xo0, yo0, xo1, yo1, p["corner_r_in"] + w), amount=lid_in - split + p["lid_t"])
    lid_cav = bd.Pos(0, 0, split - 0.01) * bd.extrude(rrect(xi0, yi0, xi1, yi1, p["corner_r_in"]), amount=lid_in - split + 0.01)
    lid = lid_outer - lid_cav
    r = p["rib"]
    lid = lid + bd.Pos((r[0] + r[1]) / 2, (r[2] + r[3]) / 2, lid_in - r[4] / 2) * bd.Box(r[1] - r[0], r[3] - r[2], r[4])
    bx, by, bdm = p["button"]
    lid = lid - bd.Pos(bx, by, lid_in - 1) * bd.Cylinder(bdm / 2, p["lid_t"] + 2, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    if not v.get("jack_hole_base_only"):
        lid = lid - hole
    parts = [("base", base), ("lid", lid)]
    s = p["screw"]
    for name, (hx, hy) in holes.items():
        scr = bd.Pos(hx, hy, top - s["len"]) * bd.Cylinder(s["d"] / 2, s["len"], align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
        scr = scr + bd.Pos(hx, hy, top) * bd.Cylinder(s["head_d"] / 2, s["head_h"], align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
        parts.append((f"screw_{name}", scr))
    loc = bd.Pos(p["assembly_offset"][0], p["assembly_offset"][1], 0) * bd.Rot(0, 0, p["assembly_rotation_deg"])
    out = []
    for name, shp in parts:
        s2 = loc * shp
        if v.get("scale"):
            s2 = s2.scale(v["scale"])
        s2 = bd.Solid(s2.solids()[0].wrapped) if len(s2.solids()) == 1 else s2
        s2.label = name
        out.append(s2)
    return out, p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", default="nominal", choices=sorted(VARIANTS))
    ap.add_argument("--out", default=HERE)
    ap.add_argument("--name")
    a = ap.parse_args()
    parts, p = build(VARIANTS[a.variant])
    root = bd.Compound(children=parts)
    root.label = "field_node_enclosure"
    path = os.path.join(a.out, a.name or ("enclosure.step" if a.variant == "nominal" else f"enclosure_{a.variant}.step"))
    if os.path.exists(path):
        raise SystemExit(f"{path} exists")
    assert bd.export_step(root, path, timestamp="2026-12-19T00:00:00")
    print("wrote", path)


if __name__ == "__main__":
    main()
