"""Addendum to the Phase 17 analytic cases: solids that end up inside each other. Pure geometry and requirements as decimal
strings, nothing computed by any engine and no expected answer (derive17b.py computes the answers in exact fractions).

The kernel measures the distance between boundaries. A peg completely inside the region a cube sweeps, or inside the cube
itself, has a positive distance to that boundary although the two share material. A peg in a tunnel, in a cup or in a closed
void is inside the outer box but outside the material, and stays clear. Every solid is a union of boxes with disjoint
interiors in the case's own frame (as cases17.py); `products` names roles that are written as one product with several solids.
"""
from __future__ import annotations

from cases17 import FRAMES, NX, PX, box, mv, st  # noqa: F401  (FRAMES is read by the fixture maker)

CUBE = [box(lx="4", ly="4", lz="4")]


def peg(x="10", y="1.2", z="1.1", lx="1.5", ly="1.5", lz="1.5"):
    return [box(x, y, z, lx, ly, lz)]


def frame_x(x0, x1, hole=("1", "5"), outer="6"):
    """Four walls around a square hole along x, x0 <= x <= x1."""
    from decimal import Decimal as D
    a, b = D(hole[0]), D(hole[1])
    lx, o = D(x1) - D(x0), D(outer)
    return [box(x0, "0", "0", lx, a, o), box(x0, b, "0", lx, o - b, o), box(x0, a, "0", lx, b - a, a),
            box(x0, a, b, lx, b - a, o - b)]


CUP = [box("0", "0", "0", "1", "6", "6")] + frame_x("1", "4")            # closed at the back, open towards +x
TUBE = frame_x("0", "4")                                                  # open at both ends
HOLLOW = [box("0", "0", "0", "1", "6", "6"), box("5", "0", "0", "1", "6", "6")] + frame_x("1", "5")     # a closed void
PIN = [box("10", "2.5", "2.4", "1", "1", "1")]                            # 1.4 mm from the nearest wall of the hole
LOOSE = [box("2.5", "2.5", "2.4", "1", "1", "1")]                         # lies in the void


def swallow_sheet():
    return {
        # the cube is wide enough to take the whole peg: contact at 6, inside it from 7.5 to 10, clear again from 11.5
        "peg": mv({"a": CUBE, "b": peg()}, "a", "b", PX, "0", "30"),
        "peg_wall": mv({"a": CUBE, "b": peg(), "c": [box("28", "0", "0", "1", "4", "4")]}, "a", ["b", "c"], PX, "0", "25"),
        "peg_end": mv({"a": CUBE, "b": peg()}, "a", "b", PX, "0", "8.3"),                     # the stroke ends with it inside
        "peg_neg": mv({"a": CUBE, "b": peg()}, "a", "b", PX, "0", "30", F="0.002"),           # only a volume can fail
        "rev": mv({"a": CUBE, "b": peg("-11.5")}, "a", "b", NX, "0", "30"),
        "off": mv({"a": CUBE, "b": peg("10.0000003")}, "a", "b", PX, "0.0000004", "29.9999996"),
        "off_n": mv({"a": CUBE, "b": peg("-7.5000003")}, "a", "b", NX, "-4.0000004", "20.0000004"),
        "group": mv({"a": [box(y="12")], "m": CUBE, "b": peg(), "c": [box("28", "12")]}, ["a", "m"], ["b", "c"], PX, "0", "29"),
        # a plate thinner than the peg: no single pose has the peg inside, the swept region has
        "plate": mv({"a": [box(lx="0.04", ly="4", lz="4")], "b": peg()}, "a", "b", PX, "0", "30"),
        # a speck far smaller than any regular step, met by a thin plate: the overlap lasts 0.08 mm of 30
        "speck": mv({"a": [box(lx="0.04", ly="4", lz="4")], "b": peg(lx="0.04", ly="0.04", lz="0.04")}, "a", "b", PX, "0", "30",
                    F="0.002"),
        "speck_low": mv({"a": [box(lx="0.04", ly="4", lz="4")], "b": peg(lx="0.04", ly="0.04", lz="0.04")}, "a", "b", PX,
                        "0", "30", F="0.0062"),
        # 0.0005 mm of material on the four sides
        "flush": mv({"a": CUBE, "b": peg(y="0.0005", z="0.0005", ly="3.999", lz="3.999")}, "a", "b", PX, "0", "30"),
        "flush_low": mv({"a": CUBE, "b": peg(y="0.0005", z="0.0005", ly="3.999", lz="3.999")}, "a", "b", PX, "0", "30",
                        F="0.0062"),
        # the same clearance in a bore: beside the material, not in it
        "bore": mv({"a": [box("0", "1.0005", "1.0005", "1", "3.999", "3.999")], "b": frame_x("-3", "6")}, "a", "b", PX, "0", "2",
                   F="0.0062"),
        # one product with two solids: the first stands beside the path, the second in it
        "two": mv({"a": CUBE, "b": [box("10", "20", "0")], "b2": peg()}, "a", ["b", "b2"], PX, "0", "30",
                  products={"b": ["b", "b2"]}),
        # hollow movers: a cup hits with its back wall, late; a void hits the part it carries
        "cup": mv({"a": CUP, "b": PIN}, "a", "b", PX, "0", "30"),
        "cup_ok": mv({"a": CUP, "b": PIN}, "a", "b", PX, "0", "6.9000004"),
        "tunnel": mv({"a": TUBE, "b": PIN}, "a", "b", PX, "0", "30"),
        "tunnel_n": mv({"a": TUBE, "b": [box("-7", "2.5", "2.4", "1", "1", "1")]}, "a", "b", NX, "-0.0000004", "29.9999996"),
        "void_ok": mv({"a": HOLLOW, "b": LOOSE}, "a", "b", PX, "0", "0.8"),
        "void_hit": mv({"a": HOLLOW, "b": LOOSE}, "a", "b", PX, "0", "4"),
        # the obstacle is the larger one
        "into": mv({"a": [box("0", "1.5", "1.5")], "b": [box("10", "0", "0", "6", "4", "4")]}, "a", "b", PX, "0", "30"),
        "out_of": mv({"a": [box("0", "1.5", "1.5")], "b": [box("-2", "0", "0", "6", "4", "4")]}, "a", "b", PX, "0", "12"),
        "within": mv({"a": [box("2", "2.5", "2.5")], "b": [box("0", "0", "0", "1", "6", "6"), box("9", "0", "0", "1", "6", "6")] +
                      frame_x("1", "9")}, "a", "b", PX, "0", "4.9999996"),
        "beside": mv({"a": CUBE, "b": peg(y="4.6")}, "a", "b", PX, "0", "30", pass_margin="0.003"),
    }


def static_sheet():
    flush = [box("0.0005", "0.0005", "0.0005", "3.999", "3.999", "3.999")]
    around = [box("1", "1", "1", "4", "4", "4")]                            # material around the void of the other
    core = [box("0", "0", "0", "2", "6", "6"), box("4", "0", "0", "2", "6", "6")] + frame_x("2", "4", ("2", "4"))
    inner = [box("1", "1", "1", "1.5", "4", "4"), box("3.5", "1", "1", "1.5", "4", "4"),
             box("2.5", "1", "1", "1", "1.5", "4"), box("2.5", "3.5", "1", "1", "1.5", "4"),
             box("2.5", "2.5", "1", "1", "1", "1.5"), box("2.5", "2.5", "3.5", "1", "1", "1.5")]
    return {
        "in": st({"a": CUBE, "b": peg("1.2")}, "a", "b"),
        "flush": st({"a": CUBE, "b": flush}, "a", "b"),
        "flush_low": st({"a": flush, "b": CUBE}, "a", "b", F="0.0062"),
        "bore": st({"a": [box("1", "1.0005", "1.0005", "2", "3.999", "3.999")], "b": TUBE}, "a", "b"),
        "bore_low": st({"a": [box("1", "1.0005", "1.0005", "2", "3.999", "3.999")], "b": TUBE}, "a", "b", F="0.0062"),
        "void": st({"a": HOLLOW, "b": LOOSE}, "a", "b"),
        "void_near": st({"a": HOLLOW, "b": [box("1.3", "2.5", "2.4")]}, "a", "b"),
        "around": st({"a": core, "b": around}, "a", "b"),
        "shells": st({"a": core, "b": inner}, "a", "b"),
        "two": st({"a": CUBE, "b": [box("10", "20", "0")], "b2": peg("1.2")}, "a", ["b", "b2"], products={"b": ["b", "b2"]}),
    }


SHEETS = {
    "swallow": {"frame": "none", "checks": swallow_sheet(), "variants": ["v0", "v3"]},
    "swallow_r3": {"frame": "r3", "checks": swallow_sheet(), "variants": ["v0"]},
    "swallow_st": {"frame": "rz37", "checks": static_sheet(), "variants": ["v0", "v3"]},
}
