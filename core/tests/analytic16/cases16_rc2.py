"""Phase 16 rc2 addendum to the sealed analytic suite (after review rc1, findings C1 and C3).
Pure geometry; no CAD kernel and no mccore. Same conventions as cases16.py (boxes (x0, y0, z0, x1, y1, z1) or cylinders in a
local frame, `frame` perm/rot + shift, stations from the CAD pose along the unit direction).

C1 (a translated-copy volume bound used a bounding-box projection, false for non-convex solids): two four-finger combs at
unit pitch (review comb/comb0/combfree/combdeep, swap, +Z moves), plus my variants: both member orders, rotations, a
comb pushed into contact (genuine interpenetration from s = 0+), a comb pulled away from contact, and the nearly flush
case where the kernel's Boolean is known to fail (genuine 1.8 mm3 overlap).
C3 (contact onset, outward display, witnessed language): review block / precontact / skew (unit cubes 3 mm apart, F 0.5
and F 0.500000034), land / two / slide / lift (a 0.04 mm pad sliding on a rail over raised features), plus an oblique
approach and a coplanar edge approach.
"""
from __future__ import annotations

import math

import cases16 as C

R3 = C.R3
RZ = C.RZ


def comb_a():
    return [(0.0, -0.1, 0.0, 4.0, 0.0, 1.0)] + [(float(k), 0.0, 0.0, k + 0.3, 1.0, 1.0) for k in range(4)]


def comb_b(g):
    return [(0.0, 1.1, 0.0, 4.0, 1.2, 1.0)] + [(k + 0.3 + g, 0.1, 0.0, k + 0.6 + g, 1.1, 1.0) for k in range(4)]


def comb_static(g, *, swap=False, frame=None, what=""):
    cl = C.cl("b", "a", 0.005) if swap else C.cl("a", "b", 0.005)
    return {"family": "comb_static", "what": what, "solids": {"a": comb_a(), "b": comb_b(g)}, "clearance": cl,
            "frame": frame, "dims": {"g": g, "swap": swap}}


def comb_move(g, d, to, *, frame=None, what=""):
    return {"family": "comb_move", "what": what, "solids": {"a": comb_a(), "b": comb_b(g)},
            "move": C.mv("a", ["b"], 0.0, to, 0.005, d=d), "frame": frame, "dims": {"g": g}}


def block(F=0.5, fr=0.0, *, b=(4.0, 0.0, 0.0, 5.0, 1.0, 1.0), d=(1.0, 0.0, 0.0), to=9.0, frame=None, what=""):
    return {"family": "block", "what": what, "solids": {"a": [(0.0, 0.0, 0.0, 1.0, 1.0, 1.0)], "b": [b]},
            "move": C.mv("a", ["b"], fr, to, F, d=d), "frame": frame}


def pad(features, *, lifted=False, what=""):
    rail = [(0.0, 0.0, -1.0, 10.0, 1.0, 0.0)] + [(x, 0.0, 0.0, x + 0.04, 1.0, 0.1) for x in features]
    z0 = 1.0 if lifted else 0.0
    return {"family": "pad", "what": what, "solids": {"a": [(0.0, 0.0, z0, 0.04, 1.0, z0 + 1.0)], "b": rail},
            "move": C.mv("a", ["b"], 0.0, 9.0, 0.005), "frame": None, "dims": {"features": list(features)}}


C45 = math.cos(math.radians(45.0))

CASES = {
    # ---------------- C1: non-convex solids (ray enters several times)
    "comb": comb_static(5e-8, what="review comb: four-finger combs, 5e-8 gap at four faces; no overlap"),
    "comb_swap": comb_static(5e-8, swap=True, what="review swap: comb with the member order swapped"),
    "comb0": comb_static(0.0, what="review comb0: face contact at four faces; no overlap"),
    "comb0_swap": comb_static(0.0, swap=True, what="comb0, member order swapped"),
    "combfree": comb_static(0.05, what="review combfree: 0.05 separation"),
    "combfree_swap": comb_static(0.05, swap=True, what="combfree, member order swapped"),
    "combdeep": comb_static(-0.01, what="review combdeep: 0.01 interpenetration at four fingers (0.036 mm3)"),
    "combdeep_swap": comb_static(-0.01, swap=True, what="combdeep, member order swapped"),
    "comb_r3": comb_static(5e-8, frame=R3, what="comb rotated about three axes at ~1111"),
    "comb0_rz": comb_static(0.0, frame=RZ, what="comb0 rotated 30 deg about Z"),
    "combdeep_r3": comb_static(-0.01, frame=R3, what="combdeep rotated about three axes at ~1111"),
    "combmove": comb_move(5e-8, (0.0, 0.0, 1.0), 0.2, what="review combmove: comb moving +Z 0.2 (gap kept)"),
    "comb0move": comb_move(0.0, (0.0, 0.0, 1.0), 0.2, what="review comb0move: touching comb moving +Z 0.2"),
    "combfreemove": comb_move(0.05, (0.0, 0.0, 1.0), 0.2, what="review combfreemove: 0.05 separation moving +Z"),
    "combdeepmove": comb_move(-0.01, (0.0, 0.0, 1.0), 0.2, what="combdeep moving +Z: interpenetrating from the start"),
    "comb0back": comb_move(0.0, (-1.0, 0.0, 0.0), 0.1, what="comb0 pulled -X 0.1 out of contact"),
    "comb0push": comb_move(0.0, (1.0, 0.0, 0.0), 0.1, what="comb0 pushed +X 0.1 into the other comb (genuine overlap)"),
    "comb0move_r3": comb_move(0.0, (0.0, 0.0, 1.0), 0.2, frame=R3, what="comb0move rotated about three axes at ~1111"),
    "flush": {"family": "flush", "what": "a box running through a boss, far faces 3.65e-7 apart (kernel Boolean failure "
                                         "band); genuine 1.8 mm3 overlap",
              "solids": {"a": [(28.0, 6.5, 5.0, 36.0 + 3.65e-7, 10.5, 10.6)], "b": [(34.0, 7.0, 10.3, 36.0, 10.0, 13.5)]},
              "clearance": C.cl("a", "b", 0.005), "frame": None, "dims": {"g": 3.65e-7}},
    "slice0": C.CASES["slice0"],
    "slice0_r3": C.CASES["slice0_r3"],
    # ---------------- C3: contact onset, displayed brackets, witnessed language
    "block": block(what="review block: unit cubes, b at x 4; distance 3 - s; F 0.5"),
    "precontact": block(fr=2.99999985, what="review precontact: block starting 1.5e-7 from contact"),
    "skew": block(F=0.500000034, what="review skew: block with F 0.500000034 (crossing 2.505999966)"),
    "block_oblique": block(b=(4.0, -10.0, -1.0, 5.0, 10.0, 2.0), d=(C45, C45, 0.0),
                           what="unit cube approaching a wall face at 45 deg (approach rate cos 45)"),
    "block_edge": block(b=(4.0, 1.0, 0.0, 5.0, 2.0, 1.0),
                        what="coplanar edge approach: b offset by one unit in y (faces y = 1 coplanar)"),
    "land": pad([3.137], what="review land: pad sliding on a rail over one raised feature"),
    "two": pad([3.137, 6.5], what="review two: two raised features"),
    "slide": pad([], what="review slide: pad sliding on a flat rail"),
    "lift": pad([3.137], lifted=True, what="review lift: pad 1 mm above the rail"),
}
