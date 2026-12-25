"""Small synthetic assemblies for the unit tests (build123d; every dimension is a test value)."""
from __future__ import annotations

import os
import shutil
import tempfile

import build123d as bd

SCRATCH = os.path.join(os.path.realpath(tempfile.gettempdir()), "autoscan-tests")        # never in the module: its folder is read-only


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


class TempDir:
    def __init__(self, name):
        os.makedirs(SCRATCH, exist_ok=True)
        self.path = tempfile.mkdtemp(prefix=name + "-", dir=SCRATCH)

    def file(self, name):
        return os.path.join(self.path, name)

    def cleanup(self):
        shutil.rmtree(self.path, ignore_errors=True)


def export(parts, path, *, location=None, unit=None):
    """Export labelled solids (or labelled sub-compounds) as one STEP assembly."""
    root = bd.Compound(children=parts)
    root.label = os.path.splitext(os.path.basename(path))[0]
    if location is not None:
        root = root.moved(location)
    kw = {"timestamp": "2026-12-19T00:00:00"}
    if unit is not None:
        kw["unit"] = unit
    assert bd.export_step(root, path, **kw), path
    return path


def sub(parts, label, location=None):
    c = bd.Compound(children=parts)
    c.label = label
    if location is not None:
        c = c.moved(location)
        c.label = label
    return c


def screw(x, y, z_tip, z_head_bottom, shank_d, head_d, head_h, label):
    s = cyl(x, y, z_tip, z_head_bottom, shank_d) + cyl(x, y, z_head_bottom, z_head_bottom + head_h, head_d)
    return solid(s, label)


def export_inch(parts, path):
    """A STEP file genuinely declared in inches (OCCT writer with write.step.unit = IN: coordinates are written in
    inches and the file's length unit is INCH). build123d's export_step(unit=IN) instead writes millimetres."""
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.Interface import Interface_Static
    from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
    root = bd.Compound(children=parts)
    assert Interface_Static.SetCVal_s("write.step.unit", "INCH")
    w = STEPControl_Writer()
    try:
        w.Transfer(root.wrapped, STEPControl_AsIs)
        assert w.Write(path) == IFSelect_RetDone, path
    finally:
        Interface_Static.SetCVal_s("write.step.unit", "MM")
    return path
