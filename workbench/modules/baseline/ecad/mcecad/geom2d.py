"""Exact 2D primitives in the board frame (mm; X right, Y up).

Segments, arcs, circles and cubic Beziers are kept as exact primitives. Sampling to points is for display, point-in-region
classification and bounding boxes only (bounding boxes include the exact axis extremes of arcs); geometry that decides a
verdict is built as exact B-rep from these primitives (``mcecad.occ``).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

SAGITTA = 0.001       # mm: largest chord error when an arc is sampled for display or classification
JOIN = 0.01           # mm: outline ends closer than this are joined (gaps above JOIN_WARN are reported)
JOIN_WARN = 0.002


def rot(x, y, deg):
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return x * c - y * s, x * s + y * c


def dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def circle_through(a, m, b):
    """(centre, radius) of the circle through three points, or None if they are collinear."""
    d = 2 * (a[0] * (m[1] - b[1]) + m[0] * (b[1] - a[1]) + b[0] * (a[1] - m[1]))
    if abs(d) < 1e-12:
        return None
    sa, sm, sb = (p[0] ** 2 + p[1] ** 2 for p in (a, m, b))
    x = (sa * (m[1] - b[1]) + sm * (b[1] - a[1]) + sb * (a[1] - m[1])) / d
    y = (sa * (b[0] - m[0]) + sm * (a[0] - b[0]) + sb * (m[0] - a[0])) / d
    return (x, y), math.hypot(a[0] - x, a[1] - y)


def _ang(c, p):
    return math.atan2(p[1] - c[1], p[0] - c[0])


@dataclass
class Prim:
    """One outline primitive. kind: seg (a, b) | arc (start, mid, end) | circle (centre, (r, 0)) | bezier (p0..p3)."""

    kind: str
    pts: tuple
    src: str = ""

    # -- exact properties -------------------------------------------------------------------------------------------
    @property
    def start(self):
        if self.kind == "circle":
            c, r = self.pts[0], self.pts[1][0]
            return (c[0] + r, c[1])
        return self.pts[0]

    @property
    def end(self):
        if self.kind == "circle":
            return self.start
        return self.pts[-1]

    def arc_params(self):
        """(centre, radius, start angle, signed sweep in radians) of an arc; None if it is degenerate."""
        a, m, b = self.pts
        cr = circle_through(a, m, b)
        if cr is None:
            return None
        c, r = cr
        t0, tm, t1 = _ang(c, a), _ang(c, m), _ang(c, b)
        sweep = (t1 - t0) % (2 * math.pi)
        if (tm - t0) % (2 * math.pi) > sweep:      # the mid point is on the other side: clockwise
            sweep -= 2 * math.pi
        return c, r, t0, sweep

    def reversed(self) -> "Prim":
        if self.kind in ("seg", "arc", "bezier"):
            return Prim(self.kind, tuple(reversed(self.pts)), self.src)
        return self

    def length(self) -> float:
        if self.kind == "seg":
            return dist(*self.pts)
        if self.kind == "circle":
            return 2 * math.pi * self.pts[1][0]
        if self.kind == "arc":
            p = self.arc_params()
            return dist(self.pts[0], self.pts[2]) if p is None else abs(p[1] * p[3])
        return sum(dist(a, b) for a, b in zip(self.sample(), self.sample()[1:]))

    def sample(self, sagitta: float = SAGITTA) -> list:
        """Points along the primitive, start to end, including the exact axis extremes of arcs and circles."""
        if self.kind == "seg":
            return [self.pts[0], self.pts[1]]
        if self.kind == "bezier":
            p0, p1, p2, p3 = self.pts
            n = max(8, min(400, int(sum(dist(a, b) for a, b in zip(self.pts, self.pts[1:])) / 0.05)))
            out = []
            for i in range(n + 1):
                t = i / n
                u = 1 - t
                out.append((u ** 3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t ** 3 * p3[0],
                            u ** 3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t ** 3 * p3[1]))
            return out
        if self.kind == "circle":
            c, r = self.pts[0], self.pts[1][0]
            t0, sweep = 0.0, 2 * math.pi
        else:
            p = self.arc_params()
            if p is None:
                return [self.pts[0], self.pts[2]]
            c, r, t0, sweep = p
        step = 2 * math.acos(max(-1.0, 1 - sagitta / r)) if r > sagitta else math.pi / 4
        n = max(2, min(4000, math.ceil(abs(sweep) / step)))
        fr = {i / n for i in range(1, n)}
        for k in range(-8, 9):                      # axis extremes, so that bounding boxes are exact
            f = (k * math.pi / 2 - t0) / sweep
            if 1e-12 < f < 1 - 1e-12:
                fr.add(f)
        pts = [(c[0] + r * math.cos(t0 + f * sweep), c[1] + r * math.sin(t0 + f * sweep)) for f in sorted(fr)]
        first = self.start
        return [first] + pts + [self.end if self.kind == "arc" else first]

    def bbox(self):
        pts = self.sample(0.05)
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return min(xs), min(ys), max(xs), max(ys)

    def point_distance(self, p) -> float:
        """Exact distance from a point to the primitive (Beziers: to the sampled curve)."""
        if self.kind == "seg":
            return seg_point_distance(p, *self.pts)
        if self.kind == "circle":
            c, r = self.pts[0], self.pts[1][0]
            return abs(dist(p, c) - r)
        if self.kind == "arc":
            prm = self.arc_params()
            if prm is None:
                return seg_point_distance(p, self.pts[0], self.pts[2])
            c, r, t0, sweep = prm
            t = _ang(c, p)
            f = ((t - t0) % (2 * math.pi)) / sweep if sweep > 0 else ((t0 - t) % (2 * math.pi)) / -sweep
            if 0 <= f <= 1 and dist(p, c) > 0:
                return abs(dist(p, c) - r)
            return min(dist(p, self.pts[0]), dist(p, self.pts[2]))
        pts = self.sample()
        return min(seg_point_distance(p, a, b) for a, b in zip(pts, pts[1:]))

    def transformed(self, fn) -> "Prim":
        if self.kind == "circle":
            c, r = self.pts[0], self.pts[1][0]
            nc = fn(*c)
            e = fn(c[0] + r, c[1])
            return Prim("circle", (nc, (dist(nc, e), 0.0)), self.src)
        return Prim(self.kind, tuple(fn(*p) for p in self.pts), self.src)

    def as_dict(self) -> dict:
        r6 = lambda p: [round(p[0], 6), round(p[1], 6)]  # noqa: E731
        if self.kind == "circle":
            return {"kind": "circle", "center": r6(self.pts[0]), "radius": round(self.pts[1][0], 6)}
        if self.kind == "arc":
            prm = self.arc_params()
            d = {"kind": "arc", "start": r6(self.pts[0]), "mid": r6(self.pts[1]), "end": r6(self.pts[2])}
            if prm:
                d.update(center=r6(prm[0]), radius=round(prm[1], 6), sweep_deg=round(math.degrees(prm[3]), 6))
            return d
        return {"kind": self.kind, "points": [r6(p) for p in self.pts]}


def seg_point_distance(p, a, b) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    L2 = dx * dx + dy * dy
    if L2 == 0:
        return dist(p, a)
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2))
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


@dataclass
class Loop:
    """A closed chain of primitives, each oriented start to end."""

    prims: list
    max_gap: float = 0.0

    def points(self, sagitta: float = SAGITTA) -> list:
        out = []
        for p in self.prims:
            s = p.sample(sagitta)
            out.extend(s[:-1])
        return out

    def signed_area(self) -> float:
        """Exact area (positive counter-clockwise): shoelace on the chords plus each arc's circular segment."""
        if len(self.prims) == 1 and self.prims[0].kind == "circle":
            return math.pi * self.prims[0].pts[1][0] ** 2
        a = 0.0
        for p in self.prims:
            if p.kind == "bezier":
                pts = p.sample()
                a += sum(u[0] * v[1] - v[0] * u[1] for u, v in zip(pts, pts[1:])) / 2
                continue
            s, e = p.start, p.end
            a += (s[0] * e[1] - e[0] * s[1]) / 2
            if p.kind == "arc":
                prm = p.arc_params()
                if prm is not None:
                    r, sw = prm[1], prm[3]
                    a += r * r / 2 * (sw - math.sin(sw))
        return a

    @property
    def area(self) -> float:
        return abs(self.signed_area())

    def bbox(self):
        bs = [p.bbox() for p in self.prims]
        return min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs)

    def contains(self, q) -> bool:
        return point_in_polygon(q, self.points(0.005))

    def distance(self, q) -> float:
        return min(p.point_distance(q) for p in self.prims)

    def ccw(self) -> "Loop":
        if self.signed_area() >= 0:
            return self
        return Loop([p.reversed() for p in reversed(self.prims)], self.max_gap)

    def is_circle(self):
        """(centre, radius) if the loop is a full circle (one circle, or arcs of one circle), else None."""
        if len(self.prims) == 1 and self.prims[0].kind == "circle":
            return self.prims[0].pts[0], self.prims[0].pts[1][0]
        if all(p.kind == "arc" for p in self.prims):
            prms = [p.arc_params() for p in self.prims]
            if all(prms):
                c0, r0 = prms[0][0], prms[0][1]
                if all(dist(q[0], c0) < 1e-6 and abs(q[1] - r0) < 1e-6 for q in prms):
                    return c0, r0
        return None

    def transformed(self, fn) -> "Loop":
        return Loop([p.transformed(fn) for p in self.prims], self.max_gap)

    def as_dict(self, sagitta: float = 0.01) -> dict:
        return {"primitives": [p.as_dict() for p in self.prims], "area_mm2": round(self.area, 6),
                "display_polyline": [[round(x, 4), round(y, 4)] for x, y in self.points(sagitta)]}


def point_in_polygon(q, poly) -> bool:
    x, y = q
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            xi = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if x < xi:
                inside = not inside
    return inside


def polygon_area(poly) -> float:
    return sum(poly[i][0] * poly[(i + 1) % len(poly)][1] - poly[(i + 1) % len(poly)][0] * poly[i][1] for i in range(len(poly))) / 2


def segments_cross(a, b, c, d, eps=1e-9) -> bool:
    def cr(o, p, q):
        return (p[0] - o[0]) * (q[1] - o[1]) - (p[1] - o[1]) * (q[0] - o[0])
    d1, d2, d3, d4 = cr(c, d, a), cr(c, d, b), cr(a, b, c), cr(a, b, d)
    return ((d1 > eps and d2 < -eps) or (d1 < -eps and d2 > eps)) and ((d3 > eps and d4 < -eps) or (d3 < -eps and d4 > eps))


def polygons_intersect(p, q) -> bool:
    """True if two simple polygons overlap (edge crossing or containment)."""
    for i in range(len(p)):
        a, b = p[i], p[(i + 1) % len(p)]
        for j in range(len(q)):
            if segments_cross(a, b, q[j], q[(j + 1) % len(q)]):
                return True
    return point_in_polygon(p[0], q) or point_in_polygon(q[0], p)


def polygon_distance(p, q) -> float:
    """Distance between two polygons' boundaries; 0 if they overlap."""
    if polygons_intersect(p, q):
        return 0.0
    best = math.inf
    for poly, other in ((p, q), (q, p)):
        for v in poly:
            for j in range(len(other)):
                best = min(best, seg_point_distance(v, other[j], other[(j + 1) % len(other)]))
    return best


def convex_hull(points) -> list:
    pts = sorted(set((round(x, 9), round(y, 9)) for x, y in points))
    if len(pts) <= 2:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


@dataclass
class ChainResult:
    loops: list = field(default_factory=list)
    problems: list = field(default_factory=list)
    warnings: list = field(default_factory=list)


def chain(prims, join: float = JOIN) -> ChainResult:
    """Chain primitives into closed loops. Circles are loops by themselves. Every open end, branch or zero-length piece
    is reported as a problem; nothing is guessed."""
    res = ChainResult()
    opens = []
    for p in prims:
        if p.kind == "circle":
            res.loops.append(Loop([p]))
        elif dist(p.start, p.end) < 1e-9:
            if p.kind == "arc":
                res.problems.append(f"{p.src}: an arc that starts and ends at the same point")
            else:
                res.problems.append(f"{p.src}: a piece of zero length")
        else:
            opens.append(p)
    nodes = []

    def node(q):
        best, bi = None, -1
        for i, n in enumerate(nodes):
            d = dist(q, n)
            if d <= join and (best is None or d < best):
                best, bi = d, i
        if bi >= 0:
            return bi, best
        nodes.append(q)
        return len(nodes) - 1, 0.0

    ends = []
    gaps = []
    for p in opens:
        a, ga = node(p.start)
        b, gb = node(p.end)
        ends.append((a, b))
        gaps += [ga, gb]
    degree = {}
    for a, b in ends:
        degree[a] = degree.get(a, 0) + 1
        degree[b] = degree.get(b, 0) + 1
    bad = [n for n, d in degree.items() if d != 2]
    if bad:
        for n in bad[:6]:
            x, y = nodes[n]
            srcs = sorted({opens[i].src for i, (a, b) in enumerate(ends) if n in (a, b)})
            res.problems.append(f"open or branching outline at ({x:.4f}, {y:.4f}) (pieces: {', '.join(srcs)})")
        return res
    mg = max(gaps) if gaps else 0.0
    if mg > JOIN_WARN:
        res.warnings.append(f"outline pieces joined across a gap of {mg:.4f} mm (join tolerance {join} mm)")
    left = set(range(len(opens)))
    while left:
        i = min(left)
        left.discard(i)
        loop = [opens[i]]
        start, cur = ends[i]
        while cur != start:
            j = next((k for k in sorted(left) if cur in ends[k]), None)
            if j is None:
                res.problems.append("outline chain broken")
                return res
            left.discard(j)
            if ends[j][0] == cur:
                loop.append(opens[j])
                cur = ends[j][1]
            else:
                loop.append(opens[j].reversed())
                cur = ends[j][0]
        res.loops.append(Loop(loop, mg))
    return res


def loops_cross(loops) -> bool:
    """True if any loop crosses itself or another loop (sampled at 0.01 mm sagitta; touching does not count).
    Edges are swept in x order so that large outlines stay fast."""
    edges = []
    for li, lp in enumerate(loops):
        p = lp.points(0.01)
        n = len(p)
        for k in range(n):
            a, b = p[k], p[(k + 1) % n]
            edges.append((min(a[0], b[0]), max(a[0], b[0]), li, k, n, a, b))
    edges.sort(key=lambda e: e[0])
    active = []
    for e in edges:
        active = [f for f in active if f[1] >= e[0] - 1e-9]
        for f in active:
            if f[2] == e[2]:
                n = e[4]
                if abs(f[3] - e[3]) in (0, 1, n - 1):
                    continue
            if segments_cross(e[5], e[6], f[5], f[6]):
                return True
        active.append(e)
    return False
