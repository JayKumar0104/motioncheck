"""How far a solid reaches along the axes: never less than it does (review 0.1.4 rc2, C1).

The kernel's box of a curved face is an estimate. It can lie up to 2 % inside of a tilted ring (nearly 3 mm for radii of 100 and 40 mm), so
that a solid whose box ends at 1999 mm may reach 2002. So whatever rests on "no farther than this" is taken from here, in two steps:

- `box`: from the edges and faces as they are drawn, in closed forms. A flat face, a cylinder, a cone or an extruded face reaches as far
  as its edges, because the straight lines on it end there. A line reaches as far as its ends; an arc of a circle or an ellipse as far as
  its ends or the one place where it is level; a ball or a ring as its edges or the place whose normal shows that way, if that can be on
  the face. A piece of a B-spline lies in the hull of its poles; and a turned face in the hull of the arcs that the poles of its profile
  go through. An offset face lies no farther from its basis than its offset. Each of them gets its own tolerance on top, 1e-7 mm at
  least. This is quick, and exact but for free-form and turned faces, where it can be too large;
- `closer`: the same from closest.Boundary.reach, which halves the pieces of a solid until it knows its greatest coordinate. It takes
  longer, and is asked where the first answer would decide against a solid.

Both hold the solid for certain, so the smaller one counts. A face or an edge of another kind has no bound: then that is said, and
nothing positive is claimed of the domain."""
from __future__ import annotations

import math
import weakref

import numpy as np

from . import closest

TOL_MM = 1e-7               # the least that is added: the kernel's own tolerance, far more than the rounding here
CLOSE_MM = 1e-8             # `closer` ends this near to a point of the solid
_known = weakref.WeakKeyDictionary()                    # {closest.Boundary of a solid as it is drawn: its _Parts}


class _Parts:
    """What of a solid can reach farthest in some direction, as it is drawn: points, arcs (centre, two half axes, first and last
    angle), balls and rings (with their face). `why`: why nothing is known, or None."""

    def __init__(self, b):
        self.points, self.arcs, self.rounds, self.why = [], [], [], None
        try:
            for e in b._edges:
                self._edge(e)
            for v in b._points:
                self._vertex(v)
            for f, ad in b._faces:
                self._face(f, ad, _tolerance(f))
        except closest.Unknown as e:
            self.why = str(e)
        except Exception as e:  # noqa: BLE001 - what the kernel cannot tell is not known
            self.why = f"the kernel failed on a face or an edge ({type(e).__name__})"
        self.points = np.array(self.points).reshape(-1, 4)                                               # (x, y, z, tolerance)
        self.arcs = [np.array(c) for c in zip(*self.arcs)]
        if not self.why and not (np.isfinite(self.points).all() and all(np.isfinite(c).all() for c in self.arcs)):
            self.why = "a coordinate that is not finite"

    def _vertex(self, v):
        from OCP.BRep import BRep_Tool
        self.points.append((*closest._xyz(BRep_Tool.Pnt_s(v)), max(BRep_Tool.Tolerance_s(v), TOL_MM)))

    def _poles(self, net, tol):
        """Homogeneous control points (..., 4)."""
        net = net.reshape(-1, 4)
        if not (net[:, 3] > 0).all():                                                               # else it is not in their hull
            raise closest.Unknown("a face or an edge with weights that are not positive")
        self.points += [(*p, tol) for p in (net[:, :3] / net[:, 3:]).tolist()]

    def _edge(self, e):
        from OCP.BRep import BRep_Tool
        from OCP.BRepAdaptor import BRepAdaptor_Curve
        from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Ellipse, GeomAbs_Line
        from OCP.TopExp import TopExp
        if BRep_Tool.Degenerated_s(e):                                                              # a point: the tip of a cone, a pole
            return self._vertex(TopExp.FirstVertex_s(e))
        ad, tol = BRepAdaptor_Curve(e), _tolerance(e)
        k, lo, hi = ad.GetType(), ad.FirstParameter(), ad.LastParameter()
        if k == GeomAbs_Line:
            self.points += [(*closest._xyz(ad.Value(t)), tol) for t in (lo, hi)]
        elif k in (GeomAbs_Circle, GeomAbs_Ellipse):
            c = ad.Circle() if k == GeomAbs_Circle else ad.Ellipse()
            rx, ry = (c.Radius(),) * 2 if k == GeomAbs_Circle else (c.MajorRadius(), c.MinorRadius())
            at = c.Position()
            self.arcs.append((closest._xyz(at.Location()), rx * closest._xyz(at.XDirection()), ry * closest._xyz(at.YDirection()),
                              lo, hi, tol))
        else:
            for net, _about in closest.Boundary._edge(e)[0]:
                self._poles(net, tol)

    def _face(self, f, ad, tol):
        from OCP.GeomAbs import (GeomAbs_BezierSurface, GeomAbs_BSplineSurface, GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_OffsetSurface,
                                 GeomAbs_Plane, GeomAbs_Sphere, GeomAbs_SurfaceOfExtrusion, GeomAbs_SurfaceOfRevolution, GeomAbs_Torus)
        k = ad.GetType()
        if k in (GeomAbs_Plane, GeomAbs_Cylinder, GeomAbs_Cone, GeomAbs_SurfaceOfExtrusion):
            return                                                                                  # (nor an offset one: it is ruled, too)
        if k in (GeomAbs_Sphere, GeomAbs_Torus):
            s = ad.Sphere() if k == GeomAbs_Sphere else ad.Torus()
            at, (big, small) = s.Position(), (0.0, s.Radius()) if k == GeomAbs_Sphere else (s.MajorRadius(), s.MinorRadius())
            frame = np.array([closest._xyz(p) for p in (at.XDirection(), at.YDirection(), at.Direction())])
            self.rounds.append(_Round(f, closest._xyz(at.Location()), frame, big, small, tol))
        elif k == GeomAbs_OffsetSurface:
            self._face(f, ad.BasisSurface(), tol + abs(ad.OffsetValue()))
        elif k in (GeomAbs_BSplineSurface, GeomAbs_BezierSurface):
            b = ad.BSpline() if k == GeomAbs_BSplineSurface else ad.Bezier()
            rows = [(i, j) for i in range(1, b.NbUPoles() + 1) for j in range(1, b.NbVPoles() + 1)]
            if (b.IsURational() or b.IsVRational()) and not all(b.Weight(i, j) > 0 for i, j in rows):
                raise closest.Unknown("a face or an edge with weights that are not positive")
            self.points += [(p.X(), p.Y(), p.Z(), tol) for p in (b.Pole(i, j) for i, j in rows)]
        elif k == GeomAbs_SurfaceOfRevolution:
            axis, (u0, u1, v0, v1) = ad.AxeOfRevolution(), closest._Trim(f).box
            o, z = closest._xyz(axis.Location()), closest._xyz(axis.Direction())
            for net, _map in closest._curve(ad.BasisCurve(), v0, v1):
                if not (net[:, 3] > 0).all():
                    raise closest.Unknown("a face or an edge with weights that are not positive")
                for p in net[:, :3] / net[:, 3:] - o:
                    up = (p @ z) * z
                    self.arcs.append((o + up, p - up, np.cross(z, p), u0, u1, tol))
        else:
            raise closest.Unknown(f"a surface of the kind {str(k).rsplit('_', 1)[-1]}")

    def most(self, ways):
        """The greatest coordinate of the solid along each of these unit vectors (n, 3), or a little more."""
        out = (self.points[:, :3] @ ways.T + self.points[:, 3:]).max(axis=0) if len(self.points) else np.full(len(ways), -math.inf)
        if self.arcs:
            o, a, b, lo, hi, tol = self.arcs
            c, s, lo, hi = a @ ways.T, b @ ways.T, lo[:, None], hi[:, None]
            level = _between(np.arctan2(s, c), lo, hi)
            ends = np.maximum(c * np.cos(lo) + s * np.sin(lo), c * np.cos(hi) + s * np.sin(hi))
            out = np.maximum(out, (o @ ways.T + np.where(level, np.hypot(c, s), ends) + tol[:, None]).max(axis=0))
        for r in self.rounds:
            out = r.most(ways, out)
        return out


class _Round:
    """A face of a ball (`big` 0) or a ring, for the places where its normal shows along a given direction."""

    def __init__(self, face, centre, frame, big, small, tol):
        self.face, self.centre, self.frame, self.big, self.small, self.tol, self.seen = face, centre, frame, big, small, tol, None

    def most(self, ways, out):
        out = out.copy()
        for i, (x, y, z) in enumerate(ways @ self.frame.T):
            side, mid = math.hypot(x, y), float(self.centre @ ways[i]) + self.small + self.tol
            for turn, far in ((0.0, self.big * side), (math.pi, -self.big * side)) if self.big else ((0.0, 0.0),):
                if mid + far > out[i] and self._there(None if side < 1e-9 else math.atan2(y, x) + turn,
                                                      math.atan2(z, -side if turn else side)):
                    out[i] = mid + far
        return out

    def _there(self, u, v):
        """Can this place be on the face? (The box of the face in its parameters holds the face; where that is not known, it can.)"""
        if self.seen is None:
            try:
                self.seen = closest._Trim(self.face).box
            except closest.Unknown:
                self.seen = -math.inf, math.inf, -math.inf, math.inf
        u0, u1, v0, v1 = self.seen
        return (u is None or bool(_between(u, u0, u1))) and bool(_between(v, v0, v1))


def _between(t, lo, hi):
    """Is an angle in [lo, hi], whole turns aside? One that is as good as at an end is: the end has the same coordinate."""
    with np.errstate(invalid="ignore"):
        return ~(t + 2 * math.pi * np.ceil((lo - 1e-9 - t) / (2 * math.pi)) > hi + 1e-9)


def _tolerance(x):
    from OCP.BRep import BRep_Tool
    return max(BRep_Tool.Tolerance_s(x), TOL_MM)


WAYS = np.vstack((-np.eye(3), np.eye(3)))


def _parts(b):
    """(the _Parts of a solid as it is drawn, how it is turned there, where it is)."""
    drawn = b if b.drawn is None else b.drawn
    if drawn not in _known:
        _known[drawn] = _Parts(drawn)
    m = np.eye(4) if b.place is None else b.place
    return _known[drawn], m[:3, :3], m[:3, 3]


def box(shape):
    """([[x, y, z], [x, y, z]], None): the corners of a box that holds the shape; or (None, why there is none)."""
    p, turn, at = _parts(closest.boundary(shape))
    if p.why:
        return closer(shape, None, p.why)
    far = p.most(WAYS @ turn) + WAYS @ at
    if not np.isfinite(far).all():
        return None, "it has no face, edge or point"
    return [(-far[:3]).tolist(), far[3:].tolist()], None


def closer(shape, known, why=None):
    """The same box after a longer look, where `known` is the one of `box`: the smaller one counts. (None, `why`) as before when nothing
    is known this way either."""
    b = closest.boundary(shape).build()
    if b.groups is None:
        return known, why
    far = np.array([b.reach(e, CLOSE_MM) for e in WAYS]) + 2 * TOL_MM
    lo, hi = -far[:3], far[3:]
    if known is not None:
        lo, hi = np.maximum(lo, known[0]), np.minimum(hi, known[1])
    return [lo.tolist(), hi.tolist()], None
