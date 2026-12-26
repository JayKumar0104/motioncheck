"""B-rep feature extraction for holecheck (SPEC.md section 2) and seating probes (section 4).

Works on TopoDS shapes in the assembly frame, as motioncheck.step_loader returns them.
"""
from __future__ import annotations

import math

import numpy as np
from OCP.Bnd import Bnd_Box
from OCP.BRep import BRep_Builder
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.BRepGProp import BRepGProp, BRepGProp_Face
from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
from OCP.BRepTools import BRepTools
from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Cylinder, GeomAbs_Ellipse, GeomAbs_Line, GeomAbs_Plane
from OCP.GProp import GProp_GProps
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt, gp_Vec
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_SOLID, TopAbs_WIRE
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS, TopoDS_Compound

# Geometric identity tolerances (SPEC 2.1-2.3). These decide "same feature", not verdicts.
R_TOL = 1e-4          # same radius
AX_LINE_TOL = 1e-4    # same axis line within one solid
PAR_TOL = 1e-4        # parallel, rad
COAX_TOL = 1e-3       # coaxial across solids / opening-to-cylinder match
FULL_SPAN = 2 * math.pi - 1e-6
PLANE_PAR_COS = math.cos(math.radians(0.01))
OPENING_MERGE = 0.01  # mm, openings on opposite board faces
HALF_SPAN = math.pi - 1e-6      # a wall that is round over half a turn or more can hold a screw
ACROSS = math.radians(45.0)     # an axis farther from the board normal than this runs across the board


def v3(p):
    return np.array([p.X(), p.Y(), p.Z()], dtype=float)


def _iter(shape, kind):
    e = TopExp_Explorer(shape, kind)
    while e.More():
        yield e.Current()
        e.Next()


def faces(shape):
    return [TopoDS.Face(f) for f in _iter(shape, TopAbs_FACE)]


def unit(v):
    v = np.asarray(v, dtype=float)
    return v / np.linalg.norm(v)


def canonical(d):
    """Direction with its first significant component positive (for grouping axes)."""
    for c in d:
        if abs(c) > 1e-9:
            return d if c > 0 else -d
    return d


def line_dist(p, a, d):
    w = p - a
    return float(np.linalg.norm(w - np.dot(w, d) * d))


def angle_between_axes(d1, d2):
    return math.acos(min(1.0, abs(float(np.dot(d1, d2)))))


def frame(n):
    """Orthonormal e1, e2 perpendicular to n."""
    a = np.array([1.0, 0, 0]) if abs(n[0]) < 0.9 else np.array([0, 1.0, 0])
    e1 = unit(np.cross(n, a))
    return e1, np.cross(n, e1)


# ---------------------------------------------------------------- cylinders

def cylinder_faces(solid):
    out = []
    for f in faces(solid):
        s = BRepAdaptor_Surface(f)
        if s.GetType() != GeomAbs_Cylinder:
            continue
        cyl = s.Cylinder()
        ax = cyl.Axis()
        p0, d = v3(ax.Location()), v3(ax.Direction())
        u0, u1, v0, v1 = BRepTools.UVBounds_s(f)
        pnt, nv = gp_Pnt(), gp_Vec()
        BRepGProp_Face(f).Normal((u0 + u1) / 2, (v0 + v1) / 2, pnt, nv)   # face orientation applied
        P, N = v3(pnt), v3(nv)
        radial = P - (p0 + d * np.dot(P - p0, d))
        out.append({"r": cyl.Radius(), "point": p0, "dir": d, "uspan": u1 - u0,
                    "ends": (p0 + v0 * d, p0 + v1 * d), "internal": bool(np.dot(N, radial) < 0)})
    return out


def cylinder_features(solid, part):
    """Merge a solid's cylindrical faces into features (SPEC 2.1)."""
    feats = []
    for cf in cylinder_faces(solid):
        d = canonical(cf["dir"])
        for ft in feats:
            if (ft["internal"] == cf["internal"] and abs(ft["r"] - cf["r"]) <= R_TOL
                    and angle_between_axes(ft["dir"], d) <= PAR_TOL
                    and line_dist(cf["point"], ft["point"], ft["dir"]) <= AX_LINE_TOL):
                ft["uspan"] += cf["uspan"]
                ft["_ends"].extend(cf["ends"])
                ft["faces"] += 1
                break
        else:
            feats.append({"part": part, "r": cf["r"], "point": cf["point"], "dir": d,
                          "internal": cf["internal"], "uspan": cf["uspan"],
                          "_ends": list(cf["ends"]), "faces": 1})
    for ft in feats:
        ts = [float(np.dot(e - ft["point"], ft["dir"])) for e in ft.pop("_ends")]
        ft["t"] = (min(ts), max(ts))
        ft["full"] = ft["uspan"] >= FULL_SPAN
        ft["end_pts"] = (ft["point"] + ft["t"][0] * ft["dir"], ft["point"] + ft["t"][1] * ft["dir"])
    return feats


def group_coaxial(feats):
    """Group full features across solids by coaxiality (SPEC 2.3)."""
    groups = []
    for ft in feats:
        for g in groups:
            if (angle_between_axes(g["dir"], ft["dir"]) <= PAR_TOL
                    and line_dist(ft["point"], g["point"], g["dir"]) <= COAX_TOL):
                g["members"].append(ft)
                break
        else:
            groups.append({"point": ft["point"], "dir": ft["dir"], "members": [ft]})
    return groups


# ---------------------------------------------------------------- board plane and openings

def _area(face):
    g = GProp_GProps()
    BRepGProp.SurfaceProperties_s(face, g)
    return g.Mass()


def board_normal(solid):
    best = None
    for f in faces(solid):
        s = BRepAdaptor_Surface(f)
        if s.GetType() != GeomAbs_Plane:
            continue
        a = _area(f)
        if best is None or a > best[0]:
            best = (a, unit(v3(s.Plane().Axis().Direction())))
    if best is None:
        raise ValueError("board solid has no planar face")
    return canonical(best[1])


def _edge_samples(edge, k=24):
    c = BRepAdaptor_Curve(edge)
    t0, t1 = c.FirstParameter(), c.LastParameter()
    return c, [v3(c.Value(t0 + (t1 - t0) * i / k)) for i in range(k + 1)]


def _min_width(pts2):
    """The smallest width of the points over all directions, and how much less it can be between two of the directions that were tried."""
    k = 1800
    a = np.pi * np.arange(k) / k
    proj = pts2 @ np.array([np.cos(a), np.sin(a)])
    return float(np.ptp(proj, axis=0).min()), float(np.linalg.norm(np.ptp(pts2, axis=0))) * math.pi / (2 * k)


def analyse_wire(wire, n, e1, e2):
    """One opening. `sizes`: every interval in which its width can lie: exact for a circle; for another shape the sampled width with what the samples can miss."""
    circles, ellipses, lines, other, pts, sag = [], [], 0, 0, [], 0.0
    for ed in _iter(wire, TopAbs_EDGE):
        c, s = _edge_samples(TopoDS.Edge(ed), 96)
        pts.extend(s)
        t = c.GetType()
        if t == GeomAbs_Circle:
            ci = c.Circle()
            circles.append((v3(ci.Location()), ci.Radius()))
        elif t == GeomAbs_Line:
            lines += 1
            continue
        else:
            other += 1
            if t == GeomAbs_Ellipse:
                ellipses.append(v3(c.Ellipse().Location()))
        s = np.array(s)                                      # what the curve can stand out over its samples: less than every second sample does over the others
        sag = max(sag, float(np.linalg.norm(s[1:-1:2] - (s[:-2:2] + s[2::2]) / 2, axis=1).max()))
    pts = np.array(pts)
    p2 = np.c_[pts @ e1, pts @ e2]
    lo, hi = p2.min(axis=0), p2.max(axis=0)
    mid2 = (lo + hi) / 2
    plane_h = float(np.mean(pts @ n))
    center = mid2[0] * e1 + mid2[1] * e2 + plane_h * n
    same_r = circles and all(abs(r - circles[0][1]) <= R_TOL for _, r in circles)
    if circles and not lines and not other and same_r and all(
            np.linalg.norm(c - circles[0][0]) <= R_TOL for c, _ in circles):
        d = 2 * circles[0][1]
        return {"shape": "round", "r": circles[0][1], "size": d, "sizes": [(d, d)], "sag": 0.0, "box2": (lo, hi),
                "center": circles[0][0], "center2": np.array([circles[0][0] @ e1, circles[0][0] @ e2])}
    width, less = _min_width(p2)
    sizes = [(width - less, width + 2 * sag)]
    if ellipses and not circles and not lines and len(ellipses) == other and all(np.linalg.norm(c - ellipses[0]) <= R_TOL for c in ellipses):
        center, mid2, sag = ellipses[0], np.array([ellipses[0] @ e1, ellipses[0] @ e2]), 0.0      # the mouth of a round hole that leans
    leans = center is ellipses[0] if ellipses else False
    if circles and lines and not other and same_r:
        d = 2 * circles[0][1]                                # the ends of a slot, or only the round corners of a window: both widths count
        return {"shape": "slot", "r": None, "size": d, "sizes": [(d, d), *sizes], "sag": sag, "box2": (lo, hi), "center": center, "center2": mid2,
                "length": float(max(hi - lo))}
    return {"shape": "non_round", "r": None, "size": width, "sizes": sizes, "sag": sag, "box2": (lo, hi), "center": center, "center2": mid2, "leans": leans,
            "edge_types": {"circle": len(circles), "line": lines, "other": other}}


def _mouths(solid, n):
    """The inner wires of the planar faces parallel to the board plane, one by one."""
    e1, e2 = frame(n)
    out = []
    for f in faces(solid):
        s = BRepAdaptor_Surface(f)
        if s.GetType() != GeomAbs_Plane or abs(float(np.dot(v3(s.Plane().Axis().Direction()), n))) < PLANE_PAR_COS:
            continue
        outer = BRepTools.OuterWire_s(f)
        for w in _iter(f, TopAbs_WIRE):
            if not w.IsSame(outer):
                out.append(analyse_wire(w, n, e1, e2))
    return out


def _merged(mouths):
    """The mouths of one hole in the faces of the board as one opening (SPEC 2.2). It has the size of the narrowest and keeps them all in `sizes`: a recess is not what a screw goes through."""
    holes = []
    for op in mouths:
        for h in holes:
            if np.linalg.norm(h["center2"] - op["center2"]) <= OPENING_MERGE and h["shape"] == op["shape"]:
                h["openings"].append(op["center"])
                h["sizes"] = h["sizes"] + op["sizes"]
                if op["size"] < h["size"]:
                    h.update({k: v for k, v in op.items() if k != "sizes"})
                break
        else:
            holes.append({**op, "openings": [op["center"]]})
    return holes


def board_openings(solid):
    """Inner wires of planar faces parallel to the board plane, merged across both faces (SPEC 2.2)."""
    n = board_normal(solid)
    return n, _merged(_mouths(solid, n))


def _narrowed(w, r, point, axis):
    """Does a round passage of radius r about this axis cut into the way through the wall w, so that the way is narrower than w is?"""
    d = line_dist(point, w["point"], w["dir"])
    return d < w["r"] + r - COAX_TOL and d + w["r"] > r + COAX_TOL


def _stopped(solid, w, n):
    """Is there material of the board in the way through a bore: a hole that ends in it, or two from both faces that do not meet?"""
    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(solid, box, False, False)
    lo, hi = v3(box.CornerMin()), v3(box.CornerMax())
    long_ = math.dist(lo, hi) + 2
    mid = ((lo + hi) / 2 - w["point"]) @ w["dir"]
    start = w["point"] + (mid - long_ / 2) * w["dir"]
    pin = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*map(float, start)), gp_Dir(*map(float, w["dir"]))), float(w["r"]) - 2 * COAX_TOL, float(long_)).Shape()
    return volume(common(solid, pin)) > 1e-6


def board_bores(solid, walls, lo, hi):
    """(board normal, holes, openings left out). A hole is every place where a bore between lo and hi can be. It is found by its round wall, whatever the board's faces show of it: a recess, a
    chamfer or a tilt changes the mouth and not the bore. `shape` "round" with its wall in `feat` is a straight hole that can be measured. Everything else has the `reason` why it can not.
    An opening without a round wall counts when one of the widths that it can have lies in the range. walls: the internal cylinder features of the board."""
    n = board_normal(solid)
    mouths = _mouths(solid, n)
    fits = lambda d: lo - 2 * R_TOL <= d <= hi + 2 * R_TOL  # noqa: E731
    lean = lambda w: angle_between_axes(w["dir"], n)  # noqa: E731
    on = lambda op, w: line_dist(op["center"], w["point"], w["dir"]) <= COAX_TOL + op["sag"]  # noqa: E731
    full = [w for w in walls if w["full"]]
    holes, left, taken = [], [], set()
    asked = [w for w in full if fits(2 * w["r"])]
    left += [{"shape": "across_the_board", "size": 2 * w["r"], "openings": [w["end_pts"][0]]} for w in asked if lean(w) > ACROSS]
    asked = [w for w in asked if lean(w) <= ACROSS]
    while asked:
        w = min(asked, key=lambda x: x["r"])
        same = [x for x in asked if x is w or _narrowed(x, w["r"], w["point"], w["dir"]) or line_dist(w["point"], x["point"], x["dir"]) <= COAX_TOL]
        asked = [x for x in asked if all(x is not y for y in same)]
        mine = [i for i, op in enumerate(mouths) if i not in taken and any(on(op, x) for x in same)]
        taken.update(mine)
        own = [mouths[i] for i in mine]
        round_ = [op for op in own if op["shape"] == "round" and abs(op["r"] - w["r"]) <= R_TOL]
        ends = [op["center"] for op in own] or list(w["end_pts"])
        hole = {"size": 2 * w["r"], "r": w["r"], "axis": w["dir"], "feat": w, "openings": ends, "center": round_[0]["center"] if round_ else sum(ends) / len(ends)}
        tilt = lean(w)
        if tilt > PAR_TOL or (not round_ and any(op.get("leans") for op in own)):
            hole.update(shape="tilted", reason="tilted_hole", tilt=tilt)
        elif len(same) > 1 or not round_ or any(_narrowed(w, x["r"], x["point"], x["dir"]) for x in full if x is not w and lean(x) <= ACROSS) \
                or any(op["shape"] == "round" and op["r"] < w["r"] - R_TOL for op in own):
            hole.update(shape="stepped", reason="stepped_hole")
        elif _stopped(solid, w, n):
            hole.update(shape="stepped", reason="stepped_hole")
        else:
            hole.update(shape="round")
        holes.append(hole)
    e1, e2 = frame(n)
    rest = _merged([op for i, op in enumerate(mouths) if i not in taken])
    for op in rest:
        if any(fits(a) or fits(b) or a <= lo <= b for a, b in op["sizes"]):
            op["reason"] = "non_cylindrical_wall" if op["shape"] == "round" else "unsupported_hole_shape"
            op["size"] = next((a for a, b in op["sizes"] if a == b and fits(a)), op["size"])
            holes.append(op)
        else:
            left.append(op)
    for w in walls:                                          # a wall that is open on one side: a notch, a hole that runs into another opening
        if w["full"] or w["uspan"] < HALF_SPAN or not fits(2 * w["r"]) or lean(w) > ACROSS:
            continue
        mid = (w["end_pts"][0] + w["end_pts"][1]) / 2
        at = np.array([mid @ e1, mid @ e2])
        if not any("box2" in h and h.get("reason") and (h["box2"][0] <= at).all() and (at <= h["box2"][1]).all() for h in holes):
            holes.append({"shape": "open_hole", "size": 2 * w["r"], "reason": "unsupported_hole_shape", "center": mid, "openings": list(w["end_pts"])})
    return n, holes, left


# ---------------------------------------------------------------- seating probes

def _compound(shapes):
    comp = TopoDS_Compound()
    b = BRep_Builder()
    b.MakeCompound(comp)
    for s in shapes:
        b.Add(comp, s)
    return comp


def line_intervals(solid, starts, u, length):
    """For each probe line start + t*u (t in [0, length]), the t-intervals inside `solid`
    (exact B-rep boolean of the solid with the line segments)."""
    edges = [BRepBuilderAPI_MakeEdge(gp_Pnt(*a), gp_Pnt(*(a + length * u))).Edge() for a in starts]
    op = BRepAlgoAPI_Common(solid, _compound(edges))
    if not op.IsDone():
        raise RuntimeError("line/solid boolean failed")
    out = [[] for _ in starts]
    for ed in _iter(op.Shape(), TopAbs_EDGE):
        c = BRepAdaptor_Curve(TopoDS.Edge(ed))
        p, q = v3(c.Value(c.FirstParameter())), v3(c.Value(c.LastParameter()))
        m = (p + q) / 2
        dists = [line_dist(m, a, u) for a in starts]
        i = int(np.argmin(dists))
        if dists[i] > 1e-5:
            continue
        ta, tb = sorted((float(np.dot(p - starts[i], u)), float(np.dot(q - starts[i], u))))
        out[i].append([ta, tb])
    for lst in out:
        lst.sort()
        merged = []
        for iv in lst:
            if merged and iv[0] <= merged[-1][1] + 1e-9:
                merged[-1][1] = max(merged[-1][1], iv[1])
            else:
                merged.append(iv)
        lst[:] = merged
    return out


def clip_cylinder(P, u, radius, t_from, t_to):
    base = P + t_from * u
    ax = gp_Ax2(gp_Pnt(*base), gp_Dir(*u))
    return BRepPrimAPI_MakeCylinder(ax, radius, t_to - t_from).Shape()


def common(a, b):
    op = BRepAlgoAPI_Common(a, b)
    if not op.IsDone():
        raise RuntimeError("clip boolean failed")
    return op.Shape()


def solid_count(shape):
    return sum(1 for _ in _iter(shape, TopAbs_SOLID))


def volume(shape):
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, g)
    return g.Mass()


def distance(a, b):
    d = BRepExtrema_DistShapeShape(a, b)
    if not d.IsDone():
        raise RuntimeError("BRepExtrema failed")
    return d.Value()


def seating(board_shape, mating_shapes, P, u, r_b, annulus, thickness, depth,
            n_radii=3, n_angles=24):
    """Seating gap along u (SPEC 4). Returns a dict; raises on kernel failure."""
    e1, e2 = frame(u)
    t_from, t_to = -(thickness + 1.0), depth
    radii = [r_b + 0.02 + (annulus - 0.02) * k / (n_radii - 1) for k in range(n_radii)]
    starts, where = [], []
    for rho in radii:
        for j in range(n_angles):
            a = 2 * math.pi * j / n_angles
            off = rho * (math.cos(a) * e1 + math.sin(a) * e2)
            starts.append(P + off + t_from * u)
            where.append(P + off)
    L = t_to - t_from
    b_iv = line_intervals(board_shape, starts, u, L)
    m_iv = [[] for _ in starts]
    for ms in mating_shapes:
        for i, lst in enumerate(line_intervals(ms, starts, u, L)):
            m_iv[i].extend(lst)
    best, best_i, hits = math.inf, None, 0
    for i in range(len(starts)):
        if not b_iv[i]:
            continue
        b0, b1 = max(b_iv[i], key=lambda iv: iv[1])
        cand = [m[0] - b1 for m in m_iv[i] if m[1] > b0 + 1e-9]
        if not cand:
            continue
        hits += 1
        g = min(cand)
        if g < best:
            best, best_i, best_b1 = g, i, b1
    res = {"probes": len(starts), "probes_hit": hits, "probe_radii_mm": [round(r, 4) for r in radii]}
    if best_i is None:
        res.update(gap_mm=None, gap_lower_bound_mm=None, overlap_volume_mm3=None, contact_xyz=None)
        return res
    contact = starts[best_i] + best_b1 * u
    clip = clip_cylinder(P, u, r_b + annulus, t_from, t_to)
    bclip = common(board_shape, clip)
    mclip = _compound([common(ms, clip) for ms in mating_shapes])
    if solid_count(mclip) == 0 or solid_count(bclip) == 0:
        lower, ov = None, 0.0
    else:
        lower = distance(bclip, mclip)
        ov = volume(common(bclip, mclip))
    res.update(gap_mm=best, gap_lower_bound_mm=lower, overlap_volume_mm3=ov,
               contact_xyz=[round(float(x), 5) for x in contact])
    return res
