"""Small fixtures for the backend adapter tests (original demo geometry; every dimension is declared here).

Run with the CAD interpreter (build123d 0.13), never overwrites an existing file unless --force:

    $MOTIONCHECK_PYTHON -B out/fixtures/make_fixtures.py [--out DIR] [--force]

pin_in_bore_rotated.step   AutoScan pin engagement (module note 3.3, N1/FF3): a 40 x 40 x 20 mm `block` with a
                           through bore D 6.4 along its local Z, and a plain `pin` D 6.0 x 30 mm on the bore axis
                           (0.2 mm radial clearance, 5 mm proud on each side, touching nothing). The whole assembly is
                           turned 37 degrees about (1, 1, 0) and moved to (12, -7, 5): the pin's axis is oblique to
                           every world axis. Expected from AutoScan: the pin unit has a candidate direction along the
                           bore axis, and the pin is not read as trapped (no C11 `potentially_trapped` naming it).
variants.step              AutoScan intentional variants (C13 `near_identical_parts`, module note 7 "C13 flags
                           deliberate variants too"): a 120 x 40 x 5 `base` plate with two L brackets standing on it,
                           `bracket_std` (flange 3.00 mm thick) and `bracket_hd` (flange 3.06 mm thick): same face
                           types, volume within 2 %. Expected: a C13 review finding with an acknowledgment proposal;
                           acknowledged with a reason, a rescan keeps it listed at P4, labelled.
drawer_rotated.step        Reproduction of a documented AutoScan limit (module note 7: "In-plane sliding directions
                           of planar contacts are not candidates. A rail, key or drawer that can only slide along a
                           direction oblique to the world axes (a rotated file) may read as undecided, or as
                           potentially trapped (C11, P2)"): a 60 x 30 x 20 `housing` with a 20 x 12 mm tunnel along
                           its local X, and a 50 x 19.8 x 11.8 `drawer` resting on the tunnel floor (0.1 mm per side,
                           0.2 mm above), the assembly turned 30 degrees about Z. Not used by the tests (it records a
                           limit, it is not an expectation); see REPORT.md.
box_item_transform.3mf     Printability 3MF build item with an instance transform: a 20 x 10 x 5 mm box mesh,
                           build item rotated +90 degrees about Z and translated (30, 40, 0) (3MF row-vector
                           convention). Expected posed part size 10 x 20 x 5 mm and the transform reported.
"""
from __future__ import annotations

import argparse
import io
import math
import os
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
STAMP = "2026-12-19T00:00:00"


def _bd():
    import build123d as bd
    return bd


def labelled(shape, label):
    sols = shape.solids()
    assert len(sols) == 1, (label, len(sols))
    s = sols[0]
    s.label = label
    return s


def pin_in_bore(bd):
    block = bd.Box(40, 40, 20) - bd.Cylinder(3.2, 20)          # centred at the origin; bore along local Z
    pin = bd.Cylinder(3.0, 30)                                 # on the bore axis, 5 mm proud on each side
    axis = bd.Axis((0, 0, 0), (1 / math.sqrt(2), 1 / math.sqrt(2), 0))
    loc = bd.Location((12, -7, 5))
    parts = []
    for shp, name in ((block, "block"), (pin, "pin")):
        s = labelled(shp, name)
        s = s.rotate(axis, 37).moved(loc)
        s.label = name
        parts.append(s)
    return parts


def l_bracket(bd, flange_t):
    # L bracket: foot 30 x 20 x 3 on the plate, upright flange 30 x flange_t x 25; one hole in the foot, one in the flange
    foot = bd.Box(30, 20, 3, align=(bd.Align.MIN,) * 3)
    flange = bd.Box(30, flange_t, 25, align=(bd.Align.MIN,) * 3)
    body = foot + flange
    body -= bd.Cylinder(2.0, 3, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)).moved(
        bd.Location((15, 12, 0)))
    body -= bd.Cylinder(2.0, flange_t, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)).moved(
        bd.Location((15, 0, 15), (-90, 0, 0)))
    return body


def variants(bd):
    base = bd.Box(120, 40, 5, align=(bd.Align.MIN,) * 3)
    std = l_bracket(bd, 3.00).moved(bd.Location((10, 10, 5)))
    hd = l_bracket(bd, 3.06).moved(bd.Location((75, 10, 5)))
    return [labelled(base, "base"), labelled(std, "bracket_std"), labelled(hd, "bracket_hd")]


def drawer(bd):
    housing = bd.Box(60, 30, 20, align=(bd.Align.MIN,) * 3) - bd.Box(60, 20, 12, align=(bd.Align.MIN,) * 3).moved(
        bd.Location((0, 5, 4)))
    drw = bd.Box(50, 19.8, 11.8, align=(bd.Align.MIN,) * 3).moved(bd.Location((5, 5.1, 4)))
    out = []
    for shp, name in ((housing, "housing"), (drw, "drawer")):
        s = labelled(shp, name).rotate(bd.Axis.Z, 30)
        s.label = name
        out.append(s)
    return out


def box_3mf():
    v = [(0, 0, 0), (20, 0, 0), (20, 10, 0), (0, 10, 0), (0, 0, 5), (20, 0, 5), (20, 10, 5), (0, 10, 5)]
    t = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6),
         (3, 0, 4), (3, 4, 7)]
    verts = "".join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x, y, z in v)
    tris = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in t)
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n'
           '<model unit="millimeter" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
           f'<resources><object id="1" type="model" name="box20x10x5"><mesh><vertices>{verts}</vertices>'
           f'<triangles>{tris}</triangles></mesh></object></resources>'
           '<build><item objectid="1" transform="0 1 0 -1 0 0 0 0 1 30 40 0"/></build></model>')
    ct = ('<?xml version="1.0" encoding="UTF-8"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/'
          'content-types"><Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-'
          '3dmodel+xml"/><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships'
          '+xml"/></Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/package/'
            '2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.'
            'com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in (("[Content_Types].xml", ct), ("_rels/.rels", rels), ("3D/3dmodel.model", xml)):
            zi = zipfile.ZipInfo(name, date_time=(2026, 12, 19, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(zi, data)
    return buf.getvalue()


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=HERE)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    bd = _bd()
    made = []
    for name, build in (("pin_in_bore_rotated.step", pin_in_bore), ("variants.step", variants),
                        ("drawer_rotated.step", drawer)):
        path = os.path.join(a.out, name)
        if os.path.exists(path) and not a.force:
            print(f"exists, kept: {path}")
            continue
        root = bd.Compound(children=build(bd))
        root.label = name.removesuffix(".step")
        assert bd.export_step(root, path, timestamp=STAMP), path
        made.append(path)
    path = os.path.join(a.out, "box_item_transform.3mf")
    if not os.path.exists(path) or a.force:
        with open(path, "wb") as fh:
            fh.write(box_3mf())
        made.append(path)
    for p in made:
        print(f"wrote {p} ({os.path.getsize(p)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
