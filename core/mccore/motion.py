"""Phase 16 (C2, C3): the core's own evaluation of a straight move, with proofs where it claims completeness and explicit
withholding where it cannot.

The checker sweeps the stroke and records rounded values at the stations it sampled. This module re-measures, with
the same kernel calls on the same loaded solids, and partitions the stroke of every (moving member, obstacle) pair
into intervals, each with a stated basis:

  separated   every station is at a positive distance, proven by one of two exclusion methods:
              (1) certified distance tracing: the distance between the solids is 1-Lipschitz in s (a translation by t
                  moves every point by |t|), so a station whose kernel distance d is above the distance resolution
                  proves a positive distance for every station within d - unc(d) of it (policy.true_at_least);
              (2) the swept solid: the region swept by a moving solid A over [a, b] is
                      S = A(a) U  U_F  F(a) (+) [0, b - a] u      (F: the faces of A whose outward normal has n . u > 0)
                  For a solid bounded by planar faces this is exact: a point p lies in A(s) for some s in [a, b] iff
                  p - s u in A; following p - t u from t = s down to t = a either stays in A (p in A(a)) or leaves A
                  through a boundary point where +u points outward, which lies in the closure of a face with
                  n . u > 0. Faces with n . u = 0 sweep inside their own plane, within the closure of the rest
                  (measure zero; they never add volume and never lower the distance). Hence, for every s in [a, b],
                  A(s) is contained in S: dist(S, O) <= dist(A(s), O) and vol(S n O) >= vol(A(s) n O). The core builds
                  S with the kernel (BRepPrimAPI_MakePrism of each front face, fused with A(a)) and measures
                  dist(S, O) (an exact lower bound of every station's distance on [a, b]) and vol(S n O) (an exact
                  upper bound of every station's common volume). Supported: moving solids whose faces are planar or
                  cylinders parallel to the motion; any other face withholds the sweep for that member (reported).
                  dist is the distance between the solids as sets of points, not between their boundaries: an obstacle
                  that ends up inside S has the distance 0 (kernel_distance; Phase 17, the lead's correction).
              Both rest on the kernel's distance, which is a closed form between flat faces and straight edges only. A pair with
              anything curved is searched by the core itself (closest.py, Phase 17 C46): its search bounds the distance over a
              whole stretch of the stroke at once and needs neither method;
  contact     the kernel distance is within the distance resolution (policy.DIST_RES_MM): a touch, an overlap (a
              distance of 0 bounds no overlap depth) or a gap up to DIST_RES_MM + DIST_NEAR_UNC_MM cannot be told
              apart. A kernel zero is never read as a proven touch. Within a contact stretch the swept solid separates
                no interference counted      vol(S n O) <= the volume cutoff over the interval: zero (no common volume
                                             resolved; never read as "no overlap") or a measured volume at or below
                                             the cutoff (disclosed, not counted); neither bounds an overlap's depth;
                                             the interval stays unresolved for a first-entry claim;
                a witnessed interpenetration   an actual station whose common volume exceeds the cutoff (its station,
                                               volume and location are reported).
  unresolved  anything else: contact within resolution, sweep not supported or failed, a swept volume no station
              resolves, a distance within the uncertainty of the FAIL line, or a budget stop. Never reported as clear.

Events, never conflated:
  distance_threshold  the first station definitely below the FAIL line (policy.is_below: reading plus uncertainty < line,
                      in exact decimals), when the line is positive;
  contact             the first station within distance resolution of contact;
  volume              the first resolved interpenetration (a common volume above the cutoff).
Each event carries a bracket [lo, hi]: hi is witnessed; every station of every pair before lo is excluded with the
stated basis (contact event: certified at a true distance above policy.CONTACT_OUT_MM, so no reading before lo can lie
within the contact resolution; volume event: a positive distance; threshold event: at or above the FAIL line). A first
entry (`first_event`) is reported ONLY when that holds for every pair, the bracket's lower end is proven by distance
(separated, or certified at or above the FAIL line) and the bracket is no wider than policy.ENTRY_RES_MM (wider brackets
hide an unresolved stretch, e.g. a sliding contact). Otherwise the earliest witnessed event is reported with the earlier
unresolved intervals and "first entry not established; no completeness claim". A step size is never a proof: every
certified interval comes from a station's distance or a swept solid.

Every evaluation counts against a budget; when one runs out the result says so, lists what is unresolved and claims
nothing more. The direction is the move's unit vector exactly as the input gives it (schema.unit_direction); it is not
normalized a second time.

Stations (Phase 17, contract M1-M4). A station is evidence only when it lies in the closed interval [from_mm, to_mm] of the
declared values and this module measured the pose at exactly that station: `Stroke.admit` is the one gate, and every
measuring function of the Probe passes through it. The vendored checker writes its stations with six decimals, so a
recorded station can lie up to 5e-7 mm away from the one it evaluated, also outside the stroke. Such a number is a hint:
`Stroke.from_record` maps it to the nearest point of the stroke when that is within the rounding (farther away: an
impossible record), and the core measures there. The projection does not move the station away from the true one, so
the core's reading there and the record may differ by at most 5e-7 (station) + 5e-7 (distance rounding) + 2 u(d); a larger
difference makes the evidence inconsistent and nothing is decided from it. No distance is ever adjusted.
`checker_record` first checks that the record belongs to this check; `record_problems` checks the finished probe record,
in `check` and in `replay` alike. Certified steps are computed in exact decimals and rounded towards the station they
start from (policy.down).
"""
from __future__ import annotations

import math
from collections import Counter

from . import closest, policy

STEP_MIN = 1e-6            # mm: a certified step shorter than this hands the neighbourhood to the swept-solid methods
JUMP0 = 1e-3               # mm: first swept-solid jump while grazing (doubles after a success)
JUMP_SHARE = 0.25          # a certified step shorter than this share of the rest of the stroke tries a swept-solid jump
LEAF = 1e-3                # mm: interval width at which a positive swept volume is checked at actual stations
REFINE = 40                # bisection steps that tighten a bracket (each step a station or a swept solid)
LADDER0 = 1e-7             # mm: first offset of the station ladder used where the sweep is not supported
PAR_EPS = 1e-12            # |n . u| at or below this: the face sweeps within its own plane (no prism needed)
SWEEP_MIN = 1e-6           # mm: no swept solid over a shorter interval (the kernel cannot build prisms that short)
APART_MM = 5e-7            # the distance that the core's own search proves where it says "apart": above policy.CONTACT_OUT_MM
FINE_MM = 2e-6             # mm: how far behind the last station it has proven it finds the first one that is too close
JITTER = 1e-5              # mm: translated copies that expose a failed Boolean (see Probe.zero_check)
VOL_REL_ERR = 2e-3         # largest relative error of a resolved kernel volume measured (1.67e-3): a translated copy's
                           # kernel volume is taken this much low before it bounds anything
BUDGETS = {"distance": 6000, "volume": 600, "sweep": 600}
# kept for readers of earlier records
MAX_DIST_EVALS, MAX_VOL_EVALS = BUDGETS["distance"], BUDGETS["volume"]


class Budget(Exception):
    pass


class SweepUnsupported(Exception):
    pass


class OutOfStroke(ValueError):
    """A station outside the declared stroke reached a measuring function: refused, whatever it was wanted for."""


HALF = policy.exact(policy.ROUNDING_HALF_STEP_MM)      # the checker's half step: 6-decimal stations and distances
OUT = policy.exact(policy.CONTACT_OUT_MM)              # a true distance above this cannot read within the resolution


def is_number(x):
    """A finite number (JSON has no other): not a boolean, not NaN or infinite, not an integer beyond every double."""
    try:
        return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)
    except OverflowError:
        return False


# ====================================================================== the one stroke (M1, M2)
class Stroke:
    """The closed interval of a move's declared stations. The one place that admits a station and the one place that maps
    a rounded station of the checker."""

    def __init__(self, s0, s1):
        if not (is_number(s0) and is_number(s1) and s0 <= s1):
            raise ValueError("a stroke needs two finite, ordered stations")
        self.s0, self.s1 = float(s0), float(s1)

    def ends(self):
        return [self.s0, self.s1]

    def holds(self, *stations):
        return all(is_number(s) and self.s0 <= s <= self.s1 for s in stations)

    def ordered(self, r):
        """r is a range [lo, hi] of the stroke."""
        return isinstance(r, (list, tuple)) and len(r) == 2 and self.holds(*r) and r[0] <= r[1]

    def admit(self, s):
        if not self.holds(s):
            raise OutOfStroke(f"station {s!r} is not in the stroke [{self.s0!r}, {self.s1!r}]")
        return float(s)

    def from_record(self, x):
        """The station to measure for a station the checker wrote as x: the nearest point of the stroke when x is within
        the rounding half step of it, else None (an impossible record)."""
        if not is_number(x):
            return None
        near = min(max(float(x), self.s0), self.s1)
        return near if policy.sub(x, near).copy_abs() <= HALF else None

    def enclose(self, lo, hi):
        """The part of the stroke that contains every station the checker can have written as lo..hi, or None."""
        if not (is_number(lo) and is_number(hi)) or lo > hi:
            return None
        a, b = policy.sub(lo, HALF), policy.add(hi, HALF)
        if a > policy.exact(self.s1) or b < policy.exact(self.s0):
            return None
        return [max(self.s0, policy.down(a)), min(self.s1, policy.up(b))]


def reach(s, r, end):
    """The farthest station certified from s by a certified step r (an exact decimal > 0): the largest double not above
    s + r, never past `end`."""
    return max(s, min(end, policy.down(policy.add(s, r))))


# ====================================================================== the checker's record of one move (M2-M4, M8)
class CheckerRecord:
    """What the core takes from the vendored checker's record of a move once it is known to be the record of this check.
    Its stations, distances and volumes are rounded hints; its bounds are lowered by their rounding and the kernel's
    uncertainty."""

    def __init__(self):
        self.delivered = False     # the checker returned per-pair results
        self.problems = []         # why the record is not one for this check (M4): then nothing in it is used
        self.radius = None         # exact decimal: up to this distance the checker's distances are exact, above it they
                                   # are upper bounds (it measures only faces this near the swept box)
        self.bounds = {}           # (member, obstacle): exact lower bound of the distance over the whole stroke
        self.rows = {}             # (member, obstacle): the checker's own rows of this pair
        self.hints = []            # (station as written, member, obstacle, distance as written or None, field, the
                                   # checker's own names of the pair)
        self.volumes = []          # {"pair", "stations", "range", "overlap_mm3"}: common volumes the checker sampled

    def usable(self):
        return self.delivered and not self.problems


def _walk(x, path=""):
    """(path, value) of every number in a JSON-like value."""
    if isinstance(x, dict):
        for k, v in x.items():
            yield from _walk(v, f"{path}.{k}" if path else str(k))
    elif isinstance(x, (list, tuple)):
        for k, v in enumerate(x):
            yield from _walk(v, f"{path}[{k}]")
    elif isinstance(x, (int, float)) and not isinstance(x, bool):
        yield path, x


_AT = ("travel_mm", "s_from", "s_to")
_SPAN = ("bracket_mm", "bracket_from", "bracket_to", "attained_over_travel_mm", "attained_runs_travel_mm",
         "could_hide_violation_mm", "not_proven_above_band_mm")


def _checker_stations(x, path=""):
    """(path, station as written) of every station in the checker's record of the approach, the violations and the pairs."""
    if isinstance(x, dict):
        for k, v in x.items():
            q = f"{path}.{k}" if path else k
            if k in _AT:
                yield q, v
            elif k in _SPAN:
                yield from _walk(v, q)
            elif k == "profile" and isinstance(v, list):
                for n, row in enumerate(v):
                    yield f"{q}[{n}]", row[0] if isinstance(row, (list, tuple)) and row else None
            elif k not in ("dimension", "reasons"):
                yield from _checker_stations(v, q)
    elif isinstance(x, (list, tuple)):
        for n, v in enumerate(x):
            yield from _checker_stations(v, f"{path}[{n}]")


def checker_direction(u):
    """The direction as the checker holds it: the same vector divided by its binary length once more."""
    n = math.sqrt(sum(x * x for x in u))
    return [x / n for x in u] if n else list(u)


def checker_record(c, res, want, names=None):
    """The checker's record `res` of move `c`, checked and translated. `want`: the required (member, obstacle) pairs of the
    core's aliases; `names`: alias -> the checker's name of its solid (its path in the STEP file)."""
    rec = CheckerRecord()
    rows = res.get("pairs") if isinstance(res, dict) else None
    if not isinstance(rows, list) or not rows:
        return rec
    rec.delivered = True
    bad, names = rec.problems.append, names or {}
    stroke = Stroke(c.from_mm, c.to_mm)

    def part(k):
        return res[k] if isinstance(res.get(k), dict) else {}

    def key(a, b):
        return names.get(a, a), names.get(b, b)
    wrong = [q for q, v in _walk(res) if not is_number(v)]
    if wrong:
        bad(f"{len(wrong)} number(s) are not finite, first {wrong[0]}")
    # this move: direction, stroke (as the checker computes its end: from + (to - from)), requirement
    ends = [c.from_mm, c.from_mm + (c.to_mm - c.from_mm)]
    if part("motion").get("direction") != checker_direction(c.direction):
        bad("its direction is not the direction of this move")
    if part("motion").get("travel_mm") != ends or \
            [part("stroke").get("start_travel_mm"), part("stroke").get("end_travel_mm")] != ends:
        bad("its stroke is not the stroke of this move")
    if part("requirement").get("min_clearance_mm") != c.min_clearance_mm or \
            part("requirement").get("band_mm") != policy.sweep_band(c.band_mm):
        bad("its requirement is not the one handed to the checker for this move")
    # exactly the required ordered pairs, each once (two solids of different input files may share a name)
    if not all(isinstance(p, dict) and isinstance(p.get("moving"), str) and isinstance(p.get("obstacle"), str) for p in rows):
        bad("a row of it names no pair")
        return rec
    if any(p.get("requirement_mm", c.min_clearance_mm) != c.min_clearance_mm for p in rows):
        bad("the requirement of a row is not the one of this move")
    have = Counter((p["moving"], p["obstacle"]) for p in rows)
    need = Counter(key(a, b) for a, b in want)
    for label, diff in (("missing", need - have), ("repeated or not required", have - need)):
        if diff:
            bad(f"pair(s) {label}: " + ", ".join(sorted(f"{a} / {b}" for a, b in diff))[:200])
    for q, x in _checker_stations({k: res.get(k) for k in ("closest_approach", "first_violation", "contact_intervals")} |
                                  {"pairs": rows}):
        if stroke.from_record(x) is None:
            bad(f"{q} = {x!r} is not a station of the stroke (beyond the rounding of six decimals)")
            break
    margin = part("settings").get("margin")
    if is_number(margin) and margin >= 0:
        rec.radius = policy.add(c.min_clearance_mm, policy.sweep_band(c.band_mm), margin)
    if rec.radius is None:
        bad("its search radius cannot be told")
    for p in rows if rec.radius is not None else ():
        if why := unsupported(p, rec.radius):
            bad(f"pair {p.get('moving')} / {p.get('obstacle')}: {why}")
    if rec.problems:
        return rec
    by = {}
    for p in rows:
        by.setdefault((p.get("moving"), p.get("obstacle")), []).append(p)
    for a, b in want:
        mine = rec.rows[(a, b)] = by[key(a, b)]
        lows = [rounded_bound(p, stroke) for p in mine]
        if all(x is not None for x in lows):       # less the kernel's uncertainty as well (M5)
            rec.bounds[(a, b)] = policy.sub(min(lows), policy.DIST_UNC_MM)
        for p in mine:
            _pair_hints(rec, a, b, p, stroke)
    return rec


def unsupported(p, radius):
    """Why the poses in the checker's record of a pair do not carry the bound and the closest approach that it states, or None.
    Its rule: between two poses that follow each other no distance is below half of what theirs, counted up to its search
    radius, exceed the way between them; the bound is the least of all of these and of the distances themselves. The poses and
    the bound are written with 6 decimals: three half steps apart at most. (review rc2, C-R: a profile with a distance of 0, or
    with nothing but its two ends, stood beside a bound of 0.084 mm, and replay agreed.)"""
    rows, v = p.get("profile") or [], p.get("certified_lower_bound_mm")
    if isinstance(p.get("pruned"), dict) or not rows and v is None:
        return None
    if not isinstance(rows, list) or not all(isinstance(r, list) and len(r) == 2 and all(map(is_number, r)) for r in rows):
        return "its profile is not a list of stations and distances"
    if not rows:
        return "it states a bound and no pose that proves one"
    at, d = ([policy.exact(r[i]) for r in rows] for i in (0, 1))
    if any(b < a for a, b in zip(at, at[1:])) or min(d) < 0:
        return "the poses of its profile are out of order, or a distance is below 0"
    top = [min(x, radius) for x in d]
    lows = [policy.sub(policy.add(a, b), policy.sub(t, s)) / 2 for s, t, a, b in zip(at, at[1:], top, top[1:])]
    proven = max(min([*lows, *d]), policy.exact(0.0))
    if not is_number(v) or policy.sub(v, proven).copy_abs() > 3 * HALF + policy.exact(1e-9):
        return f"its poses prove {policy.st_text(float(proven))} mm over the way between them, and it states {v!r}"
    near = p.get("closest") if isinstance(p.get("closest"), dict) else {}
    if not is_number(near.get("distance_mm")) or policy.sub(near["distance_mm"], min(d)).copy_abs() > 2 * HALF:
        return (f"it gives {near.get('distance_mm')!r} mm as its closest approach, and the least distance of its poses is "
                f"{float(min(d))!r} mm")
    return None


def rounded_bound(p, stroke):
    """The pair's certified bound over the whole stroke as an exact decimal, lowered by its rounding: the bounding-box
    separation of a pruned pair (4 decimals), or the bound over every interval between the evaluated poses (6 decimals),
    provided no distance query failed and those poses run from one end of the stroke to the other (a query that failed on
    the way leaves them short, and the bound then says nothing about the rest). None when there is no such bound."""
    if isinstance(p.get("pruned"), dict):
        v, step = p["pruned"].get("bounding_box_lower_bound_mm"), policy.MOVE_PRUNE_ROUNDING_MM
    else:
        v, step = p.get("certified_lower_bound_mm"), HALF
        at = [row[0] for row in p.get("profile") or [] if isinstance(row, (list, tuple)) and row and is_number(row[0])]
        if any(isinstance(r, dict) and r.get("code") == "evaluation_failure" for r in p.get("reasons") or []) or not at or \
                policy.sub(at[0], stroke.s0).copy_abs() > HALF or policy.sub(at[-1], stroke.s1).copy_abs() > HALF:
            return None
    return policy.sub(v, step) if is_number(v) else None


def _pair_hints(rec, a, b, p, stroke):
    """The stations worth measuring again: the pair's closest approach, the start and the witness of every violation; and
    where the checker sampled a common volume."""
    def runs(k):
        return [v for v in p.get(k) or [] if isinstance(v, dict)]
    def hint(x, d, field):
        if is_number(x):
            rec.hints.append((x, a, b, d, field, (p.get("moving"), p.get("obstacle"))))
    cl = p.get("closest") if isinstance(p.get("closest"), dict) else {}
    seen = []
    hint(cl.get("travel_mm"), cl.get("distance_mm"), "closest approach")
    if is_number(cl.get("travel_mm")):
        if (cl.get("overlap_mm3") or 0) > policy.INTERFERENCE_MIN_MM3:
            seen.append((cl["travel_mm"], cl["travel_mm"], cl["overlap_mm3"]))
    for v in runs("violations"):
        hint(v.get("s_from"), None, "start of a violation")
        w = v.get("witness") if isinstance(v.get("witness"), dict) else {}
        hint(w.get("travel_mm"), w.get("distance_mm"), "witness of a violation")
    for v in runs("violations") + runs("contact_intervals"):
        if is_number(v.get("s_from")) and is_number(v.get("s_to")) and \
                (v.get("overlap_max") or 0) > policy.INTERFERENCE_MIN_MM3:
            seen.append((v["s_from"], v["s_to"], v["overlap_max"]))
    if seen:
        at = sorted({stroke.from_record(x) for lo, hi, _ in seen for x in (lo, hi)})
        rec.volumes.append({"pair": (a, b), "stations": at, "overlap_mm3": max(v for _, _, v in seen),
                            "range": stroke.enclose(min(x[0] for x in seen), max(x[1] for x in seen))})


def _cast_face():
    from OCP.TopoDS import TopoDS
    return getattr(TopoDS, "Face_s", None) or TopoDS.Face


# ====================================================================== the distance between two solids
class NoReading(Exception):
    """The kernel gave no usable answer (it failed, or cannot tell inside from outside): whatever needed it is withheld."""


PIECE_POINTS = 3           # points of a piece of boundary that are classified


def boundary_distance(a, b, threads=True):
    """(distance, point on a, point on b) by the checker's own kernel call, or None. threads=False: the same call on one
    thread."""
    if threads:
        from motioncheck.engine import _distance
        return _distance(a, b)
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.Extrema import Extrema_ExtFlag_MIN
    d = BRepExtrema_DistShapeShape()
    d.SetFlag(Extrema_ExtFlag_MIN)
    d.SetMultiThread(False)
    d.LoadS1(a)
    d.LoadS2(b)
    d.Perform()
    if not d.IsDone() or d.NbSolution() < 1:
        return None
    p, q = d.PointOnShape1(1), d.PointOnShape2(1)
    return d.Value(), (p.X(), p.Y(), p.Z()), (q.X(), q.Y(), q.Z())


def _parts(shape, kind):
    from OCP.TopExp import TopExp_Explorer
    out, e = [], TopExp_Explorer(shape, kind)
    while e.More():
        out.append(e.Current())
        e.Next()
    return out


def boundary_pieces(shape):
    """A few distinct points of every shell (connected piece of boundary) of a shape, outer shells and voids alike."""
    return closest.corners(shape, PIECE_POINTS)


def lies_in(points, shape):
    """Whether the piece of boundary these points belong to, which nowhere meets the boundary of `shape`, lies inside its
    material: one of them that does, False, or None when the kernel's classification is not conclusive (a point
    "on" the boundary or unknown, points that disagree, no point, no solid)."""
    from OCP.TopAbs import TopAbs_SOLID
    solids, sure = _parts(shape, TopAbs_SOLID), bool(points)
    for solid in solids:
        inside = closest.holds(solid, points)
        if inside:
            return inside
        sure = sure and inside is False
    return False if sure and solids else None


def shared_point(a, b):
    """For two shapes whose boundaries are apart: a point of one that lies inside the other, or None when they share none.
    If the shapes meet although their boundaries do not, a whole shell of one lies inside the other: a connected solid of a
    that meets b either lies in b with its boundary, or holds points of b and points outside it, hence a point of b's
    boundary and with it that whole shell. So a few points of every shell of each, classified against the other, decide.
    Raises NoReading when a classification is not conclusive."""
    doubt = False
    for x, y in ((a, b), (b, a)):
        pieces = boundary_pieces(x)
        doubt = doubt or not pieces
        for pts in pieces:
            inside = lies_in(pts, y)
            if inside:
                return pts[0] if inside is True else inside
            doubt = doubt or inside is None
    if doubt:
        raise NoReading("the kernel could not tell whether one solid lies inside the other")
    return None


def kernel_distance(a, b, points=True):
    """(distance, point on a, point on b) of two solids with flat faces and straight edges, as sets of points: 0 when they share a
    point. The kernel measures between boundaries. It looks for one solid inside the other only when the outer shape is a
    plain SOLID (a fused swept solid is a compound), and even then not when they are less than 0.001 mm apart (measured: 3.0 for
    a peg 3 mm inside a fused solid, 0.0005 for a block 0.0005 mm inside another). So a reading above the contact resolution
    stands only when neither shape has a piece inside the other (shared_point); otherwise the distance is 0. NoReading: the
    kernel gave no distance, or cannot tell inside from outside; then nothing is concluded. Nor does the kernel's word that one
    lies inside the other stand alone: a reading of 0 is measured again between the boundaries only, and if they are apart,
    shared_point decides.
    For a reading of 0 the points come from a single-threaded repeat: with threads it is any one of several places, whichever
    is finished first (measured: 3 different points in 400 calls). points=False: they are not wanted (a swept solid)."""
    def ask(threads, a=a, b=b):
        try:
            r = boundary_distance(a, b, threads)
        except Exception as e:  # noqa: BLE001 - reported, never turned into a verdict
            raise NoReading(f"the kernel's distance query failed ({type(e).__name__})")
        if r is None:
            raise NoReading("the kernel returned no distance")
        return r
    r = ask(True)
    if r[0] <= policy.DIST_RES_MM:
        between = ask(True, closest.skin(a), closest.skin(b))
        r = between if between[0] > policy.DIST_RES_MM else r
    if r[0] > policy.DIST_RES_MM:
        p = shared_point(a, b)
        return r if p is None else (0.0, p, p)
    if points and r[0] <= 0.0:
        again = ask(False)
        if again[0] <= 0.0:
            r = r[0], again[1], again[2]
    return r


def enough(line, need=None):
    """When may the search for a closest place end before its two bounds meet (closest.Search.closest)? When what is proven is
    within a twentieth of the way from the FAIL line to the distance d found, and settles the requirement if that distance does:
    `need`, the lower bound that a PASS takes."""
    line, need = max(float(line), 0.0), math.inf if need is None else policy.up(need)

    def low(d):
        near = d - 0.05 * abs(d - line)
        return near if d <= need else max(near, need)
    return low


def searched_distance(q, a, b, s=0.0, enough=None):
    """(distance, point on a, point on b, a proven lower bound of it, was the search finished?) of two solids of which one is
    curved, as sets of points: q, their closest.Search, with the first at the station s; a, b: the two there. `enough`:
    closest.Search.closest. NoReading: it is not certain whether one lies inside the other.
    The kernel's distance proves nothing. But a solid that cannot be bounded (an offset surface) has its reading, if its two
    points are on the two boundaries, so that it can show a violation, and no lower bound. And so has a pair for which it names
    two such points that are closer than what was proven (refuted)."""
    if not q.unknown:
        before = q.spent
        got = q.closest(s, s, enough=math.inf if enough is None else enough)
        if got["found_mm"] is None:
            raise NoReading("the search for the closest place found no two points")
        if got["found_mm"] > policy.DIST_RES_MM:
            p = q.within(s)
            if p is None:
                raise NoReading("it is not certain whether one solid lies inside the other")
            if p:
                return 0.0, p, p, 0.0, True
        if q.spent == before or not refuted(q, a, b, got["proven_mm"]):               # (or their boxes are that far apart)
            return got["found_mm"], got["point_a"], got["point_b"], got["proven_mm"], got["complete"]
    r = closest.witness(a, b)
    if r is None:
        raise NoReading("the kernel gave no distance between two points of the solids")
    return (*r, 0.0, False)


def refuted(q, a, b, low):
    """The kernel's (distance, point, point) of the solids a and b, when that is closer than `low`, which the search q has proven
    for them there; else None. Then that search is wrong about this pair, and from now on it counts as one that cannot be
    bounded."""
    r = closest.witness(a, b) if low > closest.CLASH_MM else None
    if r is None or r[0] >= low - closest.CLASH_MM:
        return None
    q.unknown = closest.CLASH
    return r


class Probe:
    def __init__(self, movers, obstacles, direction, budgets=None, stroke=None):
        """movers, obstacles: [(alias, TopoDS_Shape at the CAD pose)]; direction: the move's unit vector, used as
        given. `stroke`: the move's Stroke; every measuring function refuses a station outside it (M1). None: a static
        pair, which has only its CAD pose. `budgets` overrides the evaluation budgets (tests only; the product always
        uses BUDGETS). The two stroke ends of every pair have an allowance of their own ("stroke_ends")."""
        self.stroke = stroke
        self.u = tuple(float(x) for x in direction)
        self.movers, self.obstacles = list(movers), list(obstacles)
        self.budget = dict(BUDGETS, **(budgets or {}), stroke_ends=2 * len(self.movers) * len(self.obstacles))
        self.n = {"distance": 0, "volume": 0, "sweep": 0, "stroke_ends": 0}
        self._d, self._v, self._sw, self._swd, self._swv, self._front, self._curved, self._low = {}, {}, {}, {}, {}, {}, {}, {}
        self.boolean_failures = 0       # zero Boolean results contradicted by translated copies (zero_check)
        self.enough = enough(0.0)       # when a search for a closest place may end

    # ------------------------------------------------------------------ bookkeeping
    def _spend(self, what):
        self.n[what] += 1
        if self.n[what] > self.budget[what]:
            self.n[what] = self.budget[what]
            raise Budget(f"{self.budget[what]} {what} evaluations")

    def at(self, s):
        """The station as measured: inside the stroke, or refused."""
        return float(s) if self.stroke is None else self.stroke.admit(s)

    def pairs(self):
        """Every pair, in the order of the names: the order of the input's lists changes nothing (M7)."""
        return sorted(((i, j) for i in range(len(self.movers)) for j in range(len(self.obstacles))),
                      key=lambda ij: self.names(*ij))

    def index(self, a, b):
        ia = next((i for i, m in enumerate(self.movers) if m[0] == a), None)
        jb = next((j for j, o in enumerate(self.obstacles) if o[0] == b), None)
        return None if ia is None or jb is None else (ia, jb)

    def names(self, i, j):
        return self.movers[i][0], self.obstacles[j][0]

    def _moved(self, shape, s):
        from OCP.gp import gp_Trsf, gp_Vec
        from OCP.TopLoc import TopLoc_Location
        t = gp_Trsf()
        t.SetTranslation(gp_Vec(self.u[0] * s, self.u[1] * s, self.u[2] * s))
        return shape.Moved(TopLoc_Location(t))

    # ------------------------------------------------------------------ station measurements
    def pair(self, s, i, j, what="distance"):
        """(distance, point on mover, point on obstacle) at station s."""
        key = (self.at(s), i, j)
        if key not in self._d:
            self._spend(what)
            q, a, b = self.curved(i, j), self._moved(self.movers[i][1], key[0]), self.obstacles[j][1]
            if q is None:
                r = kernel_distance(a, b)
            else:
                r = searched_distance(q, a, b, key[0], self.enough)
                if not q.unknown:
                    self._low[key] = r[3]
            self._d[key] = (float(r[0]), list(r[1]), list(r[2]))
        return self._d[key]

    def D(self, s, i, j):
        return self.pair(s, i, j)[0]

    def curved(self, i, j):
        """The search for the closest place of this pair (closest.py), or None when both solids have flat faces and straight edges
        only: there the kernel's own distance is a closed form."""
        if (i, j) not in self._curved:
            self._curved[i, j] = closest.pair(self.movers[i][1], self.obstacles[j][1], self.u)
        return self._curved[i, j]

    def search(self, i, j):
        """The same for the marches: None also for a pair that cannot be bounded. They then go by the kernel's readings, to find a
        violation if there is one."""
        q = self.curved(i, j)
        return None if q is None or q.unknown else q

    def least(self, s, i, j):
        """Exact: the true distance at station s is at least this, by the reading and its uncertainty or by the search's proof. (Of
        a pair that cannot be bounded: a guess, to find the way with; _withhold takes back what rests on it.)"""
        d, key = self.D(s, i, j), (self.at(s), i, j)
        if key not in self._low:
            return policy.true_at_least(d)
        return policy.exact(0.0 if d <= policy.DIST_RES_MM else policy.down(policy.exact(max(self._low[key], 0.0))))

    def take(self, s, i, j, place):
        """Take in a real distance (d, point, point) that the search found at station s, when it is below the reading there."""
        key = (self.at(s), i, j)
        if key not in self._d or place[0] < self._d[key][0]:
            self._d[key] = (float(place[0]), list(place[1]), list(place[2]))
            self._low[key] = min(self._low.get(key, 0.0), float(place[0]))

    def common(self, s, i, j):
        """(kernel common volume, centroid or None) of mover i at station s and obstacle j."""
        key = (self.at(s), i, j)
        if key not in self._v:
            self._spend("volume")
            self._v[key] = self._common(self._moved(self.movers[i][1], key[0]), self.obstacles[j][1])
        return self._v[key]

    def volume(self, s, i, j):
        return self.common(s, i, j)[0]

    def face_terms(self, x):
        """[(area, unit outward normal or None)] for every face of x: None for a face that is not planar."""
        from OCP.BRepAdaptor import BRepAdaptor_Surface
        from OCP.BRepGProp import BRepGProp, BRepGProp_Face
        from OCP.GeomAbs import GeomAbs_Plane
        from OCP.GProp import GProp_GProps
        from OCP.gp import gp_Pnt, gp_Vec
        from OCP.TopAbs import TopAbs_FACE
        from OCP.TopExp import TopExp_Explorer
        as_face = _cast_face()
        out = []
        e = TopExp_Explorer(x, TopAbs_FACE)
        while e.More():
            f = as_face(e.Current())
            e.Next()
            g = GProp_GProps()
            BRepGProp.SurfaceProperties_s(f, g)
            area = abs(float(g.Mass()))
            n = None
            if BRepAdaptor_Surface(f, True).GetType() == GeomAbs_Plane:
                gf = BRepGProp_Face(f)
                u0, u1, v0, v1 = gf.Bounds()
                p, vec = gp_Pnt(), gp_Vec()
                gf.Normal((u0 + u1) / 2, (v0 + v1) / 2, p, vec)
                m = vec.Magnitude()
                if m > 0.0:
                    n = (vec.X() / m, vec.Y() / m, vec.Z() / m)
            out.append((area, n))
        return out

    def zero_check(self, x, obstacle, what):
        """A kernel common volume at or below the cutoff is used as an exclusion only after this check (measured
        failure mode, docs/DATA_MODEL.md section 5: with a pair of parallel faces nearly flush, about 3e-7..5e-7 mm
        apart, Common, Cut and Fuse all returned 0 for a 1.8 mm3 overlap). For a translation t (|t| = JITTER, unit t^):
            (X + t) n O  is contained in  (X n O) U ((X + t) minus X),   so   V(X n O) >= V((X + t) n O) - V((X + t) - X).
        A point p of (X + t) minus X has p - t in X and p outside X: the segment from p - t to p leaves X through a
        boundary point q where t^ points outward, so p lies in the prism q + [0, 1] t of a face F through q. Hence
            V((X + t) - X) <= |t| * W(X, t^),   W = sum over planar faces of area * max(0, n . t^)
                                                     + the full area of every face that is not planar
        (a prism of a planar face has volume |t| area (n . t^); of any face at most |t| area). The sum counts every
        face a ray can leave through, so it holds for non-convex solids (Phase 16 rc2, review rc1 C1: a bounding-box
        projection counted a comb's four fingers once and produced a false bound). The copy's own kernel volume is
        taken low by VOL_REL_ERR (the largest relative volume error measured). Three copies along x, y and z move every
        face pair at least JITTER / sqrt(3) along its normal, out of the failure band. If one of them proves
        V(X n O) > the cutoff, returns that lower bound; otherwise None (the zero stands as the kernel's answer, still
        resolution-limited). The bound also resolves some interpenetrations below the kernel's own resolution."""
        from OCP.gp import gp_Trsf, gp_Vec
        from OCP.TopLoc import TopLoc_Location
        terms = self.face_terms(x)
        best = None
        for k in range(3):
            that = tuple(1.0 if i == k else 0.0 for i in range(3))
            w = sum(area if n is None else area * max(0.0, n[k]) for area, n in terms) * (1.0 + 1e-9)
            self._spend(what)
            tr = gp_Trsf()
            tr.SetTranslation(gp_Vec(*(JITTER * c for c in that)))
            vk = self._common(x.Moved(TopLoc_Location(tr)), obstacle)[0]
            lb = vk * (1.0 - VOL_REL_ERR) - JITTER * w
            if lb > policy.INTERFERENCE_MIN_MM3 and (best is None or lb > best):
                best = lb
        if best is not None:
            self.boolean_failures += 1
        return best

    @staticmethod
    def _common(a, b):
        """Common volume and centroid. Non-destructive: the Boolean must not change the inputs. In its default mode
        it may raise the tolerance of the arguments' edges (measured: a pin's edges 1e-7 -> 1.1e-6 after near-touch
        calls), after which every later Boolean on that solid returned 0 even 1e-2 mm deep; the result would then
        depend on the history of earlier calls."""
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
        from OCP.BRepGProp import BRepGProp
        from OCP.collections import List_TopoDS_Shape
        from OCP.GProp import GProp_GProps
        la, lb = List_TopoDS_Shape(), List_TopoDS_Shape()
        la.Append(a)
        lb.Append(b)
        op = BRepAlgoAPI_Common()
        op.SetArguments(la)
        op.SetTools(lb)
        op.SetNonDestructive(True)
        op.Build()
        if not op.IsDone():
            raise NoReading("the kernel could not compute a common volume")
        g = GProp_GProps()
        BRepGProp.VolumeProperties_s(op.Shape(), g)
        v = abs(float(g.Mass()))
        c = None
        if v > 0.0:
            p = g.CentreOfMass()
            c = [p.X(), p.Y(), p.Z()]
        return v, c

    # ------------------------------------------------------------------ swept solids
    def front_faces(self, i):
        """The planar faces of mover i whose outward normal has n . u > PAR_EPS (CAD pose). Raises SweepUnsupported
        for a face that is neither planar nor a cylinder parallel to the motion."""
        if i not in self._front:
            from OCP.BRepAdaptor import BRepAdaptor_Surface
            from OCP.BRepGProp import BRepGProp_Face
            from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Plane
            from OCP.gp import gp_Pnt, gp_Vec
            from OCP.TopAbs import TopAbs_FACE
            from OCP.TopExp import TopExp_Explorer
            as_face = _cast_face()
            out, bad = [], None
            e = TopExp_Explorer(self.movers[i][1], TopAbs_FACE)
            while e.More():
                f = as_face(e.Current())
                e.Next()
                ad = BRepAdaptor_Surface(f, True)
                kind = ad.GetType()
                if kind == GeomAbs_Plane:
                    gf = BRepGProp_Face(f)
                    u0, u1, v0, v1 = gf.Bounds()
                    p, n = gp_Pnt(), gp_Vec()
                    gf.Normal((u0 + u1) / 2, (v0 + v1) / 2, p, n)
                    m = n.Magnitude()
                    if m <= 0.0:
                        bad = "a planar face without a normal"
                        break
                    dot = (n.X() * self.u[0] + n.Y() * self.u[1] + n.Z() * self.u[2]) / m
                    if dot > PAR_EPS:
                        out.append(f)
                elif kind == GeomAbs_Cylinder:
                    a = ad.Cylinder().Axis().Direction()
                    cx = (a.Y() * self.u[2] - a.Z() * self.u[1], a.Z() * self.u[0] - a.X() * self.u[2],
                          a.X() * self.u[1] - a.Y() * self.u[0])
                    if max(abs(x) for x in cx) > PAR_EPS:
                        bad = "a cylindrical face not parallel to the motion"
                        break
                else:
                    bad = f"a {str(kind).rsplit('_', 1)[-1].lower()} face"
                    break
            self._front[i] = (out, bad)
        out, bad = self._front[i]
        if bad:
            raise SweepUnsupported(f"{self.movers[i][0]} has {bad}: the swept-solid exclusion supports planar faces "
                                   "and cylinders parallel to the motion only")
        return out

    def supported(self, i):
        try:
            self.front_faces(i)
            return True
        except SweepUnsupported:
            return False

    def sweep(self, a, b, i):
        """The solid swept by mover i over stations [a, b] (A(a) fused with the prism of every front face)."""
        a, b = self.at(a), self.at(b)
        key = (a, b, i)
        if key not in self._sw:
            faces = self.front_faces(i)
            if b - a < SWEEP_MIN:
                raise SweepUnsupported(f"no swept solid over an interval shorter than {SWEEP_MIN:g} mm")
            try:
                self._sw[key] = self._build_sweep(a, b, i, faces)
            except SweepUnsupported:
                raise
            except Exception as e:  # noqa: BLE001 - a kernel failure withholds the sweep, never a verdict
                raise SweepUnsupported(f"the kernel could not build the swept solid ({type(e).__name__})")
        return self._sw[key]

    def _build_sweep(self, a, b, i, faces):
        """A(a) fused with the prism of every front face over (b - a) u."""
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
        from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
        from OCP.collections import List_TopoDS_Shape
        from OCP.gp import gp_Vec
        base = self._moved(self.movers[i][1], a)
        v = gp_Vec(*((b - a) * x for x in self.u))
        tools = List_TopoDS_Shape()
        for f in faces:
            pm = BRepPrimAPI_MakePrism(self._moved(f, a), v, False, True)
            if not pm.IsDone():
                raise SweepUnsupported("the kernel could not build a face prism")
            tools.Append(pm.Shape())
        if tools.Size() == 0:
            return base
        args = List_TopoDS_Shape()
        args.Append(base)
        op = BRepAlgoAPI_Fuse()
        op.SetArguments(args)
        op.SetTools(tools)
        op.SetNonDestructive(True)
        op.Build()
        if not op.IsDone():
            raise SweepUnsupported("the kernel could not fuse the swept solid")
        return op.Shape()

    def sweep_dist(self, a, b, i, j):
        key = (float(a), float(b), i, j)
        if key not in self._swd:
            sw = self.sweep(a, b, i)
            self._spend("sweep")
            try:
                r = kernel_distance(sw, self.obstacles[j][1], points=False)
            except NoReading as e:
                raise SweepUnsupported(f"{e} (swept solid)")
            self._swd[key] = float(r[0])
        return self._swd[key]

    def sweep_vol(self, a, b, i, j):
        """Kernel common volume of the swept solid and obstacle j; a zero is checked (zero_check) before it can be
        used to exclude the interval: a contradicted zero is replaced by the proven lower bound (above the cutoff)."""
        key = (float(a), float(b), i, j)
        if key not in self._swv:
            sw = self.sweep(a, b, i)
            self._spend("sweep")
            v = self._common(sw, self.obstacles[j][1])[0]
            if v <= policy.INTERFERENCE_MIN_MM3:
                lb = self.zero_check(sw, self.obstacles[j][1], "sweep")
                if lb is not None:
                    v = lb
            self._swv[key] = v
        return self._swv[key]

    def station_lower_bound(self, s, i, j):
        """A proven lower bound of the common volume at station s when the kernel's own value there is a zero that
        translated copies contradict (zero_check), else None."""
        s = self.at(s)
        if self.volume(s, i, j) > policy.INTERFERENCE_MIN_MM3:
            return None
        return self.zero_check(self._moved(self.movers[i][1], s), self.obstacles[j][1], "volume")


# ====================================================================== per-pair analysis
CURVED_NOTE = "the search for the closest place on curved parts ended there without a proof"


class PairState:
    def __init__(self, i, j, s0, s1, names=("", "")):
        self.i, self.j, self.s0, self.s1, self.names = i, j, s0, s1, names
        self.sep_to = None            # every station in [s0, sep_to) is proven separated (contact march)
        self.contact = None           # first station within distance resolution of contact
        self.witness = None           # earliest resolved interpenetration {s, volume, location, lo_v}
        self.unresolved = []          # [{"range_mm": [a, b], "why": code, "note": text}]
        self.excluded = []            # [{"range_mm": [a, b], "basis": text}] (contact stretches without resolved volume)
        self.done_to = s0             # the contact/volume analysis reached this station
        self.above_to = None          # every station in [s0, above_to) is certified at or above the FAIL line
        self.below = None             # first station definitely below the FAIL line {s, d}
        self.thr_done_to = s0
        self.skipped = None           # why the pair was not analyzed (certified clear by the checker's bound)
        self.sampled = None           # where the checker sampled a common volume of this pair (CheckerRecord.volumes)
        self.copied = None            # a witness there from a translated copy (the kernel's own Boolean reading 0)
        # Phase 16 rc2 (review rc1 C3): every station in [s0, out_to) is certified at a true distance above
        # policy.CONTACT_OUT_MM, so no reading there can fall within the contact resolution; the contact event's lower
        # end. A station or jump not certified at that level closes the cover for good.
        self.out_to, self.out_open = s0, True

    def out_cover(self, a, b):
        """[a, b] is certified outside the contact resolution: extend the continuous cover from s0 if it reaches a."""
        if self.out_open:
            if a <= self.out_to:
                self.out_to = max(self.out_to, b)
            else:
                self.out_open = False

    def out_station(self, s, d):
        r = policy.sub(policy.true_at_least(d), OUT)
        if r > 0:
            self.out_cover(policy.up(policy.sub(s, r)), reach(s, r, self.s1))
        elif self.out_to < s:
            self.out_open = False

    def out_jump(self, s, b, sd):
        if policy.true_at_least(sd) > OUT:
            self.out_cover(s, b)
        elif self.out_to < b:
            self.out_open = False

    def touch(self, s, d):
        """A reading within the contact resolution: the earliest one is the contact event's witness."""
        if self.contact is None or s < self.contact["s"]:
            self.contact = {"s": s, "distance_mm": d}

    def unres(self, a, b, why, note, march="contact", **fields):
        """march: "contact" (contact / volume analysis) or "fail_line" (the FAIL-line march); fields: disclosures."""
        if b < a:
            a, b = b, a
        self.unresolved.append({"range_mm": [a, b], "why": why, "analysis": march, "note": note, **fields})


def _stretch_end(pr, st, s):
    """From a station s in contact (or near contact), the first station t > s from which separation is certified
    again (kernel distance above the resolution and a certified step of at least STEP_MIN), or the end of the stroke.
    Stations are placed at s + STEP_MIN * 2^k, then the end is tightened by bisection; whatever lies before t stays in
    the contact stretch (a conservative label)."""
    i, j, s1 = st.i, st.j, st.s1

    def clear(t):
        d = pr.D(t, i, j)
        if d <= policy.DIST_RES_MM:
            st.touch(t, d)
            return False
        return policy.down(pr.least(t, i, j)) >= STEP_MIN
    h, last = STEP_MIN, s
    while True:
        t = min(s + h, s1)
        if clear(t):
            break
        last = t
        if t >= s1:
            return s1
        h *= 2.0
    lo, hi = last, t
    for _ in range(REFINE):
        if hi - lo <= STEP_MIN:
            break
        m = (lo + hi) / 2
        d = pr.D(m, i, j)
        if d <= policy.DIST_RES_MM:
            st.touch(m, d)
            lo = m
        elif policy.down(pr.least(m, i, j)) >= STEP_MIN:
            hi = m                                  # clearly separated: the march certifies onwards from here
        else:
            lo = m
    return hi


def _subcut(pr, i, j, a, b):
    """Phase 16 rc3 (review rc2 C2): measured common volumes in [a, b] that are positive but not above the cutoff, for
    disclosure: (fields, text). A zero Boolean is not one of them; neither bounds an overlap's depth."""
    cut = policy.INTERFERENCE_MIN_MM3
    st_v = max(((v, s) for (s, ii, jj), (v, _) in pr._v.items() if ii == i and jj == j and a - 1e-12 <= s <= b + 1e-12
                and 0.0 < v <= cut), default=None)
    sw_v = max((v for (x, y, ii, jj), v in pr._swv.items() if ii == i and jj == j and a - 1e-12 <= x and y <= b + 1e-12
                and 0.0 < v <= cut), default=None)
    fields, txt = {}, []
    if st_v:
        fields.update(sub_cutoff_station_volume_mm3=st_v[0], sub_cutoff_station_s_mm=st_v[1])
        txt.append(f"a kernel common volume of {policy.vol_text(st_v[0])} was measured at s = "
                   f"{policy.st_text(st_v[1])} mm")
    if sw_v:
        fields.update(sub_cutoff_swept_volume_mm3=sw_v)
        txt.append(f"the swept solid shares a kernel common volume of up to {policy.vol_text(sw_v)} with the obstacle")
    return fields, ("; " + " and ".join(txt) + " (not above the cutoff: disclosed, not counted; a small volume bounds "
                    "no overlap depth)") if txt else ""


UNRES_NOTE = ("the solids are within the distance resolution of contact; no interference is counted where the swept "
              "solid's common volume with the obstacle is not above the volume cutoff (a zero is not proof of no "
              "overlap, and a volume at or below the cutoff bounds no depth): an overlap there can neither be "
              "confirmed nor excluded as interference")


def _point_volume(pr, st, a, b):
    """A contact stretch shorter than the shortest swept solid (typically contact at an end of the stroke): actual
    stations only (Phase 16 rc3, review rc2 C3). A witness when a station's kernel volume, or a translated-copy lower
    bound, is above the cutoff; otherwise the stretch is unresolved, with any sub-cutoff volume disclosed."""
    i, j = st.i, st.j
    cut = policy.INTERFERENCE_MIN_MM3
    pts = sorted({a, b})
    for t in pts:
        v, c = pr.common(t, i, j)
        if v > cut:
            return {"s": t, "volume": v, "location": c, "lo_v": None, "stretch": [a, b], "source": "kernel"}
    for t in pts:
        lb = pr.station_lower_bound(t, i, j)
        if lb is not None:
            return {"s": t, "volume": lb, "location": None, "lo_v": None, "stretch": [a, b],
                    "source": "translated_copy"}
    fields, txt = _subcut(pr, i, j, a, b)
    st.unres(a, b, "contact_within_resolution", "the solids are within the distance resolution of contact at the "
             "stations of this stretch and the kernel counts no common volume above the cutoff there; an overlap the "
             "kernel does not resolve (a zero is not proof of no overlap), or one at or below the cutoff, can neither be "
             "confirmed nor excluded" + txt, **fields)
    return None


def _locate_volume(pr, st, a, b):
    """Leftmost resolved interpenetration in the contact stretch [a, b] by swept solids (exact upper bounds of every
    station's common volume) and station witnesses. Records exclusions and unresolved leaves on `st`. Returns the
    witness dict or None."""
    i, j, q = st.i, st.j, pr.search(st.i, st.j)
    cut = policy.INTERFERENCE_MIN_MM3
    if q.keeps(a, b, APART_MM) if q is not None else pr.sweep_dist(a, b, i, j) > policy.DIST_RES_MM:
        return "separated"
    excl = []                                   # excluded sub-intervals of [a, b], in order

    def search(x, y):
        if pr.sweep_vol(x, y, i, j) <= cut:
            excl.append([x, y])
            return None
        if y - x <= LEAF:
            for t in (x, (x + y) / 2, y):
                v, c = pr.common(t, i, j)
                if v > cut:
                    return {"s": t, "leaf": [x, y]}
            for t in (x, (x + y) / 2, y):
                lb = pr.station_lower_bound(t, i, j)
                if lb is not None:
                    return {"s": t, "leaf": [x, y], "lower_bound": lb}
            st.unres(x, y, "unwitnessed_sweep_volume", "the swept solid shares a volume above the cutoff with the "
                                                        "obstacle, but no station evaluated here resolves it")
            return None
        m = (x + y) / 2
        return search(x, m) or search(m, y)
    w = search(a, b)
    # everything excluded before the witness (or the whole stretch) is contact within resolution: no resolved
    # interpenetration, which is not "no overlap"
    lo_v = a
    for x, y in excl:
        if x <= lo_v + 1e-15 and y > lo_v:
            lo_v = y
    if w is None:
        if excl:
            st.excluded.append({"range_mm": [a, b], "basis": "swept solid: no common volume above the cutoff"})
        if any(0.0 < pr._swv.get((float(x), float(y), i, j), 0.0) for x, y in excl):
            pr.common(a, i, j)                      # a sub-cutoff swept volume: measure the pose itself, for disclosure
        fields, txt = _subcut(pr, i, j, a, b)
        st.unres(a, b, "contact_within_resolution", UNRES_NOTE + txt, **fields)
        return None
    if w.get("lower_bound") is not None:
        # the kernel's Boolean failed at the witness pose; translated copies prove a common volume of at least this
        fields, txt = _subcut(pr, i, j, a, w["s"])
        if w["s"] > a:
            st.unres(a, w["s"], "contact_within_resolution",
                     "contact within the distance resolution before a witnessed interpenetration (its volume is a proven "
                     "lower bound from a translated copy: the kernel's own Boolean reads 0 at that pose)" + txt, **fields)
        return {"s": w["s"], "volume": w["lower_bound"], "location": None, "lo_v": a, "stretch": [a, b],
                "source": "translated_copy"}
    # tighten [lo_v, s_w]: lower end advanced by swept-solid exclusion, witness lowered by actual stations
    s_w = w["s"]
    lo_v = min(lo_v, s_w)
    for _ in range(REFINE):
        if s_w - lo_v <= 1e-9:
            break
        m = (lo_v + s_w) / 2
        if m <= lo_v or m >= s_w:
            break
        try:
            excluded = m - lo_v >= SWEEP_MIN and pr.sweep_vol(lo_v, m, i, j) <= cut
        except SweepUnsupported:
            excluded = False
        if excluded:
            lo_v = m
        elif pr.volume(m, i, j) > cut:
            s_w = m
        else:
            break
    v, c = pr.common(s_w, i, j)
    if lo_v > a:
        fields, txt = _subcut(pr, i, j, a, lo_v)
        st.unres(a, lo_v, "contact_within_resolution", UNRES_NOTE + " (before the first witnessed interpenetration)" +
                 txt, **fields)
    return {"s": s_w, "volume": v, "location": c, "lo_v": lo_v, "stretch": [a, b], "source": "kernel"}


def _ladder_volume(pr, st, a, b):
    """Where the swept solid is not supported: look for a witness at stations a + LADDER0 * 2^k (k = 0, 1, ...) and
    at the stretch end. Sampling: it can witness, it never excludes. Returns the witness dict or None."""
    i, j = st.i, st.j
    cut = policy.INTERFERENCE_MIN_MM3
    h, prev = LADDER0, a
    t = a
    while True:
        v, c = pr.common(t, i, j)
        if v > cut:
            lo, hi = prev, t
            for _ in range(REFINE):
                if hi - lo <= 1e-9:
                    break
                m = (lo + hi) / 2
                if pr.volume(m, i, j) > cut:
                    hi = m
                else:
                    lo = m
            v, c = pr.common(hi, i, j)
            return {"s": hi, "volume": v, "location": c, "lo_v": None, "stretch": [a, b], "sampled": True,
                    "source": "kernel"}
        if t >= b:
            return None
        prev, t = t, min(b, a + h)
        h *= 2.0


def analyze_contact(pr, st):
    """Contact march of one pair over its stroke: separation proven by certified distance tracing and swept-solid
    jumps, or by the search of a pair with curved parts; contact stretches handed to the volume analysis. Stops at the
    pair's first witnessed interpenetration."""
    i, j, s1, q = st.i, st.j, st.s1, pr.search(st.i, st.j)
    s = st.s0
    jump = JUMP0
    st.sep_to = None
    while True:
        # Phase 16 rc3 (review rc2 C3): both stroke ends are evaluated; a step that lands on the end station is
        # followed by a reading there, so a contact within resolution at the end is never lost
        d = pr.D(s, i, j)
        if q is None:
            st.out_station(s, d)
        elif d > policy.DIST_RES_MM and s < s1:
            # apart at s, and neither inside the other: that stays so as long as the boundaries keep apart
            lo, hi, place = q.first(s, s1, APART_MM, lambda x: x <= policy.DIST_RES_MM, FINE_MM)
            st.out_cover(s, lo)
            s = st.done_to = lo
            if hi is not None:
                pr.pair(hi, i, j)
                pr.take(hi, i, j, place)
                st.touch(hi, pr.D(hi, i, j))
            elif lo >= s1:
                break
            elif pr.D(lo, i, j) > 10 * APART_MM or q.spent > 4 * closest.WORK:           # no contact there: no more work
                st.sep_to = lo if st.sep_to is None else st.sep_to
                st.out_open = False
                st.unres(lo, s1, "curved", CURVED_NOTE)
                st.done_to = s1
                return
        elif d > policy.DIST_RES_MM and pr.least(s, i, j) > OUT:
            st.out_cover(s, s)
            break
        if q is None and d > policy.DIST_RES_MM:
            if s >= s1:
                break
            sure = policy.true_at_least(d)              # exact: every station within this of s is at a positive distance
            r = float(sure)                             # for the choice of method only
            if r < JUMP_SHARE * (s1 - s) and pr.supported(i):
                # a certified step short against the rest of the stroke: try the swept solid first (exact interval
                # minimum; parallel sliding at a small gap would otherwise take one station per gap length)
                h = max(jump, 4.0 * r)
                b = min(s + h, s1)
                try:
                    far = b - s >= SWEEP_MIN and pr.sweep_dist(s, b, i, j) > policy.DIST_RES_MM
                except SweepUnsupported:
                    far = False
                if far:
                    st.out_jump(s, b, pr.sweep_dist(s, b, i, j))
                    s = b
                    jump = min(2.0 * h, max(s1 - s, JUMP0))
                    st.done_to = s
                    continue
                jump = max(jump / 4.0, JUMP0)
            if r >= STEP_MIN:
                s = reach(s, sure, s1)
                st.done_to = s
                continue
            if pr.supported(i):
                stepped = False
                h = jump
                while h >= STEP_MIN:
                    b = min(s + h, s1)
                    try:
                        far = b - s >= SWEEP_MIN and pr.sweep_dist(s, b, i, j) > policy.DIST_RES_MM
                    except SweepUnsupported:
                        far = False
                    if far:
                        st.out_jump(s, b, pr.sweep_dist(s, b, i, j))
                        s, stepped = b, True
                        jump = min(2.0 * h, max(s1 - s, STEP_MIN))
                        break
                    h /= 8.0
                if stepped:
                    st.done_to = s
                    continue
        elif d <= policy.DIST_RES_MM:
            st.touch(s, d)
        # contact (or near contact) at s: the separated cover ends here, and so does the out-of-resolution cover
        if st.sep_to is None:
            st.sep_to = s
        st.out_open = False
        e = _stretch_end(pr, st, s)
        if e - s < SWEEP_MIN:
            w = _point_volume(pr, st, s, e)
        elif pr.supported(i):
            try:
                w = _locate_volume(pr, st, s, e)
            except SweepUnsupported as ex:
                st.unres(s, e, "sweep_failed", str(ex))
                w = _ladder_volume(pr, st, s, e)
        else:
            note = "the swept solid is not supported for this member"
            try:
                pr.front_faces(i)
            except SweepUnsupported as ex:
                note = str(ex)
            w = _ladder_volume(pr, st, s, e)
            upto = w["s"] if isinstance(w, dict) else e
            st.unres(s, upto, "sweep_unsupported", note + "; stations were sampled for a witness (sampling never "
                                                          "excludes an interval)")
        if w == "separated":
            if st.sep_to == s:
                st.sep_to = None                  # the swept solid proved the whole stretch separated
            s = e
            st.done_to = s
            continue
        if w:
            st.witness = w
            st.done_to = w["s"]
            return
        st.done_to = e
        if e >= s1:
            break
        s = e
    if st.sep_to is None:
        st.sep_to = s1
    st.done_to = s1


def analyze_threshold(pr, st, level):
    """Certified march at the FAIL line `level` (an exact decimal > 0): every station is proven at or above it (station
    distance, swept solid, or the search of a pair with curved parts) until the first station definitely below it. Near-line
    stretches are unresolved."""
    i, j, s1, q = st.i, st.j, st.s1, pr.search(st.i, st.j)
    s = st.s0
    jump = JUMP0
    st.above_to = None
    while s <= s1:
        d = pr.D(s, i, j)
        if policy.is_below(d, level):
            st.below = {"s": s, "distance_mm": d}
            if st.above_to is None:
                st.above_to = s
            st.thr_done_to = s
            return
        sure = policy.sub(pr.least(s, i, j), level)          # exact: every station within this of s is at or above the line
        r = float(sure)                                    # for the choice of method only
        if s >= s1:
            break
        if q is not None:
            lo, hi, place = q.first(s, s1, policy.up(level), lambda x: policy.is_below(x, level), FINE_MM)
            s = st.thr_done_to = lo
            if hi is not None:
                pr.pair(hi, i, j)
                pr.take(hi, i, j, place)
                if st.above_to is None:
                    st.above_to = lo
                st.below = {"s": hi, "distance_mm": pr.D(hi, i, j)}
                st.thr_done_to = hi
                return
            if lo >= s1:
                break
            if pr.D(lo, i, j) - float(level) > 1e-4 or q.spent > 4 * closest.WORK:       # not near the line: no more work
                st.above_to = lo if st.above_to is None else st.above_to
                st.unres(lo, s1, "curved", CURVED_NOTE, "fail_line")
                st.thr_done_to = s1
                return
        if q is None and STEP_MIN <= r < JUMP_SHARE * (s1 - s) and pr.supported(i):
            # try the swept solid first (exact interval minimum) when the certified step is short against the stroke
            h = max(jump, 4.0 * r)
            b = min(s + h, s1)
            try:
                sd = pr.sweep_dist(s, b, i, j) if b - s >= SWEEP_MIN else None
            except SweepUnsupported:
                sd = None
            if sd is not None and policy.is_at_least(sd, level):
                s = b
                jump = min(2.0 * h, max(s1 - s, JUMP0))
                st.thr_done_to = s
                continue
            jump = max(jump / 4.0, JUMP0)
        if q is None and r >= STEP_MIN:
            s = reach(s, sure, s1)
            st.thr_done_to = s
            continue
        if q is None and pr.supported(i):
            h, moved = jump, False
            while h >= STEP_MIN:
                b = min(s + h, s1)
                try:
                    sd = pr.sweep_dist(s, b, i, j) if b - s >= SWEEP_MIN else None
                except SweepUnsupported:
                    sd = None
                if sd is None:
                    break
                if policy.is_at_least(sd, level):
                    s, moved = b, True
                    jump = min(2.0 * h, max(s1 - s, STEP_MIN))
                    break
                if policy.is_below(sd, level):
                    # a definite violation lies in [s, b]: actual stations, left to right, then a bracket
                    hit = None
                    for k in range(1, 65):
                        t = b if k == 64 else min(b, s + (b - s) * k / 64.0)
                        if policy.is_below(pr.D(t, i, j), level):
                            hit = t
                            break
                    if hit is not None:
                        lo, hi = s, hit
                        for _ in range(REFINE):
                            if hi - lo <= 1e-9:
                                break
                            m = (lo + hi) / 2
                            if policy.is_below(pr.D(m, i, j), level):
                                hi = m
                                continue
                            try:
                                ok = m - lo >= SWEEP_MIN and policy.is_at_least(pr.sweep_dist(lo, m, i, j), level)
                            except SweepUnsupported:
                                ok = False
                            if ok:
                                lo = m
                            else:
                                break
                        if st.above_to is None:
                            st.above_to = lo
                        st.below = {"s": hi, "distance_mm": pr.D(hi, i, j)}
                        st.thr_done_to = hi
                        return
                    break
                h /= 8.0
            if moved:
                st.thr_done_to = s
                continue
        # near the line (within the distance uncertainty) or the sweep is not supported: unresolved until a station is
        # certified above the line by at least STEP_MIN again, or one is definitely below it
        if st.above_to is None:
            st.above_to = s
        a, h = s, STEP_MIN
        while True:
            t = min(a + h, s1)
            dt = pr.D(t, i, j)
            if policy.is_below(dt, level):
                st.unres(a, t, "near_fail_line", "the distance is within its uncertainty of the FAIL line (or the "
                                                 "sweep is not supported here): neither certified at or above it nor "
                                                 "definitely below it", "fail_line")
                st.below = {"s": t, "distance_mm": dt}
                st.thr_done_to = t
                return
            if float(policy.sub(pr.least(t, i, j), level)) >= STEP_MIN or t >= s1:
                break
            h *= 2.0
        st.unres(a, t, "near_fail_line", "the distance is within its uncertainty of the FAIL line (or the sweep is "
                                         "not supported here): neither certified at or above it nor definitely below it",
                 "fail_line")
        s = t
        st.thr_done_to = s
        if t >= s1:
            break
    if st.above_to is None:
        st.above_to = s1
    st.thr_done_to = s1


def _withhold(st, line, why):
    """A pair that cannot be bounded: what was found on the way stands, and nothing counts as excluded."""
    st.unres(st.s0, st.s1, "curved", f"{CURVED_NOTE} ({why})")
    if line > 0:
        st.unres(st.s0, st.s1, "curved", f"{CURVED_NOTE} ({why})", "fail_line")
        st.above_to = st.s0
    st.sep_to = st.out_to = st.s0
    st.out_open = False


def search_stroke(pr, st, line, rows):
    """The closest place of a pair with curved parts over the whole stroke, with its proof (closest.py): what the record says of it,
    and its reading. When that proves the pair apart and at or above the FAIL line everywhere, there is nothing left to march
    over. What is proven is held against the readings at both ends and against what the kernel names there, half way, and where
    the closest place was found (refuted)."""
    i, j, s0, s1 = st.i, st.j, st.s0, st.s1
    q = pr.curved(i, j)
    before = q.spent
    got = q.closest(s0, s1, enough=pr.enough)
    if got["found_mm"] is not None:
        pr.take(got["s_mm"], i, j, (got["found_mm"], got["point_a"], got["point_b"]))
    ends = min(pr.D(s0, i, j), pr.D(s1, i, j))
    if not q.unknown and ends > policy.DIST_RES_MM and got["proven_mm"] > ends + closest.CLASH_MM:
        q.unknown = closest.CLASH
    for s in ((s0 + s1) / 2, got["s_mm"]) if q.spent > before else ():
        if s is not None and not q.unknown:
            r = refuted(q, pr._moved(pr.movers[i][1], pr.at(s)), pr.obstacles[j][1], got["proven_mm"])
            if r is not None:
                pr.take(s, i, j, r)
    # (one solid inside the other: the readings at the ends say so, and the boundaries alone prove no distance)
    low = 0.0 if q.unknown or ends <= policy.DIST_RES_MM else policy.down(policy.exact(got["proven_mm"]))
    rows.append({"member_a": st.names[0], "member_b": st.names[1], **closest.described(q),
                 "complete": got["complete"] and not q.unknown, "proven_mm": low, "found_mm": got["found_mm"], "s_mm": got["s_mm"]})
    if low > OUT:
        st.sep_to = st.done_to = st.out_to = s1
        if line > 0 and policy.exact(low) >= line:
            st.above_to = st.thr_done_to = s1


# ====================================================================== the move probe
def probe_move(c, movers, obstacles, op_result, fail_line, budgets=None, record=None, need=None):
    """The core's evaluation of one move check. `movers`/`obstacles`: [(alias, shape)]; `op_result`: the checker's
    record of the operation (requirement.result), or `record`, the same already checked (checker_record); `fail_line`:
    floor - band - guard, exact (policy.Lines.fail; a number is read as the decimal it is written as); `need`: the lower bound
    that a PASS takes (policy.Lines.need), for the effort spent only. Returns a JSON-able dict (recorded in the result; replay
    re-runs it and compares)."""
    import time
    t0 = time.time()
    line = policy.exact(fail_line)
    stroke = Stroke(c.from_mm, c.to_mm)
    pr = Probe(movers, obstacles, c.direction, budgets, stroke)
    pr.enough = enough(line, need)
    s0, s1 = stroke.ends()
    want = [pr.names(i, j) for i, j in pr.pairs()]
    rec = record if record is not None else checker_record(c, op_result, want)
    out = {"kind": "move_probe", "status": "ok", "note": None, "stroke_mm": [s0, s1], "direction": list(pr.u),
           "fail_line_exact_mm": policy.plain(line), "checker_record": {
               "delivered": rec.delivered, "problems": list(rec.problems),
               "search_distance_mm": None if rec.radius is None else policy.written_down(rec.radius)},
           "consistency": None, "limiting": None,
           "interference": [], "searched": [], "first_event": None, "first_event_note": None, "earliest_event": None,
           "events": {"distance_threshold": None, "contact": None, "volume": None}, "unresolved": [], "curved": [],
           "pairs": [], "sweep_support": {}}
    states = {(i, j): PairState(i, j, s0, s1, pr.names(i, j)) for i, j in pr.pairs()}
    compared = {}
    try:
        # 1. both stroke ends of every pair (M8): the ends need no search and no sample of the checker to be known
        for i, j in states:
            pr.pair(s0, i, j, "stroke_ends")
            pr.pair(s1, i, j, "stroke_ends")
        for i in range(len(pr.movers)):
            try:
                pr.front_faces(i)
                out["sweep_support"][pr.movers[i][0]] = "supported"
            except SweepUnsupported as ex:
                out["sweep_support"][pr.movers[i][0]] = str(ex)
        # 2. the checker's rounded stations, each measured again at a station of the stroke (M2, M3)
        if rec.usable():
            out["consistency"] = []
            _measure_hints(pr, rec, stroke, out["consistency"], compared)
            for v in rec.volumes:
                _confirm_volume(pr, states[pr.index(*v["pair"])], v)
        # 3. every pair: contact / volume analysis unless the checker certified it apart over the whole stroke;
        #    the FAIL-line march when the line is positive and the pair is not certified at or above it. A pair with curved parts:
        #    nothing of the checker is used, whose bounds rest on what the kernel found; the core searches the whole stroke
        for (i, j), st in states.items():
            if pr.curved(i, j) is not None:
                search_stroke(pr, st, line, out["curved"])
                continue
            lb = rec.bounds.get(st.names) if rec.usable() else None
            if lb is not None and lb > OUT:
                st.skipped = ("certified apart over the whole stroke by the checker (lower bound "
                              f"{policy.bound_text(policy.written_down(lb))} mm, less its rounding and the kernel "
                              "uncertainty)")
                st.sep_to = st.done_to = st.out_to = s1
                if line > 0 and lb >= line:
                    st.above_to = st.thr_done_to = s1
        for st in states.values():
            if st.skipped is None and st.sep_to is None:
                analyze_contact(pr, st)
        if line > 0:
            for st in states.values():
                if st.above_to is None:
                    analyze_threshold(pr, st, line)
    except (Budget, NoReading) as e:
        out["status"] = "budget" if isinstance(e, Budget) else "no_reading"
        out["note"] = (f"the exact probe stopped {'at its evaluation budget ' if isinstance(e, Budget) else ''}({e}); every "
                       "interval it did not finish is listed as unresolved and nothing beyond what it found is claimed")
    except Exception as e:  # noqa: BLE001 - a kernel failure is reported, never turned into a verdict
        out["status"] = "error"
        out["note"] = f"the exact probe failed ({type(e).__name__}: {e}); it is not used for this check"
        return _finish(out, pr, t0)
    clash = _contradictions(pr, rec, compared)
    if clash:
        out["status"] = "inconsistent"
        out["note"] = ("the core's own measurements contradict the checker's record of this move: " + "; ".join(clash[:3]) +
                       "; nothing is decided from evidence that contradicts itself")
        return _finish(out, pr, t0)
    for (i, j), st in states.items():
        if pr.curved(i, j) is not None and pr.curved(i, j).unknown:
            _withhold(st, line, pr.curved(i, j).unknown)
    _assemble(out, pr, states, stroke, line, rec)
    return _finish(out, pr, t0)


def _measure_hints(pr, rec, stroke, rows, compared):
    """Measure at the legitimate station of every hint and compare with what the checker wrote (M2). The two may differ by
    the station's rounding, the distance's rounding and both kernel uncertainties; a distance the checker wrote above its
    search distance is only an upper bound. Fills `rows` (the record) and `compared` ({hint: its rows}) as it goes. (Not for a
    pair with curved parts: what the checker's kernel found there is no measure of anything.)"""
    for x, a, b, d, field, name in sorted(rec.hints, key=lambda h: (h[1], h[2], h[0], h[4])):
        if pr.curved(*pr.index(a, b)) is not None:
            continue
        s = stroke.from_record(x)
        r = pr.D(s, *pr.index(a, b))
        row = {"member_a": a, "member_b": b, "field": field, "recorded_station_mm": x, "s_mm": s, "recorded_distance_mm": d,
               "distance_mm": r, "agrees": None}
        if is_number(d):
            u = max(policy.dist_unc(r), policy.dist_unc(d) if d > 0 else 0.0)
            tol = policy.add(HALF, HALF, u, u)
            high = policy.add(d if d > 0 else policy.CONTACT_RESOLUTION_MM, tol)
            low = min(policy.exact(d), rec.radius) if rec.radius is not None else policy.exact(d)
            row["agrees"] = policy.sub(low, tol) <= policy.exact(r) <= high
            compared.setdefault((name, x, d, field), []).append(row)
        if row not in rows:
            rows.append(row)


def _contradictions(pr, rec, compared):
    """Where the core's readings cannot be true together with the checker's record of the same pair: a hint outside its
    tolerance, or a reading below the bound the checker certified for the whole stroke. (Not for a pair with curved parts.)"""
    # two solids of different input files may carry one name in the checker's record: then one of them must agree
    out = [f"{r[0]['member_a']} / {r[0]['member_b']} at s = {policy.st_text(r[0]['s_mm'])} mm measures "
           f"{policy.meas_text(r[0]['distance_mm'])}, the checker recorded "
           f"{policy.plain(r[0]['recorded_distance_mm'])} mm at {policy.plain(r[0]['recorded_station_mm'])} mm "
           f"({r[0]['field']})"
           for r in compared.values() if not any(x["agrees"] for x in r)]
    for (s, i, j), (d, _, _) in sorted(pr._d.items()):
        lb = rec.bounds.get(pr.names(i, j)) if rec.usable() else None
        if lb is not None and policy.true_at_most(d) < lb and pr.curved(i, j) is None:
            a, b = pr.names(i, j)
            out.append(f"{a} / {b} at s = {policy.st_text(s)} mm measures {policy.meas_text(d)}, below the lower bound "
                       f"{policy.bound_text(policy.written_down(lb))} mm the checker certified for the whole stroke")
    return out


def _confirm_volume(pr, st, v):
    """A common volume the checker sampled is a hint (M3): measure the kernel's common volume, or a translated copy's
    proven lower bound, at the legitimate stations. What is found counts like any other reading (`_assemble`)."""
    if pr.curved(st.i, st.j) is not None and all(pr.D(t, st.i, st.j) > policy.DIST_RES_MM for t in v["stations"]):
        return                                                      # apart there: no volume can be common to the two
    st.sampled = v
    for t in v["stations"]:
        if pr.volume(t, st.i, st.j) > policy.INTERFERENCE_MIN_MM3:
            return
    for t in v["stations"]:
        lb = pr.station_lower_bound(t, st.i, st.j)
        if lb is not None:
            st.copied = {"s": t, "volume": lb, "location": None, "lo_v": None, "stretch": [t, t], "hint": True,
                         "source": "translated_copy"}
            return


def _ties(live, first, s, s_of, lo_of):
    """The other pairs that cannot be ordered against this event (M7): their own event is witnessed within the entry
    resolution of its station with a bracket that reaches back to it (pairs at the very same station always are), or their
    certified cover ends just before the station and nothing decides them there (s_mm null)."""
    res = policy.exact(policy.ENTRY_RES_MM)
    out = []
    for st in live:
        own, lo = s_of(st), lo_of(st)
        if st is not first and (policy.sub(own, s) <= res and min(lo, own) <= s if own is not None else
                                lo < s and policy.sub(s, lo) <= res):
            out.append({"member_a": st.names[0], "member_b": st.names[1], "s_mm": own})
    return out


def _assemble(out, pr, states, stroke, line, rec):
    """The finished record. Every station in it was measured by the probe, so it lies in the stroke; pairs are in the order
    of their names and a tie at one station is broken by name, so the input's order changes nothing (M7)."""
    stopped = out["status"] != "ok"             # by the budget, or by a kernel that gave no usable reading
    stop = "the evaluation budget ran out" if out["status"] == "budget" else "the kernel gave no usable reading"
    s0, s1 = stroke.ends()
    cut = policy.INTERFERENCE_MIN_MM3
    # Phase 16 rc3 (review rc2 C3): every recorded station qualifies, whichever search (or hint) evaluated it, both stroke
    # ends included: a reading within the contact resolution for the contact event (the earliest is the witness), a
    # reading definitely below the FAIL line for the threshold event (the bracket's lower end never passes the end of the
    # pair's certified-above cover), a common volume above the cutoff for the volume event. So the threshold event exists
    # exactly when some reading of the check is definitely below the line (M6).
    for (s, i, j), (d, _pa, _pb) in sorted(pr._d.items()):
        st = states[(i, j)]
        if d <= policy.DIST_RES_MM:
            st.touch(s, d)
        if policy.is_below(d, line) and (st.below is None or s < st.below["s"]):
            st.below = {"s": s, "distance_mm": d}
            st.above_to = min(x for x in (st.above_to, st.thr_done_to, s) if x is not None)
    for (s, i, j), (v, loc) in sorted(pr._v.items(), key=lambda kv: kv[0]):
        st = states[(i, j)]
        if v > cut and (st.witness is None or s < st.witness["s"]):
            st.witness = {"s": s, "volume": v, "location": loc, "lo_v": None, "stretch": [s, s], "hint": True,
                          "source": "kernel"}
    for st in states.values():
        a, b = st.names
        if st.copied and (st.witness is None or st.copied["s"] < st.witness["s"]):
            st.witness = st.copied
        if stopped:
            end = st.witness["s"] if st.witness else s1
            if st.done_to < end:
                st.unres(st.done_to, end, out["status"], f"not analyzed: {stop}")
            if line > 0 and st.below is None and st.thr_done_to < s1:
                st.unres(st.thr_done_to, s1, out["status"], f"FAIL-line march not finished: {stop}", "fail_line")
        if st.sampled and not st.witness:
            st.unres(*st.sampled["range"], "checker_volume_not_confirmed",
                     "the checker sampled a common volume at a station of this range, but the core's own measurement at "
                     "the nearest station of the stroke does not show one above the cutoff: no interference is counted, and "
                     "the range is not clear", checker_volume_mm3=st.sampled["overlap_mm3"])
        for u in st.unresolved:
            out["unresolved"].append({"member_a": a, "member_b": b, **u})
        w = st.witness
        out["pairs"].append({"member_a": a, "member_b": b, "skipped": st.skipped,
                             "separated_to_mm": st.sep_to, "analyzed_to_mm": st.done_to,
                             "contact_s_mm": (st.contact or {}).get("s"), "witness_s_mm": (w or {}).get("s"),
                             "above_fail_line_to_mm": st.above_to, "below_fail_line_s_mm": (st.below or {}).get("s")})
        if w:
            # Phase 16 rc2 (QA C2-04): the entry bracket's lower end is the pair's last station proven apart by
            # distance (no overlap at or before it); the swept-solid boundary (no common volume above the cutoff
            # before it; no depth bound) can lie inside the overlap, so it is reported under its own name, never as a
            # bracket end
            lo = min(st.sep_to if st.sep_to is not None else st.done_to, w["s"])
            out["interference"].append({
                "kind": "interference", "member_a": a, "member_b": b, "first_interpenetrating_s_mm": w["s"],
                "entry_bracket_mm": [lo, w["s"]],
                "no_resolved_interpenetration_before_mm": w.get("lo_v"),
                "common_volume_mm3": w["volume"], "location_mm": w["location"],
                "volume_source": w["source"], "volume_basis": _basis(w), "searched_range_mm": [s0, s1],
                "basis": ("a station the checker sampled a common volume at, measured again by the core" if w.get("hint")
                          else "station sampling (the swept solid is not supported for this member)" if w.get("sampled")
                          else "swept solid exclusion and station witnesses"),
                "note": "an actual station whose common volume (volume_source: the kernel's reading, or a proven lower "
                        "bound from a translated copy) is above the cutoff; before the entry bracket the pair is "
                        "proven apart by distance; before no_resolved_interpenetration_before_mm the swept solid's "
                        "common volume is not above the cutoff (not proof of no overlap; no depth bound)"})
        if w or st.skipped is None:
            out["searched"].append({"member_a": a, "member_b": b, "range_mm": [s0, w["s"] if w else st.done_to],
                                    "why": "whole stroke", "found": bool(w)})
    out["interference"].sort(key=lambda e: (e["first_interpenetrating_s_mm"], e["member_a"], e["member_b"]))
    out["unresolved"].sort(key=lambda u: (u["range_mm"][0], u["member_a"], u["member_b"]))
    _limiting(out, pr, rec)

    live = list(states.values())

    def mk(kind, found, lo_of, extra, basis):
        """One event: its first pair, the bracket from the end of every pair's cover, and the pairs tied with it."""
        def s_of(x):
            return (found(x) or {}).get("s")
        st = min((x for x in live if found(x)), key=lambda x: (s_of(x), x.names), default=None)
        if st is None:
            return
        s = s_of(st)
        lo = min([lo_of(x) for x in live] + [s])
        done = (lambda x: x.thr_done_to) if kind == "distance_threshold" else (lambda x: x.done_to)
        est = (not stopped or all(done(x) >= s for x in live)) and \
            policy.sub(s, lo) <= policy.exact(policy.ENTRY_RES_MM)
        out["events"][kind] = {
            "kind": kind, "member_a": st.names[0], "member_b": st.names[1], "s_mm": s, "bracket_mm": [lo, s],
            "established": est, "source": "core", "tied_pairs": _ties(live, st, s, s_of, lo_of),
            "lower_end_basis": basis, **extra(st)}

    # contact event (Phase 16 rc2, review rc1 C3): its lower end is the end of the continuous cover, over every pair, of
    # stations certified at a true distance above CONTACT_OUT_MM, so no reading before it can lie within the contact
    # resolution; positive separation alone is not enough
    mk("contact", lambda x: x.contact, lambda x: x.out_to, lambda x: {"distance_mm": x.contact["distance_mm"]},
       f"every station of every pair before the bracket is certified at a true distance "
       f"above {policy.CONTACT_OUT_MM:g} mm (the contact resolution plus its uncertainty: "
       "no reading there can lie within the contact resolution), by certified distance "
       "tracing or swept solid")
    # volume event (first resolved interpenetration) and first entry
    # (the cover: every station of the pair before it is at a positive distance; a pair whose analysis stopped before any
    # contact is proven apart as far as it went)
    mk("volume", lambda x: x.witness, lambda x: x.sep_to if x.sep_to is not None else x.done_to,
       lambda x: {"common_volume_mm3": x.witness["volume"], "location_mm": x.witness["location"],
                  "volume_source": x.witness["source"], "volume_basis": _basis(x.witness),
                  "no_resolved_interpenetration_before_mm": x.witness.get("lo_v")},
       "every station of every pair before the bracket is at a positive distance (certified distance tracing "
       "or swept solid); inside it, contact within resolution; before no_resolved_interpenetration_before_mm "
       "the swept solid's common volume is not above the cutoff (not proof of no overlap; no depth bound)")
    # distance-threshold event: exactly when a reading is definitely below the line (never for a line at or below 0)
    mk("distance_threshold", lambda x: x.below, lambda x: x.above_to if x.above_to is not None else x.thr_done_to,
       lambda x: {"distance_mm": x.below["distance_mm"], "fail_line_mm": float(line),
                  "fail_line_exact_mm": policy.plain(line)},
       "every station of every pair before the bracket is certified at or above the FAIL line (certified "
       "distance tracing or swept solid)")
    # the first entry: the earliest definite event (FAIL-establishing), established or not
    defs = []
    if out["events"]["distance_threshold"]:
        defs.append(("first_below_fail_line", out["events"]["distance_threshold"]))
    if out["events"]["volume"]:
        defs.append(("first_interference", out["events"]["volume"]))
    if defs:
        kind, ev = min(defs, key=lambda kv: kv[1]["s_mm"])
        tag = "fail_line" if kind == "first_below_fail_line" else "contact"
        earlier = [u for u in out["unresolved"] if u["range_mm"][0] < ev["s_mm"] and u["analysis"] == tag]
        e = {"kind": kind, "member_a": ev["member_a"], "member_b": ev["member_b"],
             "s_mm": ev["s_mm"], "bracket_mm": ev["bracket_mm"], "distance_mm": ev.get("distance_mm"),
             "common_volume_mm3": ev.get("common_volume_mm3"), "location_mm": ev.get("location_mm"),
             "volume_source": ev.get("volume_source"), "volume_basis": ev.get("volume_basis"),
             "tied_pairs": ev["tied_pairs"], "established": bool(ev["established"]) and not earlier_blocking(earlier, ev),
             "lower_end_basis": ev["lower_end_basis"]}
        out["earliest_event"] = dict(e, note=("the earliest witnessed event of the stroke (" +
                                               ("a station definitely below the FAIL line" if kind ==
                                                "first_below_fail_line" else "a resolved interpenetration: an actual "
                                                "common volume above the cutoff") + ")" +
                                               ("" if e["established"] else "; not established as the first entry")))
        if e["established"]:
            out["first_event"] = dict(e, note=(
                "first entry established: every station of every pair before the bracket is excluded (" +
                ev["lower_end_basis"] + "); the upper end is witnessed; the true entry lies in the bracket"))
        else:
            why = []
            if earlier:
                why.append("earlier unresolved interval(s): " + "; ".join(
                    f"{u['member_a']}/{u['member_b']} s {policy.range_text(*u['range_mm'], (s0, s1))} ({u['why']})"
                    for u in earlier[:4]))
            if policy.sub(ev["s_mm"], ev["bracket_mm"][0]) > policy.exact(policy.ENTRY_RES_MM):
                width = policy.near(policy.sub(ev["s_mm"], ev["bracket_mm"][0]), 6, (policy.exact(policy.ENTRY_RES_MM),))
                why.append("the bracket from the last station excluded by distance "
                           f"({policy.lo_text(ev['bracket_mm'][0], (s0, s1))}) to the witness is {width} mm wide (more "
                           f"than {policy.ENTRY_RES_MM:g} mm)")
            if stopped:
                why.append(stop)
            out["first_event_note"] = ("first entry not established; no completeness claim: " + "; ".join(why or [
                "an earlier stretch is unresolved"]) + ". The earliest witnessed event is reported instead.")
    elif out["status"] == "ok":
        out["first_event_note"] = ("no event below the FAIL line and no resolved interpenetration was witnessed along "
                                   "the stroke" + ("; unresolved intervals are listed" if out["unresolved"] else ""))


def _basis(w):
    return "kernel" if w["source"] == "kernel" else policy.VOLUME_SOURCES[w["source"]]


def _limiting(out, pr, rec):
    """The lowest distance the core measured (M8). Readings within the contact resolution cannot be told apart, so among
    them the earliest station is the limiting case (a rotated contact reads as noise of order 1e-13, never as a deeper
    contact). When every reading lies above the checker's search distance, its samples said nothing about where the pair
    is closest, and the record says that the closest pose is not established."""
    want = pr.pairs()
    def rank(d):
        return 0.0 if d <= policy.DIST_RES_MM else d
    best, low = None, {}
    for (s, i, j), (d, pa, pb) in pr._d.items():
        k = (rank(d), s, pr.names(i, j))
        if best is None or k < best[0]:
            best = (k, d, [pa, pb])
        if k[2] not in low or k[:2] < low[k[2]][:2]:
            low[k[2]] = (rank(d), s, d)
    if best is None:
        return
    (r, s, (a, b)), d, points = best
    near = policy.add(r, policy.dist_unc(d))
    # (a pair with curved parts: its closest place over the stroke was searched; one with flat faces: the checker looked for it)
    known = all(x["complete"] for x in out["curved"]) and (
        len(out["curved"]) == len(want) or rec.usable() and rec.radius is not None and policy.exact(d) <= rec.radius)
    out["limiting"] = {
        "s_mm": s, "distance_mm": d, "member_a": a, "member_b": b, "points": points, "source": "core",
        "closest_pose_established": known,
        "tied_pairs": [{"member_a": n[0], "member_b": n[1], "s_mm": v[1], "distance_mm": v[2]}
                       for n, v in sorted(low.items()) if n != (a, b) and policy.exact(v[0]) <= near]}


def earlier_blocking(earlier, ev):
    """An unresolved interval that starts before the bracket's lower end blocks a first-entry claim."""
    lo = ev["bracket_mm"][0]
    return any(u["range_mm"][0] < lo for u in earlier)


def _finish(out, pr, t0=None):
    import time
    out["evaluations"] = {"distance": pr.n["distance"], "common_volume": pr.n["volume"], "sweep": pr.n["sweep"],
                          "stroke_ends": pr.n["stroke_ends"]}
    out["boolean_failures_detected"] = pr.boolean_failures
    out["budgets"] = dict(pr.budget)
    if t0 is not None:
        out["probe_seconds"] = round(time.time() - t0, 3)
    return out


# ====================================================================== the finished record (M1, M4, M6)
STATUSES = ("ok", "budget", "no_reading", "inconsistent", "error")


def record_problems(mx, c, want, line):
    """Why a finished probe record may not be used for a decision: [] when it is sound. `want`: the required (member,
    obstacle) pairs. The same function guards `check` and `replay`: it is of this move (direction, stroke, FAIL line, exact
    set of pairs), every number is finite, every station and range is ordered and inside the stroke, every bracket ends at
    its witness, and the events are exactly what the readings say."""
    if not isinstance(mx, dict) or mx.get("kind") != "move_probe":
        return ["there is no probe record for this move"]
    out = []
    if mx.get("status") not in STATUSES:
        out.append(f"unknown status {str(mx.get('status'))[:40]!r}")
    wrong = [q for q, v in _walk(mx) if not is_number(v)]
    if wrong:
        out.append(f"{wrong[0]} is not a finite number")
    if out or mx["status"] == "error":
        return out                                  # an unusable probe: nothing in it is used beyond its note
    try:
        stroke, line = Stroke(c.from_mm, c.to_mm), policy.exact(line)
        if mx.get("stroke_mm") != stroke.ends():
            out.append("its stroke is not the declared one")
        if mx.get("direction") != [float(x) for x in c.direction]:
            out.append("its direction is not the declared one")
        if mx.get("fail_line_exact_mm") != policy.plain(line):
            out.append("its FAIL line is not the one of this check")
        if mx["status"] != "inconsistent":
            _check_stations(out, mx, stroke, sorted(want))
            _check_events(out, mx, line)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) as e:
        out.append(f"malformed ({type(e).__name__})")
    return out


def _check_stations(out, mx, stroke, want):
    names = {tuple(p) for p in want}

    def who(e, what):
        if (e["member_a"], e["member_b"]) not in names:
            out.append(f"{what} names a pair this move does not have")

    def at(s, what, optional=False):
        if not (optional and s is None) and not stroke.holds(s):
            out.append(f"{what} = {s!r} is not a station of the stroke")

    def span(r, what, hi=None):
        if not stroke.ordered(r) or (hi is not None and r[1] != hi):
            out.append(f"{what} = {r!r} is not an ordered range of the stroke" +
                       (" that ends at its witness" if hi is not None else ""))
    if sorted((p["member_a"], p["member_b"]) for p in mx["pairs"]) != want:
        out.append("its pairs are not the required pairs, each once")
    for p in mx["pairs"]:
        for k in ("separated_to_mm", "analyzed_to_mm", "contact_s_mm", "witness_s_mm", "above_fail_line_to_mm",
                  "below_fail_line_s_mm"):
            at(p[k], f"pairs.{k}", optional=k != "analyzed_to_mm")
    for k, e in [(k, e) for k, e in mx["events"].items()] + [(k, mx.get(k)) for k in ("first_event", "earliest_event")]:
        if e:
            who(e, k)
            at(e["s_mm"], f"{k}.s_mm")
            span(e["bracket_mm"], f"{k}.bracket_mm", e["s_mm"])
            at(e.get("no_resolved_interpenetration_before_mm"), f"{k}.no_resolved_interpenetration_before_mm", True)
            for t in e["tied_pairs"]:
                who(t, f"{k}.tied_pairs")
                at(t["s_mm"], f"{k}.tied_pairs.s_mm", True)
    for e in mx["interference"]:
        who(e, "interference")
        at(e["first_interpenetrating_s_mm"], "interference station")
        span(e["entry_bracket_mm"], "interference.entry_bracket_mm", e["first_interpenetrating_s_mm"])
        at(e["no_resolved_interpenetration_before_mm"], "interference boundary", True)
        span(e["searched_range_mm"], "interference.searched_range_mm")
        if not e["common_volume_mm3"] > policy.INTERFERENCE_MIN_MM3:
            out.append("an interference event without a common volume above the cutoff")
    for k in ("searched", "unresolved"):
        for e in mx[k]:
            who(e, k)
            span(e["range_mm"], f"{k}.range_mm")
            at(e.get("sub_cutoff_station_s_mm"), f"{k}.sub_cutoff_station_s_mm", True)
    lim = mx["limiting"]
    if lim is not None:
        who(lim, "limiting")
        at(lim["s_mm"], "limiting.s_mm")
        for t in lim["tied_pairs"]:
            who(t, "limiting.tied_pairs")
            at(t["s_mm"], "limiting.tied_pairs.s_mm")
    for r in mx["consistency"] or []:
        who(r, "consistency")
        at(r["s_mm"], "consistency.s_mm")
    for r in mx["curved"]:
        who(r, "curved")
        at(r["s_mm"], "curved.s_mm", True)
        if r["proven_mm"] < 0 or (r["found_mm"] is not None and not r["proven_mm"] <= r["found_mm"]):
            out.append("a proven bound above the distance found")


def _check_events(out, mx, line):
    ev, lim = mx["events"], mx["limiting"]
    th, vo, ct = ev["distance_threshold"], ev["volume"], ev["contact"]
    readings = [r["distance_mm"] for r in [lim, th, ct] + (mx["consistency"] or []) if r]
    if any(d < 0 for d in readings):
        out.append("a negative distance")
    if (th is not None) != any(policy.is_below(d, line) for d in readings):
        out.append("its distance-threshold event and its readings disagree about the FAIL line")
    if th is not None and not policy.is_below(th["distance_mm"], line):
        out.append("its distance-threshold event is not definitely below the FAIL line")
    if ct is not None and not ct["distance_mm"] <= policy.DIST_RES_MM:
        out.append("its contact event is not within the contact resolution")
    if vo is not None and not vo["common_volume_mm3"] > policy.INTERFERENCE_MIN_MM3:
        out.append("its volume event is not above the cutoff")
    if (vo is not None) != bool(mx["interference"]):
        out.append("its volume event and its interference events disagree")
    if lim is None and mx["status"] == "ok":
        out.append("no distance was measured")
    first, early = mx["first_event"], mx["earliest_event"]
    if (early is not None) != (th is not None or vo is not None) or \
            (first is not None and first["established"] is not True):
        out.append("its first or earliest event does not follow from its events")
    for e in (first, early):
        if e and not any(x and (x["s_mm"], x["member_a"], x["member_b"]) == (e["s_mm"], e["member_a"], e["member_b"])
                         for x in (th, vo)):
            out.append("its first or earliest event is not one of its events")
