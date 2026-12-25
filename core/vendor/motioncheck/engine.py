"""Clearance of a part translating along a line, decided so that PASS always rests on proof.

Ordinary pairs. The mover translates by s*u with |u| = 1, so its distance f(s) to a fixed
obstacle changes by at most |ds| (1-Lipschitz). Between evaluated poses a and b,

    f(s) >= (f(a) + f(b) - (b - a)) / 2,

and an interval is proven to meet the requirement T once that bound reaches T + band. The
search refines only intervals that are not yet proven, so a thin obstacle between samples
cannot be missed. Distances are exact B-rep (OCCT BRepExtrema) on the faces that can come
within R = T + band + margin of the swept path; that subset equals the full distance up to R
and is never smaller. Containment without boundary contact is caught by point-in-solid tests.

Declared end-of-travel stops. A distance bound cannot tell touching from overlapping, so the
stop pair is certified differently (see StopSearch): the seated pose must touch and pass a
Boolean, and the mover's leading extent along u must stay behind the stop's facing extent for
the whole stroke. Then a plane separates their interiors throughout, every point-to-point
distance is non-increasing, and the sub-threshold stretch is truly terminal. Anything short of
that is reported as an unresolved interval (INCONCLUSIVE) unless an overlap witness is found
(FAIL). Sampling density alone never certifies a stop.

Verdict semantics: benchmark/expected/VERDICT_POLICY.md. FAIL needs one witness; PASS needs
the whole stroke proven; everything else is INCONCLUSIVE with a reason.
"""
from __future__ import annotations

import heapq
import math
import time
from dataclasses import dataclass, field

from OCP.Bnd import Bnd_Box
from OCP.BRep import BRep_Builder, BRep_Tool
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.BRepGProp import BRepGProp
from OCP.Extrema import Extrema_ExtFlag_MIN
from OCP.GProp import GProp_GProps
from OCP.gp import gp_Dir, gp_Pln, gp_Pnt, gp_Trsf, gp_Vec
from OCP.TopAbs import TopAbs_FACE, TopAbs_IN, TopAbs_SOLID, TopAbs_VERTEX
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS, TopoDS_Compound

from .errors import EvaluationError
from .step_loader import bbox, limits


@dataclass
class Settings:
    min_clearance: float
    band: float = 0.005          # declared delta: |closest - T| <= band is INCONCLUSIVE
    accuracy: float = 0.005      # target gap between closest evaluated pose and the proven bound
    contact_tol: float = 1e-4    # distances at or below this are contact
    overlap_vol_tol: float = 1e-3  # mm^3; common volume above this is interference
    s_resolution: float = 1e-3   # smallest interval the search will split
    max_evals: int = 300         # decision phase, per pair; running out leaves the pair INCONCLUSIVE
    accuracy_budget: int = 40    # extra poses per pair spent sharpening the closest approach
    boundary_res: float = 0.002  # violating / touching stretches are bracketed to this
    margin: float = 1.0          # extra neighbourhood beyond the requirement
    uniform_step: float | None = None  # fixed sampling only (no refinement), for comparison
    witness_budget: int = 64     # poses spent looking for an overlap witness on an uncertified stop
    axial_eps: float = 1e-6      # mm; axial support coincidence treated as touching


@dataclass
class Sample:
    s: float
    d: float                     # exact B-rep distance on the neighbourhood faces (0 if overlapping)
    overlap: float | None = None  # common volume, computed whenever d <= contact_tol
    overlap_failed: bool = False  # the Boolean that should have measured it failed
    contained: bool = False
    p_moving: tuple | None = None
    p_obstacle: tuple | None = None
    probe: bool = False          # requested in [report] probe_travel (still counts as evidence)


@dataclass
class PairResult:
    moving: str
    obstacle: str
    requirement: float
    allowed_contact: str | None
    status: str = "PASS"
    reason: str = ""
    reasons: list = field(default_factory=list)      # structured: {code, message, interval?, ...}
    samples: list = field(default_factory=list)
    certified_lower_bound: float | None = None
    closest: Sample | None = None
    violations: list = field(default_factory=list)   # below-threshold stretches (+ interference)
    allowed_contacts: list = field(default_factory=list)
    contact_runs: list = field(default_factory=list)  # touching / interference / unknown, split by kind
    unproven: list = field(default_factory=list)      # intervals that could hide a violation
    unproven_near: list = field(default_factory=list)  # intervals not proven above T + band
    exempt: dict | None = None
    stop: dict | None = None     # stop certificate details
    probes: list = field(default_factory=list)        # probes outside the stroke (reported only)
    faces_used: tuple = (0, 0)
    evals: int = 0
    seconds: float = 0.0
    pruned_bound: float | None = None


# ---- geometry helpers --------------------------------------------------------------

def _translate(shape, u, s):
    t = gp_Trsf()
    t.SetTranslation(gp_Vec(u[0] * s, u[1] * s, u[2] * s))
    return shape.Moved(TopLoc_Location(t))


def _faces_near(shape, box):
    comp = TopoDS_Compound()
    b = BRep_Builder()
    b.MakeCompound(comp)
    n = tot = 0
    e = TopExp_Explorer(shape, TopAbs_FACE)
    while e.More():
        f = e.Current()
        tot += 1
        if not bbox(f).IsOut(box):
            b.Add(comp, f)
            n += 1
        e.Next()
    return comp, n, tot


def _swept_box(shape, u, s_lo, s_hi, gap):
    bx = bbox(shape)
    bx.Add(bbox(_translate(shape, u, s_lo)))
    bx.Add(bbox(_translate(shape, u, s_hi)))
    if gap:
        bx.Enlarge(gap)
    return bx


def _box_gap(a, b):
    ax = limits(a)
    bx = limits(b)
    d2 = 0.0
    for i in range(3):
        lo = max(ax[i], bx[i]) - min(ax[i + 3], bx[i + 3])
        if lo > 0:
            d2 += lo * lo
    return math.sqrt(d2)


_as_vertex = getattr(TopoDS, "Vertex_s", None) or TopoDS.Vertex  # OCP 7 vs OCP 8 naming


def _a_vertex(shape):
    e = TopExp_Explorer(shape, TopAbs_VERTEX)
    return BRep_Tool.Pnt_s(_as_vertex(e.Current())) if e.More() else None


def _inside(point, solid):
    if point is None or solid.ShapeType() != TopAbs_SOLID:
        return False
    c = BRepClass3d_SolidClassifier(solid, point, 1e-7)
    return c.State() == TopAbs_IN


def _common_volume(a, b):
    """Common volume, or None if the Boolean fails. Callers must treat None as unknown."""
    try:
        op = BRepAlgoAPI_Common(a, b)
        if not op.IsDone():
            return None
        p = GProp_GProps()
        BRepGProp.VolumeProperties_s(op.Shape(), p)
        return abs(p.Mass())
    except Exception:  # noqa: BLE001 - reported as unknown, never as zero
        return None


def _distance(a, b):
    d = BRepExtrema_DistShapeShape()
    d.SetFlag(Extrema_ExtFlag_MIN)
    d.SetMultiThread(True)
    d.LoadS1(a)
    d.LoadS2(b)
    d.Perform()
    if not d.IsDone() or d.NbSolution() < 1:
        return None
    p1, p2 = d.PointOnShape1(1), d.PointOnShape2(1)
    return d.Value(), (p1.X(), p1.Y(), p1.Z()), (p2.X(), p2.Y(), p2.Z())


def support(shape, u):
    """max over the shape of p . u, from two independent bounds. Exact extremum: distance
    from the shape to a plane beyond it. Box bound: the optimal bounding box projected on u
    (only an upper bound unless u is axis-aligned). Returns (extremum, box_bound)."""
    b = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, b, False, False)
    lo = limits(b)
    corners = [(x, y, z) for x in (lo[0], lo[3]) for y in (lo[1], lo[4]) for z in (lo[2], lo[5])]
    box_hi = max(c[0] * u[0] + c[1] * u[1] + c[2] * u[2] for c in corners)
    box_lo = min(c[0] * u[0] + c[1] * u[1] + c[2] * u[2] for c in corners)
    diag = math.dist(lo[:3], lo[3:]) + 1.0
    plane_at = box_hi + 1.0
    centre = [(lo[i] + lo[i + 3]) / 2 for i in range(3)]
    k = plane_at - sum(c * ui for c, ui in zip(centre, u))
    origin = gp_Pnt(*(c + k * ui for c, ui in zip(centre, u)))
    face = BRepBuilderAPI_MakeFace(gp_Pln(origin, gp_Dir(*u)), -2 * diag, 2 * diag, -2 * diag, 2 * diag).Face()
    r = _distance(shape, face)
    if r is None:
        raise EvaluationError("support extent query failed")
    return plane_at - r[0], box_hi, box_lo


# ---- one (mover, obstacle) pair --------------------------------------------------------

class PairSearch:
    def __init__(self, moving, obstacle, u, s_lo, s_hi, req, st: Settings, allowed=None, probes=()):
        self.m_name, self.m = moving
        self.o_name, self.o = obstacle
        self.u, self.s_lo, self.s_hi, self.req, self.st = u, s_lo, s_hi, req, st
        self.allowed = allowed
        self.probes = list(probes)
        self.R = max(req, 0.0) + st.band + st.margin
        self.res = PairResult(self.m_name, self.o_name, req, allowed)

    # -- neighbourhood and one pose ------------------------------------------------------
    def prepare(self, never_prune=False):
        swept = _swept_box(self.m, self.u, self.s_lo, self.s_hi, 0.0)
        gap = _box_gap(swept, bbox(self.o))
        self.swept_gap = gap
        if gap > self.R and not never_prune:
            self.res.pruned_bound = round(gap, 4)
            return False
        if gap > self.R:          # a declared stop far away: use full shapes, it is evaluated anyway
            self.m_near, self.o_near = self.m, self.o
            self.o_pt = _a_vertex(self.o)
            self.res.faces_used = ("all", "all")
            return True
        self.o_near, no, nto = _faces_near(self.o, _swept_box(self.m, self.u, self.s_lo, self.s_hi, self.R))
        ob_r = bbox(self.o, self.R)
        comp = TopoDS_Compound()
        bld = BRep_Builder()
        bld.MakeCompound(comp)
        nm = ntm = 0
        e = TopExp_Explorer(self.m, TopAbs_FACE)
        while e.More():
            f = e.Current()
            ntm += 1
            if not _swept_box(f, self.u, self.s_lo, self.s_hi, 0.0).IsOut(ob_r):
                bld.Add(comp, f)
                nm += 1
            e.Next()
        self.m_near = comp
        self.res.faces_used = (f"{nm}/{ntm}", f"{no}/{nto}")
        self.o_pt = _a_vertex(self.o)
        if nm == 0 or no == 0:
            m0 = _translate(self.m, self.u, self.s_lo)
            if not never_prune and not (_inside(_a_vertex(m0), self.o) or _inside(self.o_pt, m0)):
                self.res.pruned_bound = round(self.R, 4)
                return False
            self.m_near, self.o_near = self.m, self.o
        return True

    def evaluate(self, s, probe=False) -> Sample:
        self.res.evals += 1
        r = _distance(_translate(self.m_near, self.u, s), self.o_near)
        if r is None:
            raise EvaluationError(f"distance query failed for {self.m_name} / {self.o_name} at travel {s:.6g}",
                                  pair=(self.m_name, self.o_name), s=s)
        dist, p1, p2 = r
        smp = Sample(s=s, d=dist, p_moving=p1, p_obstacle=p2, probe=probe)
        full_m = _translate(self.m, self.u, s)
        if dist > self.st.contact_tol:
            if _inside(_a_vertex(full_m), self.o) or _inside(self.o_pt, full_m):
                smp.d, smp.contained = 0.0, True
        else:
            smp.d = 0.0
        if smp.d == 0.0:
            smp.overlap = _common_volume(full_m, self.o)
            smp.overlap_failed = smp.overlap is None
        return smp

    # -- shared bits ---------------------------------------------------------------------
    def _lb(self, a, b):
        cap = self.R
        return max(0.0, (min(a.d, cap) + min(b.d, cap) - (b.s - a.s)) / 2.0)

    def _probe_samples(self, samples):
        """In-stroke probes become evidence; out-of-stroke probes are reported only."""
        for s in self.probes:
            if self.s_lo - 1e-12 <= s <= self.s_hi + 1e-12:
                if s in samples:
                    samples[s].probe = True
                else:
                    samples[s] = self.evaluate(s, probe=True)
            else:
                self.res.probes.append(self.evaluate(s, probe=True))

    def _runs(self, order, pred, level):
        """Maximal stretches of evaluated poses satisfying pred. Each boundary is bracketed by
        the neighbouring samples, tightened with the 1 mm/mm bound (from a pose p outside the
        stretch, f stays above `level` for |s - p| < f(p) - level)."""
        cap = self.R
        out, cur, prev = [], None, None
        for x in order:
            if pred(x):
                if cur is None:
                    lo = x.s if prev is None else min(x.s, prev.s + max(0.0, min(prev.d, cap) - level))
                    cur = {"s_from": x.s, "s_to": x.s, "min": x.d, "overlap_max": 0.0,
                           "bracket_from": [lo, x.s], "first": x, "approach": prev}
                cur["s_to"] = x.s
                cur["min"] = min(cur["min"], x.d)
                if x.overlap is not None:
                    cur["overlap_max"] = max(cur["overlap_max"], x.overlap)
                if x.overlap_failed:
                    cur["overlap_unknown"] = True
            elif cur is not None:
                cur["bracket_to"] = [cur["s_to"], max(cur["s_to"], x.s - max(0.0, min(x.d, cap) - level))]
                out.append(cur)
                cur = None
            prev = x
        if cur is not None:
            cur["bracket_to"] = [cur["s_to"], cur["s_to"]]
            out.append(cur)
        return out

    def _contact_runs(self, order):
        """Touching, interference and unknown-overlap stretches, kept apart: a positive-volume
        witness is never extended across poses that only touch."""
        ct, tol = self.st.contact_tol, self.st.overlap_vol_tol
        kinds = (("interference", lambda x: x.overlap is not None and x.overlap > tol),
                 ("contact; overlap volume could not be computed", lambda x: x.d <= ct and x.overlap_failed),
                 ("contact (touching; any overlap within the volume tolerance)",
                  lambda x: x.d <= ct and x.overlap is not None and x.overlap <= tol))
        runs = []
        for kind, pred in kinds:
            for run in self._runs(order, pred, ct):
                run["kind"] = kind
                runs.append(run)
        return sorted(runs, key=lambda r: r["s_from"])

    def _fail(self, code, message, **extra):
        self.res.reasons.append({"code": code, "status": "FAIL", "message": message, **extra})

    def _inconclusive(self, code, message, **extra):
        self.res.reasons.append({"code": code, "status": "INCONCLUSIVE", "message": message, **extra})

    def _finish(self, t0, samples):
        r = self.res
        r.samples = sorted(samples.values(), key=lambda x: x.s) if isinstance(samples, dict) else samples
        fails = [x for x in r.reasons if x["status"] == "FAIL"]
        incs = [x for x in r.reasons if x["status"] == "INCONCLUSIVE"]
        if fails:
            r.status = "FAIL"
            r.reason = "; ".join(x["message"] for x in fails)
        elif incs:
            r.status = "INCONCLUSIVE"
            r.reason = "; ".join(x["message"] for x in incs)
        else:
            r.status = "PASS"
        r.seconds = round(time.time() - t0, 3)
        return r

    # -- ordinary pair -------------------------------------------------------------------
    def run(self):
        if self.allowed == "end_of_travel":
            return StopSearch(self).run()
        t0 = time.time()
        r = self.res
        if not self.prepare():
            r.status = "PASS"
            r.reason = (f"no surface within {self.R:.3f} mm of the swept path "
                        f"(bounding-box bound {r.pruned_bound} mm)")
            r.certified_lower_bound = r.pruned_bound
            r.seconds = round(time.time() - t0, 3)
            return r
        samples = {}
        try:
            unresolved = self._search(samples)
            self._probe_samples(samples)
        except EvaluationError as e:
            self._inconclusive("evaluation_failure", e.message, s=e.s,
                               next_step="re-export the two parts; check for broken or self-intersecting solids")
            unresolved = []
        if samples:
            self._classify(sorted(samples.values(), key=lambda x: x.s), unresolved)
        return self._finish(t0, samples)

    def _search(self, samples):
        st, req, ct = self.st, self.req, self.st.contact_tol
        near, viol = req + st.band, req - st.band
        L = self.s_hi - self.s_lo
        lb = self._lb

        def touch(x):
            return x.d <= ct

        def bad(x):
            return x.d < viol

        def vol_edge(a, b):
            return (touch(a) and touch(b) and (a.overlap is not None and b.overlap is not None)
                    and (a.overlap > st.overlap_vol_tol) != (b.overlap > st.overlap_vol_tol))

        n = (max(1, math.ceil(L / st.uniform_step - 1e-9)) if st.uniform_step
             else min(64, max(1, math.ceil(L / max(near, 0.5)))))
        for i in range(n + 1):
            s = self.s_lo + L * i / n
            samples[s] = self.evaluate(s)
        unresolved = []
        if st.uniform_step:
            return unresolved

        heap = []
        order = sorted(samples.values(), key=lambda x: x.s)
        for a, b in zip(order, order[1:]):
            heapq.heappush(heap, (lb(a, b), a.s, b.s))
        while heap:
            _, sa, sb = heapq.heappop(heap)
            a, b = samples[sa], samples[sb]
            width = sb - sa
            edge = touch(a) != touch(b) or bad(a) != bad(b) or vol_edge(a, b)
            if edge:
                if width <= st.boundary_res:
                    continue
            elif bad(a) and bad(b):
                continue                                   # inside a violating stretch
            elif lb(a, b) >= near:
                continue                                   # proven clear
            elif lb(a, b) >= viol and any(x.d < near for x in samples.values()):
                continue                                   # already not-PASS; only a hidden FAIL matters
            if width <= st.s_resolution or self.res.evals >= st.max_evals:
                unresolved.append((sa, sb))
                continue
            sm = (sa + sb) / 2.0
            samples[sm] = self.evaluate(sm)
            heapq.heappush(heap, (lb(a, samples[sm]), sa, sm))
            heapq.heappush(heap, (lb(samples[sm], b), sm, sb))

        for _ in range(st.accuracy_budget):               # sharpen the reported minimum
            order = sorted(samples.values(), key=lambda x: x.s)
            best = min(x.d for x in order)
            cands = [(lb(a, b), a.s, b.s) for a, b in zip(order, order[1:])
                     if not (bad(a) and bad(b)) and b.s - a.s > st.s_resolution]
            if not cands or min(cands)[0] >= best - st.accuracy:
                break
            _, sa, sb = min(cands)
            sm = (sa + sb) / 2.0
            samples[sm] = self.evaluate(sm)
        return unresolved

    def _classify(self, order, unresolved):
        st, req, r, ct = self.st, self.req, self.res, self.st.contact_tol
        near, viol = req + st.band, req - st.band
        lb = self._lb
        r.closest = min(order, key=lambda x: (x.d, x.s))
        bounds = [lb(a, b) for a, b in zip(order, order[1:])]
        r.certified_lower_bound = round(min(bounds + [x.d for x in order]), 6)

        def touch(x):
            return x.d <= ct

        def bad(x):
            return x.d < viol

        def open_(a, b):
            return not (touch(a) != touch(b) or bad(a) != bad(b) or (bad(a) and bad(b)))

        pairs = list(zip(order, order[1:]))
        r.unproven = [(a.s, b.s) for a, b in pairs if open_(a, b) and lb(a, b) < viol]
        r.unproven_near = [(a.s, b.s) for a, b in pairs if open_(a, b) and lb(a, b) < near]
        r.contact_runs = self._contact_runs(order)

        for run in r.contact_runs:
            if run["kind"] == "interference":
                self._fail("interference", f"interference over stroke {run['s_from'] - self.s_lo:.4f}.."
                           f"{run['s_to'] - self.s_lo:.4f} mm "
                           f"(sampled common volume up to {run['overlap_max']:.4f} mm^3)",
                           interval=[run["s_from"], run["s_to"]])
        below = self._runs(order, bad, viol)
        for run in below:
            run["kind"] = ("below minimum clearance, reaching contact" if run["min"] <= ct
                           else "below minimum clearance")
            r.violations.append(run)
        r.violations += [dict(x) for x in r.contact_runs if x["kind"] == "interference"]
        if below:
            self._fail("below_minimum", f"clearance below {req} mm over {len(below)} travel interval(s)",
                       interval=[below[0]["s_from"], below[-1]["s_to"]])
        if any(x["status"] == "FAIL" for x in r.reasons):
            return
        if any(x["kind"].startswith("contact; overlap") for x in r.contact_runs):
            self._inconclusive("overlap_unknown", "contact found but the overlap Boolean failed")
        near_hit = r.closest.d < near
        if near_hit:
            self._inconclusive("near_threshold",
                               f"closest approach {r.closest.d:.4f} mm is inside the +/-{st.band} mm band "
                               f"around {req} mm", s=r.closest.s,
                               next_step=("the clearance sits on the requirement: decide in CAD whether to open "
                                          "the gap; widening the band or lowering min only to obtain a PASS "
                                          "hides the question"))
        if r.unproven or r.unproven_near:
            span = sorted(r.unproven_near + r.unproven)
            step = ("rerun without --uniform-step (adaptive search proves the gaps between poses)"
                    if st.uniform_step else None if near_hit else
                    "raise [search] max_evals, or check the geometry in this stretch")
            self._inconclusive("coverage_gap",
                               f"not proven >= {near:.4f} mm between evaluated poses over stroke "
                               f"{span[0][0] - self.s_lo:.4f}..{span[-1][1] - self.s_lo:.4f} mm "
                               f"(proven >= {r.certified_lower_bound:.4f} mm)"
                               + (" (fixed-step sampling, no refinement)" if st.uniform_step else ""),
                               interval=[span[0][0], span[-1][1]], **({"next_step": step} if step else {}))
        elif unresolved:
            self._inconclusive("search_limit", "search limit reached before the stroke was proven",
                               interval=[min(a for a, _ in unresolved), max(b for _, b in unresolved)])
        if not r.reasons:
            r.reason = f"proven >= {r.certified_lower_bound:.4f} mm over the stroke"


# ---- declared end-of-travel stop ---------------------------------------------------------

class StopSearch:
    """Certify a declared end-of-travel contact (see module docstring). The pair is never
    pruned: a stop that is declared must be found and seated."""

    def __init__(self, ps: PairSearch):
        self.ps = ps
        self.st = ps.st

    def run(self):
        ps, st, r = self.ps, self.st, self.ps.res
        t0 = time.time()
        req, ct = ps.req, st.contact_tol
        near = req + st.band
        samples = {}
        try:
            ps.prepare(never_prune=True)
            seat = ps.evaluate(ps.s_hi)
            samples[ps.s_hi] = seat
            start = ps.evaluate(ps.s_lo)
            samples[ps.s_lo] = start
            ps._probe_samples(samples)
            a_max, a_box_hi, _ = support(ps.m, ps.u)             # mover's leading extent at s = 0
            b_neg, b_box_hi, _ = support(ps.o, tuple(-x for x in ps.u))
            b_min = -b_neg                                         # stop's facing extent
            b_box_lo = -b_box_hi
        except EvaluationError as e:
            ps._inconclusive("evaluation_failure", e.message, s=e.s,
                             next_step="re-export the mover and stop; check for broken solids")
            return ps._finish(t0, samples)

        # Conservative extents: for an axis-aligned stroke also take the optimal bounding box,
        # so the certificate needs both independent bounds to agree; off-axis the box projection
        # is too loose to be useful and the exact extremum is used alone.
        axial = max(a_max, a_box_hi) if _axis_aligned(ps.u) else a_max
        facing = min(b_min, b_box_lo) if _axis_aligned(ps.u) else b_min
        g = axial + ps.s_hi - facing         # > 0: the mover's lead passes the stop's face
        s_cross = facing - axial              # first travel at which the extents could interleave
        r.stop = {"seat_travel_mm": ps.s_hi, "seat_distance_mm": seat.d, "seat_overlap_mm3": seat.overlap,
                  "mover_leading_extent_at_seat_mm": axial + ps.s_hi, "stop_facing_extent_mm": facing,
                  "axial_overlap_at_seat_mm": g, "certificate": None}

        # 1. the seat must exist: touching, Boolean measured, no interference
        if seat.d > ct:
            if start.d <= ct and abs(ps.s_lo) < 1e-9:
                hint = ("the mover touches the stop at the START (the pose drawn in the STEP): the boot is "
                        "exported seated, so use start = -travel")
            elif abs(ps.s_hi) < 1e-9:
                travel = ps.s_hi - ps.s_lo
                hint = (f"the stroke ends at the pose drawn in the STEP (start = -travel), {seat.d:.3f} mm short of "
                        f"the stop. To end on the seat keep the start and lengthen the stroke: start = {ps.s_lo:g}, "
                        f"travel = {travel + seat.d:g} (or redraw the boot touching the stop). Use start = 0 only "
                        "if the drawn pose has the plug fully outside the enclosure, with travel = the distance "
                        "to the seat")
            else:
                hint = ("check the direction sign (it must point from the parked pose into the port), start "
                        "and travel; for a seated export use start = -travel")
            ps._inconclusive(
                "stop_not_reached",
                f"declared stop {ps.o_name} is not reached: {seat.d:.4f} mm away at the end of travel",
                s=ps.s_hi, interval=[ps.s_lo, ps.s_hi], next_step=hint)
        elif seat.overlap_failed:
            ps._inconclusive("overlap_unknown", f"seated contact with {ps.o_name}: overlap Boolean failed",
                             s=ps.s_hi, interval=[ps.s_hi, ps.s_hi],
                             next_step="re-export the mover and stop; the seat could not be measured")

        # 2. axial certificate
        certified = False
        if g <= st.axial_eps:
            certified = True
            r.stop["certificate"] = "separated: the mover stays behind the stop's facing extent for the whole stroke"
        elif g <= st.band and ct + g < near:
            certified = True
            r.stop["certificate"] = (f"shallow: the extents interleave by at most {g:.6f} mm (<= band) in the last "
                                     f"{g:.6f} mm of travel, inside the end-of-travel window")
        overlap_witness = [x for x in samples.values() if x.overlap is not None and x.overlap > st.overlap_vol_tol]

        if certified and not overlap_witness:
            self._window(samples, monotone=True)
        elif certified:
            w = min(overlap_witness, key=lambda x: x.s)
            code = "kernel_disagreement" if g <= st.axial_eps else "shallow_overlap"
            ps._inconclusive(code, f"seated overlap with {ps.o_name}: the Boolean reports {w.overlap:.4f} mm^3 at "
                             f"stroke {w.s - ps.s_lo:.4f} mm while the axial extents allow at most {max(g, 0):.6f} mm of "
                             f"interleaving", s=w.s, interval=[max(ps.s_lo, ps.s_hi - max(g, 0)), ps.s_hi],
                             next_step="inspect the seat faces in CAD; re-export if the solids are damaged")
            self._window(samples, monotone=False)
        else:
            # Not certified (or a witness contradicts the certificate): look for interference in the
            # stretch where the extents can interleave, then report what is left unresolved.
            lo = max(ps.s_lo, min(ps.s_hi, s_cross))
            if not certified and ps.swept_gap <= 0.0:   # boxes never meet: no overlap is possible
                self._witness_search(samples, lo)
                self._refine_overlap_edges(samples)
                overlap_witness = [x for x in samples.values()
                                   if x.overlap is not None and x.overlap > st.overlap_vol_tol]
            if overlap_witness:
                w = min(overlap_witness, key=lambda x: x.s)
                ps._fail("interference",
                         f"interference with the declared stop '{ps.o_name}' at stroke {w.s - ps.s_lo:.4f} mm "
                         f"(sampled common volume {w.overlap:.4f} mm^3)", s=w.s)
            elif ps.swept_gap > 0.0 and seat.d > ct:
                pass                                   # never near the stop; stop_not_reached says why
            else:
                r.unproven = [(lo, ps.s_hi)]
                ps._inconclusive(
                    "stop_uncertified",
                    f"the declared stop '{ps.o_name}' reaches back into the path (its facing extent is "
                    f"{g:.4f} mm behind the mover's lead at the seat); no overlap was found at "
                    f"{len(samples)} evaluated poses, but touching cannot be told from overlapping "
                    f"between them over stroke {lo - ps.s_lo:.4f}..{ps.s_hi - ps.s_lo:.4f} mm",
                    interval=[lo, ps.s_hi],
                    next_step=("check the stop geometry in CAD for features that reach into the path; "
                               "declare only the face the mover seats against as the stop if it is a "
                               "separate body"))
            self._window(samples, monotone=False)

        order = sorted(samples.values(), key=lambda x: x.s)
        r.contact_runs = ps._contact_runs(order)
        ws = r.exempt["window"][0] if r.exempt else ps.s_hi
        judged = [x for x in order if x.s < ws]
        if judged:
            r.closest = min(judged, key=lambda x: (x.d, x.s))
            r.certified_lower_bound = round(min(x.d for x in judged), 6) if not certified else round(near, 6)
        for run in r.contact_runs:
            if run["kind"].startswith("contact (touching") and run["s_from"] >= ws - st.boundary_res:
                run["kind"] = "contact in end-of-travel window (allowed)"
                r.allowed_contacts.append(dict(run))
            elif run["kind"] == "interference":
                r.violations.append(dict(run))
        # a definite non-terminal violation: below T - band, then clear again later
        if not certified:
            viol = req - st.band
            last_clear = max((y.s for y in order if y.d >= near), default=None)
            early = [run for run in ps._runs(order, lambda x: x.d < viol, viol)
                     if last_clear is not None and run["s_to"] < last_clear]
            for run in early:      # below the requirement, then clear again: not the terminal approach
                run["kind"] = ("below minimum clearance, reaching contact" if run["min"] <= ct
                               else "below minimum clearance")
                r.violations.append(run)
            if early:
                x = early[0]
                ps._fail("below_minimum", f"clearance to the declared stop '{ps.o_name}' drops to {x['min']:.4f} mm over stroke "
                         f"{x['s_from'] - ps.s_lo:.4f}..{x['s_to'] - ps.s_lo:.4f} mm and recovers later, so it is not "
                         f"the terminal approach",
                         s=x["s_from"], interval=[x["s_from"], x["s_to"]])
        if not r.reasons:
            r.reason = (f"seated contact certified ({r.stop['certificate']}); end-of-travel window from stroke "
                        f"{r.exempt['window'][0] - ps.s_lo:.4f} mm")
        return ps._finish(t0, samples)

    def _witness_search(self, samples, lo):
        ps, st = self.ps, self.st
        hi = ps.s_hi
        n = max(2, st.witness_budget)
        for i in range(n + 1):
            s = lo + (hi - lo) * i / n
            if s not in samples:
                samples[s] = ps.evaluate(s)

    def _refine_edges(self, samples, pred, max_edges=6, max_steps=14):
        """Bisect each boundary between neighbouring poses that disagree on `pred`, so the
        reported start and end of a stretch are located, not just bracketed by the witness
        grid. Reporting only: the verdict already rests on the evaluated poses."""
        ps, st = self.ps, self.st
        edges = 0
        order = sorted(samples.values(), key=lambda x: x.s)
        for a, b in zip(order, order[1:]):
            if pred(a) == pred(b) or edges >= max_edges:
                continue
            edges += 1
            lo, hi = a, b
            for _ in range(max_steps):
                if hi.s - lo.s <= st.boundary_res:
                    break
                mid = ps.evaluate((lo.s + hi.s) / 2)
                samples[mid.s] = mid
                if pred(mid) == pred(lo):
                    lo = mid
                else:
                    hi = mid

    def _refine_overlap_edges(self, samples):
        st, req = self.st, self.ps.req
        tol = st.overlap_vol_tol
        self._refine_edges(samples, lambda x: x.overlap is not None and x.overlap > tol)   # interference
        self._refine_edges(samples, lambda x: x.d < req - st.band)                          # below requirement
        self._refine_edges(samples, lambda x: x.d < req + st.band, max_edges=1)             # window start

    def _window(self, samples, monotone):
        """Terminal approach window [s_w, s_hi]: the trailing stretch with clearance < T + band.
        With the certificate the clearance is non-increasing, so bisection finds s_w."""
        ps, st = self.ps, self.st
        near = ps.req + st.band
        order = sorted(samples.values(), key=lambda x: x.s)
        if monotone and not st.uniform_step:
            lo, hi = ps.s_lo, ps.s_hi
            if samples[lo].d < near:
                hi = lo
            while hi - lo > st.boundary_res:
                mid = (lo + hi) / 2
                x = samples.get(mid) or ps.evaluate(mid)
                samples[mid] = x
                if x.d < near:
                    hi = mid
                else:
                    lo = mid
            ws, bracket = hi, [lo, hi]
        else:
            ws = ps.s_hi
            for x in reversed(order):
                if x.d < near:
                    ws = x.s
                else:
                    break
            before = [x.s for x in order if x.s < ws]
            bracket = [max(before) if before else ws, ws]
        win = [x for x in samples.values() if x.s >= ws]
        ps.res.exempt = {"window": [ws, ps.s_hi], "window_bracket": bracket,
                         "min_distance": min(x.d for x in win),
                         "at_s": min(win, key=lambda x: (x.d, -x.s)).s}


def _axis_aligned(u):
    return sum(1 for c in u if abs(c) > 1e-12) == 1
