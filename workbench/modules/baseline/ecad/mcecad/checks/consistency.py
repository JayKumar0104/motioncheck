"""Consistency between the KiCad design and the assembly: the MCAD model's copy of the board, the pinned revision, and
module mates (a plug-in module's connector against the board connector it plugs into)."""
from __future__ import annotations

import math

import numpy as np

from .. import occ
from .base import CheckResult, Ctx, Finding, r6
from .motion import AXES


def mcad_board(ctx: Ctx, parts: dict, cfg: dict) -> CheckResult:
    """Does the assembly's board (solid and component solids) represent this KiCad revision?"""
    res = CheckResult("mcad_board", "The assembly's board model against the KiCad design")
    reg = ctx.reg
    tol = float(cfg.get("position_tolerance_mm", 0.05))
    if reg.board_solid:
        f = Finding("mcad_board/board_solid", res.check, "PASS", "board solid in the assembly",
                    subjects={"assembly_solids": [reg.board_solid]})
        f.measured = {"hole_rms_mm": r6(reg.rms), "hole_max_mm": r6(reg.max),
                      "unmatched_board_holes": reg.unmatched_board_holes,
                      "board_solid_thickness_mm": reg.board_solid_thickness}
        f.evidence = {"class": "exact"}
        f.info("measured", "board solid outline and holes (STEP) against the board file")
        probs = [p for p in reg.problems if p["code"] in ("holes_unmatched", "outline_mismatch")]
        if probs:
            f.verdict = "INCONCLUSIVE"
            for p in probs:
                f.reason("mcad_board_differs", p["message"])
            f.action = "update the enclosure model's board from this KiCad revision (re-export the board STEP)"
        else:
            f.reason("same_board", "every hole and the outline of the KiCad board match the assembly's board solid")
        res.findings.append(f)
    by_ref = {}
    extra = []
    for path, (ref, how) in parts.items():
        if ref is None:
            extra.append(path)
        else:
            by_ref.setdefault(ref, []).append((path, how))
    moved, absent, ok = [], [], 0
    Tinv = np.linalg.inv(ctx.T)
    sol = {s.path: s for s in ctx.asm.solids}
    for ref, comp in sorted(ctx.components.items()):
        if comp.evidence != "exact" or not any("board file model" in b.source for b in comp.bodies):
            continue
        hits = by_ref.get(ref, [])
        if not hits:
            absent.append(ref)
            continue
        mine = occ.box_union([b.bbox for b in comp.bodies])
        boxes = []
        for p, _ in hits:
            s = sol[p]
            boxes.append(occ.bbox(occ.moved(s.shape, Tinv)))                 # (a box of a box would be too large when the board stands turned in the assembly)
        theirs = occ.box_union(boxes)
        dev = max(abs(mine[i] - theirs[i]) for i in (0, 1, 3, 4))
        dz = max(abs(mine[2] - theirs[2]), abs(mine[5] - theirs[5]))
        if dev > tol:
            moved.append({"ref": ref, "xy_deviation_mm": r6(dev), "z_deviation_mm": r6(dz)})
        else:
            ok += 1
    f = Finding("mcad_board/components", res.check, "PASS", "component solids in the assembly")
    f.measured = {"matching": ok, "moved": moved, "absent_in_assembly": absent, "unmatched_solids_on_board": extra}
    f.evidence = {"class": "exact", "geometry": ["KiCad models placed from the board file", "assembly solids"]}
    f.info("measured", "positions of KiCad models and of the assembly's solids over the board")
    if moved or absent:
        f.verdict = "INCONCLUSIVE"
        if moved:
            f.reason("mcad_board_differs", f"{len(moved)} part(s) are placed differently in the assembly: "
                     + ", ".join(f"{m['ref']} ({m['xy_deviation_mm']} mm)" for m in moved[:10]))
        if absent:
            f.reason("mcad_board_differs", f"{len(absent)} modeled KiCad part(s) are absent from the assembly: "
                     + ", ".join(absent[:20]))
        f.action = "the enclosure model's board is not this revision; refresh it before trusting MCAD-only reviews"
    else:
        f.reason("same_parts", f"{ok} modeled KiCad parts sit where the assembly's board model has them")
    res.findings.append(f)
    res.summary = {"extra_solids_over_board": extra[:50]}
    return res


def revision(ctx: Ctx, lock: dict | None) -> CheckResult:
    res = CheckResult("revision", "Board revision against the pinned revision")
    ident = ctx.board.identity()
    if not lock:
        f = Finding("revision/unpinned", res.check, "PASS", "no pinned revision")
        f.reason("unpinned", "no lock file: run `mcecad pin` to record this revision's mechanical fingerprint")
        f.evidence = {"class": "design_data"}
        res.findings.append(f)
        return res
    fp_now = ctx.board.fingerprint()
    fp_lock = lock.get("board", {}).get("fingerprint", {})
    changed = sorted(k for k in fp_now if k != "all" and fp_lock.get(k) != fp_now[k])
    f = Finding("revision/board", res.check, "PASS", "mechanical content against the pin")
    f.measured = {"pinned_sha256": lock.get("board", {}).get("sha256"), "current_sha256": ident["sha256"],
                  "pinned_revision": lock.get("board", {}).get("revision"), "current_revision": ident["revision"],
                  "changed_categories": changed}
    f.evidence = {"class": "design_data"}
    if changed:
        f.verdict = "INCONCLUSIVE"
        diffs = _diff(lock.get("board", {}), ctx.board)
        f.measured["changes"] = diffs
        f.reason("board_revision_changed", f"the board's mechanical content changed since the pin ({', '.join(changed)}); "
                                           f"results apply to the new revision only after review and a new pin")
        f.action = "review the listed changes, then `mcecad pin` the project again"
    elif ident["sha256"] != lock.get("board", {}).get("sha256"):
        f.reason("electrical_only", "the board file changed, but not its mechanical content (routing, text, nets)")
    else:
        f.reason("same", "the board file is the pinned file")
    res.findings.append(f)
    for e in lock.get("enclosure", []):
        cur = next((x for x in ctx.asm.files if x.path == e.get("path")), None)
        if cur is not None and cur.sha256 != e.get("sha256"):
            g = Finding(f"revision/enclosure/{e.get('path')}", res.check, "INCONCLUSIVE", "enclosure file changed")
            g.reason("enclosure_changed", f"{e.get('path')} differs from the pinned file")
            g.evidence = {"class": "design_data"}
            res.findings.append(g)
    return res


def lock_data(board, asm, reg) -> dict:
    return {"kind": "mcecad.lock", "schema": 1,
            "board": {**board.identity(), "fingerprint": board.fingerprint(),
                      "placements": {r: [round(f.x, 4), round(f.y, 4), round(f.rot, 4), f.side] for r, f in board.footprints.items()},
                      "holes": {h.name: [round(h.x, 4), round(h.y, 4), round(h.diameter, 4)] for h in board.holes if h.kind != "via"},
                      "outline_bbox": [round(v, 4) for v in board.outline.outer.bbox()] if board.outline.outer else None,
                      "thickness": board.thickness},
            "enclosure": [{"path": f.path, "sha256": f.sha256} for f in asm.files],
            "registration": {"method": reg.method, "status": reg.status,
                             "transform": None if reg.T is None else [[round(float(v), 9) for v in row] for row in reg.T]}}


def _diff(locked: dict, board) -> dict:
    out = {"moved": [], "added": [], "removed": [], "holes_changed": [], "outline_changed": False}
    pl = locked.get("placements", {})
    for r, f in board.footprints.items():
        if r not in pl:
            out["added"].append(r)
            continue
        x, y, rot, side = pl[r]
        d = math.hypot(f.x - x, f.y - y)
        if d > 1e-3 or abs((f.rot - rot + 180) % 360 - 180) > 1e-3 or side != f.side:
            out["moved"].append({"ref": r, "shift_mm": round(d, 4), "rotation_change_deg": round((f.rot - rot + 180) % 360 - 180, 4),
                                 "side": [side, f.side] if side != f.side else f.side})
    out["removed"] = sorted(set(pl) - set(board.footprints))
    hl = locked.get("holes", {})
    now = {h.name: [round(h.x, 4), round(h.y, 4), round(h.diameter, 4)] for h in board.holes if h.kind != "via"}
    for k in sorted(set(hl) | set(now)):
        if hl.get(k) != now.get(k):
            out["holes_changed"].append({"hole": k, "pinned": hl.get(k), "now": now.get(k)})
    ob = locked.get("outline_bbox")
    if board.outline.outer and ob and [round(v, 4) for v in board.outline.outer.bbox()] != ob:
        out["outline_changed"] = True
    return out


def mates(ctx: Ctx, mates_cfg: list) -> CheckResult:
    """Module mates: the module's mating datum against the board connector's datum, along a declared axis."""
    res = CheckResult("module_mate", "Plug-in modules against the board connectors they mate with")
    for m in mates_cfg:
        name = m.get("name", m["board"])
        ref = m["board"]
        fp = ctx.board.footprints.get(ref)
        f = Finding(f"module_mate/{name}", res.check, "PASS", name, subjects={"components": [ref]})
        if fp is None:
            f.verdict = "INCONCLUSIVE"
            f.reason("unknown_ref", f"{ref} is not on the board")
            res.findings.append(f)
            continue
        sol, unmatched = ctx.asm.select_all(m["module"] if isinstance(m["module"], list) else [m["module"]])
        if not sol:
            f.verdict = "INCONCLUSIVE"
            f.reason("module_not_found", f"no assembly solid matches {m['module']!r}")
            res.findings.append(f)
            continue
        f.subjects["assembly_solids"] = [s.path for s in sol]
        a = np.array(AXES[m.get("axis", "+z")], float)          # board frame: from the board connector to the module
        T = ctx.board.thickness
        base_z = T if fp.side == "top" else 0.0
        # board datum: pads (centre in the plane, extreme along the axis) + declared offsets
        # the pad field: every pad and hole of the connector (numbered or not), so that partly populated headers keep
        # their true centre; lateral datum = centre of the field's box, axial datum = its extreme along the axis
        pads = np.array([[p.x, p.y, base_z] for p in fp.pads])
        bref = m.get("board_ref", {})
        comp = ctx.components.get(ref)
        face_from = bref.get("face", "model" if comp is not None and comp.evidence == "exact" else "pads")
        if face_from == "model" and comp is not None and comp.bodies:
            corners = np.array([[x, y, z] for b in comp.bodies for x in (b.bbox[0], b.bbox[3]) for y in (b.bbox[1], b.bbox[4])
                                for z in (b.bbox[2], b.bbox[5])])
            b_axis = float(np.max(corners @ a)) + float(bref.get("axis_offset_mm", 0.0))
            f.info("measured", f"{ref} mating face = extreme of its {comp.evidence} model along the axis")
        else:
            b_axis = float(np.max(pads @ a)) + float(bref.get("axis_offset_mm", 0.0))
            f.info("measured", f"{ref} mating face from its pads" + (" plus a declared offset" if bref.get("axis_offset_mm") else ""))
        lat_axes = [v for v in (np.array([1.0, 0, 0]), np.array([0, 1.0, 0]), np.array([0, 0, 1.0])) if abs(v @ a) < 0.5]
        b_lat = []
        for v in lat_axes:
            if abs(v[2]) > 0.5:
                b_lat.append(base_z + float(bref.get("height_mm", 0.0)))
            elif bref.get("lateral") == "anchor":
                b_lat.append(float(np.array([fp.x, fp.y, base_z]) @ v) + float(bref.get("lateral_offset_mm", 0.0)))
            else:
                b_lat.append(float((np.min(pads @ v) + np.max(pads @ v)) / 2) + float(bref.get("lateral_offset_mm", 0.0)))
        f.info("measured", f"{ref} pad positions from the board file")
        if bref:
            f.info("declared", f"board datum offsets {bref} ({m.get('basis', 'declared')})")
        # module datum: solids' box in the board frame
        Tinv = np.linalg.inv(ctx.T)
        corners = []
        for s in sol:
            q = occ.bbox(occ.moved(s.shape, Tinv))
            corners += [(x, y, z) for x in (q[0], q[3]) for y in (q[1], q[4]) for z in (q[2], q[5])]
        C = np.array(corners)
        mref = m.get("module_ref", {})
        m_axis = float(np.min(C @ a)) + float(mref.get("axis_offset_mm", 0.0))
        m_lat = []
        for v in lat_axes:
            if abs(v[2]) > 0.5 and "height_mm" in mref:
                m_lat.append(float(np.min(C @ v)) + float(mref["height_mm"]))
            else:
                m_lat.append(float((np.min(C @ v) + np.max(C @ v)) / 2) + float(mref.get("lateral_offset_mm", 0.0)))
        f.info("measured", f"module solids' extent in the assembly ({', '.join(s.name for s in sol)})")
        if mref:
            f.info("declared", f"module datum offsets {mref}")
        engage = b_axis - m_axis
        lat_err = [mm - bb for mm, bb in zip(m_lat, b_lat)]
        f.measured = {"axial_engagement_mm": r6(engage), "lateral_offsets_mm": r6(lat_err),
                      "lateral_axes_board_frame": [list(map(int, v)) for v in lat_axes]}
        lo, hi = (m.get("engagement_mm") or [None, None])
        lt = float(m.get("lateral_tolerance_mm", 0.25))
        f.requirement = {"engagement_mm": [lo, hi], "lateral_tolerance_mm": lt, "basis": m.get("basis", "declared")}
        f.evidence = {"class": "exact" if not bref and not mref else "declared"}
        bad, close = [], []
        for what, v, a_, b_ in [("engagement", engage, lo, hi)] + [("lateral offset", e, -lt, lt) for e in lat_err]:
            room = min(v - a_ if a_ is not None else math.inf, b_ - v if b_ is not None else math.inf)
            if room < ctx.u_reg - 1e-6:                                  # outside its limits by less than the band, or by less than the registration may be off
                close.append(f"{what} {v:+.4f} mm is not certain to be within [{a_}, {b_}] mm")
        if lo is not None and engage < lo - ctx.band - ctx.u_reg:
            bad.append(f"engagement {engage:.3f} mm below {lo} mm")
        if hi is not None and engage > hi + ctx.band + ctx.u_reg:
            bad.append(f"engagement {engage:.3f} mm above {hi} mm")
        for v, e in zip(lat_axes, lat_err):
            if abs(e) > lt + ctx.band + ctx.u_reg:
                bad.append(f"lateral offset {e:+.3f} mm along board {list(map(int, v))} (tolerance {lt} mm)")
        if bad:
            f.verdict = "FAIL" if not m.get("unverified_datums") else "INCONCLUSIVE"
            for b_ in bad:
                f.reason("mate_out_of_range", b_)
            if m.get("unverified_datums"):
                f.reason("unverified_datums", m["unverified_datums"])
            f.action = f"move the module or the connector so that the {name} datums agree"
        else:
            open_ = [(x, "near_threshold") for x in close]
            if unmatched:
                open_.append((f"no assembly solid matches {unmatched}", "selector_unmatched"))
            if face_from == "model" and comp is not None and comp.bodies and comp.evidence != "exact":
                open_.append((f"the mating face of {ref} is taken from geometry that is only {comp.evidence}", "approximate_geometry"))
            for said, code in open_:
                f.verdict = "INCONCLUSIVE"
                f.reason(code, said)
            if lo is None:
                f.reason("no_minimum", "no engagement_mm is declared, so how deep the two engage is measured and not judged")
            f.reason("in_range", f"engagement {engage:.3f} mm, lateral offsets {', '.join(f'{e:+.3f}' for e in lat_err)} mm")
            if m.get("unverified_datums"):
                f.verdict = "INCONCLUSIVE"
                f.reason("unverified_datums", m["unverified_datums"])
        res.findings.append(f)
    return res
