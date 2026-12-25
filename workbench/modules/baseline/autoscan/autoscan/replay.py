"""Re-measure the witnesses of a saved scan from the STEP files (SPEC 5: every witness is reproducible).

The inputs must have the SHA-256 recorded in the scan; otherwise nothing is replayed. Each witness is re-measured with
an independent call path (full solids instead of the face subsets the scan used, verified Booleans) and compared with
the recorded value. Composite evidence (a contact graph, a removal analysis, a pattern of hole sizes) is listed as not
replayable by a single query.
"""
from __future__ import annotations

import hashlib

import numpy as np

from . import occ


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _close(a, b, rel=1e-4, absol=1e-6):
    return a is not None and b is not None and abs(a - b) <= max(rel * max(abs(a), abs(b)), absol)


def replay(scan, only=None):
    from motioncheck.project_types import solid_key
    from motioncheck.step_loader import load_steps
    out = {"results": [], "agree": 0, "disagree": 0, "not_replayable": 0, "error": None}
    for f in scan["inputs"]:
        try:
            got = _sha(f["path"])
        except OSError as e:
            out["error"] = f"cannot read input {f['path']}: {e}"
            return out
        if got != f["sha256"]:
            out["error"] = f"input {f['path']} changed since the scan (sha256 {got[:12]} vs {f['sha256'][:12]})"
            return out
    paths = [f["path"] for f in sorted(scan["inputs"], key=lambda f: f["slot"])]
    asm = load_steps(paths if len(paths) > 1 else paths[0])
    shapes = {}
    for lf in asm.leaves:
        shapes.setdefault(solid_key(lf), lf.shape)
    feats = None
    vol_tol = float(((scan.get("profile") or {}).get("values") or {}).get("volume_tol_mm3", 1e-3))
    for fnd in scan["findings"]:
        if only and fnd["id"] != only:
            continue
        w = fnd.get("witness") or {}
        q = w.get("query")
        res = {"finding": fnd["id"], "query": q}
        try:
            if q == "exact_distance":
                d = occ.distance(shapes[w["a"]], shapes[w["b"]])
                ok = d is not None and _close(d.value, w["distance_mm"], 1e-6, 1e-7)
                res.update(status="agree" if ok else "disagree",
                           detail=f"distance {d.value if d else None} vs recorded {w['distance_mm']}")
            elif q == "boolean_common":
                fr = w.get("aligned_frame")
                frame = None if not fr else (np.array(fr["origin_mm"]), np.array(fr["axis"]),
                                             None if fr.get("x") is None else np.array(fr["x"]))
                _s, v, _note = occ.common_decided(shapes[w["a"]], shapes[w["b"]], vol_tol, frame)
                ok = _close(v, w["volume_mm3"])
                res.update(status="agree" if ok else "disagree", detail=f"common volume {v} vs recorded {w['volume_mm3']}")
            elif q == "face_gap":
                sa, sb = shapes[w["a"]], shapes[w["b"]]
                fa = occ.faces_of(sa)[w["face_a"] - 1]
                fb = occ.faces_of(sb)[w["face_b"] - 1]
                ga, gb = occ.face_geom(w["face_a"], fa), occ.face_geom(w["face_b"], fb)
                gap = (-gb.off) - ga.off
                ok = _close(gap, w["gap_mm"], 1e-6, 1e-7)
                res.update(status="agree" if ok else "disagree", detail=f"face gap {gap} vs recorded {w['gap_mm']}")
            elif q == "corridor_common":
                c_start, c_dir = np.array(w["start_mm"]), np.array(w["direction"])
                if w.get("volume_mm3") is None:
                    res.update(status="not_replayable", detail="the blocker was proven by an exact ball inside both "
                                                               "solids; its volume was not measured")
                else:
                    from .checks.holes import corridor_frame
                    cyl = occ.cylinder_solid(c_start, c_dir, w["radius_mm"], w["length_mm"])
                    _shp, v, _note = occ.common_decided(cyl, shapes[w["blocker"]], vol_tol,
                                                        corridor_frame(c_start, c_dir))
                    ok = _close(v, w["volume_mm3"])
                    res.update(status="agree" if ok else "disagree",
                               detail=f"corridor blocking volume {v} vs recorded {w['volume_mm3']}")
            elif q == "translation_witness" and w.get("witness_s_mm") is not None:
                mov = occ.compound([shapes[k] for k in w["moving"]]) if len(w["moving"]) > 1 else shapes[w["moving"][0]]
                obs = occ.compound([shapes[k] for k in w["obstacle"]]) if len(w["obstacle"]) > 1 else \
                    shapes[w["obstacle"][0]]
                _s, v = occ.common(occ.translated(mov, w["direction"], w["witness_s_mm"]), obs, verify=True)
                ok = v is not None and v > 1e-3 and _close(v, w["common_volume_mm3"], 1e-3)
                res.update(status="agree" if ok else "disagree",
                           detail=f"overlap at s = {w['witness_s_mm']}: {v} vs recorded {w['common_volume_mm3']}")
            elif q == "point_inside":
                ok = occ.depth_inside(w["point_mm"], shapes[w["b"]]) or occ.depth_inside(w["point_mm"], shapes[w["a"]])
                res.update(status="agree" if ok else "disagree",
                           detail="the witness point lies strictly inside the other solid" if ok else
                           "the witness point is not inside")
            elif q == "coaxial_gap":
                fa = occ.faces_of(shapes[w["shaft"]])[w["shaft_face"] - 1]
                fb = occ.faces_of(shapes[w["bore"]])[w["bore_face"] - 1]
                ga, gb = occ.face_geom(w["shaft_face"], fa), occ.face_geom(w["bore_face"], fb)
                gap = gb.r - ga.r
                ok = _close(gap, w["radial_gap_mm"], 1e-6, 1e-8)
                res.update(status="agree" if ok else "disagree", detail=f"radial gap {gap} vs recorded "
                                                                         f"{w['radial_gap_mm']}")
            elif q == "hole_axes":
                pa, da = np.array(w["axis_a"]["point_mm"]), occ.unit(w["axis_a"]["direction"])
                pb = np.array(w["axis_b"]["point_mm"])
                v = pb - pa
                off = float(np.linalg.norm(v - float(np.dot(v, da)) * da))
                rec = next((m["value"] for m in fnd["measured"] if m["name"] == "axis offset"), None)
                if feats is None:
                    feats = _features(asm, paths)
                holes = {h["id"]: h for h in feats.get("holes", [])}
                ha, hb = holes.get(w["hole_a"]), holes.get(w["hole_b"])
                same = ha is not None and hb is not None and np.allclose(ha["axis_point_mm"], w["axis_a"]["point_mm"],
                                                                        atol=1e-6)
                ok = same and _close(off, rec, 1e-6, 2e-5)     # axis points are recorded to 1e-6 mm
                res.update(status="agree" if ok else "disagree",
                           detail=f"axis offset {off} vs recorded {rec}; holes re-recognised: {same}")
            else:
                res.update(status="not_replayable", detail=f"composite evidence ({q}); see the finding's witness")
        except KeyError as e:
            res.update(status="disagree", detail=f"solid {e} not found in the inputs")
        except Exception as e:  # noqa: BLE001
            res.update(status="disagree", detail=f"replay failed: {type(e).__name__}: {e}")
        out["results"].append(res)
        out[{"agree": "agree", "disagree": "disagree"}.get(res["status"], "not_replayable")] += 1
    return out


def _features(asm, paths):
    from workbench.server import features as F
    from workbench.server import geometry as G
    from motioncheck.project_types import solid_key
    mid = "autoscan-replay-" + hashlib.sha256("|".join(paths).encode()).hexdigest()[:16]
    m = G._Model(mid, asm)
    sel = {}
    nodes = asm.nodes()
    for sl, p in nodes:
        sel[(sl, p)] = p
    m.info = {"solids": [{"key": solid_key(lf), "selector": lf.node_path, "volume_mm3": None,
                          "bbox_mm": [float(x) for x in occ.optimal_box(lf.shape)]} for lf in asm.leaves],
              "files": [{"path": p, "sha256": None} for p in paths]}
    with G.LOCK:
        G._CACHE[mid] = m
    try:
        return F.recognize(mid, budget_s=120.0)
    finally:
        with G.LOCK:
            G._CACHE.pop(mid, None)
            F.clear_cache()
