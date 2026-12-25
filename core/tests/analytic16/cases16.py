"""Phase 16 analytic fixtures for motioncheck-core (C2 continuous contact, C3 resolution): the case table and the
analytic geometry used to derive the sealed answers. Pure Python (no CAD kernel, no mccore): importing this module
never builds geometry. make_analytic16.py builds the STEP files from this table with build123d; derive16.py writes the
sealed answers from it; run_analytic16.py grades results against the sealed answers.

Conventions. Lengths in mm. Every solid is a union of axis-aligned boxes (x0, y0, z0, x1, y1, z1) or a cylinder
("cyl", cx, cy, r, z0, h; axis along local Z) given in a LOCAL frame in which the move runs along local +X (or -X
where `dir` says so). A case's `frame` places the whole assembly rigidly: `perm` (exact axis permutations, boxes
rebuilt with exact coordinates) or `rot` (rotation about the global X, then Y, then Z axis through the origin, as the
Phase 15 generator does) followed by `shift`. Stations s are translations from the CAD pose along the move's unit
direction; they are frame-invariant, so every station below is derived in the local frame.

Rule constants (unchanged decision rule): guard g = 0.001, u = 1e-5, FAIL line F - b - g, PASS line F + b + g + u,
interference = a common volume above 1e-9 mm3 at a real pose.
"""
from __future__ import annotations

import math

GUARD, U, VCUT = 0.001, 1e-5, 1e-9
T = 0.012                                     # rail mover thickness along the motion (review rc3: box(l=.012))
MOVER = (0.0, 0.0, 0.0, T, 1.0, 1.0)
RAIL = (1.0, 1.0, 0.0, 5.0, 2.0, 1.0)         # its underside y = 1 is the mover's top face plane: sliding contact
PROTRUSION = (3.0, 0.7, 0.0, 3.5, 1.0, 1.0)   # rail1's later protrusion


def rib(x, w=0.012, d=0.2):
    """a rib under the rail: x..x+w, depth d below the underside (y 1-d..1), full height z 0..1."""
    return (x, 1.0 - d, 0.0, x + w, 1.0, 1.0)


def mv(moving, obstacles, fr, to, F=0.001, band=0.005, d=(1.0, 0.0, 0.0)):
    return {"moving": moving, "obstacles": list(obstacles), "from": fr, "to": to, "dir": d, "F": F, "band": band}


def cl(a, b, F, band=0.005):
    return {"parts": [a], "against": [b], "F": F, "band": band}


def rail_case(ribs, *, extra=(), mover=MOVER, fr=0.0, to=6.0, F=0.001, frame=None, d=(1.0, 0.0, 0.0), what=""):
    return {"family": "rail", "what": what, "solids": {"a": [mover], "b": [RAIL] + list(ribs) + list(extra)},
            "move": mv("a", ["b"], fr, to, F, d=d), "frame": frame}


def needle(xo, *, frame=None, y=0.0, what=""):
    """review rc3 needle: equal 0.04 x 1 x 1 boxes, the obstacle at x = xo; a head-on face entry at s = xo - 0.04."""
    return {"family": "headon", "what": what, "solids": {"a": [(0.0, 0.0, 0.0, 0.04, 1.0, 1.0)],
                                                        "b": [(xo, y, 0.0, xo + 0.04, y + 1.0, 1.0)]},
            "move": mv("a", ["b"], 0.0, 100.0 if xo < 90 else 120.0), "frame": frame}


def pair_x(x0, g, F, band=0.005, frame=None, what=""):
    """static unit cubes a = [x0-1, x0], b = [x0+g, x0+g+1] (y, z 0..1): face gap g (g < 0: penetration -g)."""
    return {"family": "static", "what": what, "solids": {"a": [(x0 - 1.0, 0.0, 0.0, x0, 1.0, 1.0)],
                                                        "b": [(x0 + g, 0.0, 0.0, x0 + g + 1.0, 1.0, 1.0)]},
            "clearance": cl("a", "b", F, band), "frame": frame, "dims": {"x0": x0, "gap": g}}


R2 = {"rot": (20.0, 35.0, 0.0), "shift": (-700.0, 300.0, 900.0)}       # two axes, shifted
RZ = {"rot": (0.0, 0.0, 30.0)}                                          # one axis
R3 = {"rot": (10.0, 20.0, 30.0), "shift": (1111.0, 555.5, -370.0)}      # three axes, |coordinate| about 1111

CASES = {
    # ---------------- C2: sliding contact with an interior rib (review rc3 rail0/1/2 and extensions)
    "rail0": rail_case([rib(1.12)], what="review rc3 rail0: rib x 1.12..1.132 during sliding contact"),
    "rail1": rail_case([rib(1.12)], extra=[PROTRUSION], what="review rc3 rail1: rail0 plus a later protrusion x 3..3.5"),
    "rail2": rail_case([rib(1.09)], extra=[PROTRUSION], what="review rc3 rail2: rib at 1.09 plus the protrusion"),
    "rail_off": rail_case([rib(2.7182)], mover=(-0.37, 0.0, 0.0, -0.37 + T, 1.0, 1.0),
                          frame={"perm": "px", "shift": (123.456, -78.9, 10.11)},
                          what="arbitrary offsets: rib at 2.7182, mover starting at x = -0.37, assembly shifted"),
    "rail_shift": rail_case([rib(1.12)], frame={"perm": "px", "shift": (1500.0, -1500.0, 700.0)},
                            what="rail0 translated to x = 1500, y = -1500, z = 700"),
    "rail_nx": rail_case([rib(1.12)], frame={"perm": "nx"}, what="rail0, motion along -X (assembly turned 180 deg about Z)"),
    "rail_py": rail_case([rib(1.12)], frame={"perm": "py"}, what="rail0, motion along +Y"),
    "rail_pz": rail_case([rib(1.12)], frame={"perm": "pz"}, what="rail0, motion along +Z"),
    "rail_rz30": rail_case([rib(1.12)], frame=RZ, what="rail0 rotated 30 deg about Z (one axis)"),
    "rail_r2": rail_case([rib(1.12)], frame=R2, what="rail0 rotated about X and Y (two axes) and shifted"),
    "rail_w05": rail_case([rib(1.5, w=0.05)], what="rib 0.05 wide at 1.5"),
    "rail_w02": rail_case([rib(1.5, w=0.02)], what="rib 0.02 wide at 1.5"),
    "rail_w01": rail_case([rib(1.5, w=0.01)], what="rib 0.01 wide (the minimum legal feature) at 1.5"),
    "rail_d01": rail_case([rib(1.5, d=0.01)], what="rib 0.012 wide but only 0.01 deep (shallow interpenetration)"),
    "rail_rep3": rail_case([rib(1.5), rib(2.0), rib(2.5)], what="three equal ribs on one solid"),
    "rail_rep_close": rail_case([rib(1.2), rib(1.215)], what="two ribs 0.003 apart (closer than the mover is thick)"),
    "rail_rev": rail_case([rib(1.12)], extra=[PROTRUSION], mover=(6.0, 0.0, 0.0, 6.0 + T, 1.0, 1.0),
                          d=(-1.0, 0.0, 0.0), what="reverse motion through rail1: the protrusion comes first"),
    "rail_negst": rail_case([rib(1.12)], mover=(6.0, 0.0, 0.0, 6.0 + T, 1.0, 1.0), fr=-6.0, to=0.0,
                            what="rail0 run with negative stations: from -6 to 0, mover drawn at x = 6"),
    "rail_F05": rail_case([rib(1.12)], F=0.5,
                          what="rail0 with a positive FAIL line (F 0.5): distance-threshold, contact and volume events "
                               "are three different poses"),
    "slide_touch": rail_case([], what="pure sliding touch, no rib: must not FAIL; discloses sub-resolution contact"),
    "slide_touch_r2": rail_case([], frame=R2, what="pure sliding touch, rotated about two axes and shifted"),
    "group_rail": {"family": "rail", "what": "a moving group: member c meets its rail's rib (1.05) before member a",
                   "solids": {"a": [MOVER], "c": [(0.0, 3.0, 0.0, T, 4.0, 1.0)],
                              "b": [RAIL, rib(1.12)], "e": [(1.0, 4.0, 0.0, 5.0, 5.0, 1.0), (1.05, 3.8, 0.0, 1.062, 4.0, 1.0)]},
                   "groups": {"car": ["a", "c"]}, "move": mv("car", ["b", "e"], 0.0, 6.0), "frame": None},
    # ---------------- C2/C3: head-on entries (first entry can be established)
    "needle0": needle(37.123, what="review rc3 needle0: head-on entry at 37.083 (cutoff crossing 37.083000001)"),
    "needle_05": needle(0.5, what="head-on entry at 0.46"),
    "needle_1313": needle(13.13, what="head-on entry at 13.09"),
    "needle_777": needle(77.7, what="head-on entry at 77.66"),
    "needle_r3": needle(37.123, frame=R3, what="needle0 rotated about three axes, at |coordinate| ~ 1111"),
    "oblique": {"family": "headon", "what": "oblique entry: motion at 30 deg to the wall normal (approach rate cos 30)",
                "solids": {"a": [(0.0, 0.0, 0.0, 0.04, 1.0, 1.0)], "b": [(5.0, -10.0, -1.0, 6.0, 10.0, 2.0)]},
                "move": mv("a", ["b"], 0.0, 10.0, d=(math.cos(math.radians(30.0)), math.sin(math.radians(30.0)), 0.0)),
                "frame": None},
    # ---------------- curved moving solid: the sweep is not supported; completeness must be withheld
    "curved_headon": {"family": "headon", "what": "a cylindrical pin (r 0.5, axis Z) head-on into a block at x = 10",
                      "solids": {"a": [("cyl", 0.5, 0.5, 0.5, 0.0, 1.0)], "b": [(10.0, 0.0, 0.0, 11.0, 1.0, 1.0)]},
                      "move": mv("a", ["b"], 0.0, 12.0), "frame": None},
    "curved_slide": {"family": "curved_slide", "what": "a cylindrical pin rolling-free sliding under the rail (line "
                                                       "contact) with a rib at 2.0",
                     "solids": {"a": [("cyl", 0.5, 0.5, 0.5, 0.0, 1.0)], "b": [RAIL, rib(2.0)]},
                     "move": mv("a", ["b"], 0.0, 6.0), "frame": None},
    # ---------------- C3 static near-resolution controls (unit cubes)
    "slice0": pair_x(1.0, -3e-7, 0.001, what="review rc3 slice0: 3e-7 penetration, F 0.001"),
    "slice1": pair_x(1.0, -6e-7, 0.001, what="review rc3 slice1: 6e-7 penetration"),
    "slice2": pair_x(1.0, -2e-6, 0.001, what="2e-6 penetration"),
    "slice0_r3": pair_x(1.0, -3e-7, 0.001, frame=R3, what="slice0 rotated about three axes at ~1111"),
    "slice1_r3": pair_x(1.0, -6e-7, 0.001, frame=R3, what="slice1 rotated about three axes at ~1111"),
    "touch0": pair_x(1.0, 0.0, 0.001, what="exact face touch, F 0.001"),
    "touch_F05": pair_x(1.0, 0.0, 0.5, what="exact face touch, F 0.5"),
    "tinygap_F05": pair_x(1.0, 5e-8, 0.5, what="5e-8 gap, F 0.5"),
    "positive0": pair_x(1.0, 8e-8, 0.00600005, what="review rc3 positive0: 8e-8 gap, FAIL line 5e-8"),
    "positive1": pair_x(1.0, 1.5e-7, 0.00600005, what="1.5e-7 gap, FAIL line 5e-8"),
    "positive2": pair_x(1.0, 3e-7, 0.00600005, what="3e-7 gap, FAIL line 5e-8"),
    "positive3": pair_x(1.0, 1e-6, 0.00600005, what="1e-6 gap, FAIL line 5e-8"),
    "positive0_r3": pair_x(1.0, 8e-8, 0.00600005, frame=R3, what="positive0 rotated at ~1111"),
    "equal0": pair_x(2.0, 0.494, 0.5, what="review rc3 equal0: 0.494 at x = 1 (on the FAIL line)"),
    "equal3": pair_x(1112.0, 0.494, 0.5, what="review rc3 equal3: 0.494 at x = 1112"),
    "equal4": pair_x(-1110.0, 0.494, 0.5, what="review rc3 equal4: 0.494 at x = -1111"),
    "equal_1998": pair_x(1998.0, 0.494, 0.5, what="0.494 at x = 1998"),
    "equal_r3": pair_x(1.0, 0.494, 0.5, frame=R3, what="0.494 rotated about three axes at ~1111"),
    "d3": pair_x(1.0, 0.4939999, 0.5, what="review d3: 1e-7 below the FAIL line"),
    "d3_1111": pair_x(1112.0, 0.4939999, 0.5, what="d3 at x = 1112"),
    "d3_r3": pair_x(1.0, 0.4939999, 0.5, frame=R3, what="d3 rotated about three axes at ~1111"),
    "d3b": pair_x(1.0, 0.49399999, 0.5, what="1e-8 below the FAIL line (inside the stated distance uncertainty)"),
    "d4a": pair_x(1.0, 0.494000001, 0.5, what="1e-9 above the FAIL line"),
    "d4": pair_x(1.0, 0.494, 0.5, what="review d4: on the FAIL line"),
    "d7": pair_x(1.0, 0.5060099, 0.5, what="review d7: 1e-7 below the PASS line"),
    "d8": pair_x(1.0, 0.506011, 0.5, what="review d8: 1e-6 above the PASS line"),
}

# in-process probe controls (budgets): run_analytic16.py calls mccore.motion.probe_move on the generated geometry of
# the named case with reduced budgets; never through a product option
BUDGET_CONTROLS = {
    "budget_dist": {"case": "rail0", "budgets": {"distance": 3}},
    "budget_sweep": {"case": "rail0", "budgets": {"sweep": 2}},
    "budget_vol": {"case": "rail0", "budgets": {"volume": 2}},
}


# ===================================================================== analytic geometry (local frame)
def box_gap(a, b):
    """Euclidean distance between two axis-aligned boxes (exact for boxes)."""
    s = 0.0
    for i in range(3):
        g = max(0.0, b[i] - a[i + 3], a[i] - b[i + 3])
        s += g * g
    return math.sqrt(s)


def box_overlap(a, b):
    v = 1.0
    for i in range(3):
        v *= max(0.0, min(a[i + 3], b[i + 3]) - max(a[i], b[i]))
    return v


def shifted(bx, s, d):
    return tuple(bx[i] + s * d[i % 3] for i in range(6))


def mover_boxes(case, member):
    return [x for x in case["solids"][member] if x[0] != "cyl"]


def members(case):
    m = case["move"]["moving"]
    return list((case.get("groups") or {}).get(m, [m]))


def true_volume(case, member, obstacle, s):
    """exact common volume of a box mover at station s with a union of non-overlapping obstacle boxes."""
    d = case["move"]["dir"]
    return sum(box_overlap(shifted(mb, s, d), ob) for mb in mover_boxes(case, member)
               for ob in case["solids"][obstacle])


def true_distance(case, member, obstacle, s):
    d = case["move"]["dir"]
    return min(box_gap(shifted(mb, s, d), ob) for mb in mover_boxes(case, member) for ob in case["solids"][obstacle])


def overlap_intervals(case, member, obstacle, ob_boxes=None):
    """open station intervals (lo, hi) where the box mover overlaps each obstacle box with positive volume (motion
    along d with one non-zero axis component; boxes)."""
    d = case["move"]["dir"]
    ax = next(i for i in range(3) if abs(d[i]) > 0.5)
    sg = 1.0 if d[ax] > 0 else -1.0
    out = []
    for mb in mover_boxes(case, member):
        for ob in (ob_boxes or case["solids"][obstacle]):
            if any(min(mb[i + 3], ob[i + 3]) - max(mb[i], ob[i]) <= 0 for i in range(3) if i != ax):
                continue
            # overlap along ax: mb[ax] + sg s < ob[ax+3] and mb[ax+3] + sg s > ob[ax]
            if sg > 0:
                out.append((ob[ax] - mb[ax + 3], ob[ax + 3] - mb[ax], ob))
            else:
                out.append((mb[ax] - ob[ax + 3], mb[ax + 3] - ob[ax], ob))
    return sorted(out)


def first_contact(case, member, obstacle):
    """first station of the stroke where the true distance is 0 (boxes; one-axis motion), or None."""
    d = case["move"]["dir"]
    ax = next(i for i in range(3) if abs(d[i]) > 0.5)
    sg = 1.0 if d[ax] > 0 else -1.0
    fr, to = case["move"]["from"], case["move"]["to"]
    best = None
    for mb in mover_boxes(case, member):
        for ob in case["solids"][obstacle]:
            if any(max(0.0, ob[i] - mb[i + 3], mb[i] - ob[i + 3]) > 0 for i in range(3) if i != ax):
                continue
            lo = (ob[ax] - mb[ax + 3]) if sg > 0 else (mb[ax] - ob[ax + 3])
            hi = (ob[ax + 3] - mb[ax]) if sg > 0 else (mb[ax + 3] - ob[ax])
            if hi < fr or lo > to:
                continue
            s = max(lo, fr)
            best = s if best is None else min(best, s)
    return best


def first_below(case, member, obstacle, level):
    """first station where the true distance < level (boxes, one-axis motion), by exact per-box algebra."""
    d = case["move"]["dir"]
    ax = next(i for i in range(3) if abs(d[i]) > 0.5)
    sg = 1.0 if d[ax] > 0 else -1.0
    fr, to = case["move"]["from"], case["move"]["to"]
    best = None
    for mb in mover_boxes(case, member):
        for ob in case["solids"][obstacle]:
            perp = sum(max(0.0, ob[i] - mb[i + 3], mb[i] - ob[i + 3]) ** 2 for i in range(3) if i != ax)
            if perp >= level * level:
                continue
            reach = math.sqrt(level * level - perp)       # the axial gap must drop below this
            # axial gap(s) = max(0, ob_lo - (mb_hi + sg s), (mb_lo + sg s) - ob_hi) along the motion
            lo = (ob[ax] - mb[ax + 3] - reach) if sg > 0 else (mb[ax] - ob[ax + 3] - reach)
            hi = (ob[ax + 3] - mb[ax] + reach) if sg > 0 else (mb[ax + 3] - ob[ax] + reach)
            if hi <= fr or lo >= to:
                continue
            s = max(lo, fr)
            best = s if best is None else min(best, s)
    return best
