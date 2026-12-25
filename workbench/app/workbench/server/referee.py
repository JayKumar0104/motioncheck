"""Between the pinned checker and its kernel (Phase 17; found by the rehearsal of the audit, twice).

The checker takes three answers of the kernel for facts: the distance of two shapes, whether a point lies in a solid, and the box
around a shape. Between flat faces and straight edges the distance is a closed form. For anything else the kernel looks for the
closest place from a grid of samples, and can miss it: a lid that cut into the grip of a moulded cover was a PASS with a
certified margin; two plain rods read 1.12 mm that are 1.08 mm apart; a pin in a tube reads 0 now and then. It takes a corner for a point
inside a turned part 2 mm away. Its box of a tilted ring is up to 2 % too small.

The files of the checker are pinned and stay as they are. So a check is done twice: once as it is, which gives the result; and once more
in a process of its own (prove.py) where `install()` has put these classes in the place of the kernel's, before the checker is
imported. All of its rules are its own, then, and every answer that it builds on is one of these:

- a distance of shapes of which one is curved is the kernel's when closest.py, the same bytes as in motioncheck-core, proves that no
  two points are closer than that, and when the kernel's own points lie on the shapes and are that far apart. Else it is the
  distance of the closest place that closest.py finds and proves; when the proof does not end, what it proves; when nothing
  can be proven, there is none, and the checker says what it says when its kernel fails. The same for one shape in another, and
  when the kernel's points lie on the shapes and are closer than what was proven: then one of the two is wrong;
- between flat faces and straight edges the distance is the kernel's. Whether one solid lies in the other is counted there, too;
- a point lies in a solid when the counted crossings of two rays say so. (On its boundary they say nothing: the kernel's word);
- a box holds the shape, to 0.00001 mm: that of a ring or a free-form shape that is smaller is made as large as closest.py proves that
  the shape reaches. (The others stay as they are: a part is known by the last digits of its box, too.)

Common volumes are the kernel's in both runs. Not thread-safe, and for that one process only: the server itself never installs it."""
from __future__ import annotations

import math

from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer

from . import closest

TOUCH_MM = 1e-7
MODEL_MM = 1e-4                        # edges of a model that may lie off its faces by no more than this (the checker's contact) count as
                                       # lying on them, as they do for the kernel; else every distance is that much shorter
BOX_MM = 1e-5                          # a box that is smaller than its shape by no more than this stays as it is
QUESTION, WORK = 500, 12_000_000       # what a question costs beside its pairs of pieces, and what all of them may cost together (minutes)
LIMIT = 100_000                        # pairs of pieces for one question


def agree(d):
    """How far the true distance may be below the kernel's d (it stops a little before the closest place)."""
    return 2e-7 + 5e-9 * d


class Said:
    """What the kernel was asked in this process, and what became of its answers."""

    def __init__(self):
        self.asked = self.curved = self.other = self.none = self.unfinished = self.points = self.boxes = self.spent = self.free = 0
        self.unknown, self.worst = None, None                    # why one could not be bounded; the worst answer (kernel, true)
        self.broken, self.faces, self._seen = None, set(), set()  # the solid that is not valid, if one was measured; what was

    def summary(self):
        return {"distances": self.asked, "measured_again": self.curved, "another_answer": self.other + self.points + self.boxes,
                "no_answer": self.none, "not_finished": self.unfinished, "cannot_bound": self.unknown, "worst": self.worst,
                "free_form": self.free}                          # boxes that may be BOX_MM too small on a side (bounds.BOX)


    def measured(self, shape):
        """Remember of which solids this is a part: in a move the checker measures groups of faces, not the solids."""
        if hash(shape) not in self._seen:
            self._seen.add(hash(shape))
            self.faces.update(map(_as_drawn, closest._each(shape, TopAbs_FACE)))

    def ask(self, leaves):
        """Is every solid one, of which something was measured? `leaves`: the checker's, all of the model."""
        for lf in leaves:
            if self.broken is None and any(_as_drawn(f) in self.faces for f in closest._each(lf.shape, TopAbs_FACE)):
                fault = closest.boundary(lf.shape).build().fault
                self.broken = fault and f"{lf.path.rsplit('/', 1)[-1]} ({fault})"


def _as_drawn(face):
    """What a face is known by, wherever it stands."""
    from OCP.TopLoc import TopLoc_Location
    return hash(face.Located(TopLoc_Location()))


said = Said()


def _distance(kernel):
    from OCP.gp import gp_Pnt

    class BRepExtrema_DistShapeShape:
        """The kernel's own, and closest.py beside it."""

        def __init__(self, *shapes):
            self._k, self._shapes, self._mine = kernel(*shapes), [*shapes[:2], None, None][:2], None
            if len(shapes) > 1:
                self._look()

        def LoadS1(self, shape):  # noqa: N802 - the kernel's names
            self._k.LoadS1(shape)
            self._shapes[0] = shape

        def LoadS2(self, shape):  # noqa: N802
            self._k.LoadS2(shape)
            self._shapes[1] = shape

        def Perform(self, *a):  # noqa: N802
            out = self._k.Perform(*a)
            self._look()
            return out

        def __getattr__(self, name):
            if name.startswith("_"):
                raise AttributeError(name)
            if self._mine is not None:
                raise RuntimeError(f"{name}: the closest place is not where the kernel says")
            return getattr(self._k, name)

        def IsDone(self):  # noqa: N802
            return self._k.IsDone() if self._mine is None else self._mine[0] is not None

        def NbSolution(self):  # noqa: N802
            return self._k.NbSolution() if self._mine is None else int(self._mine[0] is not None)

        def Value(self):  # noqa: N802
            return self._k.Value() if self._mine is None else self._mine[0]

        def InnerSolution(self):  # noqa: N802
            return self._k.InnerSolution() if self._mine is None else self._mine[3]

        def PointOnShape1(self, n):  # noqa: N802
            return self._k.PointOnShape1(n) if self._mine is None else gp_Pnt(*self._mine[1])

        def PointOnShape2(self, n):  # noqa: N802
            return self._k.PointOnShape2(n) if self._mine is None else gp_Pnt(*self._mine[2])

        def _look(self):
            """None when the kernel's answer stands, else (distance or None, point, point, one in the other)."""
            self._mine = None
            said.asked += 1
            for s in self._shapes:
                said.measured(s)
            x, y = (closest.boundary(s) for s in self._shapes)
            if not (x.curved or y.curved):
                self._mine = plain(self._k, x, y)
                if self._mine is not None:
                    said.points += self._mine[0] is not None
                    said.none += self._mine[0] is None
                return
            said.curved += 1
            said.spent += QUESTION
            why = closest.Search(x, y).unknown
            if why or said.spent > WORK:
                said.unknown = said.unknown or why or "there was too much to measure again"
                said.none += 1
                self._mine = None, None, None, False
                return
            d = self._k.Value() if self._k.IsDone() and self._k.NbSolution() else None
            self._mine = judged(self._k, x, y, d)
            if self._mine is not None:
                said.none += self._mine[0] is None
                said.other += self._mine[0] is not None
                if d is not None and self._mine[0] is not None:
                    said.worst = max(said.worst or [0.0, 0.0], [d, self._mine[0]], key=lambda w: abs(w[0] - w[1]))
    return BRepExtrema_DistShapeShape


def plain(kernel, x, y):
    """The same for two shapes with nothing curved. Between flat faces and straight edges the kernel calculates the distance: it
    stands. But that one solid lies inside the other it knows from its classifier, which calls a whole leg of a bar that was swept
    through itself "outside"; and in a part of several solids, or less than 0.001 mm deep, it does not even ask."""
    if not (kernel.IsDone() and kernel.NbSolution() and any(TopExp_Explorer(b.shape, TopAbs_SOLID).More() for b in (x, y))):
        return None
    if kernel.Value() > TOUCH_MM:
        p = closest.within(x, y)
        return None if p is False else (0.0, p, p, True) if p else (None, None, None, False)
    if kernel.InnerSolution():
        at = kernel.PointOnShape1(1)                                               # the corner that it takes to be inside
        if not any(1 in closest.counts(b, [(at.X(), at.Y(), at.Z())]) for b in (x, y)):
            return None, None, None, False
    return None


def judged(kernel, x, y, d):
    """See _look: x, y are the closest.Boundary of the two shapes, d the kernel's distance or None."""
    q = closest.Search(x, y)
    q.loose = q.loose if q.loose > MODEL_MM else 0.0
    try:
        real = d is not None and not kernel.InnerSolution() and there(kernel, d)
        if real:
            if d <= TOUCH_MM:
                return None                                                        # two real points that touch
            if q.keeps(0.0, 0.0, max(d - agree(d), 0.0), LIMIT):
                p = closest.within(x, y)
                if p is False:
                    return None
                return (0.0, p, p, True) if p else (None, None, None, False)
        got = q.closest(0.0, 0.0, limit=LIMIT)
        if got["found_mm"] is None:
            return None, None, None, False
        if real and got["proven_mm"] > d + closest.CLASH_MM:
            said.unknown = said.unknown or closest.CLASH
            return None, None, None, False
        if got["found_mm"] <= TOUCH_MM:
            return None if d is not None and d <= TOUCH_MM else (0.0, got["point_a"], got["point_b"], False)
        p = closest.within(x, y)
        if p is None:
            return None, None, None, False
        if p:
            return None if d == 0.0 else (0.0, p, p, True)
        if got["complete"] and not q.loose:
            return got["found_mm"], got["point_a"], got["point_b"], False
        said.unfinished += not got["complete"]
        a, b, k = got["point_a"], got["point_b"], got["proven_mm"] / got["found_mm"]
        return got["proven_mm"], a, [m + (n - m) * k for m, n in zip(a, b)], False    # no closer than that
    finally:
        said.spent += q.spent


def there(kernel, d):
    """Do the kernel's points lie on the two shapes, and that far apart? (Its false zeros have a point that is on neither.)"""
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.BRepExtrema import BRepExtrema_SupportType as Kind
    from OCP.gp import gp_Pnt2d
    from OCP.TopAbs import TopAbs_OUT
    from OCP.TopoDS import TopoDS
    as_vertex, as_edge, as_face = (getattr(TopoDS, k + "_s", None) or getattr(TopoDS, k) for k in ("Vertex", "Edge", "Face"))

    def point(n, which):
        kind, shape = getattr(kernel, "SupportTypeShape" + which)(n), getattr(kernel, "SupportOnShape" + which)(n)
        if kind == Kind.BRepExtrema_IsVertex:
            return BRep_Tool.Pnt_s(as_vertex(shape))
        if kind == Kind.BRepExtrema_IsOnEdge:
            t = getattr(kernel, "ParOnEdgeS" + which)(n)
            t, (lo, hi) = t[0] if isinstance(t, tuple) else t, BRep_Tool.Range_s(as_edge(shape))
            return BRepAdaptor_Curve(as_edge(shape)).Value(t) if lo - 1e-9 <= t <= hi + 1e-9 else None
        u, v = getattr(kernel, "ParOnFaceS" + which)(n)
        if BRepClass_FaceClassifier(as_face(shape), gp_Pnt2d(u, v), 1e-7).State() == TopAbs_OUT:
            return None
        return BRepAdaptor_Surface(as_face(shape)).Value(u, v)
    for n in range(1, min(kernel.NbSolution(), 64) + 1):
        try:
            p, q = point(n, "1"), point(n, "2")
        except Exception:  # noqa: BLE001 - what cannot be looked up is not there
            return False
        if p is None or q is None or abs(p.Distance(q) - d) > 1e-6:
            return False
    return True


def _classifier(kernel):
    from OCP.TopAbs import TopAbs_IN, TopAbs_ON, TopAbs_OUT

    class BRepClass3d_SolidClassifier:
        """The kernel's own, and counted crossings beside it."""

        def __init__(self, solid, *point):
            self._k, self._solid, self._at = kernel(solid, *point), solid, point[0] if point else None

        def Perform(self, point, tolerance):  # noqa: N802
            self._at = point
            return self._k.Perform(point, tolerance)

        def __getattr__(self, name):
            if name.startswith("_"):
                raise AttributeError(name)
            return getattr(self._k, name)

        def State(self):  # noqa: N802
            state, b = self._k.State(), closest.boundary(self._solid)
            if state == TopAbs_ON or self._at is None:
                return state
            n, = closest.counts(b, [(self._at.X(), self._at.Y(), self._at.Z())])
            if n not in (None, 0, 1):                                              # a body that runs through itself
                said.broken = said.broken or f"one of them ({closest.TANGLED})"
            if n not in (0, 1):                                                    # on the boundary, as far as rays can tell
                return state
            mine = TopAbs_IN if n else TopAbs_OUT
            said.points += mine != state
            return mine
    return BRepClass3d_SolidClassifier


class _Boxes:
    """The kernel's functions for boxes; a box is made larger where the shape is known to reach farther."""

    def __init__(self, kernel):
        self._k = kernel

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return getattr(self._k, name)

    def Add_s(self, shape, box, *how):  # noqa: N802
        self._k.Add_s(shape, box, *how)
        hold(shape, box)

    def AddOptimal_s(self, shape, box, *how):  # noqa: N802
        self._k.AddOptimal_s(shape, box, *how)
        hold(shape, box)


def hold(shape, box):
    """Enlarge the box until it holds the shape. (Planes, cylinders, cones, balls and their lines and circles have closed forms.)"""
    b = closest.boundary(shape)
    if not b.free:
        return
    said.free += 1
    if b.build().unknown:
        said.unknown = said.unknown or b.unknown
        box.Enlarge(0.05 * math.sqrt(box.SquareExtent()))
        return
    far = [b.reach(e) for e in ((1, 0, 0), (0, 1, 0), (0, 0, 1), (-1, 0, 0), (0, -1, 0), (0, 0, -1))]
    if not box.IsVoid():
        lo, hi = box.CornerMin(), box.CornerMax()
        if max(far[0] - hi.X(), far[1] - hi.Y(), far[2] - hi.Z(), lo.X() + far[3], lo.Y() + far[4], lo.Z() + far[5]) <= BOX_MM:
            return
        said.boxes += 1
    box.Update(-far[3], -far[4], -far[5], far[0], far[1], far[2])


def install():
    """In this process, from now on. Before the checker is imported: it takes the names from these modules."""
    import sys

    import OCP.BRepBndLib
    import OCP.BRepClass3d
    import OCP.BRepExtrema
    if any(m == "motioncheck" or m.startswith("motioncheck.") for m in sys.modules):
        raise RuntimeError("the checker is already loaded")
    OCP.BRepExtrema.BRepExtrema_DistShapeShape = _distance(OCP.BRepExtrema.BRepExtrema_DistShapeShape)
    OCP.BRepClass3d.BRepClass3d_SolidClassifier = _classifier(OCP.BRepClass3d.BRepClass3d_SolidClassifier)
    OCP.BRepBndLib.BRepBndLib = _Boxes(OCP.BRepBndLib.BRepBndLib)
