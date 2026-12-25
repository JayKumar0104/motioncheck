"""Tolerance verification (phase3/SPEC.md section 4): does a requirement still hold for every
combination of the applied tolerances inside their ranges?

analyze(ctx) returns the SPEC 4.5 `tolerance` block, or None when no tolerance applies.

Verdicts follow the phase-1 policy, lifted from one pose to a range of tolerance values:
  * FAIL only with a realized scenario: a translation inside the placement range, a stroke position
    inside the stroke and profile surfaces at their outer limit, at which the margin is < -band (or
    the solids overlap by more than the volume tolerance);
  * PASS only with a proof over the whole range (Lipschitz cells, the exact Minkowski reduction for
    profiles, or the closed form for holes);
  * everything else is INCONCLUSIVE, with the unresolved sub-ranges.
Running out of budget or time is INCONCLUSIVE, never PASS.

Motion pairs (SPEC 4.3). For a pair (m, o) the relative translation D is a box and P the sum of the
profiles on m and o. With f(X) = dist(m + X, o), f is 1-Lipschitz in the translation X, so for a
cell of lateral offsets with centre c and half-diagonal r,

    f(c + w + t u) >= f(c + t u) - r          for |w| <= r,

and a PairSearch on the mover shifted by c, with requirement T + P + r, that comes back PASS proves
f - P >= T + band over the whole cell. For an axis-aligned motion the along-u part of D is folded
into the stroke: positions s + d_u for d_u in [a, b] cover [start + a, end + b] exactly. Only the
stroke positions where the nominal run's own proven bound could drop below
T + P + band + max|delta| ("hot" stretches) are searched again: elsewhere the nominal bound minus
max|delta| already proves the cell. For a motion that is not axis-aligned nothing is folded: the
cells are 3D boxes of D and the stroke is the nominal one.

Static clearance: the 3D box D is searched with the exact distance at each cell centre.
Holes (SPEC 4.4): closed form, exact.

Rotation (phase4/SPEC.md 2). A rotation tolerance turns every solid of its parts rigidly about the
datum line (fixed in the nominal frame) by an angle in its range. Rotations are applied first, in file
order, then the placement translations; a mover rotates in its drawn pose and is then translated along
the stroke. For a pair, each rotation that moves exactly one side adds one cell dimension. With R_i the
largest distance from the datum axis to a corner of that side's bounding box, a change of theta_i by
d moves every point of the side by at most R_i |d| (radians), so a cell with translation half-diagonal
r_t and angular half-widths w_i is proven when the centre pose is proven >= T + P + r_t + sum R_i w_i
+ band. Rotation does not depend on the stroke position, so the along-axis translation is still folded.
When a side has several rotations, R of a later one also covers the sweep of the earlier ones on that
side (conservative). A static pair turned by the same rotation on both sides cancels when no relative
translation remains; with a relative translation box D the remaining dependence is the rotation of D
itself (R = |D|max). Unsupported (INCONCLUSIVE tolerance_unsupported): a rotation that moves both sides
of a motion pair, a rotation of a USB plug or receptacle (the whole requirement, no FAIL reported), a
rotation that changes a mover/stop relation, and a rotation of a pcb_mounting board or mount.
"""
from __future__ import annotations

import dataclasses
import heapq
import itertools
import math
import time
from dataclasses import dataclass, field

from OCP.BRep import BRep_Builder
from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec
from OCP.TopAbs import TopAbs_FACE
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS_Compound

from .engine import PairSearch, _a_vertex, _common_volume, _distance, _inside
from .errors import EvaluationError
from .project_types import HolesContext, hole_key, pair_key
from .step_loader import bbox, limits

AXES = "XYZ"
CODES = ("fails_within_tolerance", "tolerance_near_threshold", "tolerance_unproven", "tolerance_unsupported",
         "approach_starts_inside")
ORDER = {"PASS": 0, "INCONCLUSIVE": 1, "FAIL": 2}
PRUNED_ROUND_EPS = 1e-4     # nominal pruned bounds are rounded to 4 decimals by the engine
BOUND_EPS = 1e-6            # certified bounds are rounded to 6 decimals by the engine
MAX_NAIVE_RUNS = 8          # extra point evaluations per pair for the informational sweeps
MAX_COMBOS = 64             # range-end combinations considered per pair for the corner sweep
HOLDS_FOR = "every combination of the applied tolerances within their ranges"
DEG = math.pi / 180.0
R_EPS = 1e-3                # mm added to every angular radius (bounding-box round-off)
ROT_METHOD = "lipschitz_cells_with_rotation"
LOCAL_RADIUS = True         # cells use the local angular radius when smaller than SPEC 2.3's (see _Rel.setup_rot)


def analyze(ctx):
    """The SPEC 4.5 tolerance block for one requirement, or None when no tolerance applies."""
    if not getattr(ctx, "tolerances", None):
        return None
    if isinstance(ctx, HolesContext):
        return _Holes(ctx).run()
    if ctx.kind == "clearance":
        return _Motion(ctx, static=True).run()
    if ctx.kind in ("insertion", "usb_mating"):
        return _Motion(ctx, static=False).run()
    return None


# =============================================================================================
# small helpers
# =============================================================================================

def _r6(x):
    return None if x is None else round(float(x), 6) + 0.0      # + 0.0: no "-0.0" in the JSON


def _xyz(p, k=4):
    return None if p is None else [round(float(c), k) + 0.0 for c in p]


def _norm(v):
    return math.sqrt(sum(c * c for c in v))


def _clamp(x, lo, hi):
    return lo if x < lo else hi if x > hi else x


def _move(shape, v):
    t = gp_Trsf()
    t.SetTranslation(gp_Vec(float(v[0]), float(v[1]), float(v[2])))
    return shape.Moved(TopLoc_Location(t))


def _transform(shape, trsf):
    return shape if trsf is None else shape.Moved(TopLoc_Location(trsf))


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _axis_dist(p, c, a):
    """Distance of point p from the line through c along the unit vector a."""
    w = [p[i] - c[i] for i in range(3)]
    return _norm(_cross(w, a))


def _box_corners(lim):
    return [(x, y, z) for x in (lim[0], lim[3]) for y in (lim[1], lim[4]) for z in (lim[2], lim[5])]


def _rotate_point(p, c, a, th_deg):
    """p rotated about the line (c, a) by th degrees (right-hand rule), Rodrigues."""
    th = th_deg * DEG
    w = [p[i] - c[i] for i in range(3)]
    ct, s = math.cos(th), math.sin(th)
    axw = _cross(a, w)
    ad = sum(a[i] * w[i] for i in range(3))
    return tuple(c[i] + w[i] * ct + axw[i] * s + a[i] * ad * (1 - ct) for i in range(3))


def _floor_deg(x):
    return math.floor(abs(x) * 100 + 1e-9) / 100


def _merge(iv, tol=1e-12):
    out = []
    for a, b in sorted(iv):
        if out and a <= out[-1][1] + tol:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def _leafname(path):
    return path.split("/")[-1] if path else path


def _axis_index(u):
    nz = [i for i, c in enumerate(u) if abs(c) > 1e-12]
    return nz[0] if len(nz) == 1 else None


def _dir_name(v):
    """A direction named by its dominant axes, e.g. -X-Z."""
    m = max(abs(c) for c in v) if v else 0.0
    if m <= 0:
        return "(0, 0, 0)"
    return "".join(f"{'+' if c > 0 else '-'}{AXES[i]}" for i, c in enumerate(v) if abs(c) >= 0.5 * m)


def _plane_text(normal, xyz):
    if xyz is None or normal is None:
        return None
    k = _axis_index(normal)
    if k is None:
        nn = _norm(normal)
        if nn < 1e-12:
            return None
        n = [c / nn for c in normal]
        k = max(range(3), key=lambda i: abs(n[i]))
        if abs(n[k]) < 0.999999:
            off = sum(a * b for a, b in zip(n, xyz))
            return f"plane normal ({', '.join(f'{c:.3f}' for c in n)}) at {off:.2f}"
    return f"{AXES[k]} = {xyz[k]:.2f}"


def _maxabs(box):
    return math.sqrt(sum(max(abs(lo), abs(hi)) ** 2 for lo, hi in box))


def _status_of_margin(m, band, zero=False):
    """Status of one evaluated scenario (not a proof)."""
    if m is None:
        return "INCONCLUSIVE"
    if m < -band:
        return "FAIL"
    if zero:
        return "PASS" if m >= 0 else "INCONCLUSIVE"
    return "PASS" if m >= band else "INCONCLUSIVE"


# =============================================================================================
# tolerances
# =============================================================================================

class _Tol:
    def __init__(self, rt):
        self.rt = rt
        self.defn = rt.defn
        self.id = rt.id
        self.kind = rt.kind
        self.ids = set(rt.leaf_ids)
        box = rt.defn.box or ((0.0, 0.0), (0.0, 0.0), (0.0, 0.0))
        self.lo = [float(b[0]) for b in box]
        self.hi = [float(b[1]) for b in box]
        self.t = float(rt.defn.t or 0.0)
        if self.kind == "rotation":
            self.c = tuple(float(x) for x in rt.defn.datum_point)
            a = [float(x) for x in rt.defn.datum_axis]
            n = _norm(a)
            self.a = tuple(x / n for x in a)
            self.alo, self.ahi = (float(rt.defn.angle_deg[0]), float(rt.defn.angle_deg[1]))
            self.ax1 = gp_Ax1(gp_Pnt(*self.c), gp_Dir(*self.a))
        else:
            self.c = self.a = self.ax1 = None
            self.alo = self.ahi = 0.0

    @property
    def amax(self):
        """Largest |theta| in the range, radians."""
        return max(abs(self.alo), abs(self.ahi)) * DEG

    def rot_trsf(self, th_deg):
        t = gp_Trsf()
        t.SetRotation(self.ax1, th_deg * DEG)
        return t

    def applied(self):
        d = self.defn
        out = {"id": self.id, "kind": self.kind, "parts": list(d.parts)}
        if self.kind == "placement":
            rng = {f"{AXES[i].lower()}_mm": [self.lo[i], self.hi[i]] for i in range(3)
                   if self.lo[i] != 0.0 or self.hi[i] != 0.0}
            out["range"] = rng or {"x_mm": [0.0, 0.0], "y_mm": [0.0, 0.0], "z_mm": [0.0, 0.0]}
        elif self.kind == "profile":
            out["range"] = {"offset_mm": [-self.t, self.t]}
        elif self.kind == "position":
            out["of"] = d.of
            out["range"] = {"zone_diameter_mm": float(d.zone_d or 0.0)}
        elif self.kind == "diameter":
            out["of"] = d.of
            lo, hi = d.diameter or (0.0, 0.0)
            out["range"] = {"diameter_change_mm": [float(lo), float(hi)]}
        elif self.kind == "rotation":
            out["range"] = {"angle_deg": [self.alo, self.ahi]}
            out["datum_point_mm"] = list(self.c)
            out["datum_axis"] = list(self.a)
        out["basis"] = d.basis
        out["solids"] = list(self.rt.paths)
        return out

    def nominal_value(self):
        if self.kind == "placement":
            return {f"{AXES[i].lower()}_mm": _clamp(0.0, self.lo[i], self.hi[i]) for i in range(3)}
        if self.kind == "profile":
            return {"offset_mm": 0.0}
        if self.kind == "position":
            return {"offset_mm": 0.0}
        if self.kind == "diameter":
            lo, hi = self.defn.diameter or (0.0, 0.0)
            return {"change_mm": _clamp(0.0, float(lo), float(hi))}
        if self.kind == "rotation":
            return {"angle_deg": _clamp(0.0, self.alo, self.ahi)}
        return {}


class _Rel:
    """The relative translation range D of a pair (m, o) and the profile sum P."""

    def __init__(self, tols, m_ids, o_ids, static=False):
        self.contribs = []          # (tol, sign) placements that change the pair
        self.profiles = []          # (tol, count) profiles on m and/or o
        self.lo = [0.0, 0.0, 0.0]
        self.hi = [0.0, 0.0, 0.0]
        self.partial = []           # placements that move only some solids of one side
        self.P = 0.0
        self.rots = []              # (tol, side), side "m" | "o" | "both": rotations that move the pair, file order
        self.cancelled = []         # static pair: one rotation of both sides and no relative translation
        self.rot_partial = []       # rotations that turn only some solids of one side
        self.R = []                 # angular radius (mm) used by the cells, per entry of rots, after setup_rot()
        self.R_spec = []            # SPEC 2.3 angular radius (whole side's bounding box), reported
        self.local = False          # some R is the local radius: bounds are capped at Rcap - P - T
        self.Rcap = math.inf
        self.growth = {"m": 0.0, "o": 0.0}   # largest displacement of any point of each side by the rotations
        for t in tols:
            if t.kind == "rotation":
                mm = [i in t.ids for i in m_ids]
                oo = [i in t.ids for i in o_ids]
                if (any(mm) and not all(mm)) or (any(oo) and not all(oo)):
                    self.rot_partial.append(t)
                sm, so = bool(mm) and all(mm), bool(oo) and all(oo)
                if sm or so:
                    self.rots.append((t, "both" if (sm and so) else "m" if sm else "o"))
                continue
        for t in tols:
            if t.kind == "placement":
                mm = [i in t.ids for i in m_ids]
                oo = [i in t.ids for i in o_ids]
                if (any(mm) and not all(mm)) or (any(oo) and not all(oo)):
                    self.partial.append(t)
                sm, so = all(mm) and bool(mm), all(oo) and bool(oo)
                sign = 1 if sm and not so else -1 if so and not sm else 0
                if sign == 0:
                    continue
                self.contribs.append((t, sign))
                for k in range(3):
                    a, b = (t.lo[k], t.hi[k]) if sign > 0 else (-t.hi[k], -t.lo[k])
                    self.lo[k] += a
                    self.hi[k] += b
            elif t.kind == "profile":
                n = int(any(i in t.ids for i in m_ids)) + int(any(i in t.ids for i in o_ids))
                if n and t.t > 0:
                    self.profiles.append((t, n))
                    self.P += n * t.t
        if static and self.rots and all(s == "both" for _, s in self.rots) and self.zero:
            # the same rigid rotation of both sides, nothing else moves them apart: cancels (SPEC 2.3)
            self.cancelled = [t for t, _ in self.rots]
            self.rots = []

    @property
    def box(self):
        return [(self.lo[k], self.hi[k]) for k in range(3)]

    @property
    def zero(self):
        return all(abs(self.lo[k]) < 1e-15 and abs(self.hi[k]) < 1e-15 for k in range(3))

    def contains_zero(self):
        return (all(self.lo[k] - 1e-12 <= 0.0 <= self.hi[k] + 1e-12 for k in range(3))
                and all(t.alo - 1e-12 <= 0.0 <= t.ahi + 1e-12 for t, _ in self.rots))

    def clamp0(self):
        return [_clamp(0.0, self.lo[k], self.hi[k]) for k in range(3)]

    def tol_ids(self):
        return sorted({t.id for t, _ in self.contribs} | {t.id for t, _ in self.profiles}
                      | {t.id for t, _ in self.rots})

    # ---- rotation -------------------------------------------------------------------------
    @property
    def abox(self):
        return [(t.alo, t.ahi) for t, _ in self.rots]

    def angles0(self):
        return tuple(_clamp(0.0, t.alo, t.ahi) for t, _ in self.rots)

    def setup_rot(self, m_shape, o_shape, Rcap, stroke=None):
        """Angular radii (SPEC 2.3). R_spec: the largest distance from the datum axis to a corner of the
        bounding box of the side the rotation moves (the mover in its drawn pose). A later rotation of
        the same side also covers the sweep of the earlier ones (sum R_j max|theta_j|). For a rotation
        of both sides of a static pair: |D|max when every rotation of the pair turns both sides (the
        pair then only sees D turned), else R_m + R_o.

        R (used by the cells): R_spec, or, when it is smaller, the local radius (LOCAL_RADIUS). A closest
        point of the turned side lies, at any pose in the range where the pair distance is < Rcap,
        inside W: the other side's swept box (every pose in the range) grown by Rcap. Distance to the
        axis does not change under that rotation, so the closest point's axis distance is at most the
        largest corner distance of W (for the mover: W shifted back by every translation). Hence
        f(x) >= min(Rcap, f(c) - r_t - sum R_i w_i) for every pose x of a cell with centre c, and every
        bound is capped at Rcap - P - T (self.local). Used only for a side with a single rotation."""
        self.R, self.R_spec, self.local, self.Rcap = [], [], False, Rcap
        if not self.rots:
            return
        from .mating import opt_limits
        lims = {"m": opt_limits(m_shape), "o": opt_limits(o_shape)}
        acc = {"m": [], "o": []}
        all_both = all(s == "both" for _, s in self.rots)
        dmax = _maxabs(self.box)
        for t, side in self.rots:
            per = {}
            for sd in ("m", "o"):
                if side in (sd, "both"):
                    base = max(_axis_dist(p, t.c, t.a) for p in _box_corners(lims[sd]))
                    per[sd] = base + sum(r * am for r, am in acc[sd]) + R_EPS
            for sd, r in per.items():
                acc[sd].append((r, t.amax))
            if side == "both":
                self.R_spec.append(dmax + R_EPS if all_both else per["m"] + per["o"])
            else:
                self.R_spec.append(per[side])
        self.growth = {sd: sum(r * am for r, am in acc[sd]) for sd in ("m", "o")}
        self.R = list(self.R_spec)
        if not LOCAL_RADIUS:
            return
        # translations of the mover: D and the stroke (static: D only)
        tlo, thi = list(self.lo), list(self.hi)
        if stroke is not None:
            S0, S1, u = stroke
            for k in range(3):
                tlo[k] += min(S0 * u[k], S1 * u[k])
                thi[k] += max(S0 * u[k], S1 * u[k])
        mb, ob = lims["m"], lims["o"]
        gm, go = self.growth["m"], self.growth["o"]
        # region of the posed mover, grown by Rcap: where the obstacle's closest points can be
        w_o = [mb[k] + tlo[k] - gm - Rcap for k in range(3)] + [mb[k + 3] + thi[k] + gm + Rcap for k in range(3)]
        # region of the posed obstacle, grown by Rcap, shifted back by every translation of the mover
        w_m = [ob[k] - go - Rcap - thi[k] for k in range(3)] + [ob[k + 3] + go + Rcap - tlo[k] for k in range(3)]
        n_side = {sd: sum(1 for _, s2 in self.rots if s2 in (sd, "both")) for sd in ("m", "o")}
        for i, (t, side) in enumerate(self.rots):
            if side == "both" or n_side[side] != 1:
                continue
            w = w_o if side == "o" else w_m
            loc = max(_axis_dist(p, t.c, t.a) for p in _box_corners(w)) + R_EPS
            if loc < self.R[i]:
                self.R[i] = loc
                self.local = True

    def capped(self, bound, P, T):
        """A margin bound derived with the local radius holds only up to Rcap - P - T."""
        if bound is None or not self.local:
            return bound
        return min(bound, self.Rcap - P - T)

    def nominal_bound(self, base, maxabs_t, abox, P, T):
        """Lower bound on the margin over every pose with translations within maxabs_t of the nominal and
        angles in abox, from a lower bound `base` on the nominal-pose distance: the better of the
        SPEC radius bound and the (capped) local radius bound."""
        spec = base - maxabs_t - sum(R * max(abs(lo), abs(hi)) * DEG for R, (lo, hi) in zip(self.R_spec, abox)) - P - T
        if not self.local:
            return spec
        return max(spec, self.capped(base - maxabs_t - self.adisp(abox) - P - T, P, T))

    def trsf(self, side, angles):
        """The rigid transform of side "m" or "o" at these angles (rotations in file order), or None."""
        tr = None
        for (t, sd), th in zip(self.rots, angles):
            if sd in (side, "both") and th != 0.0:
                r = t.rot_trsf(th)
                tr = r if tr is None else r.Multiplied(tr)
        return tr

    def adisp(self, abox):
        """Largest displacement of a point (relative to the drawn pose) for angles in abox."""
        return sum(R * max(abs(lo), abs(hi)) * DEG for R, (lo, hi) in zip(self.R, abox))

    def radii(self):
        return {t.id: _r6(R) for (t, _), R in zip(self.rots, self.R_spec)}

    def radii_used(self):
        return {t.id: _r6(R) for (t, _), R in zip(self.rots, self.R)}

    def angle_ranges(self):
        return {t.id: [t.alo, t.ahi] for t, _ in self.rots}

    def scenario(self, tols, delta, profile_on=True, angles=None):
        """Per-tolerance values that realize the relative translation `delta` (each inside its own
        range): along each axis the tolerances share the offset in proportion to their ranges.
        Rotations take their own angle (`angles`, aligned with rots); others are at nominal."""
        vals = {}
        lam = []
        for k in range(3):
            w = self.hi[k] - self.lo[k]
            lam.append(_clamp((delta[k] - self.lo[k]) / w, 0.0, 1.0) if w > 1e-15 else 0.0)
        contrib = {t.id: s for t, s in self.contribs}
        prof = {t.id: n for t, n in self.profiles}
        for t in tols:
            if t.kind == "placement":
                if t.id in contrib:
                    s = contrib[t.id]
                    v = {}
                    for k in range(3):
                        clo, chi = (t.lo[k], t.hi[k]) if s > 0 else (-t.hi[k], -t.lo[k])
                        c = clo + lam[k] * (chi - clo)
                        v[f"{AXES[k].lower()}_mm"] = round(_clamp(c * s, t.lo[k], t.hi[k]), 6) + 0.0
                    vals[t.id] = v
                else:
                    vals[t.id] = {kk: round(vv, 6) + 0.0 for kk, vv in t.nominal_value().items()}
            elif t.kind == "profile":
                vals[t.id] = {"offset_mm": round(t.t, 6) if (profile_on and t.id in prof) else 0.0}
            elif t.kind == "rotation":
                th = t.nominal_value()["angle_deg"]
                if angles:
                    for (rt, _), a in zip(self.rots, angles):
                        if rt is t:
                            th = _clamp(a, t.alo, t.ahi)
                vals[t.id] = {"angle_deg": round(th, 6) + 0.0}
        return vals


# =============================================================================================
# realized scenarios
# =============================================================================================

@dataclass
class _Real:
    margin: float
    d: float
    delta: tuple                 # relative translation of the mover (inside D)
    s: float | None              # stroke position (travel), inside [start, end]; None for static
    p_m: tuple | None
    p_o: tuple | None
    overlap: float | None = None
    kind: str = "checked"
    P: float = 0.0
    witness: bool = False
    angles: tuple = ()           # rotation angles (degrees), aligned with the pair's _Rel.rots


@dataclass
class _Item:
    key: str
    kind: str                    # pair | mating_pair | stop_pair | hole
    label: str = ""
    m: object = None
    o: object = None
    status: str = "PASS"
    code: str | None = None
    message: str = ""
    worst: _Real | None = None
    proved: float | None = None
    complete: bool = True
    method: str = ""
    unresolved: list = field(default_factory=list)
    tol_ids: list = field(default_factory=list)
    rel: object = None
    scenario: dict | None = None
    where: dict | None = None
    correction: str | None = None
    naive_one: float | None = None
    naive_corners: float | None = None
    listed: bool = True          # a nominal item, or a pair that needed evaluation under tolerance
    zero_threshold: bool = False  # mating pairs are judged against 0
    extra: dict = field(default_factory=dict)


# =============================================================================================
# pose evaluation (static pairs, sharpening)
# =============================================================================================

class _PoseEval:
    """Exact distance of the mover translated by X to the obstacle, on the faces that can come within
    R for translations inside `region` (that subset equals the full distance below R and is never
    smaller), plus containment and the common volume at contact, as engine.PairSearch.evaluate."""

    def __init__(self, m_shape, o_shape, region, R, st, rel=None):
        """rel: the pair's _Rel when rotations apply; poses are then (X, angles), each side turned by
        its rotations first and the mover then translated by X. Face boxes are grown by each side's
        largest rotation displacement so the face subsets stay valid over the whole angle range."""
        self.m, self.o, self.R, self.st = m_shape, o_shape, R, st
        self.rel = rel if (rel is not None and rel.rots) else None
        gm = self.rel.growth["m"] if self.rel else 0.0
        go = self.rel.growth["o"] if self.rel else 0.0
        mb = limits(bbox(m_shape))
        lo, hi = region
        swept = [mb[i] + lo[i] - R - gm for i in range(3)] + [mb[i + 3] + hi[i] + R + gm for i in range(3)]
        ob = limits(bbox(o_shape, R + go))
        self.o_near, no = self._faces(o_shape, lambda fb: _boxes_meet(
            [fb[i] - go for i in range(3)] + [fb[i + 3] + go for i in range(3)], swept))
        self.m_near, nm = self._faces(m_shape, lambda fb: _boxes_meet(
            [fb[i] + lo[i] - gm for i in range(3)] + [fb[i + 3] + hi[i] + gm for i in range(3)], ob))
        if no == 0 or nm == 0:
            self.m_near, self.o_near = m_shape, o_shape
        self.o_pt = _a_vertex(o_shape)
        self.evals = 0

    @staticmethod
    def _faces(shape, keep):
        comp = TopoDS_Compound()
        b = BRep_Builder()
        b.MakeCompound(comp)
        n = 0
        e = TopExp_Explorer(shape, TopAbs_FACE)
        while e.More():
            f = e.Current()
            if keep(limits(bbox(f))):
                b.Add(comp, f)
                n += 1
            e.Next()
        return comp, n

    def __call__(self, X, angles=()):
        self.evals += 1
        tm = to = None
        if self.rel is not None and angles:
            tm, to = self.rel.trsf("m", angles), self.rel.trsf("o", angles)
        o_near, o_full = _transform(self.o_near, to), _transform(self.o, to)
        r = _distance(_move(_transform(self.m_near, tm), X), o_near)
        if r is None:
            raise EvaluationError("distance query failed")
        d, p1, p2 = r
        full = _move(_transform(self.m, tm), X)
        o_pt = self.o_pt if to is None else _a_vertex(o_full)
        overlap, contained = None, False
        if d > self.st.contact_tol:
            if _inside(_a_vertex(full), o_full) or _inside(o_pt, full):
                d, contained = 0.0, True
        else:
            d = 0.0
        if d == 0.0:
            overlap = _common_volume(full, o_full)
        return d, p1, p2, overlap, contained


def _boxes_meet(a, b):
    return all(a[i] <= b[i + 3] and b[i] <= a[i + 3] for i in range(3))


# =============================================================================================
# nominal bounds of a motion pair
# =============================================================================================

class _NominalBound:
    """The nominal run's proven lower bound as a function of the stroke position s."""

    def __init__(self, p, st, S0, S1):
        self.S0, self.S1 = S0, S1
        self.valid, self.const = True, None
        self.intervals = []          # (sa, sb, lb)
        self.dmin = math.inf         # lowest evaluated distance (an upper bound on the true minimum)
        self.samples = []
        if p.pruned_bound is not None and not p.samples:
            self.const = max(0.0, p.pruned_bound - PRUNED_ROUND_EPS)
            self.bound = self.const
            return
        smp = sorted(p.samples, key=lambda x: x.s)
        bad = any(r.get("code") == "evaluation_failure" for r in p.reasons)
        if bad or not smp or smp[0].s > S0 + 1e-9 or smp[-1].s < S1 - 1e-9:
            self.valid, self.bound = False, None
            self.samples = smp
            return
        R = max(p.requirement, 0.0) + st.band + st.margin
        self.samples = smp
        pts = []
        for a, b in zip(smp, smp[1:]):
            if b.s - a.s <= 0:
                continue
            lb = max(0.0, (min(a.d, R) + min(b.d, R) - (b.s - a.s)) / 2.0)
            self.intervals.append((a.s, b.s, lb))
        for x in smp:
            pts.append(min(x.d, R))
            self.dmin = min(self.dmin, x.d)
        self.bound = max(0.0, min([lb for _, _, lb in self.intervals] + pts))
        if not self.intervals:          # a zero-length stroke: one pose
            self.intervals = [(S0, S1, min(pts))]

    def hot(self, thr):
        """Stroke stretches where the nominal bound is below thr (merged), and the lowest bound
        outside them (inf if none)."""
        if not self.valid:
            return [[self.S0, self.S1]], math.inf
        if self.const is not None:
            return ([[self.S0, self.S1]], math.inf) if self.const < thr else ([], self.const)
        hot, cold = [], math.inf
        for a, b, lb in self.intervals:
            if lb < thr:
                hot.append((a, b))
            else:
                cold = min(cold, lb)
        return _merge(hot), cold


# =============================================================================================
# requirement analysis: motion (insertion, usb_mating) and static clearance
# =============================================================================================

class _Motion:
    def __init__(self, ctx, static):
        self.ctx = ctx
        self.static = static
        self.band = float(ctx.band)
        self.budget = ctx.budget
        self.t0 = time.time()
        self.deadline = self.t0 + float(ctx.budget.max_seconds_per_requirement)
        self.timed_out = False
        self.tols = [_Tol(t) for t in ctx.tolerances]
        self.items = []
        self.reasons = []
        self.records = []            # one per scenario evaluation: (margin, record dict)
        self.n_scen = 0
        self.methods = set()
        self.st = ctx.settings
        self.cell_st = None
        if not static:
            st = ctx.settings
            self.cell_st = dataclasses.replace(st, accuracy_budget=min(st.accuracy_budget, 8), uniform_step=None)
            rule = ctx.rule
            n = _norm(rule.direction)
            self.u = tuple(c / n for c in rule.direction)
            self.S0 = float(rule.start)
            self.S1 = float(rule.start + rule.travel)
        self.has_rot = any(t.kind == "rotation" for t in self.tols)
        self.not_evaluated = None    # set when the requirement is not evaluated within tolerance at all
        self.assumptions = [
            "worst-case stack: every tolerance takes any value in its range, independently of the others "
            "(no statistical stacking)",
            ("placement is a rigid translation of every solid of the listed parts; rotation tolerances are rigid "
             "rotations about their datum axes (below)" if self.has_rot else
             "placement is a rigid translation of every solid of the listed parts; rotation is not modelled"),
            "profile is a uniform surface profile all around; the worst realization for clearance is the uniform "
            "outward offset, which reduces every distance by exactly the sum of the two profiles (Minkowski sum "
            "with balls), so profiles are evaluated exactly, not sampled",
            "tolerances on parts that move together cancel for that pair",
            "distance is 1-Lipschitz in translation: a cell of offsets with half-diagonal r is proven when its "
            "centre is proven clear by the requirement plus r",
        ]
        if self.has_rot:
            self.assumptions += [
                "rotation is a rigid rotation of every solid of the listed parts about the datum line (fixed in the "
                "nominal frame, right-hand rule), by any angle in its range; rotations are applied first, in file "
                "order, then placement translations; a mover rotates in its drawn pose and is then translated along "
                "the stroke",
                "a rotation by d radians moves every point of a side by at most R*|d|, with R (angular_radius_mm) the "
                "largest distance from the datum axis to a corner of that side's bounding box (a later rotation of "
                "the same side also covers the sweep of the earlier ones): a cell with translation half-diagonal r_t "
                "and angular half-widths w_i is proven when its centre pose is proven clear by the requirement plus "
                "r_t + sum R_i*w_i",
                "under rotation the worst angle can lie strictly inside the range: corners are checked scenarios, the "
                "cells cover the whole angle range",
            ]

    # ---- time -----------------------------------------------------------------------------
    def out_of_time(self):
        if time.time() > self.deadline:
            self.timed_out = True
        return self.timed_out

    # ---- entry ----------------------------------------------------------------------------
    def run(self):
        ctx = self.ctx
        if self.static:
            for p in ctx.nominal_pairs:
                self._static_pair(p)
        else:
            if ctx.kind == "usb_mating" and self._usb_rotated():
                return self._block()
            if ctx.kind == "usb_mating":
                self._usb_setup()
            for m, o, p in self._pairs():
                if p.allowed_contact == "usb_mating":
                    self._mating_pair(m, o, p)
                elif p.allowed_contact == "end_of_travel":
                    self._stop_pair(m, o, p)
                else:
                    self._motion_pair(m, o, p)
            if ctx.kind == "usb_mating":
                self._approach_check()
            self._run_level_reasons()
        if not ctx.nominal_pairs and not self.reasons:
            self.reasons.append({"code": "tolerance_unproven", "status": "INCONCLUSIVE", "item": None,
                                 "message": "the nominal run evaluated no pair, so nothing is proven within tolerance"})
        return self._block()

    def _run_level_reasons(self):
        """Run-level nominal reasons (seat not reached, an ambiguous stop, ...) are not about one pair
        and no tolerance can settle them: the tolerance verdict is at best INCONCLUSIVE."""
        res = self.ctx.nominal_result or {}
        seen = set()
        for r in res.get("reasons", []) or []:
            if not isinstance(r, dict) or r.get("moving") or r.get("obstacle"):
                continue
            code = r.get("code")
            if r.get("status") not in ("INCONCLUSIVE", "FAIL") or code in seen:
                continue
            if code == "approach_starts_inside":
                # the nominal run stopped before any pair: no tolerance verdict can be better
                if not any(x["code"] == "approach_starts_inside" for x in self.reasons):
                    self.reasons.append({"code": "approach_starts_inside", "status": "INCONCLUSIVE", "item": None,
                                         "message": "the nominal approach already starts inside an obstacle's box: "
                                                    + r.get("message", "")})
                seen.add(code)
                continue
            seen.add(code)
            self.reasons.append({"code": "tolerance_unproven", "status": "INCONCLUSIVE", "item": None,
                                 "nominal_reason": code,
                                 "message": f"the nominal run is not decided as a whole ({code}: {r.get('message', '')}); "
                                            "no tolerance analysis can settle it"})

    def _pairs(self):
        ctx = self.ctx
        combos = [(m, o) for m in ctx.movers for o in ctx.obstacles]
        pairs = list(ctx.nominal_pairs)
        if len(combos) == len(pairs) and all(m.path == p.moving and o.path == p.obstacle
                                              for (m, o), p in zip(combos, pairs)):
            return [(m, o, p) for (m, o), p in zip(combos, pairs)]
        left = list(combos)
        out = []
        for p in pairs:
            hit = next((c for c in left if c[0].path == p.moving and c[1].path == p.obstacle), None)
            if hit is None:
                continue
            left.remove(hit)
            out.append((hit[0], hit[1], p))
        return out

    # ---- USB specifics --------------------------------------------------------------------
    def _usb_rotated(self):
        """phase4/SPEC.md 2.3: a rotation that moves the plug or the receptacle leaves the mating
        geometry unresolved. The requirement's tolerance verdict is INCONCLUSIVE and no pair of it is
        evaluated, so no FAIL is reported from it."""
        ctx = self.ctx
        guided = {id(x) for x in ctx.movers} | {id(x) for x in ctx.receptacle}
        rots = [t for t in self.tols if t.kind == "rotation" and t.ids & guided]
        if not rots:
            return False
        self.reasons.append({
            "code": "tolerance_unsupported", "status": "INCONCLUSIVE", "item": None,
            "tolerances": [t.id for t in rots],
            "message": f"rotation tolerance(s) {', '.join(t.id for t in rots)} turn the USB plug or its receptacle: "
                       "unresolved mating geometry (the rotated mating pair is no longer prismatic along the insertion "
                       "axis, and a plug guided by a rotated receptacle would follow a different path); no pair of "
                       "this requirement is evaluated within tolerance, so no failure is reported from it"})
        self.assumptions.append("a rotation of the USB plug or receptacle is not modelled (unresolved mating geometry)")
        self.not_evaluated = "nothing: a rotation of the USB plug or receptacle is not modelled"
        return True

    def _usb_setup(self):
        ctx = self.ctx
        plug = {id(x) for x in ctx.movers}
        rec = {id(x) for x in ctx.receptacle}
        follows = False
        for t in self.tols:
            if t.kind != "placement":
                continue
            if t.ids & rec:
                if not plug <= t.ids:
                    t.ids |= plug
                follows = True
            elif t.ids & plug:
                self.reasons.append({
                    "code": "tolerance_unsupported", "status": "INCONCLUSIVE", "item": None, "tolerance": t.id,
                    "message": f"tolerance {t.id} moves the plug but not its receptacle "
                               "(tolerance_plug_without_receptacle: a USB plug is guided by its receptacle)"})
        self.assumptions.append(
            "the plug follows the receptacle: every placement tolerance that moves the receptacle also moves the "
            "plug; plug-to-receptacle play is not modelled" if follows else
            "the plug follows the receptacle (no applied placement moves the receptacle); plug-to-receptacle play "
            "is not modelled")
        self.assumptions.append("the seat is the datum: profile tolerances never move the plug's seating face or the "
                                "receptacle's seat face")

    def _approach_check(self):
        """SPEC 4.3: the approach must still start outside every obstacle's box, the boxes grown by
        the placement range (and, conservatively, by the profiles)."""
        ctx = self.ctx
        u, S0 = self.u, self.S0
        from .mating import opt_limits
        inside = []
        for o in ctx.obstacles:
            ob = self._rot_swept_box(o, opt_limits(o.shape))
            for m in ctx.movers:
                rel = _Rel(self.tols, [id(m)], [id(o)])
                mb = opt_limits(m.shape)
                g = rel.P
                box = [mb[i] + u[i] * S0 + rel.lo[i] - g for i in range(3)] + \
                      [mb[i + 3] + u[i] * S0 + rel.hi[i] + g for i in range(3)]
                if all(min(box[i + 3], ob[i + 3]) - max(box[i], ob[i]) > 1e-6 for i in range(3)):
                    inside.append(o.path)
                    break
        if inside:
            names = ", ".join(_leafname(p) for p in inside[:6]) + (" ..." if len(inside) > 6 else "")
            self.reasons.append({
                "code": "approach_starts_inside", "status": "INCONCLUSIVE", "item": None, "parts": inside,
                "message": f"within the placement range the plug's box at the start of the approach overlaps the box "
                           f"of {names}" + (" (grown by the rotation sweep)" if self.has_rot else "")
                           + "; motion before the start is not checked, so start the approach further out"})

    def _rot_swept_box(self, o, lim):
        """phase4/SPEC.md 2.3: an obstacle's box grown by the sweep of every rotation that turns it, in
        file order: the box of the 8 corners rotated to both range ends and to every multiple of 90
        degrees inside the range, plus R*max|theta| on every side (R: largest corner distance from the
        axis)."""
        for t in self.tols:
            if t.kind != "rotation" or id(o) not in t.ids:
                continue
            angles = {t.alo, t.ahi} | {90.0 * k for k in range(math.ceil(t.alo / 90.0), math.floor(t.ahi / 90.0) + 1)}
            corners = _box_corners(lim)
            R = max(_axis_dist(p, t.c, t.a) for p in corners)
            pts = [_rotate_point(p, t.c, t.a, th) for p in corners for th in sorted(angles)]
            g = R * t.amax
            lim = tuple(min(p[i] for p in pts) - g for i in range(3)) + tuple(max(p[i] for p in pts) + g
                                                                            for i in range(3))
        return lim

    # ---- ordinary motion pair -------------------------------------------------------------
    def _motion_pair(self, m, o, p):
        band, st = self.band, self.st
        T = float(p.requirement)
        rel = _Rel(self.tols, [id(m)], [id(o)])
        it = _Item(key=pair_key(m, o), kind="pair", label=f"{_leafname(m.path)} / {_leafname(o.path)}", m=m, o=o,
                   rel=rel, tol_ids=rel.tol_ids(), listed=p.pruned_bound is None)
        self.items.append(it)
        nb = _NominalBound(p, st, self.S0, self.S1)
        P = rel.P
        if not rel.contribs and not rel.profiles and not rel.rots:
            self._unchanged_pair(it, p, T, nb)
            return
        both = [t.id for t, s in rel.rots if s == "both"]
        if both or rel.rot_partial:
            it.status, it.code, it.complete, it.method = "INCONCLUSIVE", "tolerance_unsupported", False, ""
            it.listed = True
            it.message = (f"rotation tolerance(s) {', '.join(both or [t.id for t in rel.rot_partial])} turn "
                          + ("both the mover and the obstacle: the parts rotate relative to the fixed motion "
                             "direction, which is not modelled" if both else
                             "only some solids of one side of this pair, which is not modelled"))
            return
        try:
            rel.setup_rot(m.shape, o.shape, T + P + band + st.margin, stroke=(self.S0, self.S1, self.u))
        except Exception as e:  # noqa: BLE001 - a failed bounding box leaves the pair unproven, never PASS
            it.status, it.code, it.complete, it.listed = "INCONCLUSIVE", "tolerance_unproven", False, True
            it.message = f"the angular radius could not be computed ({type(e).__name__}: {e})"
            return
        # realized: the nominal run itself, when the nominal placement is inside D (profiles at +t)
        if rel.contains_zero() and p.samples:
            run = _RunRec(shift=(0.0, 0.0, 0.0), a=0.0, b=0.0, samples=list(p.samples), kind="nominal", lateral=None)
            self._absorb(it, run, T, P, record=True, label="nominal placement, profiles at their outer limit")
        # 1. prune with the nominal bound. A pair that is a nominal item still gets its checked
        #    scenarios (nominal and corners, SPEC 4.3 "always evaluated") and the informational sweeps;
        #    the proof is the nominal bound (lead fix 1 after demo run 1: the worst *checked* margin
        #    was reported without its corners)
        pb = rel.nominal_bound(nb.bound, _maxabs(rel.box), rel.abox, P, T) if nb.bound is not None else None
        if pb is not None and pb >= band:
            it.proved = pb
            it.method = "nominal_bound"
            self.methods.add("nominal_bound")
            if p.pruned_bound is None and not self.out_of_time():
                _PairRun(self, it, m, o, T, rel, nb).checked_only()
                it.proved, it.method = pb, "nominal_bound"
            self._finish_item(it, T)
            return
        it.listed = True
        pr = _PairRun(self, it, m, o, T, rel, nb)
        pr.run()
        self._finish_item(it, T)

    def _unchanged_pair(self, it, p, T, nb):
        """No applied tolerance changes this pair: the nominal result stands (it holds in every
        scenario)."""
        it.method = "nominal_bound"
        self.methods.add("nominal_bound")
        it.extra["unchanged"] = True
        if p.samples:
            run = _RunRec(shift=(0.0, 0.0, 0.0), a=0.0, b=0.0, samples=list(p.samples), kind="nominal", lateral=None)
            self._absorb(it, run, T, 0.0, record=False)
        if nb.bound is not None:
            it.proved = nb.bound - T
        else:
            it.complete = False
        if p.status == "FAIL":
            it.status, it.code = "FAIL", "fails_within_tolerance"
            it.message = "fails at nominal, and no applied tolerance changes this pair"
            if it.worst is None or not it.worst.witness:
                it.status, it.code = "INCONCLUSIVE", "tolerance_unproven"
        elif p.status == "PASS":
            it.status = "PASS"
        else:
            it.status = "INCONCLUSIVE"
            near = it.worst is not None and abs(it.worst.margin) <= self.band
            it.code = "tolerance_near_threshold" if near else "tolerance_unproven"
            it.message = "not decided at nominal (" + ", ".join(sorted({r.get("code", "") for r in p.reasons})) + \
                         "), and no applied tolerance changes this pair"
        it.scenario = self._nominal_scenario()
        if it.worst is not None:
            it.where = self._where(it.worst)

    # ---- declared stop pair ---------------------------------------------------------------
    def _stop_pair(self, m, o, p):
        rel = _Rel(self.tols, [id(m)], [id(o)])
        it = _Item(key=pair_key(m, o), kind="stop_pair", label=f"{_leafname(m.path)} / {_leafname(o.path)}",
                   m=m, o=o, rel=rel, tol_ids=rel.tol_ids(), method="nominal_bound")
        self.items.append(it)
        if not rel.zero or rel.P > 0 or rel.partial or rel.rots or rel.rot_partial:
            it.status, it.code, it.complete = "INCONCLUSIVE", "tolerance_unsupported", False
            it.message = (f"tolerance(s) {', '.join(it.tol_ids or [t.id for t in rel.partial + rel.rot_partial])} "
                          "change the relative "
                          + ("placement, orientation or profile" if (rel.rots or rel.rot_partial) else
                             "placement or profile")
                          + f" of the mover and its declared stop {_leafname(o.path)}: a moved stop "
                          "changes where the stroke ends, which is not modelled")
            return
        it.extra["unchanged"] = True
        it.status = p.status
        if p.status == "FAIL":
            it.code = "fails_within_tolerance"
            it.message = "the declared stop fails at nominal, and no applied tolerance changes this pair"
        elif p.status == "INCONCLUSIVE":
            it.code = "tolerance_unproven"
            it.message = "the declared stop is not certified at nominal, and no applied tolerance changes this pair"
        it.scenario = self._nominal_scenario()

    # ---- USB mating pair ------------------------------------------------------------------
    def _mating_pair(self, m, o, p):
        band = self.band
        rel = _Rel(self.tols, [id(m)], [id(o)])
        mt = p.mating or {}
        cert = mt.get("certificate")
        it = _Item(key=pair_key(m, o), kind="mating_pair", label=f"{_leafname(m.path)} / {_leafname(o.path)}",
                   m=m, o=o, rel=rel, tol_ids=rel.tol_ids(), zero_threshold=True, method="exact_minkowski")
        it.extra["certificate"] = cert
        self.items.append(it)
        P = rel.P
        seat = next((x for x in p.samples if abs(x.s - self.S1) < 1e-9), None)
        if not rel.zero or rel.partial:
            it.status, it.code, it.complete = "INCONCLUSIVE", "tolerance_unsupported", False
            it.message = (f"tolerance(s) {', '.join(t.id for t, _ in rel.contribs) or ', '.join(t.id for t in rel.partial)} "
                          "move the plug relative to its receptacle: plug-to-receptacle play is not modelled")
            return
        if p.status == "FAIL":
            # placement never changes a mating pair and every profile range contains 0: the nominal
            # failure is realized in every scenario
            it.status, it.code = "FAIL", "fails_within_tolerance"
            dim = getattr(p, "dimension", None) or {}
            ov = dim.get("overlap_mm")
            fis = mt.get("first_interference_stroke_mm")
            it.worst = _Real(margin=-float(ov) if ov is not None else 0.0, d=0.0, delta=(0.0, 0.0, 0.0),
                             s=None if fis is None else self.S0 + fis,
                             p_m=None, p_o=tuple(dim["xyz_mm"]) if dim.get("xyz_mm") else None, kind="nominal",
                             witness=True)
            it.message = "the mating pair interferes at nominal; placement never changes a mating pair"
            it.scenario = self._nominal_scenario()
            it.correction = dim.get("text")
            it.where = self._where(it.worst)
            self._record(it, it.worst, "nominal (the plug follows its receptacle)")
            return
        if P <= 0:
            it.extra["unchanged"] = True
            it.scenario = self._nominal_scenario()
            if cert == "separated":
                v = mt.get("seat_distance_mm")
                it.proved = v if p.status == "PASS" else None
                if v is not None:
                    it.worst = self._seat_real(seat, v, 0.0)
            elif cert == "sections":
                v = mt.get("lateral_fit_mm")
                it.proved = v if p.status == "PASS" else None
                if v is not None:
                    it.worst = _Real(margin=v, d=v, delta=(0.0, 0.0, 0.0), s=None, p_m=None, p_o=None, kind="nominal")
            if p.status == "PASS" and it.proved is not None:
                it.status = "PASS"
            else:
                it.status, it.code, it.complete = "INCONCLUSIVE", "tolerance_unproven", it.proved is not None
                it.message = ("the mating pair is not certified at nominal ("
                              + ", ".join(sorted({r.get("code", "") for r in p.reasons})) + "); placement never changes "
                              "a mating pair")
            if it.worst is not None:
                it.where = self._where(it.worst)
            return
        # a profile applies to this mating pair
        if cert != "separated":
            it.status, it.code, it.complete = "INCONCLUSIVE", "tolerance_unsupported", False
            it.message = (f"profile tolerance(s) {', '.join(t.id for t, _ in rel.profiles)} on a mating pair with "
                          + ("the sections certificate (the shell inside the cavity)" if cert == "sections"
                             else "no certificate")
                          + ": the connector's own fit; sliding contact under size variation is not modelled")
            return
        v = mt.get("seat_distance_mm")
        if v is None:
            it.status, it.code, it.complete = "INCONCLUSIVE", "tolerance_unproven", False
            it.message = "no seat distance was measured for this separated mating pair"
            return
        if v <= self.st.contact_tol:
            # Conservative reading (lanes/tolerance/PROPOSALS.md P1): the pair touches at the seat, so its
            # closest faces are the seating faces, which SPEC 4.3 makes the datum (never moved by a
            # profile); seat_distance - P would then be a false FAIL, and a PASS is not proven either.
            it.status, it.code, it.complete = "INCONCLUSIVE", "tolerance_unsupported", False
            it.message = (f"the pair touches at the seat (the datum) and profile tolerance(s) "
                          f"{', '.join(t.id for t, _ in rel.profiles)} apply to it: the seat faces do not move with a "
                          "profile, the pair's other faces would, which is not modelled")
            return
        margin = v - P
        it.method = "exact_minkowski"
        self.methods.add("exact_minkowski")
        it.proved = margin
        it.worst = self._seat_real(seat, v, P)
        it.worst.margin = margin
        it.worst.witness = margin < -band
        it.scenario = rel.scenario(self.tols, (0.0, 0.0, 0.0))
        it.where = self._where(it.worst)
        self._record(it, it.worst, "seated pose, profiles at their outer limit", scenario=it.scenario)
        it.naive_corners = margin
        it.naive_one = min(v - n * t.t for t, n in rel.profiles)
        if margin < -band:
            it.status, it.code = "FAIL", "fails_within_tolerance"
            it.message = (f"at the seat the pair is {v:.4f} mm apart and the profiles take {P:.4f} mm: the offset "
                          f"surfaces overlap by {-margin:.4f} mm")
            it.correction = self._correction(it, it.worst, margin)
        elif margin >= 0:
            it.status = "PASS"
        else:
            it.status, it.code = "INCONCLUSIVE", "tolerance_near_threshold"
            it.message = f"seat distance minus profiles is {margin:.4f} mm, inside the band below 0"

    def _seat_real(self, seat, v, P):
        return _Real(margin=v - P, d=v, delta=(0.0, 0.0, 0.0), s=self.S1,
                     p_m=seat.p_moving if seat else None, p_o=seat.p_obstacle if seat else None,
                     kind="nominal", P=P)

    # ---- static pair ----------------------------------------------------------------------
    def _static_pair(self, p):
        band, st = self.band, self.st
        a, b = p.a, p.b
        T = float(p.requirement)
        rel = _Rel(self.tols, [id(a)], [id(b)], static=True)
        it = _Item(key=pair_key(a, b), kind="pair", label=f"{_leafname(a.path)} / {_leafname(b.path)}", m=a, o=b,
                   rel=rel, tol_ids=rel.tol_ids(), listed=p.pruned_bound is None)
        self.items.append(it)
        P = rel.P
        if rel.rot_partial:
            it.status, it.code, it.complete, it.listed = "INCONCLUSIVE", "tolerance_unsupported", False, True
            it.message = (f"rotation tolerance(s) {', '.join(t.id for t in rel.rot_partial)} turn only some solids of "
                          "one side of this pair, which is not modelled")
            return
        if rel.rots:
            try:
                rel.setup_rot(a.shape, b.shape, T + P + band + st.margin)
            except Exception as e:  # noqa: BLE001 - a failed bounding box leaves the pair unproven, never PASS
                it.status, it.code, it.complete, it.listed = "INCONCLUSIVE", "tolerance_unproven", False, True
                it.message = f"the angular radius could not be computed ({type(e).__name__}: {e})"
                return
        nominal = None
        if p.distance is not None:
            nominal = p.distance
        bad = any(r.get("code") == "evaluation_failure" for r in p.reasons) or (
            p.distance is None and p.pruned_bound is None)
        nbound = (p.distance if p.distance is not None else
                  (max(0.0, p.pruned_bound - BOUND_EPS) if p.pruned_bound is not None else None))
        if p.distance is not None and rel.contains_zero():
            r = _Real(margin=p.distance - P - T, d=p.distance, delta=(0.0, 0.0, 0.0), s=None, p_m=p.p_a, p_o=p.p_b,
                      overlap=p.overlap_mm3, kind="nominal", P=P, angles=rel.angles0())
            r.witness = r.margin < -band or (p.overlap_mm3 or 0.0) > st.overlap_vol_tol or p.contained
            self._take(it, r)
            self._record(it, r, "nominal placement, profiles at their outer limit",
                         scenario=rel.scenario(self.tols, (0.0, 0.0, 0.0), angles=r.angles))
        if not rel.contribs and not rel.profiles and not rel.rots:
            it.extra["unchanged"] = True
            it.method = "nominal_bound"
            self.methods.add("nominal_bound")
            it.proved = None if nbound is None or bad else nbound - T
            it.complete = it.proved is not None
            it.status = p.status if not bad else "INCONCLUSIVE"
            if it.status == "FAIL":
                it.code = "fails_within_tolerance"
            elif it.status == "INCONCLUSIVE":
                near = it.worst is not None and abs(it.worst.margin) <= band
                it.code = "tolerance_near_threshold" if near else "tolerance_unproven"
                it.message = "not decided at nominal, and no applied tolerance changes this pair"
            it.scenario = self._nominal_scenario()
            if it.worst is not None:
                it.where = self._where(it.worst)
            if it.status == "FAIL" and it.worst is not None:
                it.correction = self._correction(it, it.worst, it.worst.margin)
            return
        pb = None if bad else rel.nominal_bound(nbound, _maxabs(rel.box), rel.abox, P, T)
        if pb is not None and pb >= band:
            it.proved = pb
            it.method = "nominal_bound"
            self.methods.add("nominal_bound")
            if p.pruned_bound is None and not self.out_of_time():     # lead fix 1: checked scenarios too
                _StaticRun(self, it, a, b, T, rel, nominal).checked_only()
                it.proved, it.method = pb, "nominal_bound"
            self._finish_item(it, T)
            return
        it.listed = True
        sr = _StaticRun(self, it, a, b, T, rel, nominal)
        sr.run()
        self._finish_item(it, T)

    # ---- realized scenarios ---------------------------------------------------------------
    def _take(self, it, r):
        if it.worst is None or r.margin < it.worst.margin or (r.witness and not it.worst.witness
                                                               and r.margin <= it.worst.margin + 1e-12):
            it.worst = r

    def _realize(self, run, x, T, P):
        """The realized scenario of one evaluated pose of a run, or None if it is not inside the range."""
        t = x.s
        if run.fold_k is None:
            lam = 0.0
            if not (self.S0 - 1e-9 <= t <= self.S1 + 1e-9):
                return None
        else:
            lo, hi = max(run.a, t - self.S1), min(run.b, t - self.S0)
            if lo > hi + 1e-9:
                return None
            lam = _clamp(0.0, lo, min(hi, run.b)) if lo <= hi else lo
        delta = list(run.shift)
        if run.fold_k is not None:
            delta[run.fold_k] += self.u[run.fold_k] * lam
        s = _clamp(t - lam, self.S0, self.S1)
        r = _Real(margin=x.d - P - T, d=x.d, delta=tuple(delta), s=s, p_m=x.p_moving, p_o=x.p_obstacle,
                  overlap=x.overlap, kind=run.kind, P=P, angles=tuple(run.angles))
        r.witness = r.margin < -self.band or (x.overlap is not None and x.overlap > self.st.overlap_vol_tol)
        return r

    def _absorb(self, it, run, T, P, record=True, label=None):
        """Take every evaluated pose of a run as a realized scenario; returns (lowest, witness?)."""
        best, wit = None, False
        for x in run.samples:
            r = self._realize(run, x, T, P)
            if r is None:
                continue
            if r.witness:
                wit = True
            if best is None or r.margin < best.margin or (r.witness and not best.witness):
                best = r
        if best is not None:
            self._take(it, best)
            if record:
                self._record(it, best, label or run.kind)
        return best, wit

    def _record(self, it, r, label, scenario=None):
        self.n_scen += 1
        sc = scenario if scenario is not None else (it.rel.scenario(self.tols, r.delta, angles=r.angles)
                                                    if it.rel else {})
        rec = {"item": it.key, "kind": label, "scenario": sc, "margin_mm": _r6(r.margin),
               "status": "FAIL" if r.witness else _status_of_margin(r.margin, self.band, it.zero_threshold),
               "at_stroke_mm": None if r.s is None or self.static else _r6(r.s - self.S0),
               "relative_offset_mm": [round(c, 6) + 0.0 for c in r.delta]}
        if it.rel is not None and it.rel.rots:
            rec["angle_deg"] = {t.id: round(a, 6) + 0.0
                                for (t, _), a in zip(it.rel.rots, r.angles or it.rel.angles0())}
        self.records.append((r.margin, rec))

    def _nominal_scenario(self):
        return {t.id: {k: round(v, 6) + 0.0 for k, v in t.nominal_value().items()} for t in self.tols
                if t.kind in ("placement", "profile", "rotation")}

    def _where(self, r):
        if r is None:
            return None
        if self.static:
            if r.p_o is not None and r.p_m is not None:
                n = [a - b for a, b in zip(r.p_m, r.p_o)]
                plane = _plane_text(n, r.p_o) if _norm(n) > 1e-9 else None
            else:
                plane = None
            return {"xyz_mm": _xyz(r.p_o), "mover_xyz_mm": _xyz(r.p_m), "plane": plane, "at_stroke_mm": None,
                    "frame": "xyz_mm on the obstacle in its nominal CAD position; mover_xyz_mm on the moved part"}
        return {"xyz_mm": _xyz(r.p_o), "mover_xyz_mm": _xyz(r.p_m), "plane": _plane_text(self.u, r.p_o),
                "at_stroke_mm": None if r.s is None else _r6(r.s - self.S0),
                "frame": "xyz_mm on the obstacle in its nominal CAD position; mover_xyz_mm on the mover at the "
                         "worst stroke position and relative offset"}

    def _correction(self, it, worst, margin):
        """SPEC 4.6; for rotations phase4/SPEC.md 2.4 (an angle range the witness lies outside of)."""
        if margin is None or margin >= 0:
            return None
        A = math.ceil(-margin * 1000 - 1e-9) / 1000
        rot_ids = {t.id for t, _ in it.rel.rots} if (it.rel is not None and it.rel.rots) else set()
        if not rot_ids:
            ids = ", ".join(it.tol_ids) or "the applied tolerances"
            return self._correction_text(it, worst, A, f"tighten {ids} by {A:.3f} mm in total")
        lin = [i for i in it.tol_ids if i not in rot_ids]
        opts = [f"tighten {', '.join(lin)} by {A:.3f} mm in total"] if lin else []
        for (t, _), th in zip(it.rel.rots, worst.angles or it.rel.angles0()):
            lim = _floor_deg(th)
            if lim <= 0:
                continue
            at_end = min(abs(th - t.alo), abs(th - t.ahi)) <= 1e-6       # the witness sits on a range end
            if at_end:
                # lead, after review4's run-1 note: at a range end "|θ| < end" says nothing new
                opts.append(f"narrow {t.id} below its present end, {abs(th):.2f}° (the reported witness is at that "
                            "end; a narrower range is not proven sufficient: rerun the check with it)")
            else:
                opts.append(f"tighten {t.id} so that |θ| < {lim:.2f}° (the reported witness is at θ = {th:.3f}°; "
                            "this is not proven sufficient: a narrower range can still fail, so rerun the check)")
        if not opts:
            opts = [f"tighten {', '.join(it.tol_ids)}: the reported witness is at the nominal angle, so narrowing the "
                    "rotation range alone does not exclude it"]
        return self._correction_text(it, worst, A, ", or ".join(opts))

    def _correction_text(self, it, worst, A, tighten):
        name = _leafname(it.o.path) if it.o is not None else "obstacle"
        r = worst
        if r.p_m is None or r.p_o is None or _norm([a - b for a, b in zip(r.p_m, r.p_o)]) < 1e-9:
            r = it.extra.get("clear_worst") or r
        if r.p_m is not None and r.p_o is not None:
            v = [a - b for a, b in zip(r.p_m, r.p_o)]
            nv = _norm(v)
            if nv > 1e-9:
                away = [-c / nv for c in v]
                return (f"move the {name} surface near ({', '.join(f'{c:.2f}' for c in r.p_o)}) at least {A:.3f} mm "
                        f"toward {_dir_name(away)} (opens the gap at the worst case), or {tighten}")
        at = r.p_o or r.p_m
        loc = f" near ({', '.join(f'{c:.2f}' for c in at)})" if at else ""
        return (f"open the gap between {_leafname(it.m.path) if it.m else 'the mover'} and {name}{loc} by at least "
                f"{A:.3f} mm at the worst case, or {tighten}")

    # ---- item verdict ---------------------------------------------------------------------
    def _finish_item(self, it, T):
        band = self.band
        w = it.worst
        if w is not None and w.witness:
            it.status, it.code = "FAIL", "fails_within_tolerance"
            it.message = (f"realized within tolerance: margin {_r6(w.margin):.4f} mm"
                          + (f" at stroke {w.s - self.S0:.3f} mm" if (w.s is not None and not self.static) else "")
                          + (" (interference)" if w.overlap is not None and w.overlap > self.st.overlap_vol_tol else ""))
            it.correction = self._correction(it, w, w.margin)
            if it.proved is not None and it.proved >= band:
                # a realized violation where a bound claimed proof: the bound is wrong. FAIL stands
                # (the witness is a realized scenario); say so instead of hiding it (lead, after the
                # reviewer's audit of fix 1)
                it.extra["bound_contradicted"] = _r6(it.proved)
                it.message += (f"; this contradicts the proved bound {it.proved:.4f} mm (kernel disagreement): "
                               "trust the witness, not the bound")
                it.proved, it.complete = None, False
        elif it.complete and it.proved is not None and it.proved >= band and not it.unresolved:
            it.status = "PASS"
        else:
            it.status = "INCONCLUSIVE"
            near = w is not None and abs(w.margin) <= band
            it.code = "tolerance_near_threshold" if near else "tolerance_unproven"
            if not it.message:
                it.message = (f"not proven over the whole range: proven margin >= {it.proved:.4f} mm"
                              if it.proved is not None else "not proven over the whole range")
                if w is not None:
                    it.message += f", worst evaluated {_r6(w.margin):.4f} mm"
                if it.unresolved:
                    it.message += f"; {len(it.unresolved)} unresolved sub-range(s)"
                if self.timed_out:
                    it.message += " (time budget reached)"
        if w is not None:
            it.scenario = it.rel.scenario(self.tols, w.delta, angles=w.angles) if it.rel else None
            it.where = self._where(w)
        else:
            it.scenario = None

    # ---- output ---------------------------------------------------------------------------
    def _block(self):
        band = self.band
        items = self.items
        reasons = list(self.reasons)
        for it in items:
            if it.status != "PASS" and it.code:
                reasons.append({"code": it.code, "status": it.status, "item": it.key, "message": it.message,
                                **({"unresolved": it.unresolved[:8]} if it.unresolved else {})})
        verdict = "PASS"
        for it in items:
            verdict = max(verdict, it.status, key=ORDER.get)
        for r in self.reasons:
            verdict = max(verdict, r["status"], key=ORDER.get)
        reasons.sort(key=lambda r: -ORDER.get(r["status"], 0))
        # proved bound over the whole range
        complete = all(it.complete for it in items) and not any(
            r["code"] == "tolerance_unsupported" for r in self.reasons)
        proved_vals = [it.proved for it in items if it.proved is not None]
        # a bound for the requirement only if every item has one (an unsupported item has none)
        lb = min(proved_vals) if proved_vals and len(proved_vals) == len(items) else None
        unresolved = []
        for it in items:
            if not it.complete or it.status == "INCONCLUSIVE":
                unresolved.append({"item": it.key, "code": it.code, "sub_ranges": it.unresolved[:8]})
        # worst evaluated
        # worst over the items some tolerance affects; an item no tolerance changes keeps its nominal
        # margin, reported separately (lead, after the reviewer's run-2 notes)
        realized_all = [it for it in items if it.worst is not None]
        realized = [it for it in realized_all if it.tol_ids and not it.extra.get("unchanged")] or realized_all
        unaffected = [it for it in realized_all if it not in realized]
        we = None
        if realized:
            wi = min(realized, key=lambda it: (it.worst.margin, not it.worst.witness))
            w = wi.worst
            we = {"margin_mm": _r6(w.margin), "item": wi.key, "scenario": wi.scenario,
                  "at_stroke_mm": None if (w.s is None or self.static) else _r6(w.s - self.S0),
                  "where": wi.where, "kind": "evaluated", "correction": wi.correction,
                  "relative_offset_mm": [round(c, 6) + 0.0 for c in w.delta]}
            if wi.rel is not None and wi.rel.rots:
                we["angle_deg"] = {t.id: round(a, 6) + 0.0
                                   for (t, _), a in zip(wi.rel.rots, w.angles or wi.rel.angles0())}
            if unaffected:
                ui = min(unaffected, key=lambda it: it.worst.margin)
                if ui.worst.margin < w.margin:
                    we["lower_margin_not_affected_by_tolerances"] = {
                        "item": ui.key, "margin_mm": _r6(ui.worst.margin),
                        "note": "no applied tolerance changes this item; its nominal margin holds in every scenario"}
        nominal = [x.get("margin_mm") for x in (self.ctx.nominal_items or []) if x.get("margin_mm") is not None]
        nom = min(nominal) if nominal else None
        one = [it.naive_one for it in items if it.naive_one is not None]
        cor = [it.naive_corners for it in items if it.naive_corners is not None]
        methods = sorted(self.methods) or ["nominal_bound"]
        recs = sorted(self.records, key=lambda t: t[0])
        out_items = []
        for it in items:
            if not it.listed and it.status == "PASS":
                continue
            out_items.append({
                "key": it.key, "kind": it.kind, "label": it.label, "status": it.status,
                "worst_margin_mm": _r6(it.worst.margin) if it.worst else None,
                "proved_margin_mm": _r6(it.proved) if it.complete else None,
                "scenario": it.scenario, "where": it.where, "correction": it.correction,
                "method": it.method or None, "tolerances": it.tol_ids,
                "relative_range_mm": ({f"{AXES[k].lower()}_mm": [round(it.rel.lo[k], 6), round(it.rel.hi[k], 6)]
                                       for k in range(3)} if it.rel is not None else None),
                "profile_sum_mm": _r6(it.rel.P) if it.rel is not None else None,
                **({"reason": {"code": it.code, "message": it.message}} if it.code else {}),
                **({"unresolved": it.unresolved[:8]} if it.unresolved else {}),
                **({"unchanged_by_tolerances": True} if it.extra.get("unchanged") else {}),
                **({"evaluations": it.extra["evaluations"]} if "evaluations" in it.extra else {}),
                **({"angular_radius_mm": it.rel.radii(), "angle_range_deg": it.rel.angle_ranges()}
                   if (self.has_rot and it.rel is not None) else {}),
                **({"angular_radius_used_mm": it.rel.radii_used(),
                    "angular_radius_note": "the cells used the local angular radius: the largest axis distance a "
                                           "closest point can have while the pair is within "
                                           f"{it.rel.Rcap:.3f} mm (bounds capped there)"}
                   if (it.rel is not None and it.rel.local) else {}),
                **({"rotation_cancelled": [t.id for t in it.rel.cancelled],
                    "rotation_cancelled_note": "the same rigid rotation turns both solids of this static pair and no "
                                               "relative translation remains: their distance does not change"}
                   if (it.rel is not None and it.rel.cancelled) else {}),
            })
        pruned_pairs = sum(1 for it in items if not it.listed and it.status == "PASS")
        assumptions = list(self.assumptions)
        if not self.static and _axis_index(self.u) is None:
            assumptions.append("the motion is not axis-aligned: the along-axis part of the placement range is "
                               "searched as a third cell dimension instead of being folded into the stroke")
        if self.timed_out:
            assumptions.append(f"the time budget ({self.budget.max_seconds_per_requirement:g} s) was reached: "
                               "sub-ranges not proven by then are reported unresolved")
        return {
            "verdict": verdict,
            "applied": [t.applied() for t in self.tols],
            "nominal_margin_mm": _r6(nom),
            "worst_evaluated": we,
            "proved": {"margin_lower_bound_mm": _r6(lb), "complete": complete,
                       "holds_for": HOLDS_FOR if complete else (
                           self.not_evaluated or
                           "every combination of the applied tolerances except the unresolved sub-ranges listed"),
                       "method": " + ".join(methods),
                       "unresolved": unresolved,
                       "threshold": {"pair_mm": band, "mating_pair_mm": 0.0}},
            "naive_sweeps": {"one_at_a_time_margin_mm": _r6(min(one)) if one else None,
                             "corners_margin_mm": _r6(min(cor)) if cor else None,
                             "note": "informational only, never used for the verdict"},
            "scenarios_evaluated": self.n_scen,
            "scenarios": [rec for _, rec in recs[:10]],
            "items": out_items,
            "pairs_proven_by_nominal_bound": pruned_pairs,
            "assumptions": assumptions,
            "reasons": reasons,
            "seconds": round(time.time() - self.t0, 2),
        }


# =============================================================================================
# one ordinary motion pair: checked scenarios, Lipschitz cells, sharpening
# =============================================================================================

def _in_range(box, abox, delta, angles, eps=1e-9):
    """True when a relative offset (and angle vector) lies inside the combined tolerance range."""
    if any(not (lo - eps <= c <= hi + eps) for (lo, hi), c in zip(box, delta)):
        return False
    if angles and abox:
        if any(not (lo - eps <= a <= hi + eps) for (lo, hi), a in zip(abox, angles)):
            return False
    return True


@dataclass
class _RunRec:
    shift: tuple                 # translation applied to the mover before the stroke
    a: float                     # fold range along u (stroke extension), in mm of travel
    b: float
    samples: list
    kind: str = "checked"
    lateral: tuple | None = None
    fold_k: int | None = None
    angles: tuple = ()           # rotation angles (degrees) of the run, aligned with _Rel.rots; () = drawn pose


@dataclass
class _Cell:
    box: list                    # 3 intervals of D; the folded axis always spans D
    bound: float | None          # proven lower bound on the margin over the cell
    r: float = 0.0               # r_t + sum R_i w_i
    evaluated: bool = False
    status: str = "open"         # open | proven | witness | error
    witness: bool = False
    ang: list = field(default_factory=list)   # angle intervals (degrees), aligned with _Rel.rots


def _angles_match(a, b, n):
    a = tuple(a) if a else (0.0,) * n
    b = tuple(b) if b else (0.0,) * n
    return len(a) == len(b) and all(abs(x - y) <= 1e-9 for x, y in zip(a, b))


def _angle_corners(abox, adims, base):
    """Every combination of range ends of the rotations in adims (others at base)."""
    out = []
    for vals in itertools.product(*[(abox[i][0], abox[i][1]) for i in adims]):
        ang = list(base)
        for i, v in zip(adims, vals):
            ang[i] = v
        out.append(tuple(ang))
    return out


def _split_dims(box, ang, dims, adims, R):
    """Bisect the widest dimension (translation in mm, angle in R_i * width radians)."""
    cands = [(box[j][1] - box[j][0], "t", j) for j in dims] + \
            [(R[i] * (ang[i][1] - ang[i][0]) * DEG, "a", i) for i in adims]
    _, kind, j = max(cands, key=lambda c: c[0])
    out = []
    if kind == "t":
        lo, hi = box[j]
        mid = (lo + hi) / 2.0
        for a, b in ((lo, mid), (mid, hi)):
            bx = list(box)
            bx[j] = (a, b)
            out.append((bx, list(ang)))
    else:
        lo, hi = ang[j]
        mid = (lo + hi) / 2.0
        for a, b in ((lo, mid), (mid, hi)):
            an = list(ang)
            an[j] = (a, b)
            out.append((list(box), an))
    return out


def _descent(nvec, p_m, p_o, X, rel, adims):
    """Steepest-descent direction of the pair distance in (X, phi) with phi_i = R_i theta_i (mm):
    3 translation components and one per rotation in adims. nvec: unit vector from the mover's
    closest point to the obstacle's. A heuristic for sharpening only (later rotations of a side are
    ignored in the point velocity); proofs never use it."""
    comp = list(nvec)
    for i in adims:
        t, side = rel.rots[i]
        dd = 0.0
        if side in ("m", "both"):
            v = _cross(t.a, [p_m[k] - X[k] - t.c[k] for k in range(3)])
            dd -= sum(nvec[k] * v[k] for k in range(3))
        if side in ("o", "both"):
            v = _cross(t.a, [p_o[k] - t.c[k] for k in range(3)])
            dd += sum(nvec[k] * v[k] for k in range(3))
        comp.append(-dd / rel.R[i])
    nn = _norm(comp)
    return [c / nn for c in comp] if nn > 1e-12 else comp


class _PairRun:
    def __init__(self, an, it, m, o, T, rel, nb):
        self.an, self.it, self.m, self.o, self.T, self.rel, self.nb = an, it, m, o, T, rel, nb
        self.u = an.u
        self.S0, self.S1 = an.S0, an.S1
        self.P = rel.P
        k = _axis_index(self.u)
        self.fold_k = k
        box = rel.box
        if k is not None:
            sg = 1.0 if self.u[k] > 0 else -1.0
            ends = (sg * box[k][0], sg * box[k][1])
            self.fa, self.fb = min(ends), max(ends)
            self.dims = [j for j in range(3) if j != k and box[j][1] - box[j][0] > 1e-12]
        else:
            self.fa = self.fb = 0.0
            self.dims = [j for j in range(3) if box[j][1] - box[j][0] > 1e-12]
        self.box = box
        self.abox = rel.abox
        self.adims = [i for i, (lo, hi) in enumerate(self.abox) if hi - lo > 1e-12]
        self.runs = []
        self.evals = 0                # cell evaluations
        self.points = 0               # checked-scenario evaluations
        self.witness = False

    # -- geometry of a cell ------------------------------------------------------------------
    def _centre(self, box):
        c = [(lo + hi) / 2.0 for lo, hi in box]
        if self.fold_k is not None:
            c[self.fold_k] = 0.0
        return tuple(c)

    def _radius(self, box):
        return math.sqrt(sum(((box[j][1] - box[j][0]) / 2.0) ** 2 for j in self.dims))

    def _ra(self, ang):
        """Angular part of a cell's radius: sum R_i w_i (w_i half-widths, radians)."""
        return sum(self.rel.R[i] * (ang[i][1] - ang[i][0]) / 2.0 * DEG for i in self.adims)

    def _point_disp(self, angles):
        return sum(R * abs(a) * DEG for R, a in zip(self.rel.R, angles))

    def _fold(self, box):
        if self.fold_k is None:
            return 0.0, 0.0
        k = self.fold_k
        sg = 1.0 if self.u[k] > 0 else -1.0
        ends = (sg * box[k][0], sg * box[k][1])
        return min(ends), max(ends)

    def _shapes(self, angles):
        """The mover (drawn pose) and the obstacle, each turned by its rotations at these angles."""
        if not angles or not self.rel.rots:
            return self.m.shape, self.o.shape
        return (_transform(self.m.shape, self.rel.trsf("m", angles)),
                _transform(self.o.shape, self.rel.trsf("o", angles)))

    # -- one PairSearch run per hot stretch ---------------------------------------------------
    def _search(self, shift, a, b, stretches, req, kind, angles=()):
        """PairSearch on the mover shifted by `shift` over each nominal stretch extended by [a, b],
        both sides turned by their rotations at `angles` first.
        Returns (all PASS, lowest certified bound or None, error?, run record)."""
        an = self.an
        spans = _merge([(lo + a, hi + b) for lo, hi in stretches])
        m_shape, o_shape = self._shapes(angles)
        shape = _move(m_shape, shift) if _norm(shift) > 0 else m_shape
        ok, clb, err, samples = True, math.inf, False, []
        for lo, hi in spans:
            ps = PairSearch((self.m.path, shape), (self.o.path, o_shape), self.u, lo, hi, req, an.cell_st)
            try:
                res = ps.run()
            except EvaluationError:
                err, ok = True, False
                continue
            if any(r.get("code") == "evaluation_failure" for r in res.reasons):
                err = True
            if res.status != "PASS":
                ok = False
            if res.certified_lower_bound is None:
                err = True
            elif res.status == "PASS":
                # PASS is decided on unrounded bounds: the whole stretch is >= req + band
                clb = min(clb, max(res.certified_lower_bound, req + an.band))
            else:
                clb = min(clb, res.certified_lower_bound - BOUND_EPS)
            samples.extend(res.samples)
        run = _RunRec(shift=tuple(shift), a=a, b=b, samples=samples, kind=kind, fold_k=self.fold_k,
                      lateral=tuple(shift), angles=tuple(angles))
        self.runs.append(run)
        return ok and not err, (None if err else clb), err, run

    # -- scenario at one point (checked corners, nominal, naive extras) ----------------------
    def _point(self, delta_box, kind, label, angles=None):
        """Evaluate a degenerate cell (a point in the searched dims) over the stroke; returns the run."""
        an, T, P = self.an, self.T, self.P
        if angles is None:
            angles = self.rel.angles0()
        maxabs = _maxabs(delta_box) + self._point_disp(angles)
        thr = max(T + P + an.band + maxabs, self.nb.dmin + 2 * maxabs) + 1e-6
        stretches, _ = self.nb.hot(thr)
        a, b = self._fold(delta_box)
        shift = self._centre(delta_box)
        if not stretches:
            return None
        _, _, _, run = self._search(shift, a, b, stretches, T + P, kind, angles)
        self.points += 1
        if kind == "naive" and not _in_range(self.box, self.abox, [(lo + hi) / 2.0 for lo, hi in delta_box], angles):
            # one-tolerance-at-a-time sweep point outside the combined range: informational only, never a
            # realized scenario (phase5/evidence FIXES_AFTER_RUN1, review5 v12)
            return run
        best, wit = an._absorb(self.it, run, T, P, record=True, label=label)
        self.witness |= wit
        return run

    # -- one Lipschitz cell -------------------------------------------------------------------
    def _eval_cell(self, cell):
        an, T, P, band = self.an, self.T, self.P, self.an.band
        box = cell.box
        r = self._radius(box) + self._ra(cell.ang)
        cell.r = r
        maxabs = _maxabs(box) + self.rel.adisp(cell.ang)
        thr = T + P + band + maxabs
        stretches, cold = self.nb.hot(thr)
        cold_bound = self.rel.capped(cold - maxabs - P - T, P, T) if cold < math.inf else math.inf
        cell.evaluated = True
        self.evals += 1
        if not stretches:
            own = cold_bound
            cell.status = "proven"
            cell.bound = own if cell.bound is None else max(cell.bound, own)
            return
        a, b = self._fold(box)
        angles = tuple((lo + hi) / 2.0 for lo, hi in cell.ang)
        ok, clb, err, run = self._search(self._centre(box), a, b, stretches, T + P + r, "cell", angles)
        _, wit = an._absorb(self.it, run, T, P, record=True, label="Lipschitz cell centre")
        if wit:
            self.witness = True
            cell.witness = True
        if err:
            cell.status = "error"
            return
        own = self.rel.capped(min(clb - r - P - T, cold_bound), P, T)
        cell.bound = own if cell.bound is None else max(cell.bound, own)
        cell.status = "proven" if ok else ("witness" if wit else "open")

    def _split(self, cell):
        return [_Cell(box=bx, bound=cell.bound, ang=ag)
                for bx, ag in _split_dims(cell.box, cell.ang, self.dims, self.adims, self.rel.R)]

    # -- the pair -------------------------------------------------------------------------------
    def checked_only(self):
        """Checked scenarios (nominal and corners), the worst sharpened, and the informational sweeps,
        for a pair already proven by the nominal bound. Adds evidence; never changes the proof."""
        self._checked_points()
        self.it.extra["evaluations"] = {"checked_scenarios": self.points, "cells": 0,
                                        "proof": "nominal bound (no cells needed)"}
        self._sharpen()
        self._naive()

    def _checked_points(self):
        """The nominal (if it is not inside the range, its clamp into the range) and every corner of
        the lateral x angle box (3D box when nothing is folded)."""
        an, rel, k = self.an, self.rel, self.fold_k
        if not rel.contains_zero() or not self.nb.samples:
            c0 = rel.clamp0()
            self._point([(c, c) for c in c0], "checked", "nominal placement clamped into the range", rel.angles0())
        if self.dims or self.adims:
            label = ("corner of the lateral range" if k is not None else "corner of the range")
            if self.adims:
                label = ("corner of the lateral and angle range" if k is not None else
                         "corner of the translation and angle range")
            for vals in itertools.product(*[(self.box[j][0], self.box[j][1]) for j in self.dims]):
                bx = list(self.box)
                for j, v in zip(self.dims, vals):
                    bx[j] = (v, v)
                for ang in _angle_corners(self.abox, self.adims, rel.angles0()):
                    if an.out_of_time():
                        return
                    self._point(bx, "checked", label, ang)
        elif k is not None and self.fa != self.fb:
            self._point(list(self.box), "checked", "along-axis range folded into the stroke", rel.angles0())

    def run(self):
        an, it, rel = self.an, self.it, self.rel
        budget = int(an.budget.max_cells_per_pair)
        # 1. checked scenarios
        self._checked_points()
        # 2. Lipschitz cells over the whole range (translation x angles), worst first
        root_bound = (rel.nominal_bound(self.nb.bound, _maxabs(self.box), self.abox, self.P, self.T)
                      if self.nb.bound is not None else None)
        root = _Cell(box=list(self.box), bound=root_bound, ang=list(self.abox))
        cap = budget if not self.witness else min(budget, max(1, budget // 4))
        partition, heap, counter = [], [], itertools.count()
        rmin = max(an.band / 4.0, 1e-4)
        splittable = bool(self.dims or self.adims)
        if cap > 0 and not an.out_of_time():
            self._eval_cell(root)
            if self.witness:
                cap = min(cap, max(1, budget // 4))
        if root.status == "proven":
            partition.append(root)
        elif root.evaluated and root.status != "error":
            heapq.heappush(heap, (root.bound if root.bound is not None else -math.inf, next(counter), root))
        else:
            partition.append(root)
        while heap:
            _, _, cell = heapq.heappop(heap)
            if self.evals >= cap or an.out_of_time() or not splittable or cell.r < rmin:
                partition.append(cell)
                continue
            for ch in self._split(cell):
                if self.evals >= cap or an.out_of_time():
                    partition.append(ch)
                    continue
                self._eval_cell(ch)
                if self.witness:
                    cap = min(cap, max(self.evals, budget // 4))
                if ch.status in ("proven", "error"):
                    partition.append(ch)
                else:
                    heapq.heappush(heap, (ch.bound if ch.bound is not None else -math.inf, next(counter), ch))
        # 3. the proved bound and the unresolved sub-ranges
        bounds = [c.bound for c in partition]
        if any(b is None for b in bounds):
            it.complete = False
            it.proved = min((b for b in bounds if b is not None), default=None)
        else:
            it.proved = min(bounds) if bounds else None
        open_cells = [c for c in partition if c.status != "proven"]
        for c in sorted(open_cells, key=lambda c: (c.bound if c.bound is not None else -math.inf)):
            it.unresolved.append(self._describe(c))
        if any(c.status == "error" for c in partition):
            it.complete = False
        it.method = (ROT_METHOD if self.adims else
                     "lipschitz_cells" if (self.dims or self.fa != self.fb) else "exact_minkowski")
        an.methods.add(it.method)
        it.extra["evaluations"] = {"checked_scenarios": self.points, "cells": self.evals,
                                   "cells_proven": sum(1 for c in partition if c.status == "proven"),
                                   "cells_open": len(open_cells), "cell_budget": budget}
        # 4. sharpen the worst scenario, then the informational sweeps
        self._sharpen()
        self._naive()

    def _describe(self, c):
        rng = {f"{AXES[j].lower()}_mm": [round(c.box[j][0], 6), round(c.box[j][1], 6)] for j in range(3)}
        lo = tuple(c.box[j][0] for j in range(3))
        hi = tuple(c.box[j][1] for j in range(3))
        alo = tuple(a for a, _ in c.ang)
        ahi = tuple(b for _, b in c.ang)
        sl = self.rel.scenario(self.an.tols, lo, angles=alo)
        sh = self.rel.scenario(self.an.tols, hi, angles=ahi)
        rot_ids = {t.id for t, _ in self.rel.rots}
        per = {}
        for tid in sl:
            if "x_mm" in sl[tid]:
                per[tid] = {kk: sorted([sl[tid][kk], sh[tid][kk]]) for kk in sl[tid]}
            elif tid in rot_ids:
                per[tid] = {"angle_deg": sorted([sl[tid]["angle_deg"], sh[tid]["angle_deg"]])}
        out = {"relative_offset_mm": rng, "per_tolerance": per,
               "proven_margin_mm": _r6(c.bound), "status": c.status,
               "note": "relative offset of the mover against the obstacle; per_tolerance shares it in proportion "
                       "to each tolerance's range"}
        if self.rel.rots:
            out["angle_deg"] = {t.id: [round(a, 6) + 0.0, round(b, 6) + 0.0]
                                for (t, _), (a, b) in zip(self.rel.rots, c.ang)}
        return out

    # -- sharpening: projected descent from the worst realized scenario ------------------------
    def _project(self, X, s_prev):
        box = self.box
        s = s_prev
        delta = [0.0, 0.0, 0.0]
        for _ in range(4):
            delta = [_clamp(X[i] - s * self.u[i], box[i][0], box[i][1]) for i in range(3)]
            s = _clamp(sum((X[i] - delta[i]) * self.u[i] for i in range(3)), self.S0, self.S1)
        return delta, s

    def _sharpen(self):
        an, it, rel = self.an, self.it, self.rel
        n = int(an.budget.refine_worst)
        w = it.worst
        if n <= 0 or w is None or w.s is None or w.p_m is None or w.p_o is None:
            return
        span = max([b - a for a, b in self.box] + [rel.R[i] * (self.abox[i][1] - self.abox[i][0]) * DEG
                                                   for i in self.adims] + [0.0])
        h0 = max(0.25 * span, 0.01)
        X0 = [w.delta[i] + w.s * self.u[i] for i in range(3)]
        reach = n * h0 * 1.5 + 0.01
        try:
            pe = _PoseEval(self.m.shape, self.o.shape, ([c - reach for c in X0], [c + reach for c in X0]),
                           self.T + self.P + an.band + an.st.margin, an.st, rel=rel)
        except EvaluationError:
            return
        cur = w
        h = h0
        for _ in range(n):
            if an.out_of_time():
                break
            g = [b - a for a, b in zip(cur.p_m, cur.p_o)]
            ng = _norm(g)
            if ng < 1e-9:
                break
            Xc = [cur.delta[i] + cur.s * self.u[i] for i in range(3)]
            ang = list(cur.angles) if cur.angles else list(rel.angles0())
            if self.adims:
                dvec = _descent([c / ng for c in g], cur.p_m, cur.p_o, Xc, rel, self.adims)
                X = [Xc[i] + h * dvec[i] for i in range(3)]
                for q, i in enumerate(self.adims):
                    ang[i] = _clamp(ang[i] + h * dvec[3 + q] / rel.R[i] / DEG, self.abox[i][0], self.abox[i][1])
            else:
                X = [Xc[i] + h * g[i] / ng for i in range(3)]
            delta, s = self._project(X, cur.s)
            Xn = [delta[i] + s * self.u[i] for i in range(3)]
            if max(abs(Xn[i] - X0[i]) for i in range(3)) > reach:
                break
            try:
                d, p1, p2, ov, cont = pe(Xn, tuple(ang))
            except EvaluationError:
                break
            r = _Real(margin=d - self.P - self.T, d=d, delta=tuple(delta), s=s, p_m=p1, p_o=p2, overlap=ov,
                      kind="refine", P=self.P, angles=tuple(ang) if rel.rots else ())
            r.witness = r.margin < -an.band or (ov is not None and ov > an.st.overlap_vol_tol)
            an._record(it, r, "sharpening the worst scenario")
            if r.d > an.st.contact_tol and (it.extra.get("clear_worst") is None
                                            or r.margin < it.extra["clear_worst"].margin):
                it.extra["clear_worst"] = r
            if r.margin < cur.margin:
                an._take(it, r)
                cur = r
                h *= 1.5
            else:
                h /= 2.0

    # -- informational sweeps ------------------------------------------------------------------
    def _naive(self):
        an, rel, T = self.an, self.rel, self.T
        placements = [(t, s) for t, s in rel.contribs]
        profiles = list(rel.profiles)
        a0 = rel.angles0()

        def verts(t, s):
            out = []
            for v in itertools.product(*[sorted({t.lo[k], t.hi[k]}) for k in range(3)]):
                out.append(tuple(s * c for c in v))
            return out

        one = []
        for t, s in placements:
            for v in verts(t, s):
                one.append((v, 0.0, a0))
        for t, n in profiles:
            one.append(((0.0, 0.0, 0.0), n * t.t, a0))
        for i in self.adims:                     # each rotation alone at each end of its range
            for end in self.abox[i]:
                ang = list(a0)
                ang[i] = end
                one.append(((0.0, 0.0, 0.0), 0.0, tuple(ang)))
        combos = [(0.0, 0.0, 0.0)]
        for t, s in placements:
            combos = list({tuple(round(a + b, 12) for a, b in zip(c, v)) for c in combos for v in verts(t, s)})
            if len(combos) > MAX_COMBOS:
                combos = None
                break
        acorners = _angle_corners(self.abox, self.adims, a0)
        if combos is not None and len(combos) * len(acorners) > MAX_COMBOS:
            combos = None
        cor = [(c, rel.P, ag) for c in combos for ag in acorners] if combos is not None else []
        extra = [0]

        def margin_at(delta, P, angles):
            best = None
            nominal = self._nominal_run()
            for run in self.runs + ([nominal] if nominal else []):
                if not self._lateral_match(run, delta) or not _angles_match(run.angles, angles, len(rel.rots)):
                    continue
                du = self._du(delta)
                if run.fold_k is not None and not (run.a - 1e-9 <= du <= run.b + 1e-9):
                    continue
                for x in run.samples:
                    s = x.s - du
                    if self.S0 - 1e-9 <= s <= self.S1 + 1e-9:
                        m = x.d - P - T
                        best = m if best is None else min(best, m)
            if best is None and extra[0] < MAX_NAIVE_RUNS and not an.out_of_time():
                extra[0] += 1
                bx = [(c, c) for c in delta]
                run = self._point(bx, "naive", "informational sweep point", angles)
                if run is not None:
                    return margin_at(delta, P, angles)
            return best

        vals = [margin_at(d, P, ag) for d, P, ag in one]
        vals = [v for v in vals if v is not None]
        self.it.naive_one = min(vals) if vals else None
        vals = [margin_at(d, P, ag) for d, P, ag in cor]
        vals = [v for v in vals if v is not None]
        self.it.naive_corners = min(vals) if vals else None

    def _nominal_run(self):
        if not self.nb.samples:
            return None
        return _RunRec(shift=(0.0, 0.0, 0.0), a=0.0, b=0.0, samples=self.nb.samples, kind="nominal",
                       fold_k=self.fold_k)

    def _du(self, delta):
        if self.fold_k is None:
            return 0.0
        return delta[self.fold_k] * self.u[self.fold_k]

    def _lateral_match(self, run, delta):
        for j in range(3):
            if self.fold_k is not None and j == self.fold_k:
                continue
            if abs(run.shift[j] - delta[j]) > 1e-9:
                return False
        if self.fold_k is None:
            return True
        return True


# =============================================================================================
# one static pair: 3D Lipschitz cells with exact distances
# =============================================================================================

class _StaticRun:
    def __init__(self, an, it, a, b, T, rel, nominal):
        self.an, self.it, self.a, self.b, self.T, self.rel = an, it, a, b, T, rel
        self.P = rel.P
        self.box = rel.box
        self.dims = [j for j in range(3) if self.box[j][1] - self.box[j][0] > 1e-12]
        self.abox = rel.abox
        self.adims = [i for i, (lo, hi) in enumerate(self.abox) if hi - lo > 1e-12]
        self.a0 = rel.angles0()
        self.nominal = nominal
        self.evals = 0
        self.witness = False
        self.cache = {}
        self.pe = None

    def _ra(self, ang):
        return sum(self.rel.R[i] * (ang[i][1] - ang[i][0]) / 2.0 * DEG for i in self.adims)

    def _pe(self):
        if self.pe is None:
            an = self.an
            r_root = math.sqrt(sum(((hi - lo) / 2) ** 2 for lo, hi in self.box)) + self._ra(self.abox)
            self.R = self.T + self.P + an.band + r_root + an.st.margin
            self.pe = _PoseEval(self.a.shape, self.b.shape, ([lo for lo, _ in self.box], [hi for _, hi in self.box]),
                                self.R, an.st, rel=self.rel)
        return self.pe

    @staticmethod
    def _key(delta, angles):
        return (tuple(round(c, 12) for c in delta), tuple(round(c, 12) for c in angles))

    def _eval(self, delta, label, angles=None):
        if angles is None:
            angles = self.a0
        key = self._key(delta, angles)
        if key in self.cache:
            return self.cache[key]
        an = self.an
        try:
            d, p1, p2, ov, cont = self._pe()(delta, tuple(angles))
        except EvaluationError:
            self.cache[key] = None
            return None
        self.evals += 1
        r = _Real(margin=d - self.P - self.T, d=d, delta=tuple(delta), s=None, p_m=p1, p_o=p2, overlap=ov,
                  kind=label, P=self.P, angles=tuple(angles))
        if label == "informational sweep point" and not _in_range(self.box, self.abox, delta, angles):
            # informational only (outside the combined range): never taken as a realized scenario
            self.cache[key] = r
            return r
        r.witness = (r.margin < -an.band or (ov is not None and ov > an.st.overlap_vol_tol) or cont)
        if r.witness:
            self.witness = True
        an._take(self.it, r)
        an._record(self.it, r, label)
        if d > an.st.contact_tol and (self.it.extra.get("clear_worst") is None
                                      or r.margin < self.it.extra["clear_worst"].margin):
            self.it.extra["clear_worst"] = r
        self.cache[key] = r
        return r

    def _checked(self):
        """The nominal (or its clamp into the range) and every corner of the translation x angle box."""
        an, rel = self.an, self.rel
        if not rel.contains_zero() or self.nominal is None:
            self._eval(rel.clamp0(), "nominal placement clamped into the range", self.a0)
        label = "corner of the range" if not self.adims else "corner of the translation and angle range"
        for v in itertools.product(*[(self.box[j][0], self.box[j][1]) for j in self.dims]):
            delta = [self.box[j][0] for j in range(3)]
            for j, x in zip(self.dims, v):
                delta[j] = x
            for ang in _angle_corners(self.abox, self.adims, self.a0):
                if an.out_of_time():
                    return
                self._eval(delta, label, ang)

    def checked_only(self):
        """Nominal and corners, the worst sharpened, and the sweeps; no cells, no proof change."""
        self._checked()
        self.it.extra["evaluations"] = {"checked_scenarios": self.evals, "cells": 0,
                                        "proof": "nominal bound (no cells needed)"}
        self._sharpen()
        self._naive()

    def run(self):
        an, it, rel = self.an, self.it, self.rel
        band = an.band
        budget = int(an.budget.max_cells_per_pair) * 8
        self._checked()
        nb = self.nominal
        root = _Cell(box=list(self.box), bound=None, ang=list(self.abox))
        if nb is not None:
            root.bound = rel.nominal_bound(nb, _maxabs(self.box), self.abox, self.P, self.T)
        cap = budget if not self.witness else max(1, budget // 4)
        rmin = max(band / 4.0, 1e-4)
        partition, heap, counter = [], [], itertools.count()
        used = [0]
        splittable = bool(self.dims or self.adims)

        def evaluate(cell):
            r = math.sqrt(sum(((cell.box[j][1] - cell.box[j][0]) / 2) ** 2 for j in self.dims)) + self._ra(cell.ang)
            cell.r = r
            c = [(lo + hi) / 2 for lo, hi in cell.box]
            ang = tuple((lo + hi) / 2 for lo, hi in cell.ang)
            used[0] += 1
            res = self._eval(c, "Lipschitz cell centre", ang)
            cell.evaluated = True
            if res is None:
                cell.status = "error"
                return
            own = rel.capped(min(res.d, self.R) - r - self.P - self.T, self.P, self.T)
            cell.bound = own if cell.bound is None else max(cell.bound, own)
            if res.witness:
                cell.status = "witness"
            elif cell.bound >= band:
                cell.status = "proven"

        nonlocal_cap = [cap]
        if not an.out_of_time() and cap > 0:
            evaluate(root)
            if self.witness:
                nonlocal_cap[0] = min(nonlocal_cap[0], max(1, budget // 4))
        if root.status in ("proven", "error") or not root.evaluated:
            partition.append(root)
        else:
            heapq.heappush(heap, (root.bound, next(counter), root))
        while heap:
            _, _, cell = heapq.heappop(heap)
            if used[0] >= nonlocal_cap[0] or an.out_of_time() or not splittable or cell.r < rmin:
                partition.append(cell)
                continue
            for bx, ag in _split_dims(cell.box, cell.ang, self.dims, self.adims, rel.R):
                ch = _Cell(box=bx, bound=cell.bound, ang=ag)
                if used[0] >= nonlocal_cap[0] or an.out_of_time():
                    partition.append(ch)
                    continue
                evaluate(ch)
                if self.witness:
                    nonlocal_cap[0] = min(nonlocal_cap[0], max(used[0], budget // 4))
                if ch.status in ("proven", "error"):
                    partition.append(ch)
                else:
                    heapq.heappush(heap, (ch.bound if ch.bound is not None else -math.inf, next(counter), ch))
        bounds = [c.bound for c in partition]
        if any(b is None for b in bounds):
            it.complete = False
        it.proved = min((b for b in bounds if b is not None), default=None)
        open_cells = [c for c in partition if c.status != "proven"]
        rot_ids = {t.id for t, _ in rel.rots}
        for c in sorted(open_cells, key=lambda c: (c.bound if c.bound is not None else -math.inf)):
            lo = tuple(c.box[j][0] for j in range(3))
            hi = tuple(c.box[j][1] for j in range(3))
            alo, ahi = tuple(a for a, _ in c.ang), tuple(b for _, b in c.ang)
            sl, sh = rel.scenario(an.tols, lo, angles=alo), rel.scenario(an.tols, hi, angles=ahi)
            per = {tid: {kk: sorted([sl[tid][kk], sh[tid][kk]]) for kk in sl[tid]} for tid in sl
                   if "x_mm" in sl[tid] or tid in rot_ids}
            desc = {"relative_offset_mm": {f"{AXES[j].lower()}_mm": [round(c.box[j][0], 6), round(c.box[j][1], 6)]
                                           for j in range(3)},
                    "per_tolerance": per, "proven_margin_mm": _r6(c.bound), "status": c.status}
            if rel.rots:
                desc["angle_deg"] = {t.id: [round(a, 6) + 0.0, round(b, 6) + 0.0]
                                     for (t, _), (a, b) in zip(rel.rots, c.ang)}
            it.unresolved.append(desc)
        if any(c.status == "error" for c in partition):
            it.complete = False
        it.method = ROT_METHOD if self.adims else ("lipschitz_cells" if self.dims else "exact_minkowski")
        an.methods.add(it.method)
        it.extra["evaluations"] = {"static_evaluations": self.evals, "cells_proven":
                                   sum(1 for c in partition if c.status == "proven"),
                                   "cells_open": len(open_cells), "evaluation_budget": budget}
        self._sharpen()
        self._naive()

    def _sharpen(self):
        an, it, rel = self.an, self.it, self.rel
        w = it.worst
        if w is None or w.p_m is None or w.p_o is None or not (self.dims or self.adims):
            return
        span = max([b - a for a, b in self.box] + [rel.R[i] * (self.abox[i][1] - self.abox[i][0]) * DEG
                                                   for i in self.adims])
        h = max(0.25 * span, 0.01)
        cur = w
        for _ in range(int(an.budget.refine_worst)):
            if an.out_of_time():
                break
            g = [b - a for a, b in zip(cur.p_m, cur.p_o)]
            ng = _norm(g)
            if ng < 1e-9:
                break
            ang = list(cur.angles) if cur.angles else list(self.a0)
            if self.adims:
                dvec = _descent([c / ng for c in g], cur.p_m, cur.p_o, cur.delta, rel, self.adims)
                X = [_clamp(cur.delta[i] + h * dvec[i], self.box[i][0], self.box[i][1]) for i in range(3)]
                for q, i in enumerate(self.adims):
                    ang[i] = _clamp(ang[i] + h * dvec[3 + q] / rel.R[i] / DEG, self.abox[i][0], self.abox[i][1])
            else:
                X = [_clamp(cur.delta[i] + h * g[i] / ng, self.box[i][0], self.box[i][1]) for i in range(3)]
            r = self._eval(X, "sharpening the worst scenario", ang)
            if r is None:
                break
            if r.margin < cur.margin:
                cur = r
                h *= 1.5
            else:
                h /= 2.0

    def _naive(self):
        rel, T = self.rel, self.T
        an = self.an
        one, extra = [], [0]
        zero_ang = all(abs(x) < 1e-15 for x in self.a0)

        def at(delta, P, angles):
            key = self._key(delta, angles)
            r = self.cache.get(key)
            if r is None and key[0] == (0.0, 0.0, 0.0) and zero_ang and key[1] == self._key((), self.a0)[1] \
                    and self.nominal is not None:
                return self.nominal - P - T
            if r is None:
                if extra[0] >= MAX_NAIVE_RUNS or an.out_of_time():
                    return None
                extra[0] += 1
                r = self._eval(list(delta), "informational sweep point", angles)
            return None if r is None else r.d - P - T

        for t, s in rel.contribs:
            for v in itertools.product(*[sorted({t.lo[k], t.hi[k]}) for k in range(3)]):
                one.append(at(tuple(s * c for c in v), 0.0, self.a0))
        for t, n in rel.profiles:
            one.append(at((0.0, 0.0, 0.0), n * t.t, self.a0))
        for i in self.adims:
            for end in self.abox[i]:
                ang = list(self.a0)
                ang[i] = end
                one.append(at((0.0, 0.0, 0.0), 0.0, tuple(ang)))
        one = [x for x in one if x is not None]
        self.it.naive_one = min(one) if one else None
        combos = [(0.0, 0.0, 0.0)]
        for t, s in rel.contribs:
            vs = [tuple(s * c for c in v) for v in itertools.product(*[sorted({t.lo[k], t.hi[k]}) for k in range(3)])]
            combos = list({tuple(round(a + b, 12) for a, b in zip(c, v)) for c in combos for v in vs})
            if len(combos) > MAX_COMBOS:
                combos = []
                break
        acorners = _angle_corners(self.abox, self.adims, self.a0)
        if len(combos) * len(acorners) > MAX_COMBOS:
            combos = []
        cor = [at(c, rel.P, ag) for c in combos for ag in acorners]
        cor = [x for x in cor if x is not None]
        self.it.naive_corners = min(cor) if cor else None


# =============================================================================================
# pcb_mounting: closed form (SPEC 4.4)
# =============================================================================================

class _Holes:
    def __init__(self, ctx):
        self.ctx = ctx
        self.band = float(ctx.band)
        self.rule = ctx.rule
        self.tols = [_Tol(t) for t in ctx.tolerances]
        self.t0 = time.time()
        self.n_scen = 0

    def _leaves_by_path(self, leaves):
        out = {}
        for lf in leaves:
            out.setdefault(lf.path, []).append(lf)
        return out

    def _rotation_unsupported(self, rots):
        """phase4/SPEC.md 2.3: a rotation that moves the board or a mount makes the requirement's
        tolerance INCONCLUSIVE tolerance_unsupported (axis angles under rotation are not modelled)."""
        ids = [t.id for t in rots]
        msg = (f"rotation tolerance(s) {', '.join(ids)} turn the board or a mount: hole axis angles under rotation "
               "are not modelled in this phase, so no hole is evaluated within tolerance")
        nominal = [x.get("margin_mm") for x in (self.ctx.nominal_items or []) if x.get("margin_mm") is not None]
        return {
            "verdict": "INCONCLUSIVE",
            "applied": [t.applied() for t in self.tols],
            "nominal_margin_mm": _r6(min(nominal)) if nominal else None,
            "worst_evaluated": None,
            "proved": {"margin_lower_bound_mm": None, "complete": False,
                       "holds_for": "nothing: the rotation of the board or a mount is not modelled",
                       "method": "closed_form", "unresolved": [{"item": None, "code": "tolerance_unsupported"}],
                       "threshold": {"hole_mm": self.band}},
            "naive_sweeps": {"one_at_a_time_margin_mm": None, "corners_margin_mm": None,
                             "note": "informational only, never used for the verdict"},
            "scenarios_evaluated": 0,
            "scenarios": [],
            "items": [],
            "assumptions": ["a rotation of the board or a mount is not modelled for pcb_mounting (axis angles under "
                            "rotation)"],
            "reasons": [{"code": "tolerance_unsupported", "status": "INCONCLUSIVE", "item": None, "tolerances": ids,
                         "message": msg}],
            "seconds": round(time.time() - self.t0, 2),
        }

    def run(self):
        ctx, rule, band = self.ctx, self.rule, self.band
        rots = [t for t in self.tols if t.kind == "rotation"]
        if rots:
            return self._rotation_unsupported(rots)
        res = ctx.nominal_result or {}
        boards = self._leaves_by_path(ctx.board)
        mounts = self._leaves_by_path(list(ctx.mounts) + list(ctx.board))
        position = [t for t in self.tols if t.kind == "position"]
        rho = sum(float(t.defn.zone_d or 0.0) for t in position) / 2.0
        dia_board = [t for t in self.tols if t.kind == "diameter" and t.defn.of == "board_holes"]
        dia_screw = [t for t in self.tols if t.kind == "diameter" and t.defn.of == "screw"]
        lo_board = sum(float((t.defn.diameter or (0, 0))[0]) for t in dia_board)
        hi_screw = sum(float((t.defn.diameter or (0, 0))[1]) for t in dia_screw)
        items, reasons, records = [], [], []
        one_all, cor_all = [], []
        for h in res.get("holes", []):
            name = h.get("name") or h.get("id")
            key = hole_key(name)
            it = {"key": key, "kind": "hole", "label": name, "status": None, "worst_margin_mm": None,
                  "proved_margin_mm": None, "scenario": None, "where": self._where(h), "correction": None,
                  "method": "closed_form", "tolerances": []}
            items.append(it)
            partner = h.get("partner") or {}
            if h.get("clearance_mm") is None or not partner or not h.get("board_hole"):
                # not measured at nominal: keeps its nominal reason
                it["status"] = "INCONCLUSIVE" if h.get("status") != "FAIL" else "FAIL"
                code = "fails_within_tolerance" if it["status"] == "FAIL" else "tolerance_unproven"
                msg = f"not measured at nominal ({', '.join(h.get('reasons') or []) or h.get('status')}); keeps that reason"
                it["reason"] = {"code": code, "message": msg, "nominal_reasons": h.get("reasons") or []}
                reasons.append({"code": code, "status": it["status"], "item": key, "message": msg,
                                "nominal_reasons": h.get("reasons") or []})
                continue
            board_lfs = boards.get(h.get("board_part"), [])
            partner_lfs = [lf for pth in partner.get("parts") or [] for lf in mounts.get(pth, [])]
            b_ids = [id(x) for x in board_lfs]
            p_ids = [id(x) for x in partner_lfs]
            # placement: partner minus board
            unsupported = []
            contribs = []
            dlo, dhi = [0.0] * 3, [0.0] * 3
            for t in self.tols:
                if t.kind != "placement":
                    continue
                pm = [i in t.ids for i in p_ids]
                bm = [i in t.ids for i in b_ids]
                if (any(pm) and not all(pm)) or (any(bm) and not all(bm)):
                    unsupported.append(t.id)
                    continue
                sp, sb = bool(pm) and all(pm), bool(bm) and all(bm)
                sign = 1 if sp and not sb else -1 if sb and not sp else 0
                if sign:
                    contribs.append((t, sign))
                    for k in range(3):
                        a, b = (t.lo[k], t.hi[k]) if sign > 0 else (-t.hi[k], -t.lo[k])
                        dlo[k] += a
                        dhi[k] += b
            if unsupported:
                it["status"] = "INCONCLUSIVE"
                msg = (f"placement tolerance(s) {', '.join(unsupported)} move some but not all of the hole's partner "
                       "parts (or of the board): the mount axis is not defined")
                it["reason"] = {"code": "tolerance_unsupported", "message": msg}
                it["tolerances"] = unsupported
                reasons.append({"code": "tolerance_unsupported", "status": "INCONCLUSIVE", "item": key, "message": msg})
                continue
            t_board = sum(t.t for t in self.tols if t.kind == "profile" and any(i in t.ids for i in b_ids))
            t_mount = max([sum(t.t for t in self.tols if t.kind == "profile" and any(id(lf) in t.ids for lf in
                                                                                     mounts.get(pth, [])))
                           for pth in partner.get("parts") or []] + [0.0])
            prof_b = [t for t in self.tols if t.kind == "profile" and any(i in t.ids for i in b_ids)]
            prof_m = [t for t in self.tols if t.kind == "profile" and any(i in t.ids for i in p_ids)]
            geo = _HoleGeo(h, rule)
            full = geo.evaluate((dlo, dhi), rho, lo_board, hi_screw, t_board, t_mount)
            self.n_scen += full["evaluated"]
            c_w, e_w = full["c"], full["e"]
            margin = min(c_w - rule.min_clearance, rule.max_offset - e_w)
            affecting = sorted({t.id for t, _ in contribs} | {t.id for t in position} | {t.id for t in dia_board}
                               | {t.id for t in dia_screw} | {t.id for t in prof_b + prof_m})
            it["tolerances"] = affecting
            it["worst_margin_mm"] = it["proved_margin_mm"] = _r6(margin)
            it["c_worst_mm"], it["e_worst_mm"] = _r6(c_w), _r6(e_w)
            it["formula"] = {"r_b_worst_mm": _r6(full["r_b"]), "r_s_worst_mm": _r6(full["r_s"]),
                             "r_p_worst_mm": _r6(full["r_p"]), "rho_mm": _r6(rho),
                             "placement_box_mm": {f"{AXES[k].lower()}_mm": [round(dlo[k], 6), round(dhi[k], 6)]
                                                  for k in range(3)},
                             "worst_face": full["face"]}
            sc = {}
            vert = full["vertex"]
            for t in self.tols:
                if t.kind == "placement":
                    s = next((s for tt, s in contribs if tt is t), 0)
                    if s:
                        v = {}
                        for k in range(3):
                            w = dhi[k] - dlo[k]
                            lam = _clamp((vert[k] - dlo[k]) / w, 0, 1) if w > 1e-15 else 0.0
                            clo, chi = (t.lo[k], t.hi[k]) if s > 0 else (-t.hi[k], -t.lo[k])
                            v[f"{AXES[k].lower()}_mm"] = round((clo + lam * (chi - clo)) * s, 6) + 0.0
                        sc[t.id] = v
                    else:
                        sc[t.id] = {kk: round(vv, 6) + 0.0 for kk, vv in t.nominal_value().items()}
                elif t.kind == "position":
                    sc[t.id] = {"offset_mm": round(float(t.defn.zone_d or 0) / 2, 6),
                                "direction": "aligned with the worst axis offset"}
                elif t.kind == "diameter":
                    lo, hi = t.defn.diameter or (0, 0)
                    sc[t.id] = {"change_mm": round(float(lo if t.defn.of == "board_holes" else hi), 6)}
                elif t.kind == "profile":
                    sc[t.id] = {"offset_mm": round(t.t, 6) if t in prof_b + prof_m else 0.0}
            it["scenario"] = sc
            # verdict: clearance and offset from the closed form; angle and seating from nominal
            tests = dict(h.get("tests") or {})
            tests["clearance"] = _classify_min(c_w, rule.min_clearance, band)
            tests["offset"] = _classify_max(e_w, rule.max_offset, band)
            it["tests"] = tests
            viol = [k for k, v in tests.items() if v == "violation"]
            ind = [k for k, v in tests.items() if v == "indeterminate"]
            nom_reasons = [r for r in (h.get("reasons") or []) if not r.startswith(("clearance", "offset",
                                                                                     "near_threshold:clearance",
                                                                                     "near_threshold:offset"))]
            if viol:
                it["status"] = "FAIL"
                tv = [k for k in viol if k in ("clearance", "offset")]
                msg = (f"realized within tolerance: c = {c_w:.4f} mm (min {rule.min_clearance}), "
                       f"e = {e_w:.4f} mm (max {rule.max_offset})" if tv else
                       f"{', '.join(viol)} fails at nominal and translations do not change it")
                it["reason"] = {"code": "fails_within_tolerance", "message": msg}
                reasons.append({"code": "fails_within_tolerance", "status": "FAIL", "item": key, "message": msg})
                it["correction"] = self._correction(it, h, full, rule, affecting) if tv else None
            elif ind or [r for r in nom_reasons if r not in ("PASS",)]:
                it["status"] = "INCONCLUSIVE"
                cl = [k for k in ind if k in ("clearance", "offset")]
                code = "tolerance_near_threshold" if cl else "tolerance_unproven"
                msg = (f"within the band at the worst case: c = {c_w:.4f} mm, e = {e_w:.4f} mm" if cl else
                       f"not decided at nominal ({', '.join(ind + nom_reasons)}); keeps that reason")
                it["reason"] = {"code": code, "message": msg}
                reasons.append({"code": code, "status": "INCONCLUSIVE", "item": key, "message": msg})
            else:
                it["status"] = "PASS"
            records.append((margin, {"item": key, "kind": "closed-form worst vertex", "scenario": sc,
                                     "margin_mm": _r6(margin), "status": _status_of_margin(margin, band)}))
            # informational sweeps
            one = []
            for t, s in contribs:
                one.append(geo.evaluate(((s * t.lo[0], s * t.lo[1], s * t.lo[2]) if s > 0 else
                                         tuple(-t.hi[k] for k in range(3)),
                                         (s * t.hi[0], s * t.hi[1], s * t.hi[2]) if s > 0 else
                                         tuple(-t.lo[k] for k in range(3))), 0, 0, 0, 0, 0)["margin"])
            for t in position:
                one.append(geo.evaluate(None, float(t.defn.zone_d or 0) / 2, 0, 0, 0, 0)["margin"])
            for t in dia_board:
                one.append(geo.evaluate(None, 0, float((t.defn.diameter or (0, 0))[0]), 0, 0, 0)["margin"])
            for t in dia_screw:
                one.append(geo.evaluate(None, 0, 0, float((t.defn.diameter or (0, 0))[1]), 0, 0)["margin"])
            for t in prof_b:
                one.append(geo.evaluate(None, 0, 0, 0, t.t, 0)["margin"])
            for t in prof_m:
                one.append(geo.evaluate(None, 0, 0, 0, 0, t.t)["margin"])
            if one:
                one_all.append(min(one))
            cor_all.append(margin)
        # requirement-level nominal reasons that no tolerance can resolve
        for r in res.get("reasons", []) or []:
            if isinstance(r, str) and r.split(":")[0] in ("hole_count_mismatch", "no_holes_found",
                                                          "evaluation_failure", "selector_error",
                                                          "fail_witness_unreliable_placement"):
                if not any(x.get("nominal_reason") == r for x in reasons):
                    reasons.append({"code": "tolerance_unproven", "status": "INCONCLUSIVE", "item": None,
                                    "nominal_reason": r,
                                    "message": f"the nominal check is not decided for the requirement as a whole ({r}); "
                                               "no tolerance analysis can settle it"})
        verdict = "PASS"
        for it in items:
            verdict = max(verdict, it["status"], key=ORDER.get)
        for r in reasons:
            verdict = max(verdict, r["status"], key=ORDER.get)
        reasons.sort(key=lambda r: -ORDER.get(r["status"], 0))
        withm = [it for it in items if it["worst_margin_mm"] is not None]
        complete = all(it["proved_margin_mm"] is not None for it in items) and bool(items)
        lb = min((it["proved_margin_mm"] for it in withm), default=None)
        we = None
        if withm:
            wi = min(withm, key=lambda it: it["worst_margin_mm"])
            we = {"margin_mm": wi["worst_margin_mm"], "item": wi["key"], "scenario": wi["scenario"],
                  "at_stroke_mm": None, "where": wi["where"], "kind": "evaluated", "correction": wi["correction"]}
        nominal = [x.get("margin_mm") for x in (ctx.nominal_items or []) if x.get("margin_mm") is not None]
        recs = sorted(records, key=lambda t: t[0])
        return {
            "verdict": verdict,
            "applied": [t.applied() for t in self.tols],
            "nominal_margin_mm": _r6(min(nominal)) if nominal else None,
            "worst_evaluated": we,
            "proved": {"margin_lower_bound_mm": _r6(lb), "complete": complete,
                       "holds_for": HOLDS_FOR if complete else
                       "every combination of the applied tolerances, for the holes measured (others listed as unresolved)",
                       "method": "closed_form",
                       "unresolved": [{"item": it["key"], "code": (it.get("reason") or {}).get("code")}
                                      for it in items if it["proved_margin_mm"] is None],
                       "threshold": {"hole_mm": self.band}},
            "naive_sweeps": {"one_at_a_time_margin_mm": _r6(min(one_all)) if one_all else None,
                             "corners_margin_mm": _r6(min(cor_all)) if cor_all else None,
                             "note": "informational only, never used for the verdict"},
            "scenarios_evaluated": self.n_scen,
            "scenarios": [r for _, r in recs[:10]],
            "items": items,
            "assumptions": [
                "worst-case stack: every tolerance takes any value in its range, independently of the others",
                "placement is a rigid translation; rotation is not modelled",
                "the offset |e + delta| is convex in the placement delta, so its maximum over the placement box is at a "
                "vertex; a position zone adds exactly its radius when aligned with the offset (exact)",
                "the nominal offset vector is used as measured (perpendicular to the mount axis) and the placement is "
                "projected on the board plane; this is never smaller than projecting both",
                "angle and seating gap are not re-evaluated: translations do not change an angle, and the screw clamps "
                "the board to its seat",
                "a profile on the board shrinks its hole radius by t; a profile on a mount grows its pin radius by t "
                "(the largest profile sum over the partner's parts)",
            ],
            "reasons": reasons,
            "seconds": round(time.time() - self.t0, 2),
        }

    def _where(self, h):
        xyz = h.get("center_seat_xyz") or (h.get("opening_centers_xyz") or [None])[0]
        axis = (h.get("board_hole") or {}).get("axis") or [0, 0, 1]
        return {"xyz_mm": xyz, "mover_xyz_mm": None, "plane": _plane_text(axis, xyz) if xyz else None,
                "at_stroke_mm": None}

    def _correction(self, it, h, full, rule, ids):
        ids_t = ", ".join(ids) or "the applied tolerances"
        c_w, e_w = full["c"], full["e"]
        parts = []
        if c_w < rule.min_clearance + self.band:                    # what a PASS takes: the requirement and the band
            r_b = float(h["board_hole"]["radius"])
            D = 2 * (rule.min_clearance + self.band + full["passing"] + e_w - full["r_b"]) + 2 * r_b
            D = math.ceil(round((D + 5e-6) * 1000, 6)) / 1000
            parts.append(f"enlarge the board hole to >= {D:.3f} mm, or tighten {ids_t}")
        if e_w > rule.max_offset - self.band:
            A = math.ceil(round((e_w - rule.max_offset + self.band + 5e-6) * 1000, 6)) / 1000
            parts.append(f"the mount axis offset reaches {e_w:.3f} mm at the worst case (limit {rule.max_offset} mm): "
                         f"re-centre the mount on the hole, or tighten {ids_t} by {A:.3f} mm in total")
        return "; ".join(parts) or None


class _HoleGeo:
    def __init__(self, h, rule):
        bh = h["board_hole"]
        n = [float(c) for c in bh["axis"]]
        nn = _norm(n) or 1.0
        self.n = [c / nn for c in n]
        self.e = [[float(c) for c in h.get("offset_vector_seat_xyz") or [0, 0, 0]]]
        if h.get("offset_vector_far_xyz") is not None:
            self.e.append([float(c) for c in h["offset_vector_far_xyz"]])
        self.r_b = float(bh["radius"])
        self.r_s = float(rule.screw_d) / 2
        pt = h.get("partner") or {}
        self.r_p = float(pt.get("r_p") or 0.0)
        self.has_hole = pt.get("r_m") is not None
        self.rule = rule

    def evaluate(self, box, rho, lo_board, hi_screw, t_board, t_mount):
        if box is None:
            verts = [(0.0, 0.0, 0.0)]
        else:
            lo, hi = box
            verts = list(itertools.product(*[sorted({lo[k], hi[k]}) for k in range(3)]))
        best = (-1.0, None, None)
        n = self.n
        for v in verts:
            dn = sum(v[i] * n[i] for i in range(3))
            vp = [v[i] - dn * n[i] for i in range(3)]
            for fi, e in enumerate(self.e):
                q = _norm([e[i] + vp[i] for i in range(3)])
                if q > best[0]:
                    best = (q, v, "seat" if fi == 0 else "far")
        e_w = best[0] + rho
        r_b = self.r_b + lo_board / 2 - t_board
        r_s = self.r_s + hi_screw / 2
        r_p = self.r_p + t_mount if self.r_p > 0 else 0.0
        passing = max(r_s if self.has_hole else 0.0, r_p)
        c_w = r_b - passing - e_w
        margin = min(c_w - self.rule.min_clearance, self.rule.max_offset - e_w)
        return {"c": c_w, "e": e_w, "r_b": r_b, "r_s": r_s, "r_p": r_p, "passing": passing, "vertex": best[1],
                "face": best[2], "margin": margin, "evaluated": len(verts) * len(self.e)}


def _classify_min(x, limit, delta):
    if x >= limit + delta:
        return "clear"
    return "violation" if x < limit - delta else "indeterminate"


def _classify_max(x, limit, delta):
    if x <= limit - delta:
        return "clear"
    return "violation" if x > limit + delta else "indeterminate"
