"""Exact measurements of the Workbench (phase11/SPEC.md 3.3). Lane G.

Phase 17 (lane reh, F1, S1): between anything but flat faces and straight edges that call only looks for the closest place, and
missed the grip of a cover that a lid cut into ("0.8 mm, exact"). There `closest_distance` asks closest.py: the place it finds is
the distance, and only what it proves is called exact.

- `distance(model_id, a, b, poses=None)`  Measurement: BRepExtrema_DistShapeShape between two solids or faces of the
  STEP B-rep, at the CAD pose or with per-solid rigid poses (Mat4, workbench.server.poses), with the closest points.
  The same call the checker makes (motioncheck.witnesses.measure: Extrema_ExtFlag_MIN, LoadS1/LoadS2, Perform), on
  the same un-meshed shapes, placed the same way (shape.Moved(TopLoc_Location(trsf)), motioncheck.witnesses.place).
- `probe(model_id, motion, moving, against, values, ...)`  ProbeResult: the same exact distance at each requested
  parameter value of a motion. Sampled: exact at each pose, never a proof of the interval between poses.

Every OCCT call holds geometry.LOCK (a probe takes it per sample). Bad input raises ValueError (malformed) or
LookupError (unknown model, solid, face).
"""
from __future__ import annotations

import math
import time

from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.BRepGProp import BRepGProp
from OCP.Extrema import Extrema_ExtFlag_MIN
from OCP.GProp import GProp_GProps
from OCP.TopLoc import TopLoc_Location

from . import closest, geometry
from . import poses as P
from .evidence import proven_text

LOCK = geometry.LOCK

METHOD = "BRepExtrema_DistShapeShape on the STEP B-rep"
METHOD_CURVED = ("a search over every face and edge of the STEP B-rep, with a proof (closest.py), held against the points that "
                 "BRepExtrema_DistShapeShape names")
EXACT_MM = 1e-6              # a distance is called exact when no two points are closer than that less this
PROBE_NOTE = "exact distances at sampled poses; not a proof of the interval between them"
MAX_PROBE_VALUES = 400
PROBE_BUDGET_S = 20.0
CONTACT_MM = 1e-9           # at or below: the two entities touch or interpenetrate
COMMON_VOLUME_MM3 = 1e-6    # Boolean common volume above this: the solids interpenetrate


# =============================================================================================
# input checking
# =============================================================================================

def _ref(m, ref, name):
    """(shape at the CAD pose, normalised EntityRef) for {solid, face_index?}."""
    if not isinstance(ref, dict):
        raise ValueError(f"{name} must be an object {{solid, face_index?}}, not {ref!r}")
    key = ref.get("solid")
    lf = m.leaf(key)
    fi = ref.get("face_index")
    if fi is None:
        return lf.shape, {"solid": key}
    f = m.face(key, fi)
    return f, {"solid": key, "face_index": int(fi)}


def _poses(m, poses):
    """{solid_key: validated Mat4}. Every key must be a solid of the model."""
    if poses is None:
        return {}
    if not isinstance(poses, dict):
        raise ValueError("poses must be an object {solid_key: Mat4}")
    out = {}
    for k, v in poses.items():
        m.leaf(k)
        try:
            out[k] = P.validate(v)
        except (TypeError, ValueError) as e:
            raise ValueError(f"bad pose for {k}: {e}") from None
    return out


def _keys(m, keys, name, allow_empty=False):
    if keys is None and allow_empty:
        return None
    if not isinstance(keys, (list, tuple)) or (not keys and not allow_empty):
        raise ValueError(f"{name} must be a non-empty list of solid keys")
    out = []
    for k in keys:
        m.leaf(k)
        if k not in out:
            out.append(k)
    return out


def _place(shape, mat):
    """shape moved by a validated Mat4 (identity: the shape itself)."""
    if mat is None or P.is_identity(mat, 0.0):
        return shape
    return shape.Moved(TopLoc_Location(P.to_gp_trsf(mat)))


def _xyz(p):
    return [float(p.X()), float(p.Y()), float(p.Z())]


# =============================================================================================
# exact distance
# =============================================================================================

def exact_distance(s1, s2):
    """(distance, point on s1, point on s2, number of solutions, inner solution) by BRepExtrema_DistShapeShape, the
    checker's own call (motioncheck.witnesses.measure). Raises RuntimeError when the query fails."""
    d = BRepExtrema_DistShapeShape()
    d.SetFlag(Extrema_ExtFlag_MIN)
    d.LoadS1(s1)
    d.LoadS2(s2)
    d.Perform()
    if not d.IsDone() or d.NbSolution() < 1:
        raise RuntimeError("BRepExtrema_DistShapeShape failed (no solution)")
    return d.Value(), _xyz(d.PointOnShape1(1)), _xyz(d.PointOnShape2(1)), d.NbSolution(), bool(d.InnerSolution())


def _boundary(m, ref):
    """The closest.Boundary of an entity of a model at its CAD pose, made once per model."""
    known = m.boundaries
    k = ref["solid"], ref.get("face_index")
    if k not in known:
        known[k] = closest.Boundary(m.leaf(k[0]).shape if k[1] is None else m.face(*k))
    return known[k]


def closest_distance(s1, s2, b1, b2, m1=None, m2=None, below=None):
    """(distance, point, point, number of solutions, inner solution, lower bound or None) of two placed shapes; b1, b2: their
    boundaries at the CAD pose, m1, m2: where they stand (Mat4 or None). None: the answer is exact.
    `below`: only a closer place than this is of interest.
    Between flat faces and straight edges the kernel's own answer stands, but for whether one solid lies inside the other. For
    anything else it only looks for the closest place, and can take a corner for a point inside the other solid (referee.py):
    there closest.py finds it, and proves it."""
    x, y = (b if m is None or P.is_identity(m, 0.0) else b.placed(m) for b, m in ((b1, m1), (b2, m2)))
    if not (b1.curved or b2.curved):
        d, qa, qb, n, inner = exact_distance(s1, s2)
        p = closest.within(x, y) if d > CONTACT_MM else False
        inner = inner and any(1 in closest.counts(b, [qa]) for b in (x, y))                 # (the corner that the kernel takes to be inside)
        return (0.0, p, p, 1, True, None) if p else (d, qa, qb, n, inner, None if p is False else 0.0)
    q = closest.Search(x, y)
    got = q.closest(0.0, 0.0, math.inf if below is None else below)
    real = closest.witness(s1, s2) if below is None and got["proven_mm"] > closest.CLASH_MM else None
    if q.unknown or real is not None and real[0] < got["proven_mm"] - closest.CLASH_MM:
        d, qa, qb, n, inner = exact_distance(closest.skin(s1), closest.skin(s2))              # what the kernel finds, and no bound
        return d, qa, qb, n, inner, 0.0
    if got["found_mm"] is None:                                                             # nothing closer than `below`
        p = closest.within(x, y)
        return (0.0, p, p, 1, True, None) if p else (below, None, None, 0, False, None if p is False and got["complete"] else 0.0)
    d, qa, qb = got["found_mm"] if got["found_mm"] > closest.CONTACT_MM else 0.0, got["point_a"], got["point_b"]
    if d > CONTACT_MM:
        p = closest.within(x, y)
        if p:
            return 0.0, p, p, 1, True, None
        if p is None:
            return d, qa, qb, 1, False, 0.0
    return d, qa, qb, 1, False, None if got["proven_mm"] >= d - EXACT_MM or d == 0.0 else got["proven_mm"]


def _common_volume(s1, s2):
    op = BRepAlgoAPI_Common(s1, s2)
    if not op.IsDone():
        return None
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(op.Shape(), props)
    return abs(props.Mass())


def distance(model_id, a, b, poses=None) -> dict:
    """Measurement (SPEC 3.3): the exact minimum distance between entity a and entity b (whole solids or single
    faces), each placed by poses[its solid] when given (absolute rigid transform from the CAD pose)."""
    with LOCK:
        m = geometry.get_model(model_id)
        sa, ra = _ref(m, a, "a")
        sb, rb = _ref(m, b, "b")
        ps = _poses(m, poses)
        pa, pb = ps.get(ra["solid"]), ps.get(rb["solid"])
        posed = any(x is not None and not P.is_identity(x) for x in (pa, pb))
        sa, sb = _place(sa, pa), _place(sb, pb)
        ba, bb = _boundary(m, ra), _boundary(m, rb)
        curved = ba.curved or bb.curved
        try:
            dist, qa, qb, nsol, inner, least = closest_distance(sa, sb, ba, bb, pa, pb)
        except RuntimeError as e:
            raise ValueError(f"cannot measure {ra} to {rb}: {e}") from None
        out = {"distance_mm": dist, "point_a_mm": qa, "point_b_mm": qb, "a": ra, "b": rb, "posed": posed,
               "exact": least is None, "method": METHOD_CURVED if curved else METHOD, "solutions": nsol, "inner_solution": inner,
               "poses_applied": {k: v for k, v in ((ra["solid"], pa), (rb["solid"], pb)) if v is not None}}
        if dist <= CONTACT_MM:
            out["contact"] = "touching_or_interpenetrating"
            note = ("distance 0: the entities touch or interpenetrate (a distance alone cannot tell which)")
            if "face_index" not in ra and "face_index" not in rb and ra["solid"] != rb["solid"]:
                vol = None
                try:
                    vol = _common_volume(sa, sb)
                except Exception:  # noqa: BLE001 - the Boolean is an extra; the distance above stands
                    vol = None
                out["common_volume_mm3"] = vol
                out["common_volume_method"] = "BRepAlgoAPI_Common (exact Boolean) volume, BRepGProp"
                if vol is None:
                    note += "; the Boolean common volume could not be computed"
                elif vol > COMMON_VOLUME_MM3:
                    out["contact"] = "interpenetrating"
                    note = (f"distance 0 and a Boolean common volume of {vol:.6g} mm^3: the solids interpenetrate")
                elif inner:
                    out["contact"] = "interpenetrating"
                    note = ("distance 0: a point of one solid lies inside the other, so they interpenetrate, although the "
                            f"kernel's Boolean gives a common volume of only {vol:.3g} mm^3")
                else:
                    out["contact"] = "touching"
                    note = (f"distance 0 and a Boolean common volume of {vol:.3g} mm^3 (<= {COMMON_VOLUME_MM3:g}): "
                            "the solids touch without measurable interpenetration")
            out["note"] = note + ". Exact B-rep distance at " + ("the given poses" if posed else "the CAD pose") + "."
        elif least is not None:
            out["at_least_mm"] = least
            out["note"] = (f"the closest two points found at {'the given poses' if posed else 'the CAD pose'}; no two are closer "
                           f"than {proven_text(least)} mm (one of the entities is curved: there the closest place is searched, and the proof "
                           "was not finished); the display mesh is not used")
        else:
            out["note"] = ("exact minimum distance between the STEP B-rep entities at "
                           + ("the given poses" if posed else "the CAD pose")
                           + "; the display mesh is not used")
        # what the 0 is, under the name that every surface uses (motioncheck/overlaps.py): None where nobody looked, or a volume too small to say
        vol = out.get("common_volume_mm3")
        out["overlap"] = False if dist > CONTACT_MM else True if out["contact"] == "interpenetrating" else False if isinstance(vol, float) and vol <= 1e-9 else None
        broken = [(k, f) for k in dict.fromkeys((ra["solid"], rb["solid"])) for f in [
            closest.boundary(m.leaf(k).shape).build().fault] if f]
        if broken:                                                 # lane reh, fourth look: it blamed an unfinished proof
            out["exact"] = False
            out.setdefault("at_least_mm", 0.0)
            out["note"] = "; ".join(f"{k.split(':', 1)[-1]} is not a valid solid as the importer hands it over ({f})" for k, f in broken) + (
                ": nothing that is measured on it means anything")
        return out


# =============================================================================================
# sampled probe along a motion
# =============================================================================================

def _motion_pose(motion, value):
    try:
        return P.validate(P.motion_pose(motion, value))
    except (KeyError, TypeError) as e:
        raise ValueError(f"bad motion: {type(e).__name__} {e} (translation needs translation.direction; rotation "
                         "needs rotation.axis_point_mm and rotation.axis_direction)") from None


def _box_gap(b1, b2):
    if b1.IsVoid() or b2.IsVoid():
        return 0.0
    return b1.Distance(b2)


def probe(model_id, motion, moving, against, values, present=None, poses=None, *, max_values=MAX_PROBE_VALUES,
          budget_s=PROBE_BUDGET_S) -> dict:
    """ProbeResult (SPEC 3.3): at each value of the motion parameter (mm for translation, deg for rotation), the moving
    solids are placed at motion_pose(value) composed after their base pose (poses[key], CAD pose when absent), the
    `against` solids at their base pose, and the exact minimum distance over every (moving, against) pair is
    reported with its pair and points. Values are evaluated in the given order, at most `max_values` of them and
    within `budget_s` seconds; anything not evaluated is reported in `truncated`. Sampled: never a proof."""
    t0 = time.time()
    if not isinstance(motion, dict):
        raise ValueError("motion must be an object (SPEC 3.4 Motion: kind translation|rotation)")
    if motion.get("kind") not in ("translation", "rotation"):
        raise ValueError(f"unknown motion kind {motion.get('kind')!r} (translation or rotation)")
    if not isinstance(values, (list, tuple)) or not values:
        raise ValueError("values must be a non-empty list of numbers")
    vals = []
    for v in values:
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
            raise ValueError(f"every value must be a finite number, not {v!r}")
        vals.append(float(v))
    _motion_pose(motion, vals[0])       # malformed motions fail before any OCCT work
    with LOCK:
        m = geometry.get_model(model_id)
        mov = _keys(m, moving, "moving")
        ag = _keys(m, against, "against")
        pres = _keys(m, present, "present", allow_empty=True)
        ps = _poses(m, poses)
        excluded = []
        if pres is not None:
            missing = [k for k in mov if k not in pres]
            if missing:
                raise ValueError(f"moving solid(s) {missing} are not in `present`")
            excluded += [{"solid": k, "reason": "not present in this state"} for k in ag if k not in pres]
        excluded += [{"solid": k, "reason": "moves with the moving solids"} for k in ag if k in mov]
        gone = {e["solid"] for e in excluded}
        obs = [k for k in ag if k not in gone]
        if not obs:
            raise ValueError("no solid left to measure against (every `against` solid is moving or not present)")
        cap = max(1, int(max_values))
        todo = vals[:cap]
        base_boxes = {k: m.box(k) for k in mov + obs}
        obs_shapes = {k: _place(m.leaf(k).shape, ps.get(k)) for k in obs}
        obs_boxes = {k: (base_boxes[k].Transformed(P.to_gp_trsf(ps[k])) if k in ps else base_boxes[k]) for k in obs}
        mshapes = {k: m.leaf(k).shape for k in mov}
    # the OCCT lock is taken per sample, so a long probe never blocks other requests for more than one pose
    samples, timed_out, short = [], False, False
    for i, v in enumerate(todo):
        if i and time.time() - t0 > budget_s:
            timed_out = True
            break
        mp = _motion_pose(motion, v)
        with LOCK:
            cands = []
            for mk in mov:
                total = P.compose(mp, ps[mk]) if mk in ps else mp
                tr = P.to_gp_trsf(total)
                mshape = mshapes[mk].Moved(TopLoc_Location(tr))
                mbox = base_boxes[mk].Transformed(tr)
                for ok in obs:
                    cands.append((_box_gap(mbox, obs_boxes[ok]), mk, ok, mshape))
            cands.sort(key=lambda c: c[0])
            best = low = None                       # low: the least that is proven of a pair whose closest place is not (Phase 19)
            for gap, mk, ok, mshape in cands:
                if best is not None and gap > best[0]:
                    break           # a box gap is a lower bound on the exact distance: no closer pair remains
                try:
                    d, qa, qb, _n, _inner, least = closest_distance(
                        mshape, obs_shapes[ok], _boundary(m, {"solid": mk}), _boundary(m, {"solid": ok}),
                        P.compose(mp, ps[mk]) if mk in ps else mp, ps.get(ok), None if best is None else best[0])
                except RuntimeError as e:
                    raise ValueError(f"distance query failed for {mk} vs {ok} at {v}: {e}") from None
                if least is not None:
                    low = least if low is None else min(low, least)
                if best is None or d < best[0]:
                    best = (d, mk, ok, qa, qb)
            # nothing that is measured on a solid that is not valid means anything
            valid = not any(closest.boundary(m.leaf(k).shape).build().fault for k in (best[1], best[2]))
        proven = valid and (low is None or low >= best[0])
        short = short or not proven
        samples.append({"value": v, "distance_mm": best[0], "pair": [best[1], best[2]], "point_a_mm": best[3], "point_b_mm": best[4],
                        "overlap": False if best[0] > CONTACT_MM else None,                        # (a sample asks for no common volume)
                        "exact": proven, **({} if proven else {"at_least_mm": float(proven_text(low)) if valid else 0.0})})
    out = {"motion": motion, "samples": samples, "kind": "sampled",
           "note": PROBE_NOTE + ("; at some of them the closest place of curved parts was searched and not proven" if short else ""),
           "moving": mov, "against": obs, "excluded": excluded,
           "unit": "mm" if motion["kind"] == "translation" else "deg",
           "method": METHOD + ", at each sampled pose", "seconds": round(time.time() - t0, 3)}
    if len(samples) < len(vals):
        out["truncated"] = {"requested": len(vals), "evaluated": len(samples),
                            "reason": "time_budget" if timed_out else "max_values",
                            "max_values": cap, "budget_s": budget_s,
                            "message": (f"only the first {len(samples)} of {len(vals)} values were evaluated ("
                                        + (f"{budget_s:g} s time budget" if timed_out else
                                           f"at most {cap} values per probe") + ")")}
    else:
        out["truncated"] = None
    return out
