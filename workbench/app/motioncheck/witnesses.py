"""Self-contained, replayable witnesses (phase5/SPEC.md 4.2).

    compute(req_out, ctx) -> list of witness dicts for one requirement (or compiled procedure operation)

Called by project.py's `_witnesses` hook after the sections. A witness names everything needed to
rebuild one pose from the input files alone: the inputs with their sha256, the mover solids (or the
modeled envelope: name, kind, diameter, length, tip, direction), the obstacle solids, the pose
(rotations, then per-solid offsets, then the mover translation, all in the assembly frame of input
slot 1), the profile allowances, the expected distance, common volume and margin, and the closest
points. `motioncheck replay` (replay.py) rebuilds the pose and recomputes the numbers with OCCT.

Which witnesses (SPEC 4.2: every FAIL witness, worst tolerance scenario, first violation, limiting pose):
  * first_violation  motion: the engine's `first_violation` (the first stroke position with a definite
                     violation), then the first definite violation of every other failing pair;
                     static: every failing pair that does not overlap (its only pose);
  * interference     motion: the first pose of the first interference stretch of each pair (the engine
                     samples overlap > the volume tolerance there); static: every overlapping pair;
  * limiting         the requirement's limiting item at nominal, at the pose of its reported minimum;
  * tolerance_worst  tolerance.worst_evaluated: its item, stroke and scenario.

The expected numbers are recomputed here, from the solids the checker evaluated, at exactly the pose
written in the witness (the engine rounds its poses to 1e-6 mm). The engine's own number for the same
pose is kept under `reported`, and `reported.difference_mm` shows how far the two are apart, so a pose
that does not reproduce the engine's value is visible in the result. A witness problem never changes a
verdict: the witness carries an `error` instead.
"""
from __future__ import annotations

import hashlib
import math
import os

FRAME = "assembly frame of input slot 1, mm"
VOL_TOL_MM3 = 1e-6          # a common volume above this is an overlap (the engine's overlap_vol_tol)
KINDS = ("first_violation", "limiting", "tolerance_worst", "interference")
_SHA_CACHE = {}


# ============================================================================== small helpers

def _d(x):
    return x if isinstance(x, dict) else {}


def _num(x):
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    return float(x) if math.isfinite(x) else None


def _xyz(p):
    if isinstance(p, (list, tuple)) and len(p) == 3 and all(_num(c) is not None for c in p):
        return [float(c) for c in p]
    return None


def _unit(v):
    n = math.sqrt(sum(c * c for c in v))
    if n < 1e-12:
        raise ValueError("zero direction")
    return [c / n for c in v]


def _r(x, n=9):
    return None if x is None else round(float(x), n) + 0.0


def file_sha256(path):
    """sha256 of a file, cached by (path, size, mtime)."""
    st = os.stat(path)
    key = (os.path.abspath(path), st.st_size, st.st_mtime_ns)
    if key not in _SHA_CACHE:
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        _SHA_CACHE[key] = h.hexdigest()
    return _SHA_CACHE[key]


def _key(leaf):
    return f"@{leaf.slot}:{leaf.path}"


# ============================================================================== geometry shared with replay

def compound(shapes):
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound
    if len(shapes) == 1:
        return shapes[0]
    c = TopoDS_Compound()
    b = BRep_Builder()
    b.MakeCompound(c)
    for s in shapes:
        b.Add(c, s)
    return c


def cylinder(diameter_mm, length_mm, tip_mm, direction):
    """SPEC 2.3: a cylinder whose tip is the centre of one end face; the body extends length_mm behind
    the tip, opposite to the approach direction."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    u = _unit(direction)
    base = [tip_mm[k] - length_mm * u[k] for k in range(3)]
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*base), gp_Dir(*u)), diameter_mm / 2.0, length_mm).Shape()


def envelope_shape(env):
    """The envelope solid at its built pose (tip at env['tip_mm']): motioncheck.envelopes.build when the
    procedure lane provides it, else the SPEC 2.3 cylinder built here. Returns (shape, builder name)."""
    tip, direction = _xyz(env.get("tip_mm")), _xyz(env.get("direction"))
    if tip is None or direction is None:
        raise ValueError("envelope without tip_mm or direction")
    if env.get("kind", "cylinder") != "cylinder":
        raise ValueError(f"envelope kind {env.get('kind')!r} is not supported")
    try:
        from .envelopes import build
        from .project_types import EnvelopeDef
        defn = EnvelopeDef(id=env.get("name"), kind="cylinder", diameter_mm=float(env["diameter_mm"]),
                           length_mm=float(env["length_mm"]))
        lf = build(defn, tuple(tip), tuple(direction))
        return lf.shape, "motioncheck.envelopes.build"
    except ImportError:
        return cylinder(float(env["diameter_mm"]), float(env["length_mm"]), tip, direction), "witnesses.cylinder"


def pose_trsf(key, pose, mover_keys):
    """gp_Trsf of one solid (by key) for a witness pose: rotations in list order (right-hand, about
    assembly-frame lines), then its solid offset, then the mover translation if it is a mover."""
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec
    trsf = gp_Trsf()
    for rot in pose.get("rotations") or []:
        if key not in (rot.get("solids") or []):
            continue
        ang = _num(rot.get("angle_deg"))
        if not ang:
            continue
        r = gp_Trsf()
        r.SetRotation(gp_Ax1(gp_Pnt(*rot["point_mm"]), gp_Dir(*_unit(rot["axis"]))), math.radians(ang))
        trsf = r.Multiplied(trsf)
    shift = list(_xyz(_d(pose.get("solid_offsets_mm")).get(key)) or [0.0, 0.0, 0.0])
    if key in mover_keys:
        mt = _xyz(pose.get("mover_translation_mm")) or [0.0, 0.0, 0.0]
        shift = [shift[k] + mt[k] for k in range(3)]
    if any(shift):
        t = gp_Trsf()
        t.SetTranslation(gp_Vec(*shift))
        trsf = t.Multiplied(trsf)
    return trsf


def place(shape, trsf):
    from OCP.TopLoc import TopLoc_Location
    return shape.Moved(TopLoc_Location(trsf))


def measure(mover, obstacle, ref=None):
    """Exact distance (BRepExtrema_DistShapeShape) with its closest points, and the common volume
    (BRepAlgoAPI_Common). With several closest-point solutions, the one whose obstacle point is nearest
    ref. Raises RuntimeError when either query fails."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.BRepGProp import BRepGProp
    from OCP.Extrema import Extrema_ExtFlag_MIN
    from OCP.GProp import GProp_GProps
    d = BRepExtrema_DistShapeShape()
    d.SetFlag(Extrema_ExtFlag_MIN)
    d.LoadS1(mover)
    d.LoadS2(obstacle)
    d.Perform()
    if not d.IsDone() or d.NbSolution() < 1:
        raise RuntimeError("distance query failed")
    sols = []
    for k in range(1, d.NbSolution() + 1):
        p1, p2 = d.PointOnShape1(k), d.PointOnShape2(k)
        sols.append(((p1.X(), p1.Y(), p1.Z()), (p2.X(), p2.Y(), p2.Z())))
    if ref is not None and len(sols) > 1:
        sols.sort(key=lambda s: math.dist(s[1], ref))
    op = BRepAlgoAPI_Common(mover, obstacle)
    if not op.IsDone():
        raise RuntimeError("common-volume Boolean failed")
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(op.Shape(), g)
    return {"distance_mm": d.Value(), "overlap_mm3": abs(g.Mass()), "mover_xyz_mm": list(sols[0][0]),
            "obstacle_xyz_mm": list(sols[0][1])}


def evaluate(m, requirement, profile_total, band=None):
    """Expected block from a measure() dict: margin = clearance - profiles - requirement, where the
    clearance is 0 when the solids share volume."""
    overlap = m["overlap_mm3"] > VOL_TOL_MM3
    clearance = 0.0 if overlap else m["distance_mm"]
    out = {"distance_mm": _r(m["distance_mm"]), "overlap_mm3": _r(m["overlap_mm3"]),
           "requirement_mm": _r(requirement, 6), "profile_total_mm": _r(profile_total, 6),
           "margin_mm": _r(clearance - profile_total - requirement)}
    if band is not None:
        out["band_mm"] = band
        out["definite_violation"] = bool(overlap or clearance - profile_total < requirement - band)
    return out


# ============================================================================== which witnesses

def _leaves(ctx, *names):
    out, seen = [], set()
    for n in names:
        for lf in getattr(ctx, n, None) or []:
            if id(lf) not in seen:
                seen.add(id(lf))
                out.append(lf)
    return out


def _by_engine_name(ctx, name, movers):
    """The leaf an engine pair names (a path without slot): movers for the moving side, else the
    obstacles, receptacle and stops (the scene as a last resort)."""
    pool = _leaves(ctx, "movers") if movers else _leaves(ctx, "obstacles", "receptacle", "stops")
    hits = [lf for lf in pool if lf.path == name or _key(lf) == name]
    if not hits:
        hits = [lf for lf in getattr(getattr(ctx, "asm", None), "leaves", None) or [] if lf.path == name]
    return hits[0] if hits else None


def _by_key(ctx, key):
    for lf in _leaves(ctx, "movers", "obstacles", "receptacle", "stops", "board", "mounts"):
        if _key(lf) == key:
            return lf
    for lf in getattr(getattr(ctx, "asm", None), "leaves", None) or []:
        if _key(lf) == key:
            return lf
    return None


def _item(req_out, key):
    for it in req_out.get("items") or []:
        if isinstance(it, dict) and it.get("key") == key:
            return it
    return None


def _requirement_for(ctx, req_out, mover, obstacle, engine_pair=None):
    it = _item(req_out, f"{_key(mover)} | {_key(obstacle)}")
    if it and _num(it.get("requirement_mm")) is not None:
        return float(it["requirement_mm"])
    if engine_pair and _num(engine_pair.get("requirement_mm")) is not None:
        return float(engine_pair["requirement_mm"])
    rf = getattr(ctx, "requirement_for", {}) or {}
    for lf in (obstacle, mover):
        if _num(rf.get(id(lf))) is not None:
            return float(rf[id(lf)])
    return float(getattr(ctx, "min_clearance", 0.0) or 0.0)


def plan(req_out, ctx):
    """[{kind, id, mover, obstacle, travel, scenario, source, reported, ref}] (leaves, not keys)."""
    rid = req_out.get("id") or "requirement"
    res = _d(req_out.get("result"))
    rule = getattr(ctx, "rule", None)
    motion = rule is not None and getattr(ctx, "kind", None) in ("insertion", "usb_mating")
    start = float(rule.start) if motion else None
    out, counts = [], {}

    def add(kind, mover, obstacle, travel, source, reported=None, scenario=None, ref=None, engine_pair=None):
        if mover is None or obstacle is None:
            return
        n = counts[kind] = counts.get(kind, 0) + 1
        out.append({"kind": kind, "id": f"{rid}/{kind}" + (f"_{n}" if n > 1 else ""), "mover": mover,
                    "obstacle": obstacle, "travel": travel, "scenario": scenario, "source": source,
                    "reported": reported or {}, "ref": ref, "engine_pair": engine_pair})

    if motion:
        pairs = [p for p in res.get("pairs") or [] if isinstance(p, dict)]
        fv = _d(res.get("first_violation"))
        first_pair = None
        if fv and _num(fv.get("travel_mm")) is not None:
            m, o = _by_engine_name(ctx, fv.get("moving"), True), _by_engine_name(ctx, fv.get("obstacle"), False)
            first_pair = (fv.get("moving"), fv.get("obstacle"))
            ep = next((p for p in pairs if (p.get("moving"), p.get("obstacle")) == first_pair), None)
            add("first_violation", m, o, float(fv["travel_mm"]), "result.first_violation",
                {"kind": fv.get("kind"), "bracket_travel_mm": fv.get("bracket_mm"), "stroke_mm": fv.get("stroke_mm")},
                engine_pair=ep)
        for p in pairs:
            if (p.get("moving"), p.get("obstacle")) == first_pair:
                continue
            vs = [v for v in p.get("violations") or [] if isinstance(v, dict) and _num(v.get("s_from")) is not None]
            if vs:
                v = min(vs, key=lambda v: v["s_from"])
                add("first_violation", _by_engine_name(ctx, p.get("moving"), True),
                    _by_engine_name(ctx, p.get("obstacle"), False), float(v["s_from"]),
                    "result.pairs[].violations (first stretch)",
                    {"kind": v.get("kind"), "bracket_travel_mm": v.get("bracket_from"),
                     "stroke_mm": v.get("stroke_from_mm")}, engine_pair=p)
        for p in pairs:
            ivs = [c for c in p.get("contact_intervals") or [] if isinstance(c, dict)
                   and c.get("kind") == "interference" and _num(c.get("s_from")) is not None]
            if ivs:
                c = min(ivs, key=lambda c: c["s_from"])
                add("interference", _by_engine_name(ctx, p.get("moving"), True),
                    _by_engine_name(ctx, p.get("obstacle"), False), float(c["s_from"]),
                    "result.pairs[].contact_intervals (first pose of the first interference stretch)",
                    {"overlap_max_mm3": c.get("overlap_max"),
                     "interval_stroke_mm": [c.get("stroke_from_mm"), c.get("stroke_to_mm")]}, engine_pair=p)
    elif getattr(ctx, "kind", None) == "clearance":
        for sp in getattr(ctx, "nominal_pairs", None) or []:
            if getattr(sp, "status", None) != "FAIL":
                continue
            over = sp.contained or (sp.overlap_mm3 is not None and sp.overlap_mm3 > VOL_TOL_MM3)
            add("interference" if over else "first_violation", sp.a, sp.b, None,
                "nominal static pair (its only pose)",
                {"distance_mm": sp.distance, "overlap_mm3": sp.overlap_mm3}, ref=sp.p_b)
    else:
        return []                           # holes (pcb_mounting): no pair witness

    # limiting item at nominal
    m = _d(req_out.get("margin"))
    lim = _item(req_out, m.get("item")) if m.get("item") else None
    if lim and lim.get("kind") == "pair" and len(lim.get("parts") or []) == 2:
        w = _d(lim.get("where"))
        s = _num(w.get("at_stroke_mm"))
        if not motion or s is not None:
            rep = {"margin_mm": lim.get("margin_mm"), "value_mm": lim.get("value_mm"), "stroke_mm": s,
                   "margin_kind": lim.get("margin_kind")}
            if lim.get("margin_kind") == "at_most":
                rep["note"] = ("the item's margin is an at-most value from the measured overlap depth, not the "
                               "clearance at this pose")
            add("limiting", _by_key(ctx, lim["parts"][0]), _by_key(ctx, lim["parts"][1]),
                None if not motion else start + s, "items[limiting].where", rep, ref=_xyz(w.get("xyz_mm")))
    # worst tolerance scenario
    we = _d(_d(req_out.get("tolerance")).get("worst_evaluated"))
    if we.get("item") and " | " in str(we["item"]) and isinstance(we.get("scenario"), dict):
        mk, ok = [x.strip() for x in str(we["item"]).split(" | ", 1)]
        s = _num(we.get("at_stroke_mm"))
        if motion and s is None:
            s = _num(_d(_d(_item(req_out, we["item"])).get("where")).get("at_stroke_mm"))
        if not motion or s is not None:
            add("tolerance_worst", _by_key(ctx, mk), _by_key(ctx, ok), None if not motion else start + s,
                "tolerance.worst_evaluated", {"margin_mm": we.get("margin_mm"), "stroke_mm": s},
                scenario=we["scenario"], ref=_xyz(_d(we.get("where")).get("xyz_mm")))
    return out


# ============================================================================== one witness

def _inputs(ctx, req_out, keys):
    """Every input file of the scene: [{slot, file, sha256}] (+ role when the record is already attached);
    envelopes have no file."""
    rec_inputs = {i.get("slot"): i for i in _d(_d(req_out.get("record")).get("frame")).get("inputs") or []
                  if isinstance(i, dict)}
    files = list(getattr(getattr(ctx, "asm", None), "files", None) or [])
    if not files:                           # a state view without .files: the files of its leaves
        seen = {}
        for lf in getattr(getattr(ctx, "asm", None), "leaves", None) or _leaves(ctx, "movers", "obstacles"):
            if isinstance(lf.slot, int) and lf.file and lf.slot not in seen:
                seen[lf.slot] = lf.file
        files = [(s, f, None) for s, f in sorted(seen.items())]
    out = []
    for slot, path, sha in files:
        entry = {"slot": slot, "file": os.path.abspath(path), "sha256": sha or file_sha256(path)}
        role = _d(rec_inputs.get(slot)).get("role")
        if role:
            entry["role"] = role
        out.append(entry)
    return out


def _envelope_record(leaf, req_out, ctx, direction):
    """{name, kind, diameter_mm, length_mm, tip_mm, direction} of an envelope mover (@env:NAME): from
    record.frame.envelopes when the result carries it, else from the leaf (an `envelope` attribute, or
    the cylinder measured from its B-rep)."""
    name = leaf.path
    for e in _d(_d(req_out.get("record")).get("frame")).get("envelopes") or []:
        e = _d(e)
        if (e.get("name") or e.get("id")) == name or e.get("key") == f"@env:{name}":
            tip = _xyz(e.get("tip_mm")) or _xyz(e.get("tip_xyz_mm")) or _xyz(e.get("origin_mm"))
            if tip is not None and _num(e.get("diameter_mm")) and _num(e.get("length_mm")):
                return {"name": name, "kind": e.get("kind", "cylinder"), "diameter_mm": float(e["diameter_mm"]),
                        "length_mm": float(e["length_mm"]), "tip_mm": tip,
                        "direction": _xyz(e.get("direction")) or list(direction), "source": "record.frame.envelopes"}
    env = getattr(leaf, "envelope", None)
    if isinstance(env, dict) and _xyz(env.get("tip_mm")) is not None:
        return {"name": name, "kind": env.get("kind", "cylinder"), "diameter_mm": float(env["diameter_mm"]),
                "length_mm": float(env["length_mm"]), "tip_mm": _xyz(env["tip_mm"]),
                "direction": _xyz(env.get("direction")) or list(direction), "source": "leaf.envelope"}
    return {**measure_cylinder(leaf.shape, direction), "name": name, "source": "measured from the envelope solid"}


def measure_cylinder(shape, direction):
    """Diameter, length and tip of a cylinder solid whose axis is parallel to `direction` (the tip is
    the centre of the end face furthest along the direction)."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Plane
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    face_of = getattr(TopoDS, "Face_s", None) or TopoDS.Face
    u = _unit(direction)
    e = TopExp_Explorer(shape, TopAbs_FACE)
    while e.More():
        s = BRepAdaptor_Surface(face_of(e.Current()))
        if s.GetType() == GeomAbs_Cylinder:
            c = s.Cylinder()
            ax = c.Axis()
            p, dv = ax.Location(), ax.Direction()
            dd = [dv.X(), dv.Y(), dv.Z()]
            if abs(abs(sum(a * b for a, b in zip(dd, u))) - 1.0) > 1e-6:
                raise ValueError("envelope cylinder is not parallel to the motion")
            p0 = [p.X(), p.Y(), p.Z()]
            # the end planes: planar faces normal to the axis, measured along u from the axis point
            proj = []
            e2 = TopExp_Explorer(shape, TopAbs_FACE)
            while e2.More():
                s2 = BRepAdaptor_Surface(face_of(e2.Current()))
                if s2.GetType() == GeomAbs_Plane:
                    q = s2.Plane().Location()
                    proj.append(sum(([q.X(), q.Y(), q.Z()][k] - p0[k]) * u[k] for k in range(3)))
                e2.Next()
            if len(proj) < 2:
                raise ValueError("envelope cylinder without two planar end faces")
            hi, low = max(proj), min(proj)
            r = c.Radius()
            tip = [p0[k] + hi * u[k] for k in range(3)]
            return {"kind": "cylinder", "diameter_mm": _r(2 * r, 9), "length_mm": _r(hi - low, 9),
                    "tip_mm": [_r(x, 9) for x in tip], "direction": [_r(x, 12) for x in u]}
        e.Next()
    raise ValueError("no cylindrical face on the envelope solid")


def _pose_json(p, ctx, keys, mover_keys, direction, start):
    tols = getattr(ctx, "tolerances", None) or []
    sc = p.get("scenario") or {}
    by_key = {k: lf for k, lf in keys.items()}
    rotations, offsets, profile = [], {}, {k: 0.0 for k in keys}
    for rt in tols:
        val = _d(sc.get(rt.defn.id))
        if not val:
            continue
        hit = sorted(k for k, lf in by_key.items() if lf is not None and id(lf) in rt.leaf_ids)
        if not hit:
            continue
        if rt.kind == "rotation":
            ang = _num(val.get("angle_deg"))
            if ang and rt.defn.datum_point is not None and rt.defn.datum_axis is not None:
                rotations.append({"tolerance": rt.defn.id, "solids": hit, "point_mm": [float(c) for c in rt.defn.datum_point],
                                  "axis": [_r(c, 15) for c in _unit(rt.defn.datum_axis)], "angle_deg": ang})
        elif rt.kind == "placement":
            vec = [_num(val.get(k)) or 0.0 for k in ("x_mm", "y_mm", "z_mm")]
            if any(vec):
                for k in hit:
                    o = offsets.setdefault(k, [0.0, 0.0, 0.0])
                    offsets[k] = [o[i] + vec[i] for i in range(3)]
        elif rt.kind == "profile":
            off = _num(val.get("offset_mm"))
            if off:
                for k in hit:
                    profile[k] += off
    travel = p.get("travel")
    pose = {"frame": FRAME, "direction": None if direction is None else [_r(c, 12) for c in direction],
            "start_mm": start, "stroke_mm": None if travel is None else _r(travel - start, 6),
            "travel_mm": None if travel is None else _r(travel, 6),
            "mover_translation_mm": [0.0, 0.0, 0.0] if travel is None else [_r(travel * c, 9) for c in direction],
            "solid_offsets_mm": {k: [_r(c, 9) for c in v] for k, v in offsets.items()},
            "rotations": rotations, "scenario": p.get("scenario")}
    return pose, {k: _r(v, 6) for k, v in profile.items()}


def _witness(p, req_out, ctx):
    rule = getattr(ctx, "rule", None)
    motion = p.get("travel") is not None
    direction = _unit(rule.direction) if motion else None
    start = float(rule.start) if motion else None
    m_leaf, o_leaf = p["mover"], p["obstacle"]
    mk, ok = _key(m_leaf), _key(o_leaf)
    env = None
    if m_leaf.slot == "env" or mk.startswith("@env:"):
        env = _envelope_record(m_leaf, req_out, ctx, direction or (0.0, 0.0, 1.0))
    pose, profile = _pose_json(p, ctx, {mk: m_leaf, ok: o_leaf}, {mk}, direction, start)
    if env is not None and motion:
        pose["tip_xyz_mm"] = [_r(env["tip_mm"][k] + pose["mover_translation_mm"][k], 9) for k in range(3)]
    T = _requirement_for(ctx, req_out, m_leaf, o_leaf, p.get("engine_pair"))
    band = _num(getattr(ctx, "band", None))
    m_shape = place(m_leaf.shape, pose_trsf(mk, pose, {mk}))
    o_shape = place(o_leaf.shape, pose_trsf(ok, pose, {mk}))
    ref = p.get("ref")
    meas = measure(m_shape, o_shape, ref)
    expected = evaluate(meas, T, sum(profile.values()), band)
    w = {"id": p["id"], "kind": p["kind"], "rule": req_out.get("id"), "item": f"{mk} | {ok}",
         "source": p["source"], "inputs": _inputs(ctx, req_out, [mk, ok]),
         "mover": {"solids": [] if env else [mk], "envelope": env, "key": mk},
         "obstacle": {"solids": [ok]},
         "pose": pose, "profile_mm": profile, "expected": expected,
         "points": {"mover_xyz_mm": [_r(c, 6) for c in meas["mover_xyz_mm"]],
                    "obstacle_xyz_mm": [_r(c, 6) for c in meas["obstacle_xyz_mm"]]}}
    rep = dict(p.get("reported") or {})
    if _num(rep.get("margin_mm")) is not None and p["kind"] in ("limiting", "tolerance_worst") \
            and rep.get("margin_kind") != "at_most":
        rep["difference_mm"] = _r(expected["margin_mm"] - float(rep["margin_mm"]), 6)
    elif _num(rep.get("distance_mm")) is not None:
        rep["difference_mm"] = _r(expected["distance_mm"] - float(rep["distance_mm"]), 6)
    w["reported"] = rep
    w["replay"] = f"motioncheck replay RESULT.json --witness {p['id']}"
    return w


def compute(req_out, ctx) -> list:
    """The SPEC 4.2 witness list for one requirement result. Never raises."""
    rid = (req_out or {}).get("id") or "requirement"
    if ctx is None:
        return []
    try:
        plans = plan(req_out, ctx)
    except Exception as e:  # noqa: BLE001 - evidence problems never change a verdict
        return [{"id": f"{rid}/error", "kind": None, "error": f"{type(e).__name__}: {e}"}]
    out = []
    for p in plans:
        try:
            out.append(_witness(p, req_out, ctx))
        except Exception as e:  # noqa: BLE001
            out.append({"id": p["id"], "kind": p["kind"], "rule": rid, "source": p.get("source"),
                        "item": f"{_key(p['mover'])} | {_key(p['obstacle'])}",
                        "error": f"{type(e).__name__}: {e}"})
    return out
