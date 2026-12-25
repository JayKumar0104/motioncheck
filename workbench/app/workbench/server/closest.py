"""The closest place of two solids, found and proven (Phase 17, C39 and C46).

Between flat faces and straight edges the kernel's distance call solves closed forms (9651 pairs, also tilted by 1e-10 to 1e-2
rad and 3600 mm long: none wrong by more than 4.3e-10 mm). For anything else it is a search: it takes a grid of samples, follows
the best ones downhill and returns the distance of two points it has reached. Measured against truths known by construction and
against this module: two plain rods 3 m long and almost parallel read 0.037 mm too much; a pin in a tube now and then reads 0, with
a point that is on neither; cut cones are wrong by up to 1.85 mm, a ring beside a rod by 2.7 mm; a grip of 1 mm on a moulded
cover was not seen at all. Read as exact, as a proven bound or as a contact, that is a wrong PASS or a wrong FAIL.

So a pair of solids is measured here when one of them is "curved": when it has a face that is not flat, or an edge that is
not straight. The kernel supplies the surfaces and curves; none of its answers about distance, inside or outside is used. This
module finds the closest place of the two boundaries, over a stretch of a straight way at once: the first solid moves by s u.

- every face is written as rational Bezier pieces. That is exact for each kind of surface a B-rep has here (plane, cylinder,
  cone, sphere, torus, extrusion, revolution, B-spline), and it is compared with the kernel's own surface at some points;
- a piece lies in the convex hull of its control points, and so does each half of it after a subdivision, whose hull fits
  ever closer (the slack falls with the square of the size). For a direction e, the smallest e.p over the control points of
  one piece, less the largest e.q over those of the other, is a lower bound of their distance; and what they are apart across
  that direction adds to it, as the sides of a right angle do. How far the solid gets along -e over a stretch of the way is
  known, too, and taken off: so the bound holds for every station of it;
- hulls fit two round surfaces with a small constant gap badly (a pin in its bore). So a round piece carries its centre line (or
  point), and its axis. Outside of each other two pieces are at least the distance of their centre lines less both radii
  apart; one within the other, the least radius of the outer one less how far the inner one reaches from its axis. How far a
  flat face reaches from an axis is told by its edges. And two points are at least as far apart as their radii and heights
  about any axis are: for two surfaces turned about the same axis that is their distance. The largest of these bounds counts;
- the pair of pieces with the lowest bound is halved next (one of the pieces, or the stretch, whichever costs the bound
  most). A pair is finished when its bound is not below the best distance found between two points that are on both solids;
- a closest place inside a face or an edge needs the line to the other point to be perpendicular to it. Two pieces for which
  that cannot be, with a margin for rounding, are dropped. The closest place can also be at a corner, or on a crease inside a
  face (a knot where a B-spline is only continuous): so edges, creases, their ends and their kinks are asked as pieces of their
  own, and what has no direction is not asked for one: a corner is dropped only when it is far enough or off its foot. Where two
  pieces are known to be apart, the direction of that line alone can rule them out. (Where they cross, the distance is 0 and has
  no direction);
- a closest place inside a flat face is the foot of the other point: only what lies straight over or under the other piece is asked;
- two flat faces need not be asked at all. From a closest place inside both one can slide along, at the same distance, to an edge
  of one of them; and when they cross, an edge of one goes through the other. The same holds for a flat face and a cylinder, a
  cone or an extrusion: one can slide along the straight line on it; and where they cross, the curve ends on an edge or goes
  round and meets the seam. Nor a straight edge and a flat face, when they are apart or parallel: then one can slide on to a
  corner or an edge;
- the part of a face that is trimmed away does not count: a piece whose place in the parameters of its face is not crossed by
  an edge of the face lies wholly on it or not at all, which the crossings of a ray with its edges tell for one point.

The result is an upper bound with its two points and its station, and a lower bound. They differ by FINE_MM when the closest
place is a point; along a line or an area of equal distance by up to TOL_MM, or by what is left when the work runs out (WORK
pairs; a count, so that the same input gives the same answer). Nothing here depends on a sample having hit the right place.
Rounding is covered by SAFETY_MM. Edges and corners of an imported model that lie off its faces lower every proof by as much. A
face of any other kind (an offset surface) cannot be bounded: then the lower bound is 0 and nothing positive is claimed.

The distance between boundaries is that of the solids unless one lies inside the other. That is counted, too (`within`): the
crossings of a ray with the faces, each with its sign, add up to 1 inside of a solid and to 0 outside.
"""
from __future__ import annotations

import heapq
import itertools
import math

import numpy as np

FINE_MM = 1e-8              # the two bounds of a search differ by no more than this as long as that costs little,
TOL_MM = 1e-5               # and else by at most this, or by a thousandth of a smaller gap
SAFETY_MM = 1e-9            # taken off every lower bound: more than the rounding of the arithmetic here (coordinates <= 2000 mm)
ROUND = 1e-12               # of a coordinate: more than rounding can make of the difference of two that are equal
WORK = 300_000              # pairs of pieces looked at for one pair of solids and one question
POLISH = 20_000             # of them, how many to bring the two bounds that close to each other
BATCH = 1024                # pairs halved in one round
TRIES = 32                  # of them, how many are asked for their closest two points
ARC = math.pi / 3           # a circle is cut into arcs of at most this
AGREE_MM = 1e-8             # the pieces and the kernel's surface agree to this where they are compared, or the face is unknown
CONTACT_MM = 1e-7           # closer than this nothing is looked for: the solids touch as far as a distance can tell
LOOSE_MM = 2e-7             # edges and corners that may lie farther off their faces than this lower the proof by that much
CLASH_MM = 1e-4             # two real points that are closer than a proof by more than this refute it (witness; the kernel takes
                            # places for a part of a face that are up to 0.00003 mm beside it)
CLASH = "two points of the solids were found that are closer than the search had proven"
FLAT, STRAIGHT, RULED = 1, 2, 4           # what a piece belongs to: a flat face; a straight edge; a cylinder, cone or extrusion


def slack(d):
    """How far the proof of a distance d may stay below it."""
    return min(TOL_MM, max(d / 1000.0, CONTACT_MM / 10.0))


class Unknown(Exception):
    """A face or an edge that cannot be written as Bezier pieces."""


# ------------------------------------------------------------------------------------------------ faces as Bezier pieces
def _xyz(p):
    return np.array((p.X(), p.Y(), p.Z()))


def _arcs(a, b):
    """[(rows (cos w, sin w, w) of the control points, map)] of the unit circle from angle a to b."""
    n = max(1, math.ceil((b - a) / ARC - 1e-9))
    out = []
    for i in range(n):
        x, y = a + (b - a) * i / n, a + (b - a) * (i + 1) / n
        m, h = (x + y) / 2, (y - x) / 2
        out.append((np.array(((math.cos(x), math.sin(x), 1.0), (math.cos(m), math.sin(m), math.cos(h)),
                              (math.cos(y), math.sin(y), 1.0))), (1.0, m, math.tan(h / 2))))
    return out


def _at(maps, t):
    """The kernel's parameter at t in [0, 1] of a piece: a + b t, or for an arc a + 2 atan(b (2 t - 1))."""
    arc, a, b = maps[..., 0], maps[..., 1], maps[..., 2]
    return np.where(arc > 0, a + 2.0 * np.arctan(b * (2.0 * t - 1.0)), a + b * t)


def _cells(maps, t):
    """The rectangles (u0, u1, v0, v1) of parts of pieces in the parameters of their face: maps (n, 2, 3), t (n, 4)."""
    return np.stack([_at(maps[:, k // 2], t[:, k]) for k in range(4)], axis=1)


def _middles(cells):
    """A point well inside of each rectangle (not its very middle, which can lie level with a corner of the face)."""
    return np.stack([0.5377 * cells[:, k] + 0.4623 * cells[:, k + 1] for k in (0, 2)], axis=1)


def _cut(net, t, axis):
    """de Casteljau: the two parts of a net (homogeneous control points, last axis) left and right of t along `axis`."""
    x = np.moveaxis(net, axis, 0).copy()
    n = x.shape[0]
    left, right = np.empty_like(x), np.empty_like(x)
    left[0], right[n - 1] = x[0], x[n - 1]
    for k in range(1, n):
        x = (1.0 - t) * x[:-1] + t * x[1:]
        left[k], right[n - 1 - k] = x[0], x[-1]
    return np.moveaxis(left, 0, axis), np.moveaxis(right, 0, axis)


def _clip(net, a, b, lo, hi, axis):
    """The part of a piece with the parameters [a, b] that lies in [lo, hi]: (net, a, b), or None."""
    if b <= lo or a >= hi:
        return None
    if a < lo:
        net, a = _cut(net, (lo - a) / (b - a), axis)[1], lo
    if b > hi:
        net, b = _cut(net, (hi - a) / (b - a), axis)[0], hi
    return net, a, b


def _end(lo, hi):
    """How near to the ends of a stretch of parameters something counts as being there. The box of a face in its parameters is a
    little wider than the face (_Trim). What lies at its end lies on the border of the face, which its edges are asked for: a
    crease there is none inside of the face, and a piece that only begins there is nothing. (Neither could ever be told to be on
    the face or off it.)"""
    return 1e-11 * (1.0 + hi - lo)


def _periods(k0, k1, lo, hi, period):
    """The shifts by whole periods with which [k0, k1] meets [lo, hi]."""
    if not period:
        return [0.0]
    return [n * period for n in range(math.floor((lo - k1) / period), math.ceil((hi - k0) / period) + 1)]


def _creases(degree, many, pieces):
    """After which of the pieces between the knots of a B-spline it may have a kink: where a knot is there as often as the degree
    says, `many` times, the two sides only meet. (Knots that do not belong to the pieces: anywhere.)"""
    return [len(many) != pieces + 1 or many[i + 1] >= degree for i in range(pieces)]


def _curve(ad, lo, hi):
    """[(net (n + 1, 4), map)] of the curve of an adaptor between two parameters, and its kinks as pieces of one point."""
    from OCP.GeomAbs import GeomAbs_BezierCurve, GeomAbs_BSplineCurve, GeomAbs_Circle, GeomAbs_Ellipse, GeomAbs_Line
    from OCP.GeomConvert import GeomConvert, GeomConvert_BSplineCurveToBezierCurve
    k = ad.GetType()
    if k == GeomAbs_Line:
        p, d = _xyz(ad.Line().Location()), _xyz(ad.Line().Direction())
        return [(np.array(((*(p + lo * d), 1.0), (*(p + hi * d), 1.0))), (0.0, lo, hi - lo))]
    if k in (GeomAbs_Circle, GeomAbs_Ellipse):
        c = ad.Circle() if k == GeomAbs_Circle else ad.Ellipse()
        rx, ry = (c.Radius(),) * 2 if k == GeomAbs_Circle else (c.MajorRadius(), c.MinorRadius())
        at = c.Position()
        o, x, y = _xyz(at.Location()), rx * _xyz(at.XDirection()), ry * _xyz(at.YDirection())
        return [(np.column_stack((r[:, :1] * x + r[:, 1:2] * y + r[:, 2:] * o, r[:, 2])), m) for r, m in _arcs(lo, hi)]
    if k not in (GeomAbs_BSplineCurve, GeomAbs_BezierCurve):
        raise Unknown(f"a curve of the kind {str(k).rsplit('_', 1)[-1]}")
    b = ad.BSpline() if k == GeomAbs_BSplineCurve else GeomConvert.CurveToBSplineCurve_s(ad.Bezier())
    period = b.LastParameter() - b.FirstParameter() if b.IsPeriodic() else 0.0
    conv = GeomConvert_BSplineCurveToBezierCurve(b)
    knots, out = _knots(conv.NbArcs() + 1, conv.Knots), []
    kink = _creases(b.Degree(), [b.Multiplicity(i) for i in range(b.FirstUKnotIndex(), b.LastUKnotIndex() + 1)], conv.NbArcs())
    end = _end(lo, hi)
    for i in range(conv.NbArcs()):
        c = conv.Arc(i + 1)
        net = np.array([(*(_xyz(c.Pole(j)) * c.Weight(j)), c.Weight(j)) for j in range(1, c.NbPoles() + 1)])
        for shift in _periods(knots[i], knots[i + 1], lo, hi, period):
            part = _clip(net, knots[i] + shift, knots[i + 1] + shift, lo, hi, 0)
            if part and part[2] > lo + end and part[1] < hi - end:
                out.append((part[0], (0.0, part[1], part[2] - part[1])))
                if kink[i] and part[2] < hi - end:
                    out.append((part[0][-1:], (0.0, part[2], 0.0)))
    return out


def _knots(n, fill):
    from OCP.collections import Array1_double
    a = Array1_double(1, n)
    fill(a)
    return [a.Value(i) for i in range(1, n + 1)]


def _surface(ad, box):
    """[(net (m + 1, n + 1, 4), map in u, map in v, round)] of the surface of an adaptor over a rectangle of its parameters. Its
    creases are pieces, too, with one control point in the direction across. round: None, or (axis, net of the points of the axis
    at the height of each control point, net of the centre line, the radius about it or 0); axis: (point, direction), and for a
    ball its centre and 0."""
    from OCP.GeomAbs import (GeomAbs_BezierSurface, GeomAbs_BSplineSurface, GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Plane,
                             GeomAbs_Sphere, GeomAbs_SurfaceOfExtrusion, GeomAbs_SurfaceOfRevolution, GeomAbs_Torus)
    k, (u0, u1, v0, v1) = ad.GetType(), box
    if k == GeomAbs_Plane:
        at = ad.Plane().Position()
        o, x, y = _xyz(at.Location()), _xyz(at.XDirection()), _xyz(at.YDirection())
        return [(np.array([[(*(o + u * x + v * y), 1.0) for v in (v0, v1)] for u in (u0, u1)]), (0.0, u0, u1 - u0),
                 (0.0, v0, v1 - v0), None)]
    line = (0.0, v0, v1 - v0)
    if k in (GeomAbs_Cylinder, GeomAbs_Cone, GeomAbs_Sphere, GeomAbs_Torus):
        if k == GeomAbs_Cylinder:
            s, t = ad.Cylinder(), 0.0
            across = [(np.array([(s.Radius(), v, 1.0) for v in (v0, v1)]), line)]
        elif k == GeomAbs_Cone:
            s = ad.Cone()
            r, a = s.RefRadius(), s.SemiAngle()
            across = [(np.array([(r + v * math.sin(a), v * math.cos(a), 1.0) for v in (v0, v1)]), line)]
        elif k == GeomAbs_Sphere:
            s = ad.Sphere()
            across = [(r * (s.Radius(), s.Radius(), 1.0), m) for r, m in _arcs(v0, v1)]
        else:
            s = ad.Torus()
            across = [(np.column_stack((s.MajorRadius() * r[:, 2] + s.MinorRadius() * r[:, 0], s.MinorRadius() * r[:, 1],
                                        r[:, 2])), m) for r, m in _arcs(v0, v1)]
        at = s.Position()
        o, x, y, z = (_xyz(p) for p in (at.Location(), at.XDirection(), at.YDirection(), at.Direction()))

        def turned(ring, prof):                        # (distance from the axis, height, 1), each times its weight
            c, s_, w = (ring[:, None, i, None] for i in range(3))
            r, h, wv = (prof[None, :, i, None] for i in range(3))
            return np.concatenate((c * r * x + s_ * r * y + w * h * z + w * wv * o, w * wv), axis=-1)
        out = []
        for ring, mu in _arcs(u0, u1):
            for prof, mv in across:
                net, axis = turned(ring, prof), turned(ring, prof * (0.0, 1.0, 1.0))
                if k == GeomAbs_Cylinder:
                    about = (o, z), axis, axis, s.Radius()
                elif k == GeomAbs_Cone:
                    about = (o, z), axis, net, 0.0
                elif k == GeomAbs_Sphere:
                    centre = turned(ring, prof * (0.0, 0.0, 1.0))
                    about = (o, 0.0 * z), centre, centre, s.Radius()
                else:
                    about = (o, z), axis, turned(ring, np.column_stack((
                        s.MajorRadius() * prof[:, 2], 0.0 * prof[:, 1], prof[:, 2]))), s.MinorRadius()
                out.append((net, mu, mv, about))
        return out
    if k == GeomAbs_SurfaceOfExtrusion:
        d = _xyz(ad.Direction())
        return [(np.stack([np.column_stack((c[:, :3] + v * c[:, 3:] * d, c[:, 3])) for v in (v0, v1)], axis=1), mu, line, None)
                for c, mu in _curve(ad.BasisCurve(), u0, u1)]
    if k == GeomAbs_SurfaceOfRevolution:
        axis = ad.AxeOfRevolution()
        o, z, out = _xyz(axis.Location()), _xyz(axis.Direction()), []
        for c, mv in _curve(ad.BasisCurve(), v0, v1):
            d = c[:, :3] - c[:, 3:] * o
            up = (d @ z)[:, None] * z
            p = d - up
            q = np.cross(z, p)
            side = p[np.argmax(np.linalg.norm(p, axis=1))]      # the profile lies on one side of the axis, or its radii say nothing
            for ring, mu in _arcs(u0, u1):
                cs, sn, w = (ring[:, None, i, None] for i in range(3))
                net = np.concatenate((cs * p + sn * q + w * (up + c[:, 3:] * o), w * c[None, :, 3:]), axis=-1)
                axis = np.concatenate((w * (up + c[:, 3:] * o), w * c[None, :, 3:]), axis=-1)
                out.append((net, mu, mv, ((o, z), axis, net, 0.0) if (p @ side >= 0).all() and np.linalg.norm(
                    np.cross(p, side), axis=1).max() <= 1e-9 * np.linalg.norm(side) ** 2 else None))
        return out
    if k not in (GeomAbs_BSplineSurface, GeomAbs_BezierSurface):
        raise Unknown(f"a surface of the kind {str(k).rsplit('_', 1)[-1]}")
    from OCP.GeomConvert import GeomConvert, GeomConvert_BSplineSurfaceToBezierSurface
    b = ad.BSpline() if k == GeomAbs_BSplineSurface else GeomConvert.SurfaceToBSplineSurface_s(ad.Bezier())
    ends = [b.UKnot(b.FirstUKnotIndex()), b.UKnot(b.LastUKnotIndex()), b.VKnot(b.FirstVKnotIndex()), b.VKnot(b.LastVKnotIndex())]
    period = (ends[1] - ends[0] if b.IsUPeriodic() else 0.0, ends[3] - ends[2] if b.IsVPeriodic() else 0.0)
    conv, out = GeomConvert_BSplineSurfaceToBezierSurface(b), []
    ku, kv = _knots(conv.NbUPatches() + 1, conv.UKnots), _knots(conv.NbVPatches() + 1, conv.VKnots)
    kink_u = _creases(b.UDegree(), [b.UMultiplicity(i) for i in range(b.FirstUKnotIndex(), b.LastUKnotIndex() + 1)], len(ku) - 1)
    kink_v = _creases(b.VDegree(), [b.VMultiplicity(i) for i in range(b.FirstVKnotIndex(), b.LastVKnotIndex() + 1)], len(kv) - 1)
    eu, ev = _end(u0, u1), _end(v0, v1)
    for i in range(conv.NbUPatches()):
        for su in _periods(ku[i], ku[i + 1], u0, u1, period[0]):
            if ku[i + 1] + su <= u0 + eu or ku[i] + su >= u1 - eu:
                continue
            for j in range(conv.NbVPatches()):
                for sv in _periods(kv[j], kv[j + 1], v0, v1, period[1]):
                    if kv[j + 1] + sv <= v0 + ev or kv[j] + sv >= v1 - ev:
                        continue
                    p = conv.Patch(i + 1, j + 1)
                    net = np.array([[(*(_xyz(p.Pole(r, c)) * p.Weight(r, c)), p.Weight(r, c)) for c in
                                     range(1, p.NbVPoles() + 1)] for r in range(1, p.NbUPoles() + 1)])
                    net, a, z = _clip(net, ku[i] + su, ku[i + 1] + su, u0, u1, 0)
                    net, c, y = _clip(net, kv[j] + sv, kv[j + 1] + sv, v0, v1, 1)
                    out.append((net, (0.0, a, z - a), (0.0, c, y - c), None))
                    if kink_u[i] and z < u1 - eu:
                        out.append((net[-1:], (0.0, z, 0.0), (0.0, c, y - c), None))
                    if kink_v[j] and y < v1 - ev:
                        out.append((net[:, -1:], (0.0, a, z - a), (0.0, y, 0.0), None))
                        if kink_u[i] and z < u1 - eu:                                 # where two creases meet
                            out.append((net[-1:, -1:], (0.0, z, 0.0), (0.0, y, 0.0), None))
    return out


def _crosses_itself(ad, box):
    """Does a face of a cone, a ring or a turned surface go through its own axis? The distance from the axis, with a sign, must not
    be below 0 at one place of the face and above it at another: there the surface runs through itself in the point where it
    meets the axis. No solid has such a face, but the importer makes them (Phase 17, lane pre): a crowned roller, whose side is
    the inner part of a ring that crosses itself, comes out 100 mm high instead of 8 when its two borders do not say which part
    is meant, and the kernel's own check calls it valid."""
    from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_SurfaceOfRevolution, GeomAbs_Torus
    k, (_, _, lo, hi) = ad.GetType(), box
    if k == GeomAbs_Cone:
        r = [ad.Cone().RefRadius() + v * math.sin(ad.Cone().SemiAngle()) for v in (lo, hi)]
    elif k == GeomAbs_Torus:
        turns = [i * math.pi for i in range(math.ceil(lo / math.pi), math.floor(hi / math.pi) + 1)]
        r = [ad.Torus().MajorRadius() + ad.Torus().MinorRadius() * math.cos(v) for v in (lo, hi, *turns)]
    elif k == GeomAbs_SurfaceOfRevolution:
        axis = ad.AxeOfRevolution()
        o, z = _xyz(axis.Location()), _xyz(axis.Direction())
        nets = [c for c, _ in _curve(ad.BasisCurve(), lo, hi)]
        out = []
        for _ in range(6):                                                         # points of the profile, ever more of them
            nets = [half for c in nets for half in (_cut(c, 0.5, 0) if len(c) > 1 else (c,))]
        for c in nets:
            d = c[(0, -1), :3] / c[(0, -1), 3:] - o
            out += list(d - np.outer(d @ z, z))
        out = np.array(out)
        far = out[np.linalg.norm(out, axis=1).argmax()]
        far = far / max(np.linalg.norm(far), 1e-300)
        if np.linalg.norm(np.cross(out, far), axis=1).max() > 1e-6:
            return False                                                           # not in one plane with the axis: no sides
        r = (out @ far).tolist()
    else:
        return False
    return min(r) < -1e-6 and max(r) > 1e-6


class _Trim:
    """The edges of a face in its parameters, as short Bezier pieces, and which side is the face."""
    STEPS, DEPTH, OPEN = 3, 40, 9
    WAYS = [np.array(((math.cos(a), math.sin(a)), (-math.sin(a), math.cos(a)))) for a in (
        0.7312, 2.1147, 4.0021, 5.3309, 1.4363, 3.5871)]

    def __init__(self, face):
        from OCP.BRep import BRep_Tool
        from OCP.Geom2d import Geom2d_TrimmedCurve
        from OCP.Geom2dAdaptor import Geom2dAdaptor_Curve
        from OCP.Geom2dConvert import Geom2dConvert, Geom2dConvert_BSplineCurveToBezierCurve
        from OCP.GeomAbs import GeomAbs_OffsetCurve, GeomAbs_OtherCurve
        from OCP.TopAbs import TopAbs_EDGE, TopAbs_FORWARD, TopAbs_REVERSED
        nets, border, way = [], [], {TopAbs_FORWARD: 1, TopAbs_REVERSED: -1}
        for e in _each(face, TopAbs_EDGE):
            lo, hi = BRep_Tool.Range_s(e, face)
            c = BRep_Tool.CurveOnSurface_s(e, face, lo, hi)
            if c is None or not hi > lo:
                raise Unknown("an edge without a curve on its face")
            if Geom2dAdaptor_Curve(c).GetType() in (GeomAbs_OffsetCurve, GeomAbs_OtherCurve):              # only approximated
                raise Unknown("an edge on an offset curve")
            conv = Geom2dConvert_BSplineCurveToBezierCurve(Geom2dConvert.CurveToBSplineCurve_s(Geom2d_TrimmedCurve(c, lo, hi)))
            for i in range(1, conv.NbArcs() + 1):
                p = conv.Arc(i)
                net = np.array([(p.Pole(j).X() * p.Weight(j), p.Pole(j).Y() * p.Weight(j), p.Weight(j))
                                for j in range(1, p.NbPoles() + 1)])[None]
                for _ in range(self.STEPS if net.shape[1] > 2 else 0):
                    net = np.concatenate(_cut(net, 0.5, 1))
                nets.append(net)
                # the face lies on the left of it: 1, on the right: -1, on both sides: 0 (an edge inside the face)
                border += [way.get(e.Orientation(), 0) * way.get(face.Orientation(), 1)] * len(net)
        if not any(border):
            raise Unknown("a face without a border")
        most = max(net.shape[1] for net in nets)
        for i, net in enumerate(nets):
            while net.shape[1] < most:                                             # the same curve, written with one point more
                n = net.shape[1]
                k = (np.arange(n + 1) / n)[None, :, None]
                net = (1.0 - k) * np.concatenate((net, net[:, -1:]), axis=1) + k * np.concatenate((net[:, :1], net), axis=1)
            nets[i] = net
        self.nets, self.border, self.seen = np.concatenate(nets), np.array(border), {}
        if not (np.isfinite(self.nets).all() and (self.nets[..., 2] > 0).all()):
            raise Unknown("an edge with weights that are not positive")
        q = self.nets[..., :2] / self.nets[..., 2:]
        self.lo, self.hi = q.min(axis=1), q.max(axis=1)
        lo, hi = self.lo.min(axis=0), self.hi.max(axis=0)
        self.near, over = 1e-12 * max(1.0, float(np.abs((lo, hi)).max())), 1e-12 * (hi - lo) + 1e-12
        self.box = (float(lo[0] - over[0]), float(hi[0] + over[0]), float(lo[1] - over[1]), float(hi[1] + over[1]))

    def side(self, p):
        """Do these points (n, 2) of the parameters lie on the face (1), or where it is cut away (0)? The borders of a face go round
        each of its points once, and round no other: -1 where they do anything else, or where it is not certain."""
        w = self.winds(p)
        return np.where((w == 0) | (w == 1), w, -1)

    def sound(self):
        """Do the borders agree on what of the face is there, right beside each of them? Not where two holes overlap, or a hole and
        the outer border, or where one goes round the wrong way. (150 thousand faces in 515 STEP files: all do. The kernel's own
        check does not see each of these, and its classifier takes them in another way than a count does.)"""
        nets = self.nets[self.border != 0]
        nets = nets[::math.ceil(len(nets) / 512)]
        mid, across = _cut(nets, 0.5, 1)[0][:, -1], nets[:, -1, :2] / nets[:, -1, 2:] - nets[:, 0, :2] / nets[:, 0, 2:]
        mid, across = mid[:, :2] / mid[:, 2:], 1e-3 * np.stack((-across[:, 1], across[:, 0]), axis=1)
        w = self.winds(np.concatenate((mid + across, mid - across)))
        return bool(((w == 0) | (w == 1) | (w == self.OPEN)).all())

    def inner(self):
        """A place (u, v) well on the face, or None: left of one of its longest borders, as far from it as that goes."""
        nets, sign = self.nets[self.border != 0], self.border[self.border != 0]
        ends = nets[:, (0, -1), :2] / nets[:, (0, -1), 2:]
        long = np.argsort(-np.linalg.norm(ends[:, 1] - ends[:, 0], axis=1), kind="stable")[:4]
        mid, across = _cut(nets[long], 0.5, 1)[0][:, -1], (ends[long, 1] - ends[long, 0]) * sign[long, None]
        mid, across = mid[:, :2] / mid[:, 2:], np.stack((-across[:, 1], across[:, 0]), axis=1)
        p = np.concatenate([mid + k * across for k in (0.4, 0.1, 0.02, 0.001)])
        on = np.nonzero(self.winds(p) == 1)[0]
        return p[on[0]] if len(on) else None

    def winds(self, p):
        """How many times the borders go round these points (n, 2), counted so that it is 1 on a proper face; OPEN: not certain. A
        ray from a point crosses each border that goes round it once more in the one direction than in the other. Pieces of the
        borders are halved until all of a piece is on one side of the ray's line, or behind the point, or before it: then its ends
        say whether it crosses, and which way. A ray that passes an end too closely says nothing. Two rays more have to say a number
        than any other (one can slip through where two edges do not quite meet)."""
        out, todo = np.full(len(p), self.OPEN), np.arange(len(p))
        said = np.zeros((len(p), 2 * self.OPEN - 1), int)                          # how many rays said -OPEN + 1 .. OPEN - 1
        for k, turn in enumerate(self.WAYS):
            if k not in self.seen:
                on = self.border != 0
                nets = np.concatenate((self.nets[on][..., :2] @ turn.T, self.nets[on][..., 2:]), axis=-1)
                q = nets[..., :2] / nets[..., 2:]
                self.seen[k] = nets, self.border[on], q.min(axis=1), q.max(axis=1), 1e-13 * max(1.0, float(np.abs(q).max()))
            nets, sign, lo, hi, close = self.seen[k]
            at, count, sure = p[todo] @ turn.T, np.zeros(len(todo), int), np.ones(len(todo), bool)
            for i in range(0, len(todo), 512):
                a = at[i:i + 512, None]
                n, m = np.nonzero((lo[:, 1] <= a[..., 1]) & (hi[:, 1] >= a[..., 1]) & (hi[:, 0] >= a[..., 0]))
                n, x, way = n + i, nets[m], sign[m]
                for _ in range(self.DEPTH):
                    q = x[..., :2] / x[..., 2:] - at[n, None]
                    on = ~((q[..., 1] > 0).all(axis=1) | (q[..., 1] < 0).all(axis=1) | (q[..., 0] < 0).all(axis=1))
                    sure[n[on & (np.abs(q[:, (0, -1), 1]).min(axis=1) <= close)]] = False
                    before = on & (q[..., 0] > 0).all(axis=1)
                    up = (q[:, -1, 1] > 0).astype(int) - (q[:, 0, 1] > 0).astype(int)
                    np.add.at(count, n[before], (up * way)[before])
                    on &= ~before & sure[n]
                    n, x, way = n[on], x[on], way[on]
                    if not len(n):
                        break
                    n, x, way = np.tile(n, 2), np.concatenate(_cut(x, 0.5, 1)), np.tile(way, 2)
                sure[n] = False
            said[todo[sure], count[sure].clip(1 - self.OPEN, self.OPEN - 1) + self.OPEN - 1] += 1
            most = np.sort(said[todo], axis=1)
            done = most[:, -1] - most[:, -2] > 1
            out[todo[done]] = said[todo[done]].argmax(axis=1) - self.OPEN + 1
            todo = todo[~done]
            if not len(todo):
                break
        return out

    def crossed(self, cells):
        """Which of these rectangles (u0, u1, v0, v1) an edge of the face crosses, or may cross. An edge along the border of one
        does not: nothing of it is cut away. (The rectangle is taken a little smaller for that.) Pieces of the edges that may come
        into a rectangle are halved until one has an end in it, or all of them are off."""
        mid = np.stack((cells[:, 0] + cells[:, 1], cells[:, 2] + cells[:, 3]), axis=1) / 2
        half = np.stack((cells[:, 1] - cells[:, 0], cells[:, 3] - cells[:, 2]), axis=1) / 2
        half = np.maximum(half - np.maximum(1e-9 * half, self.near), 0.0)
        out = np.zeros(len(cells), bool)
        for i in range(0, len(cells), 512):
            m, h = mid[i:i + 512, None], half[i:i + 512, None]
            c, k = np.nonzero(np.all((m - h < self.hi) & (m + h > self.lo), axis=2))
            c, nets = c + i, self.nets[k]
            for _ in range(self.DEPTH):
                q = nets[..., :2] / nets[..., 2:] - mid[c, None]
                h = half[c]
                n = q[:, -1] - q[:, 0]
                n = np.stack((-n[:, 1], n[:, 0]), axis=1)
                far, wide = np.einsum("nkd,nd->nk", q, n), np.sum(h * np.abs(n), axis=1)[:, None]
                on = ~((q >= h[:, None]).all(axis=1) | (q <= -h[:, None]).all(axis=1)).any(axis=1)
                on &= ~((far > wide).all(axis=1) | (far < -wide).all(axis=1))
                hit = on & ((np.abs(q[:, 0]) < h).all(axis=1) | (np.abs(q[:, -1]) < h).all(axis=1))
                out[c[hit]] = True
                on &= ~out[c]
                c, nets = c[on], nets[on]
                if not len(c):
                    break
                c, nets = np.tile(c, 2), np.concatenate(_cut(nets, 0.5, 1))
            out[c] = True                                                          # not decided: it may
        return out


def _each(shape, kind, outside=None):
    """The faces, edges or vertices of a shape; `outside`: only those that belong to nothing of this kind."""
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
    name = {TopAbs_FACE: "Face", TopAbs_EDGE: "Edge"}.get(kind, "Vertex")
    cast = getattr(TopoDS, name + "_s", None) or getattr(TopoDS, name)
    e = TopExp_Explorer(shape, kind) if outside is None else TopExp_Explorer(shape, kind, outside)
    while e.More():
        yield cast(e.Current())
        e.Next()


class Boundary:
    """The faces and edges of a solid (or of one face) as Bezier pieces, grouped by their number of control points.
    `curved_faces`: how many of its faces are not flat; `curved_edges`: how many edges between flat faces are not straight;
    `curved`: is there any of them, or is it no valid solid (then the kernel's word is not enough)? `free`: has it a ring, a
    free-form, turned or extruded face, or an edge that is no line, circle or ellipse; `loose`: how far its edges and corners may
    lie off its faces, 0 for a clean model. After build(): `unknown`: why it cannot be bounded, or None; `fault`: why it is no
    valid solid, so that nothing about it is known, be it near or far, or None."""

    def __init__(self, shape):
        from OCP.BRep import BRep_Tool
        from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
        from OCP.GeomAbs import (GeomAbs_Circle, GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Ellipse, GeomAbs_Line, GeomAbs_Plane,
                                 GeomAbs_Sphere)
        from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_FORWARD, TopAbs_REVERSED, TopAbs_VERTEX
        self.shape, self.place, self.drawn = shape, None, None                     # `drawn`: this one is that one, moved by `place`
        self.unknown = self.fault = self.groups = self._curved = None
        self.trims, self.sides = [], []
        # flat face: (([origin, x, y of its parameters], its edges), the points and the directions of the axes of the circles among
        # them, {axis: the reach of the face from it, once it is wanted}), all as drawn
        self.flats = {}
        self._faces, self._edges, seen = [], [], {}
        for f in _each(shape, TopAbs_FACE):
            self._faces.append((f, BRepAdaptor_Surface(f, True)))
            self.sides.append({TopAbs_FORWARD: 1, TopAbs_REVERSED: -1}.get(f.Orientation(), 0))      # the normal shows outwards, or
        flat = [ad.GetType() == GeomAbs_Plane for _, ad in self._faces]
        self.curved_faces, self.curved_edges, self.extent = flat.count(False), 0, {}
        simple = GeomAbs_Plane, GeomAbs_Cylinder, GeomAbs_Cone, GeomAbs_Sphere
        self.free = any(ad.GetType() not in simple for _, ad in self._faces)
        for (f, _), is_flat in sorted(zip(self._faces, flat), key=lambda x: x[1]):
            for e in _each(f, TopAbs_EDGE):
                if any(e.IsSame(x) for x in seen.get(hash(e), ())):
                    continue
                seen.setdefault(hash(e), []).append(e)
                self._edges.append(e)
                sort = None if BRep_Tool.Degenerated_s(e) else BRepAdaptor_Curve(e).GetType()
                self.curved_edges += is_flat and sort not in (None, GeomAbs_Line)
                self.free |= sort not in (None, GeomAbs_Line, GeomAbs_Circle, GeomAbs_Ellipse)
        for e in _each(shape, TopAbs_EDGE, TopAbs_FACE):                                              # edges and points of no face
            self._edges.append(e)
            self.curved_edges += BRepAdaptor_Curve(e).GetType() != GeomAbs_Line
        self._points = list(_each(shape, TopAbs_VERTEX, TopAbs_EDGE))
        self.loose = float(max([BRep_Tool.Tolerance_s(e) for e in (*self._edges, *_each(shape, TopAbs_VERTEX))], default=0.0))
        self.loose = self.loose if self.loose > LOOSE_MM else 0.0

    @property
    def curved(self):
        if self._curved is None:
            self._curved = bool(self.curved_faces or self.curved_edges or _is_solid(self.shape) and self.build().fault)
        return self._curved

    def build(self):
        """The pieces, made when they are wanted; and a look whether the solid is one."""
        if self.groups is not None or self.unknown:
            return self
        if self.drawn is not None:
            d = self.drawn.build()
            self.unknown, self.fault, self.trims, self.flats = d.unknown, d.fault, d.trims, d.flats
            self.groups = None if d.groups is None else [g.placed(self.place) for g in d.groups]
            return self
        from OCP.BRep import BRep_Tool
        from OCP.BRepAdaptor import BRepAdaptor_Curve
        from OCP.BRepCheck import BRepCheck_Analyzer
        from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Line, GeomAbs_Plane, GeomAbs_SurfaceOfExtrusion
        from OCP.TopAbs import TopAbs_EDGE
        try:
            if _is_solid(self.shape) and not BRepCheck_Analyzer(self.shape).IsValid():
                raise Unknown(INVALID)
            rows, points = [], set()
            for f, ad in self._faces:
                trim = _Trim(f)
                if not trim.sound():
                    raise Unknown(OVERLAP)
                if _crosses_itself(ad, trim.box):
                    raise Unknown(CROSSED)
                pieces = _surface(ad, trim.box)
                self._compare(ad, pieces)
                self.trims.append(trim)
                rows += [(net, (mu, mv), len(self.trims) - 1, 2, *_round(net, about)) for net, mu, mv, about in pieces]
            made = {}
            for e in self._edges:
                self.trims.append(None)
                pieces, ends = self._edge(e)
                made.setdefault(hash(e), []).append((e, pieces))
                for net, about in pieces:
                    rows.append((net[:, None], ((0.0, 0.0, 1.0),) * 2, len(self.trims) - 1, 1, *_round(net[:, None], about)))
                for p in ends:
                    if (key := tuple(np.round(p[:3] / p[3], 10))) not in points:                   # where edges meet: once
                        points.add(key)
                        rows.append((p[None, None], ((0.0, 0.0, 1.0),) * 2, len(self.trims) - 1, 0, *_round(p[None, None], None)))
            for v in self._points:
                self.trims.append(None)
                p = np.array((*_xyz(BRep_Tool.Pnt_s(v)), 1.0))[None, None]
                rows.append((p, ((0.0, 0.0, 1.0),) * 2, len(self.trims) - 1, 0, *_round(p, None)))
            for k, (f, ad) in enumerate(self._faces):
                if ad.GetType() == GeomAbs_Plane:
                    at = ad.Plane().Position()
                    flat = [_xyz(p) for p in (at.Location(), at.XDirection(), at.YDirection())], [
                        x for e in _each(f, TopAbs_EDGE) for x in next(pieces for w, pieces in made[hash(e)] if w.IsSame(e))]
                    flat = flat[0], _Edges(flat[1])
                    axes = {tuple(np.round(about[0][0], 9)): about[0] for about in flat[1].abouts if about}.values()
                    self.flats[k] = flat, *(np.array([a[i] for a in axes]).reshape(-1, 3) for i in (0, 1)), {}
            faces, n = [ad for _, ad in self._faces], len(self._faces)
            normal = [_xyz(ad.Plane().Axis().Direction()) if ad.GetType() == GeomAbs_Plane else np.zeros(3) for ad in faces]
            straight = [BRepAdaptor_Curve(e).GetType() == GeomAbs_Line for e in self._edges]
            kind = [FLAT if ad.GetType() == GeomAbs_Plane else RULED if ad.GetType() in (
                GeomAbs_Cylinder, GeomAbs_Cone, GeomAbs_SurfaceOfExtrusion) else 0 for ad in faces]
            found = {}
            for net, maps, k, dim, turns, on, along, axis, core, radius in rows:
                if not (np.isfinite(net).all() and (net[..., 3] > 0).all()):              # else it does not lie in its hull
                    raise Unknown("a face or an edge with weights that are not positive")
                sort = kind[k] if k < n else STRAIGHT if dim and straight[k - n] else 0
                way = normal[k] if k < n else _along(net) if sort == STRAIGHT else np.zeros(3)
                centred = radius > 0 and dim == 2 and (not along.any() or net.shape[1] > 2)           # a ball, a ring; no cylinder
                if (most := net[..., 3].max()) != 1.0:                                      # the same with weights of at most 1
                    net, axis, core = net / most, axis / most, core / most
                shape, ways = tuple(max(3, i) for i in net.shape[:2]), tuple(i > 1 for i in net.shape[:2])
                found.setdefault(shape, []).append((*(_raised(x, *shape) for x in (net, axis, core)), maps, k, dim, ways, turns, on,
                                                    along, radius, centred, sort, way))
            self.groups = [_Group(*(np.array(c) for c in zip(*found[shape]))) for shape in sorted(found)]
            if _is_solid(self.shape) and self._tangled():
                raise Unknown(TANGLED)
        except Unknown as e:
            self.unknown, self.groups = str(e), None
            self.fault = self.unknown if self.unknown in (INVALID, OVERLAP, CROSSED, TANGLED) and _is_solid(self.shape) else None
        except Exception as e:  # noqa: BLE001 - what the kernel cannot tell is not known
            self.unknown, self.groups = f"the kernel failed on a face ({type(e).__name__})", None
        return self

    def _tangled(self):
        """Does the solid contradict itself in space? Its boundary has to go round every point once or not at all: what of it is
        there does not depend on who counts, then. Asked just inside and just outside of each face, and beside each corner (of the
        largest solids, of 400 of either): where faces run through each other, or a part of them is turned inside out, some of
        these points are counted twice, or the wrong way round. The kernel's own check does not see that, each face being sound;
        its importer even turns the lobes of a crossed outline against each other to make it so. Two rays have to say the same odd
        number. (A crossing far from all of these places is not noticed. Then a distance is one to the faces as they are drawn, and
        what is inside is counted where it is asked: holds, within.)"""
        at = []
        for k, place in ((k, self.trims[k].inner()) for k in range(0, len(self._faces), math.ceil(len(self._faces) / 400) or 1)):
            if place is not None and self.sides[k]:
                p, du, dv = self._tangents(k, place)
                n, real = _unit(np.cross(du, dv)[None])
                if real[0]:
                    at += [p - BESIDE_MM * n[0], p + BESIDE_MM * n[0]]
        for k, place in self._by_corners():
            p, du, dv = self._tangents(k, place)
            n, real = _unit(np.cross(du, dv)[None])
            if real[0]:
                at += [p - CORNER_MM / 5 * n[0], p + CORNER_MM / 5 * n[0]]
        at, odd = np.array(at).reshape(-1, 3), []
        for e in RAYS[:4]:
            if not len(at):
                return False
            w = _windings(self, at, np.array(e))
            again = (w < 0) | (w > 1)                                                  # (or not certain on this ray)
            for p, n in zip(at[again], w[again]):
                if n != _Trim.OPEN:
                    if (key := (*p.tolist(), int(n))) in odd:
                        return True
                    odd.append(key)
            at = at[again]
        return False

    def _tangents(self, k, place):
        """A point of a face, and the two directions of its parameters there."""
        from OCP.gp import gp_Pnt, gp_Vec
        p, du, dv = gp_Pnt(), gp_Vec(), gp_Vec()
        self._faces[k][1].D1(float(place[0]), float(place[1]), p, du, dv)
        return _xyz(p), _xyz(du), _xyz(dv)

    def _by_corners(self):
        """Beside each corner of the solid a place on one of its faces, [(face, (u, v))]: CORNER_MM along an edge, and as far or
        less into the face. Where a corner sticks out of the solid, or into it, only points close to it are counted wrongly. Not
        at a corner that may lie off its faces: a ray that slips through such a gap is counted wrongly, too."""
        from OCP.BRep import BRep_Tool
        from OCP.gp import gp_Pnt2d, gp_Vec2d
        from OCP.TopAbs import TopAbs_EDGE, TopAbs_FORWARD, TopAbs_REVERSED
        from OCP.TopExp import TopExp
        corners, way = {}, {TopAbs_FORWARD: 1, TopAbs_REVERSED: -1}
        for k, (f, _) in enumerate(self._faces):
            for e in _each(f, TopAbs_EDGE) if self.sides[k] else ():
                side = way.get(e.Orientation(), 0) * way.get(f.Orientation(), 1)                       # 1: the face is on its left
                if side and not BRep_Tool.Degenerated_s(e):
                    for v, first in ((TopExp.FirstVertex_s(e), True), (TopExp.LastVertex_s(e), False)):
                        if not v.IsNull() and BRep_Tool.Tolerance_s(v) <= CORNER_MM / 500:
                            corners.setdefault(hash(v), (k, e, side, first))
        tries = {}
        for k, e, side, first in list(corners.values())[::math.ceil(len(corners) / 400) or 1]:
            lo, hi = BRep_Tool.Range_s(e, self._faces[k][0])
            p, t = gp_Pnt2d(), gp_Vec2d()
            BRep_Tool.CurveOnSurface_s(e, self._faces[k][0], lo, hi).D1(lo if first else hi, p, t)
            p, t = np.array((p.X(), p.Y())), np.array((t.X(), t.Y())) * (1 if first else -1)
            _, du, dv = self._tangents(k, p)
            if (long := np.linalg.norm(t[0] * du + t[1] * dv)) < 1e-9:
                continue
            p = p + CORNER_MM / long * t                                                 # along the edge; from there into the face
            _, du, dv = self._tangents(k, p)
            g = np.array(((du @ du, du @ dv), (du @ dv, dv @ dv))) @ t
            left = np.array((-g[1], g[0])) * (side if first else -side)                        # at a right angle, seen on the face
            if (long := np.linalg.norm(left[0] * du + left[1] * dv)) > 1e-9:
                tries.setdefault(k, []).append([p + CORNER_MM * far / long * left for far in (1.0, 0.3, 0.1)])
        out = []
        for k, places in tries.items():
            on = (self.trims[k].winds(np.array(places).reshape(-1, 2)) == 1).reshape(-1, 3)
            out += [(k, p[int(np.argmax(o))]) for p, o in zip(places, on) if o.any()]
        return out

    def placed(self, matrix):
        """This solid moved by a rigid motion: a 4 x 4 matrix, row by row."""
        b, m = object.__new__(Boundary), np.array(matrix, float).reshape(4, 4)
        b.__dict__.update(self.__dict__)
        b.place, b.drawn = m if self.place is None else m @ self.place, self.drawn or self
        b.groups = b.unknown = b.fault = None
        return b

    def corners(self):
        """Some points of every shell, where the solid is: [[point, ...], ...]."""
        m = np.eye(4) if self.place is None else self.place
        return [[m[:3, :3] @ np.array(p) + m[:3, 3] for p in shell] for shell in corners(self.shape)]

    def box(self):
        """The least box of its control points: it holds the solid. (The kernel's box of a tilted ring is up to 2 % too small.)"""
        groups = self.build().groups
        return np.min([g.lo.min(axis=0) for g in groups], axis=0), np.max([g.hi.max(axis=0) for g in groups], axis=0)

    def reach(self, e, fine=1e-6):
        """The greatest e.p of a point of the shape (e: a unit vector): what none exceeds, at most `fine` more than one of them
        has. Pieces that reach farther than any point known are halved; inside of a face only a place counts where it is level."""
        e, best, todo = np.array(e, float), -math.inf, []
        if self.drawn is not None:
            return self.drawn.reach(e @ self.place[:3, :3], fine) + float(e @ self.place[:3, 3])
        key = tuple(np.round(e, 14))
        if key not in self.extent:
            self.extent[key] = self._reach_of(e, best, todo, fine) + self.loose
        return self.extent[key]

    def _reach_of(self, e, best, todo, fine):
        for g in self.build().groups:
            k = np.nonzero((g.sort != FLAT) & (g.sort != RULED))[0]                  # (these faces reach as far as their edges)
            todo.append((g, k, g.nets[k], np.tile((0.0, 1.0, 0.0, 1.0), (len(k), 1)), g.dim[k] < 2))
        for _ in range(60):
            for _, _, nets, _, there in todo:                                      # its corners are points of a piece
                if there.any():
                    p = nets[there][:, ::nets.shape[1] - 1][:, :, ::nets.shape[2] - 1]
                    best = max(best, float(((p[..., :3] @ e) / p[..., 3]).max()))
            left, now = [], best
            for g, k, nets, t, there in todo:
                h = _flat(nets) @ e
                keep = h.max(axis=1) > best + fine
                for d in (nets[:, 1:] - nets[:, :-1], nets[:, :, 1:] - nets[:, :, :-1]):         # does e.p rise all over the piece?
                    slope = ((d[..., :3] @ e) - d[..., 3] * h.mean(axis=1)[:, None, None]).reshape(len(d), -1)
                    off = np.abs(d[..., 3]).max(axis=(1, 2)) * (h.max(axis=1) - h.min(axis=1)) + ROUND * (
                        1.0 + np.abs(_flat(nets)).max(axis=(1, 2)))
                    keep &= (slope.min(axis=1) - off <= 0) & (slope.max(axis=1) + off >= 0)
                k, nets, t, there = k[keep], nets[keep], t[keep], there[keep]
                if not len(k):
                    continue
                now, parts = max(now, float(h[keep].max())), []
                high = h[keep].reshape(-1, *nets.shape[1:3])
                over = np.stack([np.ptp(high, axis=x).max(axis=1) for x in (1, 2)])
                size = np.stack([np.linalg.norm(np.diff(nets[..., :3] / nets[..., 3:], axis=x), axis=-1).sum(axis=x).max(axis=1)
                                 for x in (1, 2)]) * (0.1 * ~there)               # where an edge may cross it, its size counts, too
                for axis in (0, 1):
                    some = (over[0] + size[0] >= over[1] + size[1]) == (axis == 0)
                    if some.any():
                        m = t[some, 2 * axis:2 * axis + 2].mean(axis=1)
                        for half, end in zip(_cut(nets[some], 0.5, axis + 1), (1, 0)):
                            u = t[some].copy()
                            u[:, 2 * axis + end] = m
                            parts.append((k[some], half, u, there[some]))
                left.append(self._on_face(g, *(np.concatenate(x) for x in zip(*parts))))
            todo = [x for x in left if len(x[1])]
            if not todo:
                return best + fine
            if sum(len(x[1]) for x in todo) > 20_000:
                break
        return max(best + fine, now)

    def _on_face(self, g, k, nets, t, there):
        """These parts of pieces without those that are not on their face; and which are known to be there."""
        keep, there = np.ones(len(k), bool), there.copy()
        for f in np.unique(g.part[k[~there]]):
            some = np.nonzero(~there & (g.part[k] == f))[0]
            cells = _cells(g.maps[k[some]], t[some])
            clear = some[~self.trims[f].crossed(cells)]
            on = self.trims[f].side(_middles(_cells(g.maps[k[clear]], t[clear])))
            keep[clear], there[clear] = on != 0, on > 0
        return g, k[keep], nets[keep], t[keep], there[keep]

    def girths(self, k, which):
        """The least and the greatest distance of a point of flat face k from these of its own axes: two arrays."""
        flat, on, along, known = self.flats[k]
        for i in np.unique(which).tolist():
            if i not in known:
                known[i] = _girth(flat, self.trims[k], on[i], along[i], [np.zeros(3)])
        return np.array([known[i] for i in which.tolist()]).T

    @staticmethod
    def _edge(e):
        """([(net, round)] of an edge, the net points of its ends and its kinks)."""
        from OCP.BRep import BRep_Tool
        from OCP.BRepAdaptor import BRepAdaptor_Curve
        from OCP.Geom import Geom_TrimmedCurve
        from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_OffsetCurve, GeomAbs_OtherCurve
        from OCP.GeomConvert import GeomConvert, GeomConvert_BSplineCurveToBezierCurve
        from OCP.TopExp import TopExp
        if BRep_Tool.Degenerated_s(e):                              # a point: the tip of a cone, a pole
            return [], [np.array((*_xyz(BRep_Tool.Pnt_s(TopExp.FirstVertex_s(e))), 1.0))]
        ad = BRepAdaptor_Curve(e)
        if ad.GetType() in (GeomAbs_OffsetCurve, GeomAbs_OtherCurve):
            raise Unknown("an edge on an offset curve")
        lo, hi = BRep_Tool.Range_s(e)
        c = BRep_Tool.Curve_s(e, lo, hi)
        if c is None:
            raise Unknown("an edge without a curve in space")
        b = GeomConvert.CurveToBSplineCurve_s(Geom_TrimmedCurve(c, lo, hi))
        conv = GeomConvert_BSplineCurveToBezierCurve(b)
        nets = [np.array([(*(_xyz(p.Pole(j)) * p.Weight(j)), p.Weight(j)) for j in range(1, p.NbPoles() + 1)])
                for p in (conv.Arc(i) for i in range(1, conv.NbArcs() + 1))]
        kink = _creases(b.Degree(), [b.Multiplicity(i) for i in range(b.FirstUKnotIndex(), b.LastUKnotIndex() + 1)], len(nets))
        points = [nets[0][0], *(net[-1] for net, k in zip(nets, kink) if k), nets[-1][-1]]
        if ad.GetType() != GeomAbs_Circle:
            return [(net, None) for net in nets], points
        o, z = _xyz(ad.Circle().Location()), _xyz(ad.Circle().Axis().Direction())
        centre = [np.column_stack((net[:, 3:] * o, net[:, 3]))[:, None] for net in nets]
        return [(net, ((o, z), c, c, ad.Circle().Radius())) for net, c in zip(nets, centre)], points

    @staticmethod
    def _compare(ad, pieces):
        """The pieces are the surface: at a few places of some of them."""
        if not pieces:
            raise Unknown("a face without pieces")
        for net, mu, mv, about in pieces[::max(1, len(pieces) // 8)]:
            for tu, tv in ((0.0, 0.0), (0.31, 0.77), (0.5, 0.5), (1.0, 0.13)):
                p = _point(net[None], np.array((tu,)), np.array((tv,)))[0]
                q = ad.Value(float(_at(np.array(mu), tu)), float(_at(np.array(mv), tv)))
                if not np.linalg.norm(p - _xyz(q)) <= AGREE_MM:
                    raise Unknown("a face whose pieces are not its surface")
                if about and about[3]:
                    c = _point(about[2][None], np.array((tu,)), np.array((tv,)))[0]
                    if not abs(np.linalg.norm(p - c) - about[3]) <= AGREE_MM:
                        raise Unknown("a face whose centre line is not its own")


# Why a solid is none. (Of 5400 different solids in 515 STEP files not one is like that.)
INVALID = "the kernel's own check calls it not valid"
OVERLAP = "the borders of a face overlap or cross, so that nobody can say what of it is there"
CROSSED = "a face of it runs through its own axis: a ring or a cone that crosses itself, of which the importer took both parts"
TANGLED = "its faces run through each other, or some are inside out, so that nobody can say what is inside of it"
BESIDE_MM, CORNER_MM = 1e-3, 5e-3


def _is_solid(shape):
    from OCP.TopAbs import TopAbs_SOLID
    return shape.ShapeType() == TopAbs_SOLID


def _girth(flat, trim, on, along, go):
    """The least and the greatest distance from a line (or a point: along 0) that a point of a flat face can have, when the line
    is moved by any of the vectors `go`. Over a plane the distance from a line is convex: it is greatest on an edge of the face;
    and least on an edge, too, unless the line goes through the face (or the point stands over it)."""
    (o, x, y), edges = flat
    n, least, most = np.cross(x, y), math.inf, 0.0
    for g in go:
        for far in (True, False):
            reach = _edge_reach(edges, on + g, along, far)
            least, most = (least, max(most, reach)) if far else (min(least, reach), most)
    slant = n @ along if along.any() else 1.0
    r = np.array([g - go[0] for g in go])
    aside = np.linalg.norm(r - np.outer(r @ along, along), axis=1).max()
    if abs(slant) < 1e-3 or aside > 1e-9:
        return 0.0, most                                                           # along the face, or the line moves across it
    p = on + go[0] - o
    p = p - (p @ n) / slant * (along if along.any() else n)                          # where the line meets the plane
    return 0.0 if trim.side(np.array(((p @ x, p @ y),)))[0] else max(least - aside, 0.0), most


class _Edges:
    """The edges of a flat face, for the question how near and how far they reach."""

    def __init__(self, edges):
        self.nets, self.abouts = [net for net, _ in edges], [about for _, about in edges]
        most = max(len(net) for net in self.nets)
        self.points = np.array([np.concatenate((p, np.repeat(p[-1:], most - len(p), axis=0))) for p in (
            net[:, :3] / net[:, 3:] for net in self.nets)])
        o = [about[0] if about else (np.zeros(3), np.zeros(3)) for about in self.abouts]
        self.on, self.along, self.radius = np.array([a[0] for a in o]), np.array([a[1] for a in o]), np.array(
            [about[3] if about else -1.0 for about in self.abouts])

    def __len__(self):
        return len(self.nets)


def _edge_reach(edges, on, along, far):
    """The greatest (`far`) distance of some curves from a line or a point, from above, or the least one, from below: to 1e-9 mm,
    or as close as some hundred halvings get. No point of a hull is farther than its control points, nor closer than they are in
    one direction; and none of a circle farther than the distance of its centre and its radius together, nor closer than the
    radius, as seen along the line, less that distance. (From a point both are known.) All of them are bounded at once; only
    those that may hold the farthest or the nearest point are looked at any closer."""
    r = edges.points - on
    r = r - (r @ along)[..., None] * along
    size = np.linalg.norm(r, axis=2)
    c = edges.on - on
    if along.any():
        h, c, lean = 0.0, np.linalg.norm(c - (c @ along)[:, None] * along, axis=1), np.abs(edges.along @ along)
    else:
        h, c, lean = np.einsum("nd,nd->n", c, edges.along), np.linalg.norm(np.cross(c, edges.along), axis=1), 1.0
    ring = edges.radius >= 0
    if far:
        known = np.where(ring, -np.hypot(h, c + edges.radius), -math.inf)
        low, real = np.maximum(-size.max(axis=1), known), -np.maximum(size[:, 0], size[:, -1])
    else:
        known = np.where(ring, np.hypot(h, np.maximum(0.0, edges.radius * lean - c)), 0.0)
        m, _ = _unit(r.mean(axis=1))
        low, real = np.maximum(known, np.einsum("nkd,nd->nk", r, m).min(axis=1)), np.minimum(size[:, 0], size[:, -1])
    best = float(real.min())
    some = np.nonzero(low < best - 1e-9)[0]
    if not len(some):
        return abs(min(float(low.min()), best))

    def bounds(net, known):
        """(what no point of the curve exceeds, or falls short of; that of a point on it): far with the sign turned."""
        r = net[:, :3] / net[:, 3:] - on
        r = r - np.outer(r @ along, along)
        size = np.linalg.norm(r, axis=1)
        if far:
            return max(-size.max(), known), -max(size[0], size[-1])
        best, m = known, r.mean(axis=0)
        for _ in range(12):                                                        # the point of its hull next to the line
            d = np.linalg.norm(m)
            if d <= 0:
                break
            k = (r @ m).argmin()
            best = max(best, float(r[k] @ m) / d)
            e = m - r[k]
            m = m - min(max((m @ e) / max(e @ e, 1e-300), 0.0), 1.0) * e
        return best, min(size[0], size[-1])
    todo = [(*bounds(edges.nets[i], float(known[i])), int(i), edges.nets[i], float(known[i])) for i in some]
    heapq.heapify(todo)
    rest = low[low >= best - 1e-9]                                                 # of those that are not looked at
    best, rest, many = min(best, *(x[1] for x in todo)), float(rest.min()) if len(rest) else math.inf, len(edges)
    for _ in range(400):
        if todo[0][0] >= best - 1e-9:
            break
        _, _, _, net, k = heapq.heappop(todo)
        for part in _cut(net, 0.5, 0):
            many += 1
            one = (*bounds(part, k), many, part, k)
            best = min(best, one[1])
            heapq.heappush(todo, one)
    return abs(min(todo[0][0], best, rest))


def _along(net):
    """The direction of a straight edge."""
    d = net[-1, 0, :3] / net[-1, 0, 3] - net[0, 0, :3] / net[0, 0, 3]
    return d / max(np.linalg.norm(d), 1e-300)


def _round(net, about):
    """What a piece carries when it is round, else as if it were its own axis and centre line, with the radius 0."""
    if about is None:
        return False, np.zeros(3), np.zeros(3), net, net, 0.0
    return True, *about[0], *about[1:]


def _raised(net, m, n):
    """The same piece written with m x n control points."""
    for axis, want in ((0, m), (1, n)):
        while (k := net.shape[axis]) < want:
            x = np.moveaxis(net, axis, 0)
            t = (np.arange(k + 1) / k).reshape(-1, *(1,) * (x.ndim - 1))
            net = np.moveaxis((1.0 - t) * np.concatenate((x, x[-1:])) + t * np.concatenate((x[:1], x)), 0, axis)
    return net


class _Group:
    """Pieces with the same numbers of control points, in blocks of neighbours with a common box. (Points, lines, arcs, flat and
    simple round faces are all written with 3 x 3: many small groups would cost more than the points that say nothing.)"""

    def __init__(self, nets, axis, core, maps, part, dim, ways, turns, on, along, radius, centred, sort, normal):
        self.nets, self.axis, self.core, self.maps = nets, axis, core, maps            # and the points of its axis and centre line
        self.part, self.dim = part, dim                                                # its face or edge; 0 a point, 1 a curve, 2
        self.ways = ways                                                  # does it go anywhere along u, along v? (a point does not)
        self.turns, self.on, self.along = turns, on, along                             # is it turned about an axis? the axis
        self.radius, self.centred = radius, centred                              # about its centre line; is that a point or a ring?
        self.sort, self.normal = sort, normal             # FLAT: its normal; STRAIGHT: its direction; RULED; or 0: anything else
        size, first = max(16, math.ceil(len(nets) / 400)), [0]
        for i in range(1, len(nets)):
            if i - first[-1] >= size or size == 16 and part[i] != part[i - 1]:
                first.append(i)
        self.first, self.last = np.array(first), np.array([*first[1:], len(nets)])
        self.block_sort = np.array([sort[i] if (sort[i:j] == sort[i]).all() else 0 for i, j in zip(self.first, self.last)])
        self._boxes()

    def _boxes(self):
        p = _flat(self.nets)
        self.lo, self.hi = p.min(axis=1), p.max(axis=1)
        self.block_lo, self.block_hi = np.minimum.reduceat(self.lo, self.first), np.maximum.reduceat(self.hi, self.first)

    def placed(self, m):
        """These pieces moved by a rigid motion (4 x 4)."""
        g, turn = object.__new__(_Group), m[:3, :3].T
        g.__dict__.update(self.__dict__)
        g.nets, g.axis, g.core = self.nets @ m.T, self.axis @ m.T, self.core @ m.T
        g.on, g.along, g.normal = self.on @ turn + m[:3, 3], self.along @ turn, self.normal @ turn
        g._boxes()
        return g


def _weights(n, t):
    """Bernstein polynomials of degree n at the places t: (len(t), n + 1)."""
    t = np.asarray(t, float)[:, None]
    k = np.arange(n + 1)
    return np.array([math.comb(n, i) for i in range(n + 1)]) * t ** k * (1.0 - t) ** (n - k)


def _point(nets, tu, tv, slopes=False):
    """The point of each net at its (tu, tv); with `slopes` also its derivatives along u and v."""
    m, n = nets.shape[1] - 1, nets.shape[2] - 1
    bu, bv = _weights(m, tu), _weights(n, tv)
    row = np.einsum("nijc,nj->nic", nets, bv)
    h = np.einsum("nic,ni->nc", row, bu)
    p = h[:, :3] / h[:, 3:]
    if not slopes:
        return p
    out = [p]
    du = m * np.einsum("nic,ni->nc", row[:, 1:] - row[:, :-1], _weights(m - 1, tu)) if m else np.zeros_like(h)
    dv = n * np.einsum("nic,ni->nc", np.einsum("nijc,nj->nic", nets[:, :, 1:] - nets[:, :, :-1], _weights(n - 1, tv)), bu) \
        if n else np.zeros_like(h)
    for d in (du, dv):
        out.append((d[:, :3] - d[:, 3:] * p) / h[:, 3:])
    return out


# ------------------------------------------------------------------------------------------------ the way of the first solid
STILL = np.zeros(3)


def _moved(nets, u, s):
    """Nets of control points of the first solid at the stations s, one for each net: it moves by s u."""
    w = nets[..., 3:]
    return np.concatenate((nets[..., :3] + w * (s[:, None] * u)[:, None, None], w), axis=-1)


def _from_axis(p, on, along, u, mid, half, axis_moves):
    """The least and the greatest distance from an axis (a point and a direction, or a point alone: 0) that a point of the hulls
    of p (n, k, 3) can have on the stretch: the points are those at its middle, or the axis is the one that moves. (The farthest
    one is a control point; the nearest is at least as far as they reach in the direction of their middle.)"""
    r = p - (on + mid[:, None] * u if axis_moves else on)[:, None]
    r = r - np.einsum("nkd,nd->nk", r, along)[..., None] * along[:, None]
    m = _unit(r.mean(axis=1))[0]
    go = half * np.linalg.norm(u - (along @ u)[:, None] * along, axis=1)                  # along the axis nothing changes
    return np.einsum("nkd,nd->nk", r, m).min(axis=1) - go, np.linalg.norm(r, axis=-1).max(axis=1) + go


def _middle(s):
    return s.mean(axis=1), (s[:, 1] - s[:, 0]) / 2


# ------------------------------------------------------------------------------------------------ the search
class _Pairs:
    """Pairs of pieces, of a mover (x) and an obstacle (y), all with the same numbers of control points."""
    FIELDS = ("nx", "ny", "ax", "ay", "cx", "cy", "ix", "iy", "tx", "ty", "kx", "ky", "s", "low", "way")
    # nets, those of their axes and of their centre lines, their pieces, the part of each piece ([t0, t1] in u and v), is it known
    # to lie inside its face?, the stretch of the way, the lower bound and the direction that gives it

    def __init__(self, gx, gy, **fields):
        self.gx, self.gy = gx, gy
        self.__dict__.update(fields)

    def __len__(self):
        return len(self.low)

    def take(self, which):
        return _Pairs(self.gx, self.gy, **{k: getattr(self, k)[which] for k in self.FIELDS})

    def plus(self, *others):
        return _Pairs(self.gx, self.gy, **{k: np.concatenate([getattr(x, k) for x in (self, *others)]) for k in self.FIELDS})


def _flat(nets):
    return (nets[..., :3] / nets[..., 3:]).reshape(len(nets), math.prod(nets.shape[1:-1]), 3)


def _low(pairs, u):
    """(a lower bound of the distance of each pair over its stretch, the direction that gives it)."""
    mid, half = _middle(pairs.s)
    x, y = _flat(_moved(pairs.nx, u, mid)), _flat(pairs.ny)
    c, across = x.mean(axis=1) - y.mean(axis=1), []
    for nets, moves in ((pairs.nx, True), (pairs.ny, False)):
        if nets.shape[1] > 1 and nets.shape[2] > 1:                               # across the piece, to the other one
            p = (x if moves else y).reshape(*nets.shape[:3], 3)
            m = np.cross(p[:, -1, -1] - p[:, 0, 0], p[:, 0, -1] - p[:, -1, 0])
            across.append(np.where((np.einsum("nd,nd->n", m, c) < 0)[:, None], -m, m))
    gx, gy, n = pairs.gx, pairs.gy, len(pairs)
    both = gx.radius[pairs.ix] + gy.radius[pairs.iy]
    k = np.nonzero(both > 0)[0]                                                    # those with a radius also by their centre lines
    x, y = np.concatenate((x, _flat(_moved(pairs.cx[k], u, mid[k])))), np.concatenate((y, _flat(pairs.cy[k])))
    low, e = _apart(x, y, np.concatenate((half, half[k])), u, [np.concatenate((m, np.zeros((len(k), 3)))) for m in across])
    best, to = low[:n], e[:n]

    def better(k, low, e):
        up = low > best[k]
        best[k[up]], to[k[up]] = low[up], e[up]
    better(k, low[n:] - both[k], e[n:])
    asks = []
    for outer, inner, moves in (("y", "x", False), ("x", "y", True)):               # the inner one within the outer one
        g, i = getattr(pairs, "g" + outer), getattr(pairs, "i" + outer)
        k = np.nonzero(g.turns[i])[0]
        if len(k):
            on, along = g.on[i[k]], g.along[i[k]]
            out = (y if moves else x)[k].mean(axis=1) - (on + mid[k][:, None] * u if moves else on)    # from its axis to the inner
            out = _across(out, along)
            p = getattr(pairs, "a" + inner)[k]
            reach = _from_axis(_flat(p if moves else _moved(p, u, mid[k])), on, along, u, mid[k], half[k], moves)[1]
            better(k, _radii(pairs, outer, k)[0] - reach - _radii(pairs, inner, k)[1], out)
            asks += [(k[some], q, r, less, out[some], along[some]) for some, q, r, less in
                     _meridian(pairs, outer, inner, k, u, mid[k], half[k])]
    if asks:                                                                       # all of them at once
        def filled(which):
            most = max(a[which].shape[1] for a in asks)
            p = np.concatenate([np.concatenate((a[which], np.repeat(a[which][:, -1:], most - a[which].shape[1], axis=1)), axis=1)
                                for a in asks])
            return np.concatenate((p, np.zeros((*p.shape[:2], 1))), axis=2)
        low, e = _apart(filled(1), filled(2), np.zeros(sum(len(a[0]) for a in asks)), STILL, ())
        at = 0
        for k, _, _, less, out, along in asks:
            m, at = slice(at, at + len(k)), at + len(k)
            better(k, low[m] - less - 1e-9, e[m, :1] * out + e[m, 1:2] * along)
    return np.maximum(np.where(np.isfinite(best), best, 0.0) - SAFETY_MM, 0.0), to


def _meridian(pairs, outer, inner, k, u, mid, half):
    """What bounds the distance of pairs from the radii and heights of their points about the axis of the `outer` piece: [(which
    of them, those of the inner one's points, those of the outer one's, what goes off their distance)]. A piece around a centre (a
    ball, a ring) can count as that centre, less its radius."""
    g, i, h, j = (getattr(pairs, c + side) for side in (outer, inner) for c in "gi")
    i, j, moves = i[k], j[k], outer == "x"
    on0, along, out = g.on[i], g.along[i], []

    def drawn(r, a, on, along):
        """Radii and heights; a profile that reaches beyond the axis is there with both signs."""
        z = np.einsum("nkd,nd->nk", a - on[:, None], along)
        beyond = (r < 0).any(axis=1)[:, None]
        return np.concatenate((np.stack((r, z), axis=2), np.stack((np.where(beyond, -r, r), z), axis=2)), axis=1)

    def seen(p, on, along):
        """Those of anything: within a hull the radius is no more than the control points say, taken together, and no less than
        their extents in one direction do."""
        d = p - on[:, None]
        z = np.einsum("nkd,nd->nk", d, along)
        d = d - z[..., None] * along[:, None]
        m = _unit(d.mean(axis=1))[0]
        return np.concatenate((np.stack((np.einsum("nkd,nd->nk", d, m), z), axis=2),
                               np.stack((np.linalg.norm(d, axis=2), z), axis=2)), axis=1)
    go = mid[:, None] * u
    on, along2 = on0 + go if moves else on0, h.along[j]
    axes, lean = along.any(axis=1), np.linalg.norm(np.cross(along, along2), axis=1)
    same = h.turns[j] & axes & along2.any(axis=1) & (lean < 1e-7)                         # (a ball has no axis)

    def points(which, some):
        """Control points of the inner piece, of its centre line or of its axis, at the middle of the stretch."""
        p = getattr(pairs, which + inner)[k[some]]
        return _flat(p if moves else _moved(p, u, mid[some]))
    up, aside = half * np.abs(along @ u), half * np.linalg.norm(u - (along @ u)[:, None] * along, axis=1)  # along the axis, across
    own = drawn(*_profile(pairs, outer, k), on0, along)                                                        # its profile

    def all_the_way(some, q):
        go = np.stack((np.zeros(len(some)), up[some]), axis=1)[:, None]
        return np.concatenate((q - go, q + go), axis=1)
    some = np.nonzero(same)[0]
    if len(some):
        r, _ = _profile(pairs, inner, k[some])
        a = getattr(pairs, "a" + inner)[k[some]][:, :1]
        a = _flat(a if moves else _moved(a, u, mid[some]))
        d = a - on[some][:, None]                                               # how far the one axis is from the other there
        d = np.linalg.norm(d - np.einsum("nkd,nd->nk", d, along[some])[..., None] * along[some][:, None], axis=2).max(axis=1) + \
            lean[some] * np.abs(r).max(axis=1)
        same[some] = d < 5e-9
        some, r, a, d = (x[d < 5e-9] for x in (some, r, a, d))
        out.append((some, all_the_way(some, drawn(r, a, on[some], along[some])), own[some], aside[some] + d))
    some = np.nonzero(~same & axes)[0]
    if len(some):
        out.append((some, all_the_way(some, seen(points("n", some), on[some], along[some])), own[some], aside[some]))
    mine, other = g.radius[i] * g.centred[i], h.radius[j] * h.centred[j]
    some = np.nonzero(axes & (mine + other > 0))[0]
    if len(some):
        core = _flat(getattr(pairs, "c" + outer)[k[some]][:, :1])
        core = np.where(mine[some, None, None] > 0, seen(core, on0[some], along[some]), own[some])
        q = seen(np.where(other[some, None, None] > 0, points("c", some), points("n", some)), on[some], along[some])
        out.append((some, all_the_way(some, q), core, aside[some] + mine[some] + other[some]))
    return out


def _profile(pairs, side, k):
    """The control points of a turned piece's profile, its first border: (their radii, their points on the axis). A radius is
    counted in the direction in which the profile lies from the axis; below 0 the point is beyond it, which control points of a
    fat ring can be while the ring is not."""
    a = _flat(getattr(pairs, "a" + side)[k][:, :1])
    d = _flat(getattr(pairs, "n" + side)[k][:, :1]) - a
    far = d[np.arange(len(d)), np.linalg.norm(d, axis=2).argmax(axis=1)]
    return np.einsum("nkd,nd->nk", d, _unit(far)[0]), a


def _radii(pairs, side, k):
    """(least, greatest) distance of a piece's points from its own axis: 0 for one that has none. (The axis of a ball is its
    centre.)"""
    r = _profile(pairs, side, k)[0]
    g, i = getattr(pairs, "g" + side), getattr(pairs, "i" + side)[k]
    ball = g.turns[i] & ~g.along[i].any(axis=1)
    return np.where(ball, g.radius[i], np.maximum(r.min(axis=1), 0.0)), np.where(ball, g.radius[i], np.abs(r).max(axis=1))


def _asker(x, y, half, u):
    """For two sets of control points (n, k, 3), the first where it is at the middle of the stretch: a function that says for one
    direction e for each pair how far apart they are along it over the whole stretch, and the difference of the two points that
    say so."""
    row = np.arange(len(x))

    def ask(e):
        ex, ey, eu = np.einsum("nkd,nd->nk", x, e), np.einsum("nkd,nd->nk", y, e), e @ u
        i, j = ex.argmin(axis=1), ey.argmax(axis=1)
        return ex[row, i] - ey[row, j] - half * np.abs(eu), x[row, i] - (half * np.sign(eu))[:, None] * u - y[row, j]
    return ask


def _unit(e):
    """These vectors with the length 1, and which of them have a direction at all."""
    size = np.linalg.norm(e, axis=1)
    return e / np.where(size > 1e-150, size, 1.0)[:, None], size > 1e-150


def _across(v, along):
    """Unit vectors across the unit vectors `along`: v as far as it is, or any of them where nothing but rounding is left of v. (A
    ball has no axis, along 0: then it is v.)"""
    w, size = v - np.einsum("nd,nd->n", v, along)[:, None] * along, np.linalg.norm(v, axis=1)
    weak = np.linalg.norm(w, axis=1) <= 1e-9 * (1.0 + size)
    w[weak] = np.eye(3)[np.abs(along[weak]).argmin(axis=1)]
    for _ in range(2):                                                             # twice: exact also when little was left
        w = _unit(w - np.einsum("nd,nd->n", w, along)[:, None] * along)[0]
    return w


def _closer(c, w, last):
    """The point next to 0 of the triangles c, w, last: all three are points of a hull, w the one that lies farthest towards 0 and
    `last` the one before it. (Gilbert's method takes the line from c to w alone, and goes to and fro between the two ends of an
    edge.)"""
    a = np.stack((c, c, last))                                                     # the nearest points of its three sides
    d = a - np.stack((w, last, w))
    k = np.einsum("snd,snd->sn", d, d)
    side = a - (np.einsum("snd,snd->sn", a, d) / np.where(k > 0, k, 1.0)).clip(0.0, 1.0)[..., None] * d
    best = side[np.einsum("snd,snd->sn", side, side).argmin(axis=0), np.arange(len(c))]
    u, v = -d[0], -d[1]                                                       # and the foot in its plane, if it lies between them
    uu, vv, uv = k[0], k[1], np.einsum("nd,nd->n", u, v)
    cu, cv, size = np.einsum("nd,nd->n", c, u), np.einsum("nd,nd->n", c, v), uu * vv - uv * uv
    real = size > 1e-10 * uu * vv
    size = np.where(real, size, 1.0)
    p, q = (uv * cv - vv * cu) / size, (uv * cu - uu * cv) / size
    return np.where((real & (p >= 0) & (q >= 0) & (p + q <= 1))[:, None], c + p[:, None] * u + q[:, None] * v, best)


def _apart(x, y, half, u, across):
    """(a lower bound of the distance of each pair of sets of control points, the direction that gives it). `across`: directions
    to ask first."""
    n, ask = len(x), _asker(x, y, half, u)
    best, to = np.full(n, -np.inf), np.zeros((n, 3))
    c = last = x.mean(axis=1) - y.mean(axis=1)
    for k in range(len(across) + 6):
        e, real = _unit(across[k] if k < len(across) else c)
        got, w = ask(e)
        better = real & (got > best)
        best, to = np.where(better, got, best), np.where(better[:, None], e, to)
        if k >= len(across):
            c, last = _closer(c, w, last), w
    return best, to


def _better(pairs, u):
    """Better bounds for the pairs that the first ones did not settle: by the centre line of one round piece and the other as it is;
    and from what they are apart across the direction that gave the last bound: along perpendicular directions the distances
    add up like the sides of a right angle."""
    mid, half = _middle(pairs.s)
    x, y = _flat(_moved(pairs.nx, u, mid)), _flat(pairs.ny)
    rx, ry = pairs.gx.radius[pairs.ix], pairs.gy.radius[pairs.iy]
    k = np.nonzero((rx > 0) & (ry > 0))[0]
    if len(k):
        for a, b, r in ((_flat(_moved(pairs.cx[k], u, mid[k])), y[k], rx[k]), (x[k], _flat(pairs.cy[k]), ry[k])):
            low, e = _apart(a, b, half[k], u, ())
            up = low - r - SAFETY_MM > pairs.low[k]
            pairs.low[k[up]], pairs.way[k[up]] = (low - r - SAFETY_MM)[up], e[up]
    ask, e = _asker(x, y, half, u), _unit(pairs.way)[0]

    def across(c):
        return c - np.einsum("nd,nd->n", c, e)[:, None] * e
    first, side, to = np.maximum(ask(e)[0], 0.0), np.zeros(len(x)), np.zeros((len(x), 3))
    c = last = across(x.mean(axis=1) - y.mean(axis=1))
    for _ in range(4):
        d, real = _unit(across(_unit(c)[0]))                                       # (what is left of c may be rounding along e)
        got, w = ask(d)
        better = real & (np.abs(np.einsum("nd,nd->n", d, e)) < 1e-12) & (got > side)
        side, to = np.where(better, got, side), np.where(better[:, None], d, to)
        w = across(w)
        c, last = across(_closer(c, w, last)), w
    third = np.cross(e, to)
    third = np.maximum(np.maximum(ask(third)[0], ask(-third)[0]), 0.0)
    pairs.low = np.fmax(pairs.low, np.sqrt(first ** 2 + side ** 2 + third ** 2) * (1.0 - 1e-11) - SAFETY_MM)


def _may_be_closest(pairs, u, apart=False):
    """Can the closest place of each pair lie inside both pieces, as far as they are pieces of faces? There the line between the
    two points is perpendicular to both. With c the vector between the middles, r how far a vector between two points can be from
    it, and a slope that is g within d: (c + r).(g + d) cannot be 0 when |c.g| > r |g| + d (|c| + r). `pairs.low`, a bound of each
    pair: where it is positive, the line has a direction. All the slopes of the two are perpendicular to it, so any three of them
    lie in one plane, wherever the pieces are. Three whose determinant cannot be 0 rule the pair out, also when the two are very
    close to each other (the flat end of a pin and the wall of its bore)."""
    mid, half = _middle(pairs.s)
    nx = _moved(pairs.nx, u, mid)
    x, y = _flat(nx), _flat(pairs.ny)
    mx, my = x.mean(axis=1), y.mean(axis=1)
    rx, ry = (np.linalg.norm(p - m[:, None], axis=2).max(axis=1) for p, m in ((x, mx), (y, my)))
    c = mx - my
    r = rx + ry + half * np.linalg.norm(u) + SAFETY_MM
    size, out, slopes = np.linalg.norm(c, axis=1), np.ones(len(pairs), bool), []
    rounding = ROUND * (1.0 + np.maximum(np.abs(x).max(axis=(1, 2)), np.abs(y).max(axis=(1, 2))))
    for nets, m, far, g, i in ((nx, mx, rx, pairs.gx, pairs.ix), (pairs.ny, my, ry, pairs.gy, pairs.iy)):
        for axis, h in enumerate((nets[:, 1:] - nets[:, :-1], nets[:, :, 1:] - nets[:, :, :-1])):
            has, h = g.ways[i, axis], h.reshape(len(nets), -1, 4)                   # a point has no slope, an edge has one: the
            if not has.any():                                                       # equal points of their nets differ by rounding
                continue
            v = h[..., :3] - h[..., 3:] * m[:, None]                                # the slope at a point m, times a weight
            s = v.mean(axis=1)
            d = np.linalg.norm(v - s[:, None], axis=2).max(axis=1) + np.abs(h[..., 3]).max(axis=1) * far + rounding
            length = np.linalg.norm(s, axis=1)
            out &= ~(has & (np.abs(np.einsum("nc,nc->n", c, s)) > r * length + d * (size + r)))
            slopes.append((s, length, length + d, has))
    for (a, la, da, ha), (b, lb, db, hb), (e, le, de, he) in itertools.combinations(slopes, 3) if apart else ():
        out &= ~((pairs.low > 0) & ha & hb & he & (np.abs(np.einsum("nc,nc->n", np.cross(a, b), e)) >
                                                   da * db * de - la * lb * le + 1e-12 * da * db * de))
    return out


def _under(pairs, u):
    """The pairs with every piece of a flat face cut down to what lies straight over or under the other piece on the way: a
    closest place inside a flat face is the foot of the other point. (One on an edge of the face is asked with the edge.)"""
    (mid, half), keep = _middle(pairs.s), np.ones(len(pairs), bool)
    for flat, other, back in (("x", "y", -1.0), ("y", "x", 1.0)):
        g, i = getattr(pairs, "g" + flat), getattr(pairs, "i" + flat)
        k = np.nonzero(g.sort[i] == FLAT)[0]
        if not len(k):
            continue
        net, whole, t = getattr(pairs, "n" + flat)[k], g.nets[i[k]], getattr(pairs, "t" + flat).copy()
        o, p, parts, cut = net[:, 0, 0, :3], _flat(getattr(pairs, "n" + other)[k]) + (back * mid[k][:, None] * u)[:, None], [], []
        rounding = ROUND * (1.0 + np.abs(p).max(axis=(1, 2)) + np.abs(o).max(axis=1))
        p = p - o[:, None]
        for part, line in ((net[:, -1, 0], whole[:, -1, 0] - whole[:, 0, 0]), (net[:, 0, -1], whole[:, 0, -1] - whole[:, 0, 0])):
            size = np.linalg.norm(line[:, :3], axis=1)                         # (the whole tells the direction better than a part)
            e = line[:, :3] / np.where(size > 0, size, 1.0)[:, None]
            h, go = np.einsum("nkd,nd->nk", p, e), half[k] * np.abs(e @ u) + SAFETY_MM + rounding * (
                1.0 + np.abs(p).max(axis=(1, 2)) / np.where(size > 0, size, 1.0))
            size = np.maximum(np.einsum("nd,nd->n", part[:, :3] - o, e), 0.0)
            lo, hi = h.min(axis=1) - go, h.max(axis=1) + go
            keep[k] &= ~((hi < 0) | (lo > size))
            lo, hi = np.clip(lo, 0.0, size), np.clip(hi, 0.0, size)
            parts.append((e, lo, hi))
            size = np.where(size > 0, size, math.inf)                                   # (a piece without any size stays as it is)
            cut.append((lo / size, np.where(np.isfinite(size), hi / size, 1.0)))
        (a, a0, a1), (b, b0, b1) = parts
        m, n = (np.linspace(0.0, 1.0, i) for i in net.shape[1:3])
        new = o[:, None, None] + (a0[:, None] + (a1 - a0)[:, None] * m)[:, :, None, None] * a[:, None, None] + \
            (b0[:, None] + (b1 - b0)[:, None] * n)[:, None, :, None] * b[:, None, None]
        new = np.concatenate((new, np.ones((*new.shape[:3], 1))), axis=-1)
        for which in "nac":
            x = getattr(pairs, which + flat).copy()
            x[k] = new
            setattr(pairs, which + flat, x)
        for i, (lo, hi) in ((0, cut[0]), (2, cut[1])):
            t0, size = t[k, i], t[k, i + 1] - t[k, i]
            t[k, i], t[k, i + 1] = t0 + lo * size, t0 + hi * size
        setattr(pairs, "t" + flat, t)
    return pairs if keep.all() else pairs.take(keep)


def _bend(nets, e):
    """How far each net is from being straight along u and along v, as seen along e: what its hull is wider than the piece."""
    h, out = np.einsum("nijc,nc->nij", nets[..., :3] / nets[..., 3:], e), []
    for axis in (1, 2):
        x = np.moveaxis(h, axis, 1)
        t = np.linspace(0.0, 1.0, x.shape[1])[None, :, None] if x.shape[1] > 1 else np.zeros((1, 1, 1))
        out.append(np.abs(x - (1.0 - t) * x[:, :1] - t * x[:, -1:]).max(axis=(1, 2)))
    return out


def _lengths(nx, ny, m, travel):
    """How long each piece is along u and along v (its control polygon: a closed piece ends where it begins), and the stretch:
    across the direction m in which the solid moves, and along it as far as the one is longer than the other. (A pin that is
    pushed along itself is a longer pin; to cut both helps nothing.)"""
    rows = []
    for nets in (nx, ny):
        p = nets[..., :3] / nets[..., 3:]
        for axis in (1, 2):
            c = np.moveaxis(p, axis, 1)
            h, d = np.einsum("nijc,nc->nij", c, m), np.diff(c, axis=1)
            d = d - np.einsum("nijc,nc->nij", d, m)[..., None] * m[:, None, None]
            rows.append((np.linalg.norm(d, axis=-1).sum(axis=1).max(axis=1), np.ptp(h, axis=1).max(axis=1)))
    across, along = (np.stack([r[k] for r in rows], axis=1) for k in (0, 1))
    size = np.sqrt(across ** 2 + np.maximum(along - travel[:, None], 0.0) ** 2)
    return np.concatenate((size, np.maximum(travel - along.max(axis=1), 0.0)[:, None]), axis=1)


def _halves(pairs, u, need):
    """Each pair as two, in one list: the one of its parts halved that costs its bound most, one of the pieces along u or v, or
    the stretch. A hull loses nothing on what is straight, the way included, only on what is bent. When all that is bent does not
    make up for what the bound lacks, the two are not all there or do not face each other: then the longest is halved, as it is in
    part where an edge may cross."""
    mid, half = _middle(pairs.s)
    nx, size = _moved(pairs.nx, u, mid), np.linalg.norm(u)
    bend = np.stack((*_bend(nx, pairs.way), *_bend(pairs.ny, pairs.way), 0.0 * half), axis=1)
    size = _lengths(nx, pairs.ny, np.broadcast_to(u / (size or 1.0), (len(half), 3)), 2.0 * half * size)
    score = np.maximum(bend, np.where(pairs.kx & pairs.ky, 0.0, 0.2)[:, None] * size)
    score = np.where((bend.sum(axis=1) < need - pairs.low)[:, None], size, score)
    which = score.argmax(axis=1)
    parts = []
    for k in range(5):
        p = pairs.take(which == k)
        if not len(p):
            continue
        a, b = p.take(slice(None)), p.take(slice(None))
        if k == 4:
            m = p.s.mean(axis=1)
            a.s, b.s = np.stack((p.s[:, 0], m), axis=1), np.stack((m, p.s[:, 1]), axis=1)
        else:
            side, axis = ("x", "y")[k // 2], k % 2
            a_net, b_net = _cut(getattr(p, "n" + side), 0.5, axis + 1)
            more = [(k, _cut(getattr(p, k + side), 0.5, axis + 1)) for k in "ac"]
            t = getattr(p, "t" + side)
            m = t[:, 2 * axis:2 * axis + 2].mean(axis=1)
            ta, tb = t.copy(), t.copy()
            ta[:, 2 * axis + 1], tb[:, 2 * axis] = m, m
            setattr(a, "n" + side, a_net)
            setattr(b, "n" + side, b_net)
            for k, (a_, b_) in more:
                setattr(a, k + side, a_)
                setattr(b, k + side, b_)
            setattr(a, "t" + side, ta)
            setattr(b, "t" + side, tb)
        parts += [a, b]
    return parts[0].plus(*parts[1:])


def _gaps(xlo, xhi, ylo, yhi, s, u):
    """The distance of boxes, the first moving over the stretch s."""
    a, b = s[:, :1] * u, s[:, 1:] * u
    lo, hi = xlo + np.minimum(a, b), xhi + np.maximum(a, b)
    return np.linalg.norm(np.maximum(np.maximum(lo - yhi, ylo - hi), 0.0), axis=1)


class Search:
    """The question for one pair of solids: `x` moves by s u, `y` stands still. Best first: whatever may hold the closest place is
    looked at before anything else, so the best distance found soon rules out the rest."""

    def __init__(self, x, y, u=(0.0, 0.0, 0.0)):
        self.x, self.y, self.u = x.build(), y.build(), np.array(u, float)
        self.unknown = next((f"the {n} solid: {b.unknown}" for n, b in (("first", self.x), ("second", self.y)) if b.unknown), None)
        self.loose, self.spent = self.x.loose + self.y.loose, 0

    # -------------------------------------------------------------------------------------------- the questions
    def closest(self, a, b, known=math.inf, enough=math.inf, limit=WORK):
        """The closest place over the stations [a, b], when it is closer than `known` (a distance that is known for this pair).
        `enough`: a lower bound that serves its purpose, or how to get it from the best distance found. {"proven_mm": no two points
        are closer than this, "found_mm", "s_mm", "point_a", "point_b": the closest two points found, None when they are not closer
        than `known`, "complete": the search ended}. (Of boundaries: within() tells whether one solid lies inside the other.)"""
        out = {"proven_mm": 0.0, "found_mm": None, "s_mm": None, "point_a": None, "point_b": None, "complete": False}
        if not self.unknown:
            low, best, place = self._search(float(a), float(b), float(known), False, limit,
                                            enough if callable(enough) else lambda _: enough)
            out.update(proven_mm=low, complete=low + self.loose >= best - slack(best) - SAFETY_MM or best <= CONTACT_MM)
            if place is not None:
                out.update(found_mm=best, s_mm=place[0], point_a=place[1], point_b=place[2])
        return out

    def keeps(self, a, b, level, limit=WORK):
        """Is it proven that the two keep the distance `level` over [a, b]?"""
        if self.unknown:
            return False
        low, _, place = self._search(float(a), float(b), float(level), True, limit)
        return place is None and low >= level

    def first(self, a, b, level, hit, fine, limit=WORK):
        """How far from a on is it proven that the two keep the distance `level`, and where are they first found closer?
        (lo, hi, place): every station before lo is proven, and lo = b when all are up to the end. hi: a station at which two
        points are at a distance d with hit(d), at most `fine` behind lo, and place = (d, point, point); both None when the proof
        ends at lo and none was found that near."""
        a, b = float(a), float(b)
        lo, hi, found, todo, end = a, None, None, [(a, b)], self.spent + limit
        while todo and not self.unknown:
            s0, s1 = todo.pop()
            if hi is not None:
                if s0 >= hi:
                    break
                s1 = min(s1, hi)
            low, d, place = self._search(s0, s1, float(level), True, max(1, min(end - self.spent, limit // 8)))
            if place is None and low >= level:
                lo = s1
                continue
            if place is not None and hit(d):
                hi = s1 = place[0]
                found = d, place[1], place[2]
            if s1 - s0 <= fine or self.spent >= end:
                break
            m = (s0 + s1) / 2
            todo += [(m, s1), (s0, m)]
        return (lo, hi, found) if hi is not None and hi - lo <= fine else (lo, None, None)

    def within(self, s=0.0):
        """Does one of the two solids lie inside the other at the station s, or a part of its boundary? (within)"""
        return within(self.x, self.y, s * self.u)

    # -------------------------------------------------------------------------------------------- the search
    def _search(self, a, b, goal, fixed, limit, enough=None):
        """Look at pairs of pieces until every bound reaches the goal. fixed: the goal is a distance to keep, and one real
        distance below it ends the search. Else it is the best real distance so far, less what the proof may stay below it.
        (the lowest bound, the best real distance or the goal, its place or None). The edges of a face are asked where they are
        in space; where they may lie off the face, all is proven that much farther."""
        level = goal
        goal += self.loose if fixed else 0.0
        best, place, at, work, idle, live = goal, None, None, 0, 0, []
        self.ends, self.girths = (a, b), {}

        def need():
            return goal if fixed else best - (slack(best) if work >= POLISH else min(FINE_MM, slack(best)))

        def look(pairs):
            """New pairs: without the ones that are not on the solids or are far enough; and the best of their middles. (Along a
            constant gap no place is better than the last one, and where a level is to be proven there should be none at all: they
            are looked for more and more rarely.)"""
            nonlocal best, place, at, work, idle
            idle += 1
            work += len(pairs)
            pairs = _under(pairs, self.u)
            if len(pairs):
                pairs = pairs.take(_may_be_closest(pairs, self.u))
            if len(pairs):
                low, pairs.way = _low(pairs, self.u)
                pairs.low = np.maximum(pairs.low, low)
                pairs = pairs.take(pairs.low < need())
            if len(pairs):
                self._by_edges(pairs)
                a, b = pairs.gx.sort[pairs.ix], pairs.gy.sort[pairs.iy]
                pairs = pairs.take((pairs.low < need()) & ~((pairs.low > 0) & (a + b == FLAT + STRAIGHT)))
            if len(pairs):
                _better(pairs, self.u)
                pairs = pairs.take(pairs.low < need())
            if len(pairs):
                pairs = self._trimmed(pairs.take(_may_be_closest(pairs, self.u, True)))
            if len(pairs) and (not idle % 16 or (idle < 64 if not fixed else not idle & (idle - 1))):
                order = np.argsort(pairs.low, kind="stable")
                sure = order[(pairs.kx & pairs.ky)[order]][:TRIES // 2]                    # (what is found there is on both)
                first = np.unique(np.concatenate((order[:TRIES], sure)))
                d, s, p, q, t = self._nearest(pairs.take(first))
                for i in np.argsort(d, kind="stable"):
                    if d[i] >= best:
                        break
                    if self._real(pairs, first[i], t[i]):
                        idle = idle if best - d[i] < 1e-6 * best else 0
                        best, place = float(d[i]), (float(s[i]), p[i].tolist(), q[i].tolist())
                        at = pairs.take(first[i:i + 1]), t[i:i + 1], s[i:i + 1]
                        pairs = pairs.take(pairs.low < need())
                        break
            if len(pairs):
                live.append(pairs)

        def ended():
            return place is not None and (fixed or best <= CONTACT_MM)
        blocks = self._blocks(a, b, goal)
        while not ended() and work < limit:
            live[:] = [q for q in (p.take(p.low < need()) for p in live) if len(q)]
            blocks = [x for x in (x.take(x.gap < need()) for x in blocks) if len(x)]
            nearest = min((float(x.gap.min()) for x in blocks), default=math.inf)
            lowest = min((float(p.low.min()) for p in live), default=math.inf)
            if math.isinf(nearest) and math.isinf(lowest) or \
                    work >= POLISH and enough and min(nearest, lowest) - self.loose >= enough(best):
                break
            if nearest <= lowest:
                blocks = self._open(blocks, 4 * BATCH if fixed else 64, look, need)
                continue
            keys = np.concatenate([p.low for p in live])
            chosen = np.zeros(len(keys), bool)
            chosen[np.argsort(keys, kind="stable")[:BATCH]] = True
            done, old = 0, live[:]
            live.clear()
            for p in old:
                mine = chosen[done:done + len(p)]
                done += len(p)
                if not mine.all():
                    live.append(p.take(~mine))
                if mine.any():
                    look(_halves(p.take(mine), self.u, need()))
            live[:] = _joined(live)
        if at is not None and not fixed and best > CONTACT_MM:                       # the last digits: the same place, whole pieces
            one, t, s = at
            for side, k in (("x", 0), ("y", 2)):
                c, g = getattr(one, "t" + side), getattr(one, "g" + side)
                t[:, k:k + 2] = c[:, ::2] + t[:, k:k + 2] * (c[:, 1::2] - c[:, ::2])
                setattr(one, "n" + side, g.nets[getattr(one, "i" + side)])
                setattr(one, "t" + side, np.array(((0.0, 1.0, 0.0, 1.0),)))
                setattr(one, "k" + side, np.zeros(1, bool))
            one.s = np.array(((a, b),))
            d, s, p, q, t = self._nearest(one, np.concatenate((t, s[:, None]), axis=1), 100)
            if d[0] < best and self._real(one, 0, t[0]):
                best, place = float(d[0]), (float(s[0]), p[0].tolist(), q[0].tolist())
        self.spent += work
        left = [float(p.low.min()) for p in live if len(p)] + [float(x.gap.min()) - SAFETY_MM for x in blocks if len(x)]
        proven = min([need()] + left)
        return level if fixed and proven >= goal else max(0.0, proven - self.loose), best, place        # (not less by a rounding)

    def _by_edges(self, pairs):
        """Raises the bounds of the pairs with a piece of a flat face: no point of the face is closer to an axis, or farther from
        it, than its edges allow. The axis is that of the other piece, when it is round, or that of the nearest circle among the
        edges."""
        mid, half = _middle(pairs.s)
        for flat, other in (("x", "y"), ("y", "x")):
            b, g, h, moves = getattr(self, flat), getattr(pairs, "g" + flat), getattr(pairs, "g" + other), flat == "x"
            face, i = g.part[getattr(pairs, "i" + flat)], getattr(pairs, "i" + other)
            on_flat = g.sort[getattr(pairs, "i" + flat)] == FLAT
            some = np.nonzero(h.turns[i] & on_flat)[0]
            if len(some):
                (low, high), reach = _radii(pairs, other, some), np.empty((len(some), 2))
                for n, k in enumerate(some):
                    key = flat, int(face[k]), int(h.part[i[k]])
                    if key not in self.girths:
                        self.girths[key] = self._reach(b, key[1], moves, h.on[i[k]], h.along[i[k]])
                    reach[n] = self.girths[key]
                pairs.low[some] = np.fmax(pairs.low[some], np.fmax(reach[:, 0] - high, low - reach[:, 1]) - SAFETY_MM)
            for k in np.unique(face[on_flat]):
                _, on, along, _ = b.flats[k]
                if not len(on):
                    continue
                some = np.nonzero(face == k)[0]
                if b.place is not None:
                    on, along = on @ b.place[:3, :3].T + b.place[:3, 3], along @ b.place[:3, :3].T
                p = getattr(pairs, "n" + other)[some]
                p = _flat(p if moves else _moved(p, self.u, mid[some]))
                r = p.mean(axis=1)[:, None] - on                                  # to the nearest circle, about where it is drawn
                c = np.linalg.norm(r - np.einsum("nkd,kd->nk", r, along)[..., None] * along, axis=2).argmin(axis=1)
                least, most = b.girths(k, c)
                near, far = _from_axis(p, on[c], along[c], self.u, mid[some], half[some], moves)
                pairs.low[some] = np.fmax(pairs.low[some], np.fmax(least - far, near - most) - SAFETY_MM)

    def _reach(self, b, k, moves, on, along):
        """The least and the greatest distance from an axis of the other solid that a point of the flat face k of b can have on
        the whole way. `moves`: is it b that moves?"""
        go = [(-s if moves else s) * self.u for s in self.ends]                         # the axis, as seen from the face
        if b.place is not None:                                                    # where the face is drawn
            r, t = b.place[:3, :3], b.place[:3, 3]
            on, along, go = (on - t) @ r, along @ r, [g @ r for g in go]
        return _girth(b.flats[k][0], b.trims[k], on, along, go)

    @staticmethod
    def _level(d, e, across=False):
        """Are these directions of the first and of the second solid parallel (`across`: perpendicular)?"""
        lean = np.abs(np.einsum("nc,nc->n", d, e)) if across else np.linalg.norm(np.cross(d, e), axis=1)
        return d.any(axis=1) & e.any(axis=1) & (lean < 1e-12)

    def _blocks(self, a, b, goal):
        """Blocks of pieces whose boxes come closer than the goal on the way."""
        out, stretch = [], np.array(((a, b),))
        for gx in self.x.groups:
            for gy in self.y.groups:
                bx, by = (i.ravel() for i in np.meshgrid(np.arange(len(gx.first)), np.arange(len(gy.first)), indexing="ij"))
                s = np.repeat(stretch, len(bx), axis=0)
                gap = _gaps(gx.block_lo[bx], gx.block_hi[bx], gy.block_lo[by], gy.block_hi[by], s, self.u)
                near = (gap < goal) & ~_never(gx.block_sort[bx], gy.block_sort[by])
                if near.any():
                    out.append(_Blocks(gx, gy, bx[near], by[near], s[near], gap[near]))
        return out

    def _open(self, blocks, many, look, need):
        """The nearest blocks (so `many`): a long stretch is halved, a short one is opened into pairs of pieces."""
        out = []
        level = np.sort(np.concatenate([x.gap for x in blocks]))[:many][-1]
        for x in blocks:
            order = np.argsort(x.gap, kind="stable")[:many]
            order = order[(x.gap[order] <= level) & (x.gap[order] < need())]
            if not len(order):
                out.append(x)
                continue
            now, rest = x.take(order), np.ones(len(x), bool)
            rest[order] = False
            if rest.any():
                out.append(x.take(rest))
            gx, gy = x.gx, x.gy
            size = np.maximum(np.linalg.norm(gx.block_hi[now.bx] - gx.block_lo[now.bx], axis=1),
                              np.linalg.norm(gy.block_hi[now.by] - gy.block_lo[now.by], axis=1))
            long = (now.s[:, 1] - now.s[:, 0]) * np.linalg.norm(self.u) > np.maximum(size, 1e-3)
            if long.any():
                h = now.take(long)
                m = h.s.mean(axis=1)
                bx, by = np.tile(h.bx, 2), np.tile(h.by, 2)
                s = np.concatenate((np.stack((h.s[:, 0], m), axis=1), np.stack((m, h.s[:, 1]), axis=1)))
                out.append(_Blocks(gx, gy, bx, by, s, _gaps(gx.block_lo[bx], gx.block_hi[bx], gy.block_lo[by], gy.block_hi[by],
                                                            s, self.u)))
            rows = []
            for k in np.nonzero(~long)[0]:
                i, j = (m.ravel() for m in np.meshgrid(np.arange(gx.first[now.bx[k]], gx.last[now.bx[k]]),
                                                      np.arange(gy.first[now.by[k]], gy.last[now.by[k]]), indexing="ij"))
                rows.append((i, j, np.repeat(now.s[k:k + 1], len(i), axis=0)))
            if rows:
                ix, iy, s = (np.concatenate(c) for c in zip(*rows))
                gap = _gaps(gx.lo[ix], gx.hi[ix], gy.lo[iy], gy.hi[iy], s, self.u)
                a, b = gx.sort[ix], gy.sort[iy]
                # a flat face and a circle level with it, or a straight edge along it
                never = gx.turns[ix] & (gx.dim[ix] == 1) & (b == FLAT) & self._level(gx.along[ix], gy.normal[iy]) | \
                    gy.turns[iy] & (gy.dim[iy] == 1) & (a == FLAT) & self._level(gx.normal[ix], gy.along[iy]) | \
                    (a + b == FLAT + STRAIGHT) & self._level(gx.normal[ix], gy.normal[iy], True)
                near = np.nonzero((gap < need()) & ~(never | _never(a, b)))[0]
                near = near[np.argsort(gap[near], kind="stable")]
                for c in range(0, len(near), 4 * BATCH):
                    n = near[c:c + 4 * BATCH]
                    whole, no = np.tile((0.0, 1.0, 0.0, 1.0), (len(n), 1)), np.zeros(len(n), bool)
                    look(_Pairs(gx, gy, nx=gx.nets[ix[n]], ny=gy.nets[iy[n]], ax=gx.axis[ix[n]], ay=gy.axis[iy[n]],
                                cx=gx.core[ix[n]], cy=gy.core[iy[n]], ix=ix[n], iy=iy[n], tx=whole, ty=whole, kx=no, ky=no,
                                s=s[n], low=np.maximum(gap[n] - SAFETY_MM, 0.0), way=np.zeros((len(n), 3))))
        return [x for x in out if len(x)]

    def _trimmed(self, pairs):
        """Without the pairs with a piece that is not on its face; and which pieces are known to lie wholly on it."""
        keep = np.ones(len(pairs), bool)
        for side, g, owner in (("x", pairs.gx, self.x), ("y", pairs.gy, self.y)):
            known, piece, t = getattr(pairs, "k" + side).copy(), getattr(pairs, "i" + side), getattr(pairs, "t" + side)
            todo = np.nonzero(~known & keep)[0]
            part = g.part[piece[todo]]
            for k in np.unique(part):
                rows, trim = todo[part == k], owner.trims[k]
                if trim is None:                                                  # an edge: all of it is there
                    known[rows] = True
                    continue
                cells, which = np.unique(_cells(g.maps[piece[rows]], t[rows]), axis=0, return_inverse=True)
                clear = np.nonzero(~trim.crossed(cells))[0]
                on = np.full(len(cells), -1)
                on[clear] = trim.side(_middles(cells[clear]))
                on = on[which.ravel()]
                keep[rows], known[rows] = on != 0, on > 0
            setattr(pairs, "k" + side, known)
        return pairs if keep.all() else pairs.take(keep)

    def _nearest(self, pairs, start=None, steps=12):
        """The closest two points of each pair near its middle (or the places `start`), by Newton's method inside its pieces and
        its stretch: (distance, station, point, point, their four places)."""
        n = len(pairs)
        lo = np.concatenate((np.zeros((n, 4)), pairs.s[:, :1]), axis=1)
        hi = np.concatenate((np.ones((n, 4)), pairs.s[:, 1:]), axis=1)
        x, damp, best = (lo + hi) / 2 if start is None else np.clip(start, lo, hi), np.full(n, 1e-6), None

        def at(x):
            p, pu, pv = _point(pairs.nx, x[:, 0], x[:, 1], True)
            q, qu, qv = _point(pairs.ny, x[:, 2], x[:, 3], True)
            return p + x[:, 4:] * self.u, q, np.stack((pu, pv, -qu, -qv, np.broadcast_to(self.u, p.shape)), axis=2)
        p, q, slope = at(x)
        best = np.linalg.norm(p - q, axis=1)
        for _ in range(steps):
            r = p - q
            g, h = np.einsum("nci,nc->ni", slope, r), np.einsum("nci,ncj->nij", slope, slope)
            stuck = ((x <= lo) & (g > 0)) | ((x >= hi) & (g < 0)) | (hi <= lo)              # at a border that it would leave
            free = ~stuck
            size = np.einsum("nii->n", h) / 5 + 1e-30
            held = (stuck + damp[:, None] * free) * size[:, None]
            h = h * free[:, :, None] * free[:, None, :] + np.eye(5) * held[:, :, None]
            y = np.clip(x - np.linalg.solve(h, (g * free)[:, :, None])[:, :, 0], lo, hi)
            py, qy, sy = at(y)
            d = np.linalg.norm(py - qy, axis=1)
            good = d < best
            if not (good & (best - d > 1e-15 * best)).any() and np.abs(y - x).max() < 1e-9:
                break                                                              # nobody gets anywhere any more
            damp = np.where(good, damp / 10, damp * 100).clip(1e-12, 1e6)
            x, best = np.where(good[:, None], y, x), np.where(good, d, best)
            p, q, slope = (np.where(good.reshape(-1, *(1,) * (a.ndim - 1)), a, b) for a, b in ((py, p), (qy, q), (sy, slope)))
        return best, x[:, 4], p, q, x[:, :4]

    def _real(self, pairs, i, at):
        """Are these two places of pair i on both solids?"""
        for side, k, g, owner in (("x", 0, pairs.gx, self.x), ("y", 2, pairs.gy, self.y)):
            piece = getattr(pairs, "i" + side)[i]
            trim, t, m = owner.trims[g.part[piece]], getattr(pairs, "t" + side)[i], g.maps[piece]
            if trim is not None and not getattr(pairs, "k" + side)[i] and trim.side(np.array(((
                    _at(m[0], t[0] + at[k] * (t[1] - t[0])), _at(m[1], t[2] + at[k + 1] * (t[3] - t[2]))),)))[0] < 1:
                return False
        return True


def _never(a, b):
    """Two flat faces, or a flat and a ruled one."""
    return (a == FLAT) & ((b == FLAT) | (b == RULED)) | (a == RULED) & (b == FLAT)


class _Blocks:
    """Pairs of blocks with a stretch of the way and the distance of their boxes on it."""

    def __init__(self, gx, gy, bx, by, s, gap):
        self.gx, self.gy, self.bx, self.by, self.s, self.gap = gx, gy, bx, by, s, gap

    def __len__(self):
        return len(self.gap)

    def take(self, which):
        return _Blocks(self.gx, self.gy, self.bx[which], self.by[which], self.s[which], self.gap[which])


def _joined(live):
    out = {}
    for p in live:
        out.setdefault((id(p.gx), id(p.gy)), []).append(p)
    return [v[0].plus(*v[1:]) if len(v) > 1 else v[0] for v in out.values()]


_drawn, _known = {}, {}     # {hash: [(shape, its Boundary)]}: as they are drawn, and where they stand; the last ones asked for


def _found(where, shape, make, most):
    """The Boundary kept for this very shape in `where`, or a new one."""
    for x, b in where.get(hash(shape), ()):
        if x.IsEqual(shape):
            return b
    b = make()
    while len(where) >= most:
        where.pop(next(iter(where)))
    where.setdefault(hash(shape), []).append((shape, b))
    return b


def boundary(shape):
    """The Boundary of a shape where it stands. Its pieces are made once, however often the shape is there or is moved."""
    from OCP.TopLoc import TopLoc_Location
    t = shape.Location().Transformation()
    if shape.Location().IsIdentity() or t.IsNegative() or abs(t.ScaleFactor() - 1.0) > 1e-12:
        return _found(_drawn, shape, lambda: Boundary(shape), 4096)

    def here():
        plain = shape.Located(TopLoc_Location())
        return _found(_drawn, plain, lambda: Boundary(plain), 4096).placed(
            [*(t.Value(i, j) for i in (1, 2, 3) for j in (1, 2, 3, 4)), 0.0, 0.0, 0.0, 1.0])
    return _found(_known, shape, here, 64)


def pair(x, y, u=(0.0, 0.0, 0.0)):
    """The Search for two solids at their CAD poses, the first moving along u; None when both are valid and bounded by flat faces
    and straight edges only (there the kernel's own answer stands)."""
    x, y = boundary(x), boundary(y)
    return Search(x, y, u) if x.curved or y.curved else None


def described(q):
    """What a record says about the curved parts of a pair: how many faces and edges of each solid, and why it cannot be bounded,
    or None."""
    return {"faces": [q.x.curved_faces, q.y.curved_faces], "edges": [q.x.curved_edges, q.y.curved_edges], "cannot_bound": q.unknown}


# ------------------------------------------------------------------------------------------------ inside or outside
RAYS = ((0.27531, 0.86107, 0.42742), (-0.71903, 0.31447, 0.6197), (0.53127, -0.40291, 0.74523), (-0.38117, -0.60409, 0.69987),
        (0.81713, 0.13957, -0.55932), (0.10337, -0.91271, -0.39531), (-0.90419, -0.22193, -0.36511), (-0.17093, 0.47713, -0.86204))
# (along no edge and in the plane of no circle that a designer or a rotation by round numbers would make; one that is says nothing)


def _exits(b, p, e):
    """How many times more a ray from the point p along e leaves a solid than it enters it: 1 when p lies inside, 0 when it lies
    outside. None when that cannot be told on this ray, because it passes an edge or a border of the pieces too closely. Seen
    along the ray, the border of a piece is a closed curve. How often it goes round the ray (the winding number) is how often the
    piece crosses the line, with the sign of the side it shows; no root is searched. A piece whose control points lie on one side
    of the line does not cross it, nor one that is not on its face (p may lie in the plane of a face, beside it). The others are
    halved until all of them is on the face and in front of p, and each of their four borders lies on one side, clearly: a border
    that the ray meets is seen as a line through it, half a turn that rounding would count as one or none."""
    e = e / np.linalg.norm(e)
    a = np.cross(e, (1.0, 0.0, 0.0) if abs(e[0]) < 0.8 else (0.0, 1.0, 0.0))
    a = a / np.linalg.norm(a)
    turn, total = np.array((a, np.cross(e, a), e)).T, 0
    for g in b.groups:
        piece = np.nonzero((g.dim == 2) & (g.maps[:, :, 2] != 0).all(axis=1))[0]         # no edge, no crease
        if not len(piece):
            continue
        nets = g.nets[piece]
        nets = np.concatenate(((nets[..., :3] - nets[..., 3:] * p) @ turn, nets[..., 3:]), axis=-1)
        t = np.tile((0.0, 1.0, 0.0, 1.0), (len(nets), 1))
        there = np.zeros(len(nets), bool)                                           # known to be on its face
        close = ROUND * (1.0 + float(np.abs(p).max()) + float(np.abs(_flat(nets)).max()))
        for _ in range(100):
            q = nets[..., :2] / nets[..., 3:]
            flat = q.reshape(len(q), -1, 2)
            c = _unit(flat.mean(axis=1))[0]
            keep = (nets[..., 2] > -close).any(axis=(1, 2)) & ~(np.einsum("nkd,nd->nk", flat, c) > close).all(axis=1)
            for k in (0, 1):
                keep &= ~((flat[..., k] > close).all(axis=1) | (flat[..., k] < -close).all(axis=1))
            for k in np.unique(g.part[piece[keep & ~there]]):
                some = np.nonzero(keep & ~there & (g.part[piece] == k))[0]
                clear = some[~b.trims[k].crossed(_cells(g.maps[piece[some]], t[some]))]
                on = b.trims[k].side(_middles(_cells(g.maps[piece[clear]], t[clear])))
                keep[clear], there[clear] = on != 0, on > 0
            nets, q, flat, piece, t, there = nets[keep], q[keep], flat[keep], piece[keep], t[keep], there[keep]
            if not len(nets):
                break
            if len(nets) > 20000:
                return None
            whole = (nets[..., 2] > close).all(axis=(1, 2))
            for side in (q[:, 0], q[:, -1], q[:, :, 0], q[:, :, -1]):
                far = np.maximum(np.linalg.norm(side, axis=2), 1e-300)
                c = side[:, 0] / far[:, :1] + side[:, -1] / far[:, -1:]
                size = np.linalg.norm(c, axis=1)
                whole &= (size > 1e-3) & (np.einsum("nkd,nd->nk", side, c / np.maximum(size, 1e-300)[:, None]) >
                                          1e-6 * far.max(axis=1)[:, None]).all(axis=1)
            done = whole & there
            for i in np.nonzero(done)[0]:
                x = q[i][(0, -1, -1, 0), (0, 0, -1, -1)]
                y = np.roll(x, -1, axis=0)
                turns = np.arctan2(x[:, 0] * y[:, 1] - x[:, 1] * y[:, 0], (x * y).sum(axis=1)).sum() / (2 * math.pi)
                if abs(turns - round(float(turns))) > 1e-6:
                    return None
                total += b.sides[g.part[piece[i]]] * round(float(turns))
            nets, q, piece, t, there = nets[~done], q[~done], piece[~done], t[~done], there[~done]
            if not len(nets):
                break
            wide = [np.linalg.norm(q.max(axis=k) - q.min(axis=k), axis=-1).max(axis=1) for k in (1, 2)]
            rows = []
            for k in (0, 1):
                some = (wide[0] >= wide[1]) == (k == 0)
                if some.any():
                    mid = t[some, 2 * k:2 * k + 2].mean(axis=1)
                    for half, end in zip(_cut(nets[some], 0.5, k + 1), (1, 0)):
                        u = t[some].copy()
                        u[:, 2 * k + end] = mid
                        rows.append((half, piece[some], u, there[some]))
            nets, piece, t, there = (np.concatenate(x) for x in zip(*rows))
        else:
            return None
    return total


def _windings(b, points, e):
    """How many times the boundary of a solid goes round each of these points (n, 3): _exits for many of them at once, each on
    its own ray along e. _Trim.OPEN: not certain on that ray. What of a face is there is asked only where the ray goes through."""
    e = e / np.linalg.norm(e)
    a = np.cross(e, (1.0, 0.0, 0.0) if abs(e[0]) < 0.8 else (0.0, 1.0, 0.0))
    a = a / np.linalg.norm(a)
    turn = np.array((a, np.cross(e, a), e)).T
    at, count, sure = points @ turn, np.zeros(len(points), int), np.ones(len(points), bool)
    for g in b.groups:
        piece = np.nonzero((g.dim == 2) & (g.maps[:, :, 2] != 0).all(axis=1))[0]                             # no edge, no crease
        if not len(piece):
            continue
        whole_nets = np.concatenate((g.nets[piece][..., :3] @ turn, g.nets[piece][..., 3:]), axis=-1)
        q = _flat(whole_nets)
        lo, hi, close = q.min(axis=1), q.max(axis=1), ROUND * (1.0 + float(np.abs(points).max()) + float(np.abs(q).max()))
        for first in range(0, len(points), 64):
            p = at[first:first + 64, None]
            n, m = np.nonzero(((lo[:, :2] <= p[..., :2] + close) & (hi[:, :2] >= p[..., :2] - close)).all(axis=2) &
                              (hi[:, 2] >= p[..., 2] - close))
            if not len(n):
                continue
            n, k = n + first, piece[m]
            nets, t = whole_nets[m], np.tile((0.0, 1.0, 0.0, 1.0), (len(n), 1))
            nets[..., :3] -= nets[..., 3:] * at[n][:, None, None]
            for _ in range(60):
                q = nets[..., :2] / nets[..., 3:]
                flat = q.reshape(len(q), -1, 2)
                c = _unit(flat.mean(axis=1))[0]
                keep = (nets[..., 2] > -close).any(axis=(1, 2)) & ~(np.einsum("nkd,nd->nk", flat, c) > close).all(axis=1) & sure[n]
                for i in (0, 1):
                    keep &= ~((flat[..., i] > close).all(axis=1) | (flat[..., i] < -close).all(axis=1))
                nets, q, n, k, t = nets[keep], q[keep], n[keep], k[keep], t[keep]
                if not len(n):
                    break
                if len(n) > 40_000:
                    sure[n] = False
                    break
                whole = (nets[..., 2] > close).all(axis=(1, 2))
                for side in (q[:, 0], q[:, -1], q[:, :, 0], q[:, :, -1]):
                    far = np.maximum(np.linalg.norm(side, axis=2), 1e-300)
                    c = side[:, 0] / far[:, :1] + side[:, -1] / far[:, -1:]
                    size = np.linalg.norm(c, axis=1)
                    whole &= (size > 1e-3) & (np.einsum("nkd,nd->nk", side, c / np.maximum(size, 1e-300)[:, None]) >
                                              1e-6 * far.max(axis=1)[:, None]).all(axis=1)
                left = ~whole
                rows = np.nonzero(whole)[0]
                x = q[rows][:, (0, -1, -1, 0), (0, 0, -1, -1)]
                y = np.roll(x, -1, axis=1)
                turns = np.arctan2(x[..., 0] * y[..., 1] - x[..., 1] * y[..., 0], (x * y).sum(axis=2)).sum(axis=1) / (2 * math.pi)
                sure[n[rows[np.abs(turns - np.rint(turns)) > 1e-6]]] = False
                rows, turns = rows[np.rint(turns) != 0], np.rint(turns[np.rint(turns) != 0]).astype(int)
                for f in np.unique(g.part[k[rows]]):                                         # through a piece: is the face there?
                    mine = np.nonzero(g.part[k[rows]] == f)[0]
                    cells = _cells(g.maps[k[rows[mine]]], t[rows[mine]])
                    crossed = b.trims[f].crossed(cells)
                    left[rows[mine[crossed]]] = True
                    mine, cells = mine[~crossed], cells[~crossed]
                    on = b.trims[f].side(_middles(cells))
                    sure[n[rows[mine[on < 0]]]] = False
                    np.add.at(count, n[rows[mine[on == 1]]], b.sides[f] * turns[mine[on == 1]])
                nets, q, n, k, t = nets[left], q[left], n[left], k[left], t[left]
                if not len(n):
                    break
                wide = [np.linalg.norm(q.max(axis=i) - q.min(axis=i), axis=-1).max(axis=1) for i in (1, 2)]
                parts = []
                for i in (0, 1):
                    some = (wide[0] >= wide[1]) == (i == 0)
                    if some.any():
                        mid = t[some, 2 * i:2 * i + 2].mean(axis=1)
                        for half, end in zip(_cut(nets[some], 0.5, i + 1), (1, 0)):
                            u = t[some].copy()
                            u[:, 2 * i + end] = mid
                            parts.append((half, n[some], k[some], u))
                nets, n, k, t = (np.concatenate(x) for x in zip(*parts))
            else:
                sure[n] = False
    return np.where(sure, count, _Trim.OPEN)


def skin(shape):
    """The faces of a shape without its solids. Between two solids the kernel says 0, too, when it takes a corner of one for a
    point inside the other; between their skins it measures the distance of the boundaries and nothing else."""
    from OCP.BRep import BRep_Builder
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopoDS import TopoDS_Compound
    c, b = TopoDS_Compound(), BRep_Builder()
    b.MakeCompound(c)
    for f in _each(shape, TopAbs_FACE):
        b.Add(c, f)
    return c


def witness(a, b):
    """(distance, point, point) of two shapes, as the kernel names them, when the two points lie on the two boundaries; else None.
    No bound: it may have missed a closer place. But two points are a fact, whatever found them. A proof that denies them is wrong,
    for whatever reason, and nothing is concluded from it (CLASH). In each case of the one mistake that this module had when others
    first read it (a corner that was left out) the kernel named the corner."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    a, b = skin(a), skin(b)

    def ask(x, y):
        d = BRepExtrema_DistShapeShape()
        d.SetMultiThread(False)
        d.LoadS1(x)
        d.LoadS2(y)
        d.Perform()
        return d if d.IsDone() and d.NbSolution() else None
    try:
        d = ask(a, b)
        p, q = d.PointOnShape1(1), d.PointOnShape2(1)
        if all(ask(BRepBuilderAPI_MakeVertex(x).Vertex(), s).Value() <= 1e-6 for x, s in ((p, a), (q, b))):
            return d.Value(), tuple(_xyz(p).tolist()), tuple(_xyz(q).tolist())
    except Exception:  # noqa: BLE001 - it names none
        pass
    return None


def corners(shape, most=6):
    """Some points of every shell (connected piece of boundary) of a shape, outer shells and voids alike; of a face its own:
    corners as far from each other as possible, so that not all of them lie where the shape touches another."""
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_FACE, TopAbs_SHELL, TopAbs_VERTEX
    from OCP.TopExp import TopExp_Explorer
    out, shells = [], TopExp_Explorer(shape, TopAbs_FACE if shape.ShapeType() == TopAbs_FACE else TopAbs_SHELL)
    while shells.More():
        pts = [tuple(float(x) for x in _xyz(BRep_Tool.Pnt_s(v))) for v in _each(shells.Current(), TopAbs_VERTEX)]
        pts, mine = list(dict.fromkeys(pts)), []
        for k in range(min(most, len(pts))):                                   # each time the one farthest from those taken
            p = pts[0] if not k else max(pts, key=lambda p: min(math.dist(p, q) for q in mine))
            mine.append(p)
        out.append(mine)
        shells.Next()
    return out


def encloses(b, p):
    """Does the solid of a Boundary hold the point p? True, False, or None: not certain. Two rays have to agree."""
    seen = []
    for e in RAYS if not b.build().unknown else ():
        n = _exits(b, np.array(p, float), np.array(e))
        if n is not None:
            seen.append(n)
        if len(seen) == 2:
            break
    return {(1, 1): True, (0, 0): False}.get(tuple(seen))


def counts(b, points):
    """How many times the solid of a Boundary goes round each of these points: a number that two rays agree on, or None: not
    certain (on its boundary, as far as rays can tell). Of a proper solid 1 inside and 0 outside; any other number says that it is
    none there (_tangled asks beside its faces only)."""
    out, seen, todo = [None] * len(points), [[] for _ in points], list(range(len(points)))
    for e in RAYS if not b.build().unknown else ():
        if not todo:
            break
        left = []
        for i, n in zip(todo, _windings(b, np.array([points[i] for i in todo], float), np.array(e)).tolist()):
            if n in seen[i]:
                out[i] = n
                continue
            seen[i] += [n] if n != _Trim.OPEN else []
            left.append(i)
        todo = left
    return out


def within(x, y, shift=(0.0, 0.0, 0.0)):
    """Does one of two solids (Boundaries) whose boundaries do not cross lie inside the other, or a part of its boundary? A point
    of it that does, False, or None: not certain. The first is moved by `shift`. (All of a shell lies on one side, so one of its
    corners is enough. A corner where the two touch tells nothing, and the next one is asked.)"""
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    sure, shift = not (x.build().unknown or y.build().unknown), np.array(shift, float)
    for a, b, s in ((x, y, shift), (y, x, -shift)) if sure else ():
        if not TopExp_Explorer(b.shape, TopAbs_SOLID).More():
            continue                                                            # faces alone hold nothing
        lo, hi = b.box()
        for shell in a.corners():
            inside = None
            for p in shell:
                inside = False if (p + s < lo).any() or (p + s > hi).any() else encloses(b, p + s)
                if inside:
                    return (p + s if a is x else p).tolist()
                if inside is False:
                    break
            sure = sure and inside is False
    return False if sure else None


def holds(solid, points):
    """Does a solid with flat faces only hold this piece of boundary, of which some points are given, and which nowhere meets its
    own? A point of it that lies inside, False, or None when it is not certain: the kernel and the count of the crossings (counts)
    have to say the same of every point. (On turned and extruded faces the kernel is wrong now and then, with neighbouring points
    wrong together: there `within` counts alone. And of a body that runs through itself, though each of its faces is sound, it
    calls a whole part "outside" (Phase 17, lane pre): a probe inside of the last leg of such a bar was a PASS.)"""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_IN, TopAbs_OUT
    if not points:
        return None
    box = Bnd_Box()
    BRepBndLib.Add_s(solid, box, False)
    if any(box.IsOut(gp_Pnt(*p)) for p in points):
        return False                                                   # one point outside its box: all of it is outside
    try:
        states = {BRepClass3d_SolidClassifier(solid, gp_Pnt(*p), CONTACT_MM).State() for p in points}
    except Exception:  # noqa: BLE001 - a failure tells nothing
        return None
    b = boundary(solid).build()
    mine = {TopAbs_IN: 1, TopAbs_OUT: 0}.get(*states, -1) if len(states) == 1 else -1
    if mine < 0 or not b.unknown and set(counts(b, points)) != {mine}:
        return None
    return points[0] if mine else False
