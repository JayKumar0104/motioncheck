"""An independent example: a small sensor pod. Declared test geometry:
every dimension below is a demo value chosen for this example, not a product dimension. Z is up, mm.

Parts (STEP labels = the selectors `motioncheck parts` prints):
  housing      open tray: outer X 0..100, Y 0..70, Z 0..35; floor Z 0..3; walls 2.5 thick.
               -X end wall has the battery port: Y 20..47, Z 5..22 (27 x 17).
               Four standoffs, OD 6, Z 3..9, at (55,15) (85,15) (55,55) (85,55), each with a blind pilot
               hole D 2.1 from Z 9 down to Z PILOT_BOTTOM (rev A 4.0: 5.0 deep; rev B 2.0: 7.0 deep).
               A wire-guide boss inside the port, X 2.5..5.0, Y 30..37, Z BOSS_BOTTOM..23
               (rev A 20.5: 0.5 below the cartridge top; rev B 21.8: 0.8 above it).
  pcb          X 50..90, Y 10..60, Z 9..10.6, four through holes D 2.9 on the standoff axes.
  connector    tall board connector on the PCB: X 60..70, Y 25..35, Z 10.6..26.6.
  screw_1..4   M2.5 x 8 pan head (modelled plainly): head D 4.5, Z 10.6..12.3; shank D 2.5, Z 2.6..10.6 (8 under
               the head). Rev A: the tip (Z 2.6) lies 1.4 below the pilot bottom (Z 4.0): it is drawn into the
               standoff material. Rev B: 0.6 above the pilot bottom (Z 2.0).
  battery      cartridge X 6..46, Y 21..46, Z 6..21, drawn centred in its bay (held by spring contacts that are
               not modelled); withdrawn along -X through the port (1.0 clearance to every port edge).
  lid          plate X 0..100, Y 0..70, Z 35..37.5, resting on the wall tops; a stiffening rib X 55..75, Y 28..32,
               Z RIB_BOTTOM..35 (rev A 26.8: 0.2 above the connector; rev B 28.0: 1.4 above it).

Expected outcomes (derived from these numbers, before any run; see README.md):
  connector vs lid, min 0.5        rev A FAIL (0.200)       rev B PASS (1.400)
  battery withdrawal, -X 0..50,    rev A FAIL mid-stroke    rev B PASS (limiting 0.8 at the boss)
    min 0.3                          (the boss is 0.5 into the cartridge's path; both ends clear)
  screw bottoming (DFMA), screw 8  rev A FAIL (pilot 5.0 under a 1.6 board leaves 6.6 < 8)
                                   rev B PASS (8.6 available, 0.6 to the pilot bottom)

Run: bin/py examples/phase12/sensor_pod/make_sensor_pod.py [--out DIR]   (never overwrites)
"""
import os
import sys

import build123d as bd

HERE = os.path.dirname(os.path.abspath(__file__))
REV = {
    "sensor_pod_revA.step": {"pilot_bottom": 4.0, "boss_bottom": 20.5, "rib_bottom": 26.8},
    "sensor_pod_revB.step": {"pilot_bottom": 2.0, "boss_bottom": 21.8, "rib_bottom": 28.0},
}
STANDOFFS = [(55.0, 15.0), (85.0, 15.0), (55.0, 55.0), (85.0, 55.0)]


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
    housing = box(0, 0, 0, 100, 70, 35) - box(2.5, 2.5, 3, 97.5, 67.5, 36)
    housing = housing - box(-1, 20, 5, 3.5, 47, 22)                       # battery port in the -X wall
    for x, y in STANDOFFS:
        housing = housing + cyl(x, y, 3, 9, 6.0)
        housing = housing - cyl(x, y, p["pilot_bottom"], 9.5, 2.1)
    housing = housing + box(2.5, 30, p["boss_bottom"], 5.0, 37, 23)        # wire-guide boss inside the port
    pcb = box(50, 10, 9, 90, 60, 10.6)
    for x, y in STANDOFFS:
        pcb = pcb - cyl(x, y, 8, 11, 2.9)
    connector = box(60, 25, 10.6, 70, 35, 26.6)
    screws = [cyl(x, y, 2.6, 10.6, 2.5) + cyl(x, y, 10.6, 12.3, 4.5) for x, y in STANDOFFS]
    battery = box(6, 21, 6, 46, 46, 21)
    lid = box(0, 0, 35, 100, 70, 37.5) + box(55, 28, p["rib_bottom"], 75, 32, 35)
    parts = [solid(housing, "housing"), solid(pcb, "pcb"), solid(connector, "connector")]
    parts += [solid(s, f"screw_{i + 1}") for i, s in enumerate(screws)]
    parts += [solid(battery, "battery"), solid(lid, "lid")]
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
        assert bd.export_step(root, path, timestamp="2026-12-13T00:00:00"), path
        print("wrote", path)


if __name__ == "__main__":
    main(sys.argv)
