"""Lead-side USB-mating fixtures for tests/test_usb_mating.py (independent of lanes/review2).

Frame: the plug moves +Y. Receptacle front face at Y = 0, cavity 6.9 x 1.9 (X x Z) to Y = 5,
back wall to Y = 6, tongue 4.0 x 0.6 from Y = 1 to 5. Plug shell 6.8 x 1.8, wall 0.25, Y -0.6..5.0
(drawn seated), boot 12 x 8 behind it. Enclosure wall Y -3..-1 with a 13 x 9 port opening."""
import os
import build123d as bd

C = (bd.Align.CENTER, bd.Align.MIN, bd.Align.CENTER)


def box(x, y, z, at=(0, 0, 0)):
    return bd.Box(x, y, z, align=C).moved(bd.Location(at))


def receptacle(cav=(6.9, 1.9), tongue=(4.0, 0.6), bump=None, chamfer_mouth=0.0, rib=None):
    r = box(8.0, 6.0, 2.8) - box(cav[0], 5.0, cav[1])
    if rib:                       # a thin rib hanging from the cavity ceiling: (width X, length Y, drop below ceiling)
        w, l, drop = rib
        r = r + box(w, l, drop + 0.05, (0, 3.0, cav[1] / 2 - drop + (drop + 0.05) / 2))
    if tongue:
        r = r + box(tongue[0], 4.0, tongue[1], (0, 1.0, 0))
    if bump:                      # a latch bump: a cylinder across the axis on the cavity ceiling
        rad, y, z_in = bump
        cyl = bd.Cylinder(rad, 3.0, rotation=(0, 90, 0)).moved(bd.Location((0, y, cav[1] / 2 + rad - z_in)))
        r = r + cyl
    if chamfer_mouth:
        r = bd.chamfer(r.edges().filter_by_position(bd.Axis.Y, -1e-6, 1e-6), chamfer_mouth)
    return r


def plug(shell=(6.8, 1.8), wall=0.25, front=5.0, length=5.6, offset=(0.0, 0.0), boot=(12.0, 8.0), lead_chamfer=0.0):
    sx, sz = shell
    s = box(sx, length, sz, (offset[0], front - length, offset[1])) - \
        box(sx - 2 * wall, length, sz - 2 * wall, (offset[0], front - length, offset[1]))
    if lead_chamfer:
        s = bd.chamfer(s.edges().filter_by_position(bd.Axis.Y, front - 1e-6, front + 1e-6).filter_by(
            lambda e: True), lead_chamfer) if False else _outer_chamfer(s, front, lead_chamfer)
    b = box(boot[0], 20.0, boot[1], (offset[0], front - length - 20.0, offset[1]))
    return s, b


def _outer_chamfer(s, front, c):
    edges = [e for e in s.edges().filter_by_position(bd.Axis.Y, front - 1e-6, front + 1e-6)
             if abs(abs(e.center().X) - 3.4) < 1e-6 or abs(abs(e.center().Z) - 0.9) < 1e-6]
    return bd.chamfer(edges, c)


def wall(opening=(13.0, 9.0), offset=(0.0, 0.0), ramp=0.0):
    w = box(40.0, 2.0, 20.0, (0, -3.0, 0)) - box(opening[0], 2.0, opening[1], (offset[0], -3.0, offset[1]))
    if ramp:      # chamfer the opening's lower edge on the approach face (Y = -3): a lead-in ramp
        zb = offset[1] - opening[1] / 2
        e = [x for x in w.edges() if abs(x.center().Y + 3.0) < 1e-6 and abs(x.center().Z - zb) < 1e-6
             and abs(x.center().X - offset[0]) < 1e-6]
        w = bd.chamfer(e, ramp)
    return w


def write(folder, name, children, label):
    comp = bd.Compound(children=children)
    comp.label = label
    path = os.path.join(folder, name)
    bd.export_step(comp, path, timestamp="2026-01-01T00:00:00")
    return path


def labelled(shape, label):
    shape.label = label
    return shape


def make_case(folder, *, rec=None, plug_kw=None, wall_kw=None, draw_shift=0.0, rotate_z=0.0):
    os.makedirs(folder, exist_ok=True)

    def rot(x):
        return x.rotate(bd.Axis.Z, rotate_z) if rotate_z else x
    r = labelled(rot(receptacle(**(rec or {}))), "usb_receptacle")
    w = labelled(rot(wall(**(wall_kw or {}))), "enclosure_wall")
    s, b = plug(**(plug_kw or {}))
    s = labelled(rot(s.moved(bd.Location((0, draw_shift, 0)))), "shell")
    b = labelled(rot(b.moved(bd.Location((0, draw_shift, 0)))), "boot")
    plug_node = bd.Compound(children=[s, b])
    plug_node.label = "usb_plug"
    e = write(folder, "enclosure.step", [w, r], "enclosure")
    p = write(folder, "plug.step", [plug_node], "plug_file")
    return e, p


RULE = """[check]
name = "{name}"
assembly = ["enclosure.step", "plug.step"]

[motion]
moving = ["usb_plug"]
direction = {direction}
{start_line}
travel = {travel}

[usb]
receptacle = ["usb_receptacle"]
seated_at = {seated_at}

[clearance]
min = 0.25
basis = "test threshold"
obstacles = ["*"]
"""


def rule(folder, name="usb_case", start=-30.0, travel=30.0, seated_at=0.0, extra="", direction="[0, 1, 0]",
         drop_usb=False):
    start_line = "" if start is None else f"start = {start}"
    text = RULE.format(name=name, start_line=start_line, travel=travel, seated_at=seated_at,
                       direction=direction) + extra
    if drop_usb:
        text = text.replace('[usb]\nreceptacle = ["usb_receptacle"]\nseated_at = ' + str(seated_at) + '\n', "")
    p = os.path.join(folder, name + ".toml")
    with open(p, "w") as fh:
        fh.write(text)
    return p
