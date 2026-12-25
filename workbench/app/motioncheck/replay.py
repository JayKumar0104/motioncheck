"""motioncheck replay: recompute a result's witnesses from the exported geometry (phase5/SPEC.md 4.2).

    motioncheck replay RESULT.json [--witness ID ...] [--out R.json] [--input SLOT=FILE ...]

For each witness (requirements[].witnesses and procedures[].operations[].requirement.witnesses):
  1. every input file is read again and its sha256 must equal the witness's (--input SLOT=FILE points a
     slot at a moved copy; the hash must still match);
  2. the mover and obstacle solids are taken from the reloaded files by key (@slot:path), an envelope is
     rebuilt from its record (motioncheck.envelopes.build when available, else the SPEC 2.3 cylinder);
  3. the pose is applied: rotations in list order (right-hand, about assembly-frame lines), then the
     per-solid offsets, then the mover translation;
  4. distance (BRepExtrema_DistShapeShape) and common volume (BRepAlgoAPI_Common) are recomputed and
     compared with `expected`: distance within 1e-5 mm, volume within 1e-6 mm3 or 1e-4 relative, the
     margin within 1e-5 mm, and the definite-violation claim must be the same.

Exit 0: every witness agrees; 1: any disagrees; 3: a witness cannot be replayed (missing or changed
input, unknown solid, a witness that carries an error, an unknown --witness id); 2: usage error.

Lift-off witnesses (phase6/SPEC.md 2.5, family "lift_off") are replayed by replay_lift_off: solids or named faces
(optionally clipped by the seat plane), the mover translated by t along the seat normal, distance within 1e-6 mm
and common volume within 1e-3 mm3 plus 1 %, and the witness's claim re-evaluated on the replayed numbers.
Variation witnesses (phase7/SPEC.md 2.4, a lift_off witness with a "variation" block) rebuild B_rest and the
support columns from the recorded base face indices (variation_rebuild), move the column by delta_j * n
(pose.obstacle_translation_mm) and the part by (s0 + t) * n, and re-measure the same way.
Nothing here imports the engine, the tolerance analysis or the section code.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import math
import os
import sys

from .witnesses import compound, envelope_shape, evaluate, file_sha256, measure, place, pose_trsf

DIST_TOL_MM = 1e-5
VOL_TOL_MM3 = 1e-6
VOL_REL = 1e-4
KIND = "motioncheck.replay"


def _d(x):
    return x if isinstance(x, dict) else {}


def _num(x):
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    return float(x) if math.isfinite(x) else None


def collect(result):
    """[(json path of the witness, witness dict)] in page order: requirements, then procedure operations."""
    out = []
    for q in result.get("requirements") or []:
        if not isinstance(q, dict):
            continue
        for k, w in enumerate(q.get("witnesses") or []):
            if isinstance(w, dict):
                out.append((f"requirements[{q.get('id')}].witnesses[{k}]", w))
    for pr in result.get("procedures") or []:
        if not isinstance(pr, dict):
            continue
        for op in pr.get("operations") or []:
            if not isinstance(op, dict):
                continue
            q = _d(op.get("requirement"))
            for k, w in enumerate(q.get("witnesses") or []):
                if isinstance(w, dict):
                    out.append((f"procedures[{pr.get('id')}].operations[{op.get('id')}].requirement.witnesses[{k}]", w))
    return out


class Loader:
    """Input files loaded once per (file, slot); sha256 checked against every witness that names them."""

    def __init__(self, overrides, base_dir):
        self.overrides, self.base_dir = overrides, base_dir
        self.assemblies, self.hashes = {}, {}

    def path_for(self, inp):
        slot = inp.get("slot")
        if slot in self.overrides:
            return self.overrides[slot]
        f = inp.get("file")
        if not isinstance(f, str):
            return None
        if os.path.isabs(f) or os.path.exists(f):
            return f
        return os.path.join(self.base_dir, f)

    def check(self, inp):
        """(path, problem or None)."""
        path = self.path_for(inp)
        if path is None or not os.path.exists(path):
            return path, f"input slot {inp.get('slot')} not found: {inp.get('file')}"
        sha = self.hashes.get(path) or file_sha256(path)
        self.hashes[path] = sha
        if sha != inp.get("sha256"):
            return path, (f"input slot {inp.get('slot')} changed: {path} has sha256 {sha}, the witness was made "
                          f"on {inp.get('sha256')}")
        return path, None

    def leaves(self, path, slot):
        key = (os.path.abspath(path), slot)
        if key not in self.assemblies:
            from .step_loader import load_step
            asm = load_step(path, slot=slot)
            self.assemblies[key] = {f"@{lf.slot}:{lf.path}": lf for lf in asm.leaves}
        return self.assemblies[key]


def _close_vol(a, b):
    return abs(a - b) <= VOL_TOL_MM3 or abs(a - b) <= VOL_REL * max(abs(a), abs(b))


def replay_one(w, loader):
    """One witness -> {"id", "status": agree | disagree | not_replayable, ...}."""
    out = {"id": w.get("id"), "kind": w.get("kind"), "rule": w.get("rule"), "item": w.get("item")}
    if w.get("error"):
        return {**out, "status": "not_replayable", "message": f"the witness carries an error: {w['error']}"}
    if w.get("family") == "lift_off":           # phase6/SPEC.md 2.5: lift-off witnesses (faces, t, own tolerances)
        return replay_lift_off(w, loader)
    if w.get("family") == "slide":              # phase9/SPEC.md 5, P9-E1 14: slide witnesses (cells, face parts)
        return replay_slide(w, loader)
    if w.get("family") == "swing":              # phase10/SPEC.md 5: swing witnesses (cells, face parts, rotation)
        return replay_swing(w, loader)
    exp = _d(w.get("expected"))
    pose = _d(w.get("pose"))
    if _num(exp.get("distance_mm")) is None or _num(exp.get("requirement_mm")) is None:
        return {**out, "status": "not_replayable", "message": "the witness has no expected distance or requirement"}
    by_slot = {}
    inputs = []
    for inp in w.get("inputs") or []:
        inp = _d(inp)
        path, problem = loader.check(inp)
        inputs.append({"slot": inp.get("slot"), "file": path, "sha256": loader.hashes.get(path), "ok": problem is None})
        if problem:
            return {**out, "status": "not_replayable", "message": problem, "inputs": inputs}
        by_slot[inp.get("slot")] = path
    mover, obstacle = _d(w.get("mover")), _d(w.get("obstacle"))
    env = mover.get("envelope")
    mkeys = list(mover.get("solids") or [])
    okeys = list(obstacle.get("solids") or [])
    if not okeys or not (mkeys or env):
        return {**out, "status": "not_replayable", "message": "the witness names no mover or no obstacle solid"}
    mover_keys = set(mkeys) | ({mover.get("key")} if env and mover.get("key") else set())

    def solid(key):
        slot_s = key[1:].split(":", 1)[0] if key.startswith("@") else None
        try:
            slot = int(slot_s)
        except (TypeError, ValueError):
            raise LookupError(f"solid key {key!r} names no input slot")
        if slot not in by_slot:
            raise LookupError(f"solid {key} is in slot {slot}, which the witness lists no input for")
        lf = loader.leaves(by_slot[slot], slot).get(key)
        if lf is None:
            raise LookupError(f"solid {key} is not in {by_slot[slot]}")
        return lf.shape

    try:
        m_shapes = [place(solid(k), pose_trsf(k, pose, mover_keys)) for k in mkeys]
        builder = None
        if env:
            shape, builder = envelope_shape(env)
            ek = mover.get("key") or f"@env:{env.get('name')}"
            m_shapes.append(place(shape, pose_trsf(ek, pose, mover_keys | {ek})))
        o_shapes = [place(solid(k), pose_trsf(k, pose, mover_keys)) for k in okeys]
    except (LookupError, ValueError, KeyError, TypeError) as e:
        return {**out, "status": "not_replayable", "message": f"{type(e).__name__}: {e}", "inputs": inputs}
    ref = _d(w.get("points")).get("obstacle_xyz_mm")
    try:
        m = measure(compound(m_shapes), compound(o_shapes), ref)
    except RuntimeError as e:
        return {**out, "status": "not_replayable", "message": str(e), "inputs": inputs}
    profile = sum(_num(v) or 0.0 for v in _d(w.get("profile_mm")).values())
    got = evaluate(m, float(exp["requirement_mm"]), profile, _num(exp.get("band_mm")))
    diffs = {"distance_mm": got["distance_mm"] - float(exp["distance_mm"]),
             "margin_mm": got["margin_mm"] - float(exp["margin_mm"]) if _num(exp.get("margin_mm")) is not None else None}
    problems = []
    if abs(diffs["distance_mm"]) > DIST_TOL_MM:
        problems.append(f"distance {got['distance_mm']:.6f} mm, expected {exp['distance_mm']:.6f} mm")
    if diffs["margin_mm"] is not None and abs(diffs["margin_mm"]) > DIST_TOL_MM:
        problems.append(f"margin {got['margin_mm']:+.6f} mm, expected {exp['margin_mm']:+.6f} mm")
    if _num(exp.get("overlap_mm3")) is not None:
        diffs["overlap_mm3"] = got["overlap_mm3"] - float(exp["overlap_mm3"])
        if not _close_vol(got["overlap_mm3"], float(exp["overlap_mm3"])):
            problems.append(f"common volume {got['overlap_mm3']:.7f} mm3, expected {exp['overlap_mm3']:.7f} mm3")
    if "definite_violation" in exp and got.get("definite_violation") != exp["definite_violation"]:
        problems.append(f"definite violation {got.get('definite_violation')}, expected {exp['definite_violation']}")
    rec = {**out, "status": "disagree" if problems else "agree", "expected": exp, "replayed": got,
           "differences": {k: (None if v is None else round(v, 12)) for k, v in diffs.items()},
           "points": {"mover_xyz_mm": [round(c, 6) for c in m["mover_xyz_mm"]],
                      "obstacle_xyz_mm": [round(c, 6) for c in m["obstacle_xyz_mm"]]},
           "inputs": inputs}
    if builder:
        rec["envelope_builder"] = builder
    if problems:
        rec["message"] = "; ".join(problems)
    return rec


# ============================================================================== lift-off witnesses (phase 6)
#
# A lift-off witness (family "lift_off", written by seat.py) names its solids by key and, where the claim is about
# faces, the face indices (TopExp_Explorer order over the solid, from 1); a face that straddles the seat plane may be
# clipped to its part above or below it (clips, with the witness's seat_plane). The mover is translated by
# pose.mover_translation_mm (t times the seat normal). `measure` lists what is recomputed: "distance"
# (BRepExtrema_DistShapeShape between the two shapes) and "common_volume" (BRepAlgoAPI_Common). Agreement:
# distance within 1e-6 mm, volume within 1e-3 mm3 plus 1 %, and the claim (contact, penetration, no_penetration,
# below_floor, interference, value) must evaluate the same on the replayed numbers. seat.py builds its expected
# numbers with these same functions, at exactly the pose written in the witness. Phase-5 witnesses (no family)
# are replayed exactly as before.

LIFT_DIST_TOL_MM = 1e-6
LIFT_VOL_TOL_MM3 = 1e-3
LIFT_VOL_REL = 0.01
LIFT_CONTACT_MM = 1e-4          # SPEC6 2.2: contact
LIFT_PENETRATION_MM3 = 1e-3     # SPEC6 2.4 (a): penetration


def _faces_by_index(shape, idxs):
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    want, got = set(int(i) for i in idxs), {}
    e = TopExp_Explorer(shape, TopAbs_FACE)
    i = 0
    while e.More():
        i += 1
        if i in want:
            got[i] = e.Current()
        e.Next()
    missing = sorted(want - set(got))
    if missing:
        raise LookupError(f"face index(es) {missing} not found (the solid has {i} faces)")
    return [got[int(k)] for k in idxs]


def lift_off_halfspace(plane, side):
    """A closed half-space of the seat plane as a finite prism (deterministic from the witness's `seat_plane`:
    normal, plane_offset_mm, centre_mm, half_size_mm): side "above" (x.n >= offset) or "below"."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.gp import gp_Dir, gp_Pln, gp_Pnt, gp_Vec
    n = [float(c) for c in plane["normal"]]
    k = math.sqrt(sum(c * c for c in n))
    n = [c / k for c in n]
    c = [float(x) for x in plane["centre_mm"]]
    off = float(plane["plane_offset_mm"])
    h = float(plane["half_size_mm"])
    s = sum(c[i] * n[i] for i in range(3)) - off
    c0 = [c[i] - s * n[i] for i in range(3)]
    face = BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(*c0), gp_Dir(*n)), -h, h, -h, h).Face()
    sign = 1.0 if side == "above" else -1.0
    return BRepPrimAPI_MakePrism(face, gp_Vec(*[sign * h * x for x in n])).Shape()


def lift_off_slab(plane, k):
    """phase8/SPEC.md 1.3: slab k of the split planes as a finite prism, deterministic from the witness's `seat_plane`
    (normal, offsets_mm = the split planes in ascending order, centre_mm, half_size_mm): {P[k-1] <= x.n <= P[k]},
    with P[-1] = -inf and P[K] = +inf represented by half_size_mm beyond the outermost plane."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.gp import gp_Dir, gp_Pln, gp_Pnt, gp_Vec
    n = [float(c) for c in plane["normal"]]
    q = math.sqrt(sum(c * c for c in n))
    n = [c / q for c in n]
    c = [float(x) for x in plane["centre_mm"]]
    P = [float(x) for x in plane["offsets_mm"]]
    h = float(plane["half_size_mm"])
    k = int(k)
    if not 0 <= k <= len(P):
        raise LookupError(f"slab {k} does not exist ({len(P)} split planes)")
    lo = P[k - 1] if k > 0 else P[0] - h
    hi = P[k] if k < len(P) else P[-1] + h
    s = sum(c[i] * n[i] for i in range(3)) - lo
    c0 = [c[i] - s * n[i] for i in range(3)]
    face = BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(*c0), gp_Dir(*n)), -h, h, -h, h).Face()
    return BRepPrimAPI_MakePrism(face, gp_Vec(*[(hi - lo) * x for x in n])).Shape()


def _clip_region(plane, side):
    """The closed region a witness clip names: "above" / "below" the seat plane (phase 6) or "slab:k" (phase 8)."""
    if isinstance(side, str) and side.startswith("slab:"):
        return lift_off_slab(plane, side.split(":", 1)[1])
    return lift_off_halfspace(plane, side)


def lift_off_clip(shape, half):
    """The part of a face inside a half-space prism (Boolean common) as a compound of faces; None if empty;
    raises RuntimeError when the Boolean fails."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    op = BRepAlgoAPI_Common(shape, half)
    if not op.IsDone():
        raise RuntimeError("seat-plane split Boolean failed")
    faces = []
    e = TopExp_Explorer(op.Shape(), TopAbs_FACE)
    while e.More():
        faces.append(e.Current())
        e.Next()
    if not faces:
        return None
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound
    comp = TopoDS_Compound()
    b = BRep_Builder()
    b.MakeCompound(comp)
    for f in faces:
        b.Add(comp, f)
    return comp


def lift_off_clip_solid(shape, half):
    """The part of a solid inside a half-space prism (Boolean common), or None when it holds no solid; raises
    RuntimeError when the Boolean fails."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    op = BRepAlgoAPI_Common(shape, half)
    if not op.IsDone():
        raise RuntimeError("seat-plane split Boolean failed")
    res = op.Shape()
    return res if TopExp_Explorer(res, TopAbs_SOLID).More() else None


def lift_off_shape(keys, faces, solid_fn, translation, clips=None, plane=None):
    """The shape a lift-off witness names: the solids by key, or only the listed faces of a solid
    (faces = {key: [index, ...]}), a face optionally clipped by the seat plane (clips = {key: {"index": "above" |
    "below"}}) or a whole solid clipped (clips = {key: {"solid": "above" | "below"}}: SPEC6 P6-E2 pieces), with
    `plane` = the witness's seat_plane, as one compound, translated by `translation` (mm) when given. Clipping
    happens at the CAD pose, before the translation."""
    from OCP.gp import gp_Trsf, gp_Vec
    parts, halves = [], {}
    for k in keys:
        s = solid_fn(k)
        if faces and k in faces:
            idxs = list(faces[k])
            for i, f in zip(idxs, _faces_by_index(s, idxs)):
                side = ((clips or {}).get(k) or {}).get(str(i))
                if side:
                    if plane is None:
                        raise LookupError("a clipped face needs the witness's seat_plane")
                    if side not in halves:
                        halves[side] = _clip_region(plane, side)
                    f = lift_off_clip(f, halves[side])
                    if f is None:
                        raise LookupError(f"face {i} of {k} has no part {side} the seat plane")
                parts.append(f)
        else:
            side = ((clips or {}).get(k) or {}).get("solid")
            if side:
                if plane is None:
                    raise LookupError("a clipped solid needs the witness's seat_plane")
                if side not in halves:
                    halves[side] = _clip_region(plane, side)
                s = lift_off_clip_solid(s, halves[side])
                if s is None:
                    raise LookupError(f"{k} has no part {side} the seat plane")
            parts.append(s)
    if not parts:
        raise LookupError("the witness names no shape")
    shape = compound(parts)
    if translation and any(float(c) for c in translation):
        t = gp_Trsf()
        t.SetTranslation(gp_Vec(*[float(c) for c in translation]))
        shape = place(shape, t)
    return shape


# ============================================================================== variation witnesses (phase 7)
#
# phase7/SPEC.md 2.2: the rigid-column model. Pi_j is the base face of support j swept against n through the whole
# base (a finite prism of depth `prism_depth_mm`, reaching below the base's lowest point); the support column is
# K_j = B n Pi_j and the rest of the base B_rest = B - U Pi_j. Under a configuration the column moves by delta_j * n,
# the moving part by (s0 + t) * n, everything else stays. A variation witness (lift_off family with a "variation"
# block) names the column and rest solids by derived keys ("@1:pan#support:pad_b", "@1:pan#base_rest", "/2" ... for
# further solids of one piece); variation_rebuild() rebuilds them from the recorded base face indices with the same
# functions seat_variation.py used, so the replayed shapes are the checker's.

def variation_prism(face, normal, depth):
    """Pi_j: the face swept by `depth` mm against the unit normal (half-open prism made finite), as a solid."""
    from OCP.BRepGProp import BRepGProp
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.GProp import GProp_GProps
    from OCP.gp import gp_Vec
    n = [float(c) for c in normal]
    k = math.sqrt(sum(c * c for c in n))
    d = float(depth)
    shape = BRepPrimAPI_MakePrism(face, gp_Vec(*[-d * c / k for c in n])).Shape()
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, g)
    if g.Mass() < 0:
        shape = shape.Reversed()
    return shape


def _solids_of(shape):
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    out = []
    e = TopExp_Explorer(shape, TopAbs_SOLID)
    while e.More():
        out.append(e.Current())
        e.Next()
    return out


def variation_piece_keys(bkey, piece, count):
    """Derived keys of the solids of one piece of one base solid: KEY#support:NAME or KEY#base_rest, then /2, /3."""
    return [f"{bkey}#{piece}" + (f"/{i}" if i > 1 else "") for i in range(1, count + 1)]


def variation_pieces(base, prisms):
    """The rigid-column split. base: [(solid key, solid)], prisms: [(pair name, prism)] in declaration order.
    Returns {"columns": {pair: [(key, solid)]}, "rest": [(key, solid)], "per_base": [{"solid", "columns": {pair:
    [solids]}, "rest": [solids], "shapes": {"columns": {pair: shape}, "rest": shape}}]}. Raises RuntimeError when a
    Boolean fails."""
    from OCP.BRep import BRep_Builder
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut
    from OCP.TopoDS import TopoDS_Compound
    tool = TopoDS_Compound()
    bld = BRep_Builder()
    bld.MakeCompound(tool)
    for _, p in prisms:
        bld.Add(tool, p)
    out = {"columns": {name: [] for name, _ in prisms}, "rest": [], "per_base": []}
    for bkey, b in base:
        row = {"solid": bkey, "columns": {}, "rest": [], "shapes": {"columns": {}, "rest": None}}
        for name, p in prisms:
            op = BRepAlgoAPI_Common(b, p)
            if not op.IsDone():
                raise RuntimeError(f"column Boolean (common of {bkey} and the prism of {name}) failed")
            sols = _solids_of(op.Shape())
            row["columns"][name] = sols
            row["shapes"]["columns"][name] = op.Shape()
            out["columns"][name] += list(zip(variation_piece_keys(bkey, f"support:{name}", len(sols)), sols))
        op = BRepAlgoAPI_Cut(b, tool)
        if not op.IsDone():
            raise RuntimeError(f"rest-of-base Boolean (cut of {bkey} by the prisms) failed")
        sols = _solids_of(op.Shape())
        row["rest"] = sols
        row["shapes"]["rest"] = op.Shape()
        out["rest"] += list(zip(variation_piece_keys(bkey, "base_rest", len(sols)), sols))
        out["per_base"].append(row)
    return out


def variation_rebuild(var, solid_fn):
    """{derived key: solid} of a variation witness: the base solids by key, each column's prism from its recorded
    base face index, then variation_pieces(). Raises LookupError / RuntimeError."""
    base_keys = list(var.get("base_solids") or [])
    faces = var.get("column_faces") or {}
    owners = var.get("column_face_solids") or {}
    if not base_keys or not faces:
        raise LookupError("the variation witness names no base solid or no column face")
    prisms = []
    for name, idxs in faces.items():
        key = owners.get(name)
        if key is None:
            raise LookupError(f"column {name}: the witness names no solid for its base face")
        fs = _faces_by_index(solid_fn(key), list(idxs))
        if len(fs) != 1:
            raise LookupError(f"column {name}: one base face expected, got {len(fs)}")
        prisms.append((name, variation_prism(fs[0], var["normal"], var["prism_depth_mm"])))
    pcs = variation_pieces([(k, solid_fn(k)) for k in base_keys], prisms)
    out = {}
    for lst in list(pcs["columns"].values()) + [pcs["rest"]]:
        for k, s in lst:
            out[k] = s
    return out


def lift_off_measure(mover, obstacle, what, ref=None):
    """{"distance_mm", "mover_xyz_mm", "obstacle_xyz_mm"[, "common_volume_mm3"]}; raises RuntimeError when a
    query fails."""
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
        sols.append(([p1.X(), p1.Y(), p1.Z()], [p2.X(), p2.Y(), p2.Z()]))
    # points only (the distance is Value()): skip solutions whose points the kernel left unset (0, 0, 0)
    good = [s for s in sols if abs(math.dist(s[0], s[1]) - d.Value()) <= 1e-6] or sols
    if ref is not None and len(good) > 1:
        good.sort(key=lambda s: math.dist(s[1], ref))
    out = {"distance_mm": d.Value(), "mover_xyz_mm": good[0][0], "obstacle_xyz_mm": good[0][1]}
    if "common_volume" in (what or []):
        op = BRepAlgoAPI_Common(mover, obstacle)
        if not op.IsDone():
            raise RuntimeError("common-volume Boolean failed")
        g = GProp_GProps()
        BRepGProp.VolumeProperties_s(op.Shape(), g)
        out["common_volume_mm3"] = abs(g.Mass())
    return out


def lift_off_claim(claim, meas, exp):
    """Does the claim hold on these numbers? contact (distance <= 1e-4 mm), penetration / interference (common
    volume > 1e-3 mm3), no_penetration, below_floor (clearance < requirement - band; 0 when overlapping), value
    (no predicate)."""
    d = meas.get("distance_mm")
    v = meas.get("common_volume_mm3")
    if claim == "contact":
        return d is not None and d <= LIFT_CONTACT_MM
    if claim in ("penetration", "interference"):
        return v is not None and v > LIFT_PENETRATION_MM3
    if claim == "no_penetration":
        return v is not None and v <= LIFT_PENETRATION_MM3
    if claim == "below_floor":
        req, band = _num(exp.get("requirement_mm")), _num(exp.get("band_mm")) or 0.0
        clearance = 0.0 if (v is not None and v > LIFT_PENETRATION_MM3) else d
        return req is not None and clearance is not None and clearance < req - band
    return True


def _close_lift_vol(a, b):
    return abs(a - b) <= LIFT_VOL_TOL_MM3 + LIFT_VOL_REL * max(abs(a), abs(b))


def replay_lift_off(w, loader):
    """One lift-off witness -> {"id", "status": agree | disagree | not_replayable, ...}."""
    out = {"id": w.get("id"), "kind": w.get("kind"), "family": "lift_off", "rule": w.get("rule"),
           "item": w.get("item"),
           "tolerances": {"distance_mm": LIFT_DIST_TOL_MM, "volume_mm3": LIFT_VOL_TOL_MM3,
                          "volume_relative": LIFT_VOL_REL}}
    exp, pose = _d(w.get("expected")), _d(w.get("pose"))
    if _num(exp.get("distance_mm")) is None:
        return {**out, "status": "not_replayable", "message": "the witness has no expected distance"}
    by_slot, inputs = {}, []
    for inp in w.get("inputs") or []:
        inp = _d(inp)
        path, problem = loader.check(inp)
        inputs.append({"slot": inp.get("slot"), "file": path, "sha256": loader.hashes.get(path), "ok": problem is None})
        if problem:
            return {**out, "status": "not_replayable", "message": problem, "inputs": inputs}
        by_slot[inp.get("slot")] = path

    def solid(key):
        slot_s = key[1:].split(":", 1)[0] if key.startswith("@") else None
        try:
            slot = int(slot_s)
        except (TypeError, ValueError):
            raise LookupError(f"solid key {key!r} names no input slot")
        if slot not in by_slot:
            raise LookupError(f"solid {key} is in slot {slot}, which the witness lists no input for")
        lf = loader.leaves(by_slot[slot], slot).get(key)
        if lf is None:
            raise LookupError(f"solid {key} is not in {by_slot[slot]}")
        return state_posed(key, lf.shape, pose)          # phase10/SPEC.md 6.1: unchanged without a state pose

    mover, obstacle = _d(w.get("mover")), _d(w.get("obstacle"))
    try:
        plane = w.get("seat_plane") if isinstance(w.get("seat_plane"), dict) else None
        shape_of = solid
        if isinstance(w.get("variation"), dict):        # phase 7: B_rest and support columns rebuilt from base faces
            derived = variation_rebuild(w["variation"], solid)
            out["variation"] = {k: w["variation"].get(k) for k in ("piece", "configuration", "s0_mm", "t_mm", "s_mm")}

            def shape_of(key):
                return derived[key] if key in derived else solid(key)
        m = lift_off_shape(list(mover.get("solids") or []), mover.get("faces"), shape_of,
                           pose.get("mover_translation_mm"), mover.get("clips"), plane)
        o = lift_off_shape(list(obstacle.get("solids") or []), obstacle.get("faces"), shape_of,
                           pose.get("obstacle_translation_mm"), obstacle.get("clips"), plane)
    except (LookupError, ValueError, KeyError, TypeError, RuntimeError) as e:
        return {**out, "status": "not_replayable", "message": f"{type(e).__name__}: {e}", "inputs": inputs}
    what = list(w.get("measure") or ["distance"])
    try:
        got = lift_off_measure(m, o, what, _d(w.get("points")).get("obstacle_xyz_mm"))
    except RuntimeError as e:
        return {**out, "status": "not_replayable", "message": str(e), "inputs": inputs}
    problems = []
    diffs = {"distance_mm": got["distance_mm"] - float(exp["distance_mm"])}
    if abs(diffs["distance_mm"]) > LIFT_DIST_TOL_MM:
        problems.append(f"distance {got['distance_mm']:.7f} mm, expected {float(exp['distance_mm']):.7f} mm")
    if "common_volume" in what:
        ev = _num(exp.get("common_volume_mm3"))
        if ev is None:
            problems.append("the witness expects a common volume but gives none")
        else:
            diffs["common_volume_mm3"] = got["common_volume_mm3"] - ev
            if not _close_lift_vol(got["common_volume_mm3"], ev):
                problems.append(f"common volume {got['common_volume_mm3']:.6f} mm3, expected {ev:.6f} mm3")
    holds = lift_off_claim(exp.get("claim"), got, exp)
    if "holds" in exp and bool(exp["holds"]) != holds:
        problems.append(f"claim '{exp.get('claim')}' {'holds' if holds else 'does not hold'} on the replayed numbers, "
                        f"the witness says it {'holds' if exp['holds'] else 'does not'}")
    rec = {**out, "status": "disagree" if problems else "agree", "expected": exp,
           "replayed": {"distance_mm": got["distance_mm"], "common_volume_mm3": got.get("common_volume_mm3"),
                        "claim": exp.get("claim"), "holds": holds},
           "differences": {k: round(v, 12) for k, v in diffs.items()},
           "points": {"mover_xyz_mm": [round(c, 6) for c in got["mover_xyz_mm"]],
                      "obstacle_xyz_mm": [round(c, 6) for c in got["obstacle_xyz_mm"]]},
           "inputs": inputs}
    if problems:
        rec["message"] = "; ".join(problems)
    return rec


# ============================================================================== slide witnesses (phase 9)
#
# phase9/SPEC.md 3 and errata P9-E1: M and B are split into cells at up to three guide planes, and each original face
# of a solid is clipped to the cells (face parts); a face part may further be split by the closed prism over the
# declared guide faces of one plane (P9-E1 item 3). A slide witness (family "slide", written by slide.py) names each
# side as a list of part specs:
#     {"solid": KEY, "face_index": i | null, "cell": "+-" | null, "prisms": [{"plane": k, "mode": "in" | "out",
#      "faces": [{"solid": KEY, "face_index": j}, ...]}]}
# face_index null = the solid (a cell when "cell" is given); "cell" given = clipped to that cell's region (built from
# the witness's guide_planes: normals, offsets, centre, half size). Everything is rebuilt at the CAD pose with the
# functions below, then the mover is translated by pose.mover_translation_mm. slide.py builds its expected numbers with
# these same functions, so the replayed shapes are the checker's.

def slide_halfspace(spec, k, sign):
    """The closed half-space {n_k.x >= c_k} (sign "+") or {n_k.x <= c_k} ("-") of guide plane k as a finite prism."""
    pl = spec["planes"][int(k)]
    return lift_off_halfspace({"normal": pl["normal"], "plane_offset_mm": pl["offset_mm"],
                               "centre_mm": spec["centre_mm"], "half_size_mm": spec["half_size_mm"]},
                              "above" if sign == "+" else "below")


def slide_region(spec, signs):
    """The closed cell region of a sign string (one sign per guide plane, in plane order): the Boolean common of the
    half-space prisms, or None when it is empty. Raises RuntimeError when a Boolean fails."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    signs = str(signs or "")
    if len(signs) != len(spec["planes"]):
        raise LookupError(f"cell {signs!r} does not match {len(spec['planes'])} guide plane(s)")
    if not signs:
        raise LookupError("no guide plane: there is no cell region")
    reg = slide_halfspace(spec, 0, signs[0])
    for k in range(1, len(signs)):
        op = BRepAlgoAPI_Common(reg, slide_halfspace(spec, k, signs[k]))
        if not op.IsDone():
            raise RuntimeError("cell region Boolean failed")
        reg = op.Shape()
        if not TopExp_Explorer(reg, TopAbs_SOLID).More():
            return None
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(reg, g)
    return reg if abs(g.Mass()) > 1e-9 else None


def slide_prism(faces, normal, half_size):
    """The closed prism over planar faces along +-normal (half_size each way), fused into one solid."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.gp import gp_Vec
    n = [float(c) for c in normal]
    q = math.sqrt(sum(c * c for c in n))
    h = float(half_size)
    out = None
    for f in faces:
        for sgn in (1.0, -1.0):
            pr = BRepPrimAPI_MakePrism(f, gp_Vec(*[sgn * h * c / q for c in n])).Shape()
            if out is None:
                out = pr
            else:
                op = BRepAlgoAPI_Fuse(out, pr)
                if not op.IsDone():
                    raise RuntimeError("guide prism Boolean failed")
                out = op.Shape()
    if out is None:
        raise LookupError("a guide prism needs at least one face")
    return out


def slide_prism_part(shape, prism, mode):
    """The part of a face (or compound of faces) inside ("in", Boolean common) or outside ("out", cut) a prism, as a
    compound of faces, or None when empty. Raises RuntimeError when the Boolean fails."""
    from OCP.BRep import BRep_Builder
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS_Compound
    op = BRepAlgoAPI_Common(shape, prism) if mode == "in" else BRepAlgoAPI_Cut(shape, prism)
    if not op.IsDone():
        raise RuntimeError("guide prism split Boolean failed")
    faces = []
    e = TopExp_Explorer(op.Shape(), TopAbs_FACE)
    while e.More():
        faces.append(e.Current())
        e.Next()
    if not faces:
        return None
    comp = TopoDS_Compound()
    b = BRep_Builder()
    b.MakeCompound(comp)
    for f in faces:
        b.Add(comp, f)
    return comp


def slide_part_shape(part, solid_fn, spec, cache=None):
    """One part spec -> its shape at the CAD pose (see the block comment). Raises LookupError / RuntimeError."""
    cache = cache if cache is not None else {}
    key = part["solid"]
    s = solid_fn(key)
    cell = part.get("cell")
    idx = part.get("face_index")
    if cell is not None and ("region", cell) not in cache:
        cache[("region", cell)] = slide_region(spec, cell)
    reg = cache.get(("region", cell)) if cell is not None else None
    if cell is not None and reg is None:
        raise LookupError(f"cell {cell} is empty")
    if idx is None:
        shape = s if cell is None else lift_off_clip_solid(s, reg)
        if shape is None:
            raise LookupError(f"{key} has no part in cell {cell}")
        return shape
    shape = _faces_by_index(s, [idx])[0]
    if cell is not None:
        shape = lift_off_clip(shape, reg)
        if shape is None:
            raise LookupError(f"face {idx} of {key} has no part in cell {cell}")
    for pr in part.get("prisms") or []:
        fk = json.dumps(pr.get("faces"), sort_keys=True) + str(pr.get("plane"))
        if ("prism", fk) not in cache:
            faces = [_faces_by_index(solid_fn(f["solid"]), [f["face_index"]])[0] for f in pr.get("faces") or []]
            cache[("prism", fk)] = slide_prism(faces, spec["planes"][int(pr["plane"])]["normal"], spec["half_size_mm"])
        shape = slide_prism_part(shape, cache[("prism", fk)], pr.get("mode"))
        if shape is None:
            raise LookupError(f"face {idx} of {key} has no part {pr.get('mode')} the guide prism of plane {pr.get('plane')}")
    return shape


def slide_shape(parts, solid_fn, spec, translation=None, cache=None):
    """A list of part specs -> one compound, translated by `translation` (mm) when given."""
    from OCP.gp import gp_Trsf, gp_Vec
    if not parts:
        raise LookupError("the witness names no shape")
    shape = compound([slide_part_shape(p, solid_fn, spec, cache) for p in parts])
    if translation and any(float(c) for c in translation):
        t = gp_Trsf()
        t.SetTranslation(gp_Vec(*[float(c) for c in translation]))
        shape = place(shape, t)
    return shape


def replay_slide(w, loader):
    """One slide witness -> {"id", "status": agree | disagree | not_replayable, ...} (tolerances as lift-off)."""
    out = {"id": w.get("id"), "kind": w.get("kind"), "family": "slide", "rule": w.get("rule"),
           "item": w.get("item"),
           "tolerances": {"distance_mm": LIFT_DIST_TOL_MM, "volume_mm3": LIFT_VOL_TOL_MM3,
                          "volume_relative": LIFT_VOL_REL}}
    exp, pose = _d(w.get("expected")), _d(w.get("pose"))
    if _num(exp.get("distance_mm")) is None:
        return {**out, "status": "not_replayable", "message": "the witness has no expected distance"}
    by_slot, inputs = {}, []
    for inp in w.get("inputs") or []:
        inp = _d(inp)
        path, problem = loader.check(inp)
        inputs.append({"slot": inp.get("slot"), "file": path, "sha256": loader.hashes.get(path), "ok": problem is None})
        if problem:
            return {**out, "status": "not_replayable", "message": problem, "inputs": inputs}
        by_slot[inp.get("slot")] = path

    def solid(key):
        slot_s = key[1:].split(":", 1)[0] if key.startswith("@") else None
        try:
            slot = int(slot_s)
        except (TypeError, ValueError):
            raise LookupError(f"solid key {key!r} names no input slot")
        if slot not in by_slot:
            raise LookupError(f"solid {key} is in slot {slot}, which the witness lists no input for")
        lf = loader.leaves(by_slot[slot], slot).get(key)
        if lf is None:
            raise LookupError(f"solid {key} is not in {by_slot[slot]}")
        return state_posed(key, lf.shape, pose)          # phase10/SPEC.md 6.1: unchanged without a state pose

    spec = w.get("guide_planes") if isinstance(w.get("guide_planes"), dict) else {"planes": []}
    try:
        cache = {}
        m = slide_shape(list(_d(w.get("mover")).get("parts") or []), solid, spec, pose.get("mover_translation_mm"), cache)
        o = slide_shape(list(_d(w.get("obstacle")).get("parts") or []), solid, spec, None, cache)
    except (LookupError, ValueError, KeyError, TypeError, RuntimeError) as e:
        return {**out, "status": "not_replayable", "message": f"{type(e).__name__}: {e}", "inputs": inputs}
    what = list(w.get("measure") or ["distance"])
    try:
        got = lift_off_measure(m, o, what, _d(w.get("points")).get("obstacle_xyz_mm"))
    except RuntimeError as e:
        return {**out, "status": "not_replayable", "message": str(e), "inputs": inputs}
    problems = []
    diffs = {"distance_mm": got["distance_mm"] - float(exp["distance_mm"])}
    if abs(diffs["distance_mm"]) > LIFT_DIST_TOL_MM:
        problems.append(f"distance {got['distance_mm']:.7f} mm, expected {float(exp['distance_mm']):.7f} mm")
    if "common_volume" in what:
        ev = _num(exp.get("common_volume_mm3"))
        if ev is None:
            problems.append("the witness expects a common volume but gives none")
        else:
            diffs["common_volume_mm3"] = got["common_volume_mm3"] - ev
            if not _close_lift_vol(got["common_volume_mm3"], ev):
                problems.append(f"common volume {got['common_volume_mm3']:.6f} mm3, expected {ev:.6f} mm3")
    holds = lift_off_claim(exp.get("claim"), got, exp)
    if "holds" in exp and bool(exp["holds"]) != holds:
        problems.append(f"claim '{exp.get('claim')}' {'holds' if holds else 'does not hold'} on the replayed numbers, "
                        f"the witness says it {'holds' if exp['holds'] else 'does not'}")
    rec = {**out, "status": "disagree" if problems else "agree", "expected": exp,
           "replayed": {"distance_mm": got["distance_mm"], "common_volume_mm3": got.get("common_volume_mm3"),
                        "claim": exp.get("claim"), "holds": holds},
           "differences": {k: round(v, 12) for k, v in diffs.items()},
           "points": {"mover_xyz_mm": [round(c, 6) for c in got["mover_xyz_mm"]],
                      "obstacle_xyz_mm": [round(c, 6) for c in got["obstacle_xyz_mm"]]},
           "inputs": inputs}
    if problems:
        rec["message"] = "; ".join(problems)
    return rec


# ============================================================================== swing witnesses (phase 10)
#
# phase10/SPEC.md 3 and erratum P10-E1: M and B are split into cells at up to three separators about the hinge axis
# (cylinders {rho = r}, planes {z = c}), at the CAD pose; each original face of a solid is clipped to the cells (face
# parts); a face part may further be split by the radial region over the declared faces of one separator (M3) or, for a
# plane separator, the prism over them along +-a. A swing witness (family "swing", written by swing.py) names each side
# as a list of part specs:
#     {"solid": KEY, "face_index": i | null, "cell": "io+-..." | null, "regions": [{"separator": k, "mode": "in" | "out",
#      "faces": [{"solid": KEY, "face_index": j}, ...]}]}
# and carries `separators` = {"axis": {"point_mm", "direction"}, "separators": [{"index", "kind", "radius_mm" |
# "offset_mm" (a.(x - p)), "moving_side"}], "centre_mm", "half_size_mm"}. Everything is rebuilt at the CAD pose with the
# functions below (cells are rotation-invariant), then the mover is turned by pose.rotations. A solid that the state
# poses (pose.rotations entries with "pose": "state") is turned first, at lookup. swing.py builds its expected numbers
# with these same functions.

def state_posed(key, shape, pose):
    """A solid turned by the state rotations of a witness pose that list it (phase10/SPEC.md 6.1); the shape itself when
    the pose has none (every witness written before phase 10)."""
    for rot in (_d(pose).get("rotations") or []):
        if not isinstance(rot, dict) or rot.get("pose") != "state" or key not in (rot.get("solids") or []):
            continue
        shape = place(shape, _rotation_trsf(rot))
    return shape


def _rotation_trsf(rot):
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf
    a = [float(c) for c in rot["axis"]]
    q = math.sqrt(sum(c * c for c in a))
    t = gp_Trsf()
    t.SetRotation(gp_Ax1(gp_Pnt(*[float(c) for c in rot["point_mm"]]), gp_Dir(*[c / q for c in a])),
                  math.radians(float(rot["angle_deg"])))
    return t


def _swing_frame(spec):
    ax = _d(spec.get("axis"))
    p = [float(c) for c in ax["point_mm"]]
    a = [float(c) for c in ax["direction"]]
    q = math.sqrt(sum(c * c for c in a))
    a = [c / q for c in a]
    t = [1.0, 0.0, 0.0] if abs(a[0]) < 0.9 else [0.0, 1.0, 0.0]
    d = sum(t[i] * a[i] for i in range(3))
    e1 = [t[i] - d * a[i] for i in range(3)]
    q = math.sqrt(sum(c * c for c in e1))
    e1 = [c / q for c in e1]
    e2 = [a[1] * e1[2] - a[2] * e1[1], a[2] * e1[0] - a[0] * e1[2], a[0] * e1[1] - a[1] * e1[0]]
    return p, a, e1, e2


def _swing_cyl(p, a, r, z0, z1):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*[p[i] + z0 * a[i] for i in range(3)]), gp_Dir(*a)), r,
                                    z1 - z0).Shape()


def _swing_half(spec, n, off_world, side):
    return lift_off_halfspace({"normal": n, "plane_offset_mm": off_world, "centre_mm": spec["centre_mm"],
                               "half_size_mm": spec["half_size_mm"]}, side)


def swing_halfregion(spec, k, sign):
    """The closed region of one separator's side: cylinder "i" (rho <= r) / "o" (rho >= r), plane "+" (z >= c) / "-"
    (z <= c); finite solids larger than the model."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    p, a, _, _ = _swing_frame(spec)
    sep = spec["separators"][int(k)]
    c = [float(x) for x in spec["centre_mm"]]
    h = float(spec["half_size_mm"])
    zc = sum(a[i] * (c[i] - p[i]) for i in range(3))
    if sep["kind"] == "cylinder":
        r = float(sep["radius_mm"])
        inner = _swing_cyl(p, a, r, zc - 2 * h, zc + 2 * h)
        if sign == "i":
            return inner
        w = [c[i] - p[i] - zc * a[i] for i in range(3)]
        big = h + math.sqrt(sum(x * x for x in w)) + r + 10.0
        op = BRepAlgoAPI_Cut(_swing_cyl(p, a, big, zc - 2 * h, zc + 2 * h), inner)
        if not op.IsDone():
            raise RuntimeError("separator region Boolean failed")
        return op.Shape()
    off = float(sep["offset_mm"]) + sum(a[i] * p[i] for i in range(3))
    return _swing_half(spec, a, off, "above" if sign == "+" else "below")


def swing_region(spec, signs):
    """The closed cell region of a sign string (one sign per separator, in separator order), or None when empty."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    signs = str(signs or "")
    if len(signs) != len(spec.get("separators") or []) or not signs:
        raise LookupError(f"cell {signs!r} does not match {len(spec.get('separators') or [])} separator(s)")
    reg = swing_halfregion(spec, 0, signs[0])
    for k in range(1, len(signs)):
        op = BRepAlgoAPI_Common(reg, swing_halfregion(spec, k, signs[k]))
        if not op.IsDone():
            raise RuntimeError("cell region Boolean failed")
        reg = op.Shape()
        if not TopExp_Explorer(reg, TopAbs_SOLID).More():
            return None
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(reg, g)
    return reg if abs(g.Mass()) > 1e-9 else None


def swing_face_domain(face, spec):
    """(z1, z2, phi1, phi2 | None) of a cylindrical face about the hinge axis: the axial range and the angular range from
    its UV bounds (None = a full turn). Raises on a non-cylindrical face."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepTools import BRepTools
    from OCP.GeomAbs import GeomAbs_Cylinder
    from OCP.TopoDS import TopoDS
    fc = getattr(TopoDS, "Face_s", None) or TopoDS.Face
    f = fc(face)
    s = BRepAdaptor_Surface(f)
    if s.GetType() != GeomAbs_Cylinder:
        raise LookupError("a radial region needs a cylindrical declared face")
    p, a, e1, e2 = _swing_frame(spec)
    u0, u1, v0, v1 = BRepTools.UVBounds_s(f)
    pos = s.Cylinder().Position()
    X, Y = pos.XDirection(), pos.YDirection()
    X, Y = [X.X(), X.Y(), X.Z()], [Y.X(), Y.Y(), Y.Z()]
    cr = [X[1] * Y[2] - X[2] * Y[1], X[2] * Y[0] - X[0] * Y[2], X[0] * Y[1] - X[1] * Y[0]]
    sgn = 1.0 if sum(cr[i] * a[i] for i in range(3)) > 0 else -1.0
    zs = []
    for v in (v0, v1):
        q = s.Value((u0 + u1) / 2.0, v)
        zs.append(sum(a[i] * ([q.X(), q.Y(), q.Z()][i] - p[i]) for i in range(3)))
    span = u1 - u0
    if span >= 2 * math.pi - 1e-9:
        return min(zs), max(zs), None, None
    q = s.Value(u0 if sgn > 0 else u1, (v0 + v1) / 2.0)
    w = [q.X() - p[0], q.Y() - p[1], q.Z() - p[2]]
    ph = math.atan2(sum(w[i] * e2[i] for i in range(3)), sum(w[i] * e1[i] for i in range(3)))
    return min(zs), max(zs), ph, ph + span


def swing_radial_region(faces, spec, k):
    """M3: the closed region over a separator's declared faces: for a cylinder separator the radial region (a slab
    {z1 <= z <= z2}, intersected with the wedge [phi1, phi2] about the axis when the face is not a full turn), one per
    face, fused; for a plane separator the prism over the faces along +-a."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Fuse
    p, a, e1, e2 = _swing_frame(spec)
    sep = spec["separators"][int(k)]
    if sep["kind"] == "plane":
        return slide_prism(faces, a, spec["half_size_mm"])
    out = None
    pa = sum(a[i] * p[i] for i in range(3))
    for f in faces:
        z1, z2, f1, f2 = swing_face_domain(f, spec)
        reg = BRepAlgoAPI_Common(_swing_half(spec, a, z1 + pa, "above"), _swing_half(spec, a, z2 + pa, "below")).Shape()
        if f1 is not None:
            n1 = [-math.sin(f1) * e1[i] + math.cos(f1) * e2[i] for i in range(3)]
            n2 = [math.sin(f2) * e1[i] - math.cos(f2) * e2[i] for i in range(3)]
            h1 = _swing_half(spec, n1, sum(n1[i] * p[i] for i in range(3)), "above")
            h2 = _swing_half(spec, n2, sum(n2[i] * p[i] for i in range(3)), "above")
            wedge = (BRepAlgoAPI_Common(h1, h2) if f2 - f1 <= math.pi else BRepAlgoAPI_Fuse(h1, h2)).Shape()
            reg = BRepAlgoAPI_Common(reg, wedge).Shape()
        out = reg if out is None else BRepAlgoAPI_Fuse(out, reg).Shape()
    if out is None:
        raise LookupError("a radial region needs at least one face")
    return out


def swing_part_shape(part, solid_fn, spec, cache=None):
    """One part spec -> its shape at the CAD pose (see the block comment). Raises LookupError / RuntimeError."""
    cache = cache if cache is not None else {}
    key = part["solid"]
    s = solid_fn(key)
    cell = part.get("cell")
    idx = part.get("face_index")
    if cell is not None and ("region", cell) not in cache:
        cache[("region", cell)] = swing_region(spec, cell)
    reg = cache.get(("region", cell)) if cell is not None else None
    if cell is not None and reg is None:
        raise LookupError(f"cell {cell} is empty")
    if idx is None:
        shape = s if cell is None else lift_off_clip_solid(s, reg)
        if shape is None:
            raise LookupError(f"{key} has no part in cell {cell}")
        return shape
    shape = _faces_by_index(s, [idx])[0]
    if cell is not None:
        shape = lift_off_clip(shape, reg)
        if shape is None:
            raise LookupError(f"face {idx} of {key} has no part in cell {cell}")
    for rg in part.get("regions") or []:
        fk = json.dumps(rg.get("faces"), sort_keys=True) + str(rg.get("separator"))
        if ("radial", fk) not in cache:
            faces = [_faces_by_index(solid_fn(f["solid"]), [f["face_index"]])[0] for f in rg.get("faces") or []]
            cache[("radial", fk)] = swing_radial_region(faces, spec, rg.get("separator"))
        shape = slide_prism_part(shape, cache[("radial", fk)], rg.get("mode"))
        if shape is None:
            raise LookupError(f"face {idx} of {key} has no part {rg.get('mode')} the region over separator "
                              f"{rg.get('separator')}")
    return shape


def swing_shape(parts, solid_fn, spec, rotation=None, cache=None):
    """A list of part specs -> one compound, turned by `rotation` ({"point_mm", "axis", "angle_deg"}) when given."""
    if not parts:
        raise LookupError("the witness names no shape")
    shape = compound([swing_part_shape(p, solid_fn, spec, cache) for p in parts])
    if rotation and float(rotation.get("angle_deg") or 0.0):
        shape = place(shape, _rotation_trsf(rotation))
    return shape


def swing_closure(declared, solid_fn, rotation=None):
    """The closure of the declared faces of a swing probe witness (P10-E3 1), turned by `rotation` for the moving side."""
    faces = [_faces_by_index(solid_fn(f["solid"]), [f["face_index"]])[0] for f in declared or []]
    if not faces:
        raise LookupError("a probe witness names no declared face")
    shape = compound(faces)
    if rotation and float(rotation.get("angle_deg") or 0.0):
        shape = place(shape, _rotation_trsf(rotation))
    return shape


def swing_probe_measure(point, own, other, closure):
    """A probe point of a swing witness (P10-E3 1): its distance to its own part (<= 1e-6: it lies on it), to the declared
    closure (> 1e-6: it is off it) and to the other side (<= 1e-4: contact), exact B-rep distances; and whether the probe
    claim holds."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.gp import gp_Pnt
    v = BRepBuilderAPI_MakeVertex(gp_Pnt(*[float(c) for c in point])).Vertex()

    def dist(s):
        d = BRepExtrema_DistShapeShape(v, s)
        d.Perform()
        if not d.IsDone() or d.NbSolution() < 1:
            raise RuntimeError("probe distance query failed")
        return d.Value()
    a, b, c = dist(own), dist(closure), dist(other)
    return {"to_own_part_mm": a, "to_declared_closure_mm": b, "to_other_side_mm": c,
            "holds": a <= 1e-6 and b > 1e-6 and c <= LIFT_CONTACT_MM}


def replay_swing(w, loader):
    """One swing witness -> {"id", "status": agree | disagree | not_replayable, ...} (tolerances as lift-off: 1e-6 mm,
    1e-3 mm3 plus 1 %)."""
    out = {"id": w.get("id"), "kind": w.get("kind"), "family": "swing", "rule": w.get("rule"),
           "item": w.get("item"),
           "tolerances": {"distance_mm": LIFT_DIST_TOL_MM, "volume_mm3": LIFT_VOL_TOL_MM3,
                          "volume_relative": LIFT_VOL_REL}}
    exp, pose = _d(w.get("expected")), _d(w.get("pose"))
    if _num(exp.get("distance_mm")) is None:
        return {**out, "status": "not_replayable", "message": "the witness has no expected distance"}
    by_slot, inputs = {}, []
    for inp in w.get("inputs") or []:
        inp = _d(inp)
        path, problem = loader.check(inp)
        inputs.append({"slot": inp.get("slot"), "file": path, "sha256": loader.hashes.get(path), "ok": problem is None})
        if problem:
            return {**out, "status": "not_replayable", "message": problem, "inputs": inputs}
        by_slot[inp.get("slot")] = path

    def solid(key):
        slot_s = key[1:].split(":", 1)[0] if key.startswith("@") else None
        try:
            slot = int(slot_s)
        except (TypeError, ValueError):
            raise LookupError(f"solid key {key!r} names no input slot")
        if slot not in by_slot:
            raise LookupError(f"solid {key} is in slot {slot}, which the witness lists no input for")
        lf = loader.leaves(by_slot[slot], slot).get(key)
        if lf is None:
            raise LookupError(f"solid {key} is not in {by_slot[slot]}")
        return state_posed(key, lf.shape, pose)

    spec = w.get("separators") if isinstance(w.get("separators"), dict) else {"separators": []}
    rot = next((r for r in (pose.get("rotations") or []) if isinstance(r, dict) and r.get("pose") == "swing"), None)
    try:
        cache = {}
        m = swing_shape(list(_d(w.get("mover")).get("parts") or []), solid, spec, rot, cache)
        o = swing_shape(list(_d(w.get("obstacle")).get("parts") or []), solid, spec, None, cache)
    except (LookupError, ValueError, KeyError, TypeError, RuntimeError) as e:
        return {**out, "status": "not_replayable", "message": f"{type(e).__name__}: {e}", "inputs": inputs}
    what = list(w.get("measure") or ["distance"])
    try:
        got = lift_off_measure(m, o, what, _d(w.get("points")).get("obstacle_xyz_mm"))
    except RuntimeError as e:
        return {**out, "status": "not_replayable", "message": str(e), "inputs": inputs}
    problems = []
    diffs = {"distance_mm": got["distance_mm"] - float(exp["distance_mm"])}
    if abs(diffs["distance_mm"]) > LIFT_DIST_TOL_MM:
        problems.append(f"distance {got['distance_mm']:.7f} mm, expected {float(exp['distance_mm']):.7f} mm")
    if "common_volume" in what:
        ev = _num(exp.get("common_volume_mm3"))
        if ev is None:
            problems.append("the witness expects a common volume but gives none")
        else:
            diffs["common_volume_mm3"] = got["common_volume_mm3"] - ev
            if not _close_lift_vol(got["common_volume_mm3"], ev):
                problems.append(f"common volume {got['common_volume_mm3']:.6f} mm3, expected {ev:.6f} mm3")
    holds = lift_off_claim(exp.get("claim"), got, exp)
    if "holds" in exp and bool(exp["holds"]) != holds:
        problems.append(f"claim '{exp.get('claim')}' {'holds' if holds else 'does not hold'} on the replayed numbers, "
                        f"the witness says it {'holds' if exp['holds'] else 'does not'}")
    probe = None
    if isinstance(w.get("probe"), dict):            # P10-E3 1: re-measure the probe point pair
        pr = w["probe"]
        try:
            closure = swing_closure(pr.get("declared"), solid, rot if pr.get("side") == "moving" else None)
            own, other = (m, o) if pr.get("side") == "moving" else (o, m)
            probe = swing_probe_measure(pr.get("point_mm"), own, other, closure)
        except (LookupError, ValueError, KeyError, TypeError, RuntimeError) as e:
            return {**out, "status": "not_replayable", "message": f"probe: {type(e).__name__}: {e}", "inputs": inputs}
        ep = _d(exp.get("probe"))
        for k in ("to_own_part_mm", "to_declared_closure_mm", "to_other_side_mm"):
            if _num(ep.get(k)) is None or abs(probe[k] - float(ep[k])) > LIFT_DIST_TOL_MM:
                problems.append(f"probe {k} {probe[k]:.7f} mm, expected {ep.get(k)}")
        if bool(ep.get("holds")) != probe["holds"] or not probe["holds"]:
            problems.append(f"the probe claim (on its part, off the declared closure, within contact of the other side) "
                            f"{'holds' if probe['holds'] else 'does not hold'} on the replayed numbers")
    rec = {**out, "status": "disagree" if problems else "agree", "expected": exp,
           "replayed": {"distance_mm": got["distance_mm"], "common_volume_mm3": got.get("common_volume_mm3"),
                        "claim": exp.get("claim"), "holds": holds, **({"probe": probe} if probe else {})},
           "differences": {k: round(v, 12) for k, v in diffs.items()},
           "points": {"mover_xyz_mm": [round(c, 6) for c in got["mover_xyz_mm"]],
                      "obstacle_xyz_mm": [round(c, 6) for c in got["obstacle_xyz_mm"]]},
           "inputs": inputs}
    if problems:
        rec["message"] = "; ".join(problems)
    return rec


def replay(result, *, witness_ids=None, overrides=None, base_dir="."):
    """The replay report for a loaded result dict."""
    found = collect(result)
    picked = found
    unknown = []
    if witness_ids:
        ids = list(witness_ids)
        picked = [(p, w) for p, w in found if w.get("id") in ids]
        unknown = [i for i in ids if i not in {w.get("id") for _, w in found}]
    loader = Loader(overrides or {}, base_dir)
    rows = []
    for path, w in picked:
        try:
            r = replay_one(w, loader)
        except Exception as e:  # noqa: BLE001 - a kernel or loader failure: this witness cannot be replayed
            r = {"id": w.get("id"), "kind": w.get("kind"), "status": "not_replayable",
                 "message": f"{type(e).__name__}: {e}"}
        r["path"] = path
        rows.append(r)
    for i in unknown:
        rows.append({"id": i, "status": "not_replayable", "message": "no witness with this id in the result"})
    n = {s: sum(r["status"] == s for r in rows) for s in ("agree", "disagree", "not_replayable")}
    code = 3 if n["not_replayable"] else 1 if n["disagree"] else 0
    if not rows:
        code = 3
    return {"kind": KIND, "schema": 1,
            "created_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tolerances": {"distance_mm": DIST_TOL_MM, "volume_mm3": VOL_TOL_MM3, "volume_relative": VOL_REL,
                           "margin_mm": DIST_TOL_MM},
            "witnesses": rows, "summary": {"witnesses": len(rows), **n,
                                           "note": None if rows else "the result carries no witness"},
            "exit": code}


def _overrides(items):
    out = {}
    for it in items or []:
        if "=" not in it:
            raise ValueError(f"--input expects SLOT=FILE, got {it!r}")
        k, v = it.split("=", 1)
        out[int(k)] = v
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog="motioncheck replay",
                                 description="Recompute a result's witnesses (distance and common volume at each "
                                             "witness pose) from the input files, with OCCT directly.")
    ap.add_argument("result")
    ap.add_argument("--witness", action="append", metavar="ID", help="only this witness (repeatable)")
    ap.add_argument("--out", help="write the replay report JSON here")
    ap.add_argument("--input", action="append", metavar="SLOT=FILE",
                    help="read this file for an input slot (its sha256 must still match the witness)")
    a = ap.parse_args(argv)
    try:
        with open(a.result, "rb") as fh:
            raw = fh.read()
        result = json.loads(raw)
        ov = _overrides(a.input)
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    rep = replay(result, witness_ids=a.witness, overrides=ov, base_dir=os.path.dirname(os.path.abspath(a.result)))
    rep["result"] = {"file": os.path.abspath(a.result), "sha256": hashlib.sha256(raw).hexdigest()}
    for r in rep["witnesses"]:
        if r["status"] == "agree" and r.get("family") in ("lift_off", "slide", "swing"):
            g = r["replayed"]
            vol = (f", volume {g['common_volume_mm3']:.6f} mm3" if g.get("common_volume_mm3") is not None else "")
            print(f"agree          {r['id']}: distance {g['distance_mm']:.7f} mm (expected "
                  f"{r['expected']['distance_mm']:.7f}){vol}, claim {g['claim']}: {'holds' if g['holds'] else 'no'}")
        elif r["status"] == "agree":
            e, g = r["expected"], r["replayed"]
            print(f"agree          {r['id']}: distance {g['distance_mm']:.6f} mm (expected {e['distance_mm']:.6f}), "
                  f"volume {g['overlap_mm3']:.6f} mm3, margin {g['margin_mm']:+.6f} mm")
        else:
            print(f"{r['status']:<14} {r['id']}: {r.get('message')}")
    s = rep["summary"]
    print(f"{s['witnesses']} witness(es): {s['agree']} agree, {s['disagree']} disagree, "
          f"{s['not_replayable']} cannot be replayed")
    if a.out:
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        with open(a.out, "w") as fh:
            json.dump(rep, fh, indent=1)
    return rep["exit"]


if __name__ == "__main__":
    sys.exit(main())
