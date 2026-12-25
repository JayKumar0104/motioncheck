"""A practical example: a field data logger enclosure. Original declared test
geometry: every dimension is a demo value chosen for this example, not a product dimension. Z is up, mm.

A designer's first layout (rev A) with five mistakes a real designer makes, and the repaired layout (rev B):

  D1  The housing bosses were placed from an old board outline: 0.6 mm off the PCB holes (X).
  D2  The USB-C receptacle protrudes into the end-wall window, but the window is closed above: the populated board
      cannot be lowered into the housing.
  D3  The cover's stiffening rib passes 0.2 mm over the tall electrolytic capacitor C1 (0.5 required).
  D4  The window passes only the plug's metal shell: the cable overmold meets the outer wall before the plug mates.
  D5  The 2x5 header J2 sits 2.2 mm from the axis of PCB screw 2: a 5 mm driver cannot reach the screw.

Parts (STEP labels = the selectors `motioncheck parts` prints):
  housing      open tray, outer X 0..90, Y 0..60, Z 0..30; floor Z 0..2.5; walls 2.5 thick (cavity X 2.5..87.5,
               Y 2.5..57.5). Four bosses D 6.0, Z 2.5..8.0, each with a blind pilot D 2.5 from Z 8.0 down to Z 3.0,
               at BOSS (rev A: the PCB hole pattern shifted -0.6 in X; rev B: on the hole pattern).
               USB end (+X wall, X 87.5..90): rev A a closed window Y 25.0..35.0, Z 9.1..13.36;
               rev B a slot Y 25.0..35.0, Z 9.1 up through the wall top, and an outer recess X 88.0..90,
               Y 23.3..36.7, Z 7.48..14.98 for the cable overmold.
  pcb          X 3.5..86.5, Y 3.5..56.5, Z 8.0..9.6 (1.6 thick, resting on the boss tops), four holes D 3.2 at
               HOLES (10,10) (80,10) (10,50) (80,50) (both revisions).
  usb_c        receptacle envelope X 81.1..88.5, Y 25.53..34.47, Z 9.6..12.86 (8.94 x 3.26, overhangs the board edge
               by 2.0 and reaches 1.0 into the end wall).
  c1           electrolytic capacitor D 8.0 at (45, 39), Z 9.6..23.6 (14.0 tall).
  j2           2x5 header body X 70..82.7, Z 9.6..18.1; rev A Y 12.2..17.28 (2.2 from screw 2's axis), rev B
               Y 14.0..19.08 (4.0).
  screw_1..4   M2.5 pan head at HOLES: head D 4.5, Z 9.6..11.3; shank D 2.5, Z 3.6..9.6 (drawn at the major diameter;
               in rev A the shank overlaps the offset pilot wall, as a CAD drawing of D1 would).
  cover        plate X 0..90, Y 0..60, Z 30..32.5 on the wall tops, with a rib X 20..70, Y 38..40 from Z RIB_BOTTOM to
               Z 30 (rev A 23.8: 0.2 over C1; rev B 24.8: 1.2).
  plug_shell   USB-C plug metal shell at the mated pose: X 82.5..89.1, Y 25.875..34.125, Z 10.005..12.455 (it enters
               the receptacle envelope 6.0 deep by design: mating itself is the connector vendor's domain).
  plug_boot    cable overmold at the mated pose: X 89.1..104.1, Y 23.8..36.2, Z 7.98..14.48 (12.4 x 6.5).

Run: bin/py examples/phase13/field_logger/make_field_logger.py [--out DIR]   (never overwrites)
"""
import os
import sys

import build123d as bd

HERE = os.path.dirname(os.path.abspath(__file__))
HOLES = [(10.0, 10.0), (80.0, 10.0), (10.0, 50.0), (80.0, 50.0)]
REV = {
    "field_logger_revA.step": {"boss_dx": -0.6, "usb_end": "window", "rib_bottom": 23.8, "j2_y0": 12.2},
    "field_logger_revB.step": {"boss_dx": 0.0, "usb_end": "slot", "rib_bottom": 24.8, "j2_y0": 14.0},
}


def box(x0, y0, z0, x1, y1, z1):
    return bd.Box(x1 - x0, y1 - y0, z1 - z0, align=(bd.Align.MIN,) * 3).moved(bd.Location((x0, y0, z0)))


def cyl(x, y, z0, z1, d):
    return bd.Cylinder(d / 2, z1 - z0, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)).moved(
        bd.Location((x, y, z0)))


def solid(shape, label):
    sols = shape.solids()
    assert len(sols) == 1, (label, len(sols))
    s = bd.Solid(sols[0].wrapped)
    s.label = label
    return s


def build(rev):
    p = REV[rev]
    housing = box(0, 0, 0, 90, 60, 30) - box(2.5, 2.5, 2.5, 87.5, 57.5, 31)
    for x, y in HOLES:
        bx = x + p["boss_dx"]
        housing = housing + cyl(bx, y, 2.5, 8.0, 6.0)
        housing = housing - cyl(bx, y, 3.0, 8.5, 2.5)
    if p["usb_end"] == "window":
        housing = housing - box(87.0, 25.0, 9.1, 91.0, 35.0, 13.36)
    else:
        housing = housing - box(87.0, 25.0, 9.1, 91.0, 35.0, 31.0)          # slot open through the wall top
        housing = housing - box(88.0, 23.3, 7.48, 91.0, 36.7, 14.98)        # outer recess for the overmold
    pcb = box(3.5, 3.5, 8.0, 86.5, 56.5, 9.6)
    for x, y in HOLES:
        pcb = pcb - cyl(x, y, 7.0, 10.6, 3.2)
    usb_c = box(81.1, 25.53, 9.6, 88.5, 34.47, 12.86)
    c1 = cyl(45.0, 39.0, 9.6, 23.6, 8.0)
    j2 = box(70.0, p["j2_y0"], 9.6, 82.7, p["j2_y0"] + 5.08, 18.1)
    screws = [cyl(x, y, 3.6, 9.6, 2.5) + cyl(x, y, 9.6, 11.3, 4.5) for x, y in HOLES]
    cover = box(0, 0, 30.0, 90, 60, 32.5) + box(20.0, 38.0, p["rib_bottom"], 70.0, 40.0, 30.0)
    plug_shell = box(82.5, 25.875, 10.005, 89.1, 34.125, 12.455)
    plug_boot = box(89.1, 23.8, 7.98, 104.1, 36.2, 14.48)
    parts = [solid(housing, "housing"), solid(pcb, "pcb"), solid(usb_c, "usb_c"), solid(c1, "c1"), solid(j2, "j2")]
    parts += [solid(s, f"screw_{i + 1}") for i, s in enumerate(screws)]
    parts += [solid(cover, "cover"), solid(plug_shell, "plug_shell"), solid(plug_boot, "plug_boot")]
    return parts


def main(argv):
    out = os.path.abspath(argv[argv.index("--out") + 1]) if "--out" in argv else HERE
    os.makedirs(out, exist_ok=True)
    for name in REV:
        path = os.path.join(out, name)
        if os.path.exists(path):
            sys.exit(f"{path} exists: rerun with --out SCRATCH_DIR")
        root = bd.Compound(children=build(name))
        root.label = name.removesuffix(".step")
        assert bd.export_step(root, path, timestamp="2026-12-19T00:00:00"), path
        print("wrote", path)


if __name__ == "__main__":
    main(sys.argv)
