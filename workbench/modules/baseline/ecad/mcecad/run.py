"""One verification run: load, register, classify, build geometry, check, and write the structured result."""
from __future__ import annotations

import datetime as dt
import json
import math
import os
import platform
import time
import traceback

import numpy as np

from . import TOOL, __version__, geometry, occ
from . import registration as R
from .assembly import Assembly, identify_board_parts, infer_fasteners
from .checks import consistency, motion, mounting, static
from .checks.base import BAND, ORDER, SPARE, CheckResult, Ctx, Finding
from .errors import EXIT, InputError, SetupError
from .kicad import compat
from .kicad.board import load_board
from .kicad.models3d import Resolver
from .project import component_declarations, load_project


def utc_now():
    sde = os.environ.get("SOURCE_DATE_EPOCH")
    t = dt.datetime.fromtimestamp(int(sde), dt.timezone.utc) if sde and sde.isdigit() else dt.datetime.now(dt.timezone.utc)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def versions():
    v = {"tool": TOOL, "tool_version": __version__, "python": platform.python_version(), "platform": platform.platform()}
    try:
        import OCP
        v["ocp"] = getattr(OCP, "__version__", "unknown")
    except Exception:  # noqa: BLE001
        v["ocp"] = "unavailable"
    try:
        from OCP.Standard import Standard_Version
        v["occt"] = Standard_Version.String_s() if hasattr(Standard_Version, "String_s") else "unknown"
    except Exception:  # noqa: BLE001
        pass
    from .kicad import kicad_cli
    v["kicad_cli"] = kicad_cli.version()
    return v


def _register(p, board, asm, board_solid_b):
    """Run the declared method and every evidence-based method (board solid, mounting holes): the evidence methods are
    always cross-checks. A declared placement (explicit transform or points) that matches no evidence placement is a
    conflict and blocks the checks; one that matches one placement of an ambiguous fit selects it."""
    cfg = p.data.get("registration", {})
    method = cfg.get("method", "auto")
    tol = float(cfg.get("tolerance_mm", 0.05))
    regs = []
    regs.append(R.register_board_solid(board, [s for s in asm.solids if s.role in ("", "board")], tol=tol, cfg=cfg))
    regs.append(R.register_holes(board, [s for s in asm.solids if s.role in ("", "enclosure", "fasteners")],
                                 cfg, board_solid_b=board_solid_b))
    if method == "points" or "pairs" in cfg:
        regs.append(R.register_points(board, cfg.get("pairs", []), tol=tol))
    if method == "explicit" or "transform" in cfg:
        if not cfg.get("transform"):
            miss = R.Registration("explicit", "failed", information="missing")
            miss.problem("transform_missing", "method = \"explicit\" but no transform is declared: the board's placement "
                                              "in the assembly is missing (declare transform, or use auto, holes, "
                                              "board_solid or points)")
            regs.append(miss)
        else:
            regs.append(R.register_explicit(board, cfg.get("transform", {})))
    order = {"explicit": 0, "points": 1, "board_solid": 2, "holes": 3}
    if method != "auto":
        primary = next((r for r in regs if r.method == method), None)
    else:
        usable = [r for r in regs if r.T is not None and r.status in ("registered", "ambiguous")
                  and r.method in ("board_solid", "holes")]
        usable.sort(key=lambda r: (r.status != "registered", order.get(r.method, 9)))
        # with no usable result, lead with the most specific diagnosis (mirrored, units, ...) over a plain no-match
        specific = ("mirrored", "unit_mismatch", "ambiguous", "hole_outlier", "no_support")

        def rank(r):
            codes = [pr["code"] for pr in r.problems]
            return (not any(c in specific for c in codes), "no_board_solid" in codes or not codes, order.get(r.method, 9))
        failed = sorted((r for r in regs if r.method in ("board_solid", "holes")), key=rank)
        primary = usable[0] if usable else (failed[0] if failed else regs[0])
        decl = next((r for r in regs if r.method in ("explicit", "points") and r.T is not None), None)
        if primary.status == "ambiguous" and decl is not None and "choose" not in cfg:
            primary = decl                      # a declared placement may select one of the ambiguous fits (below)
    if primary is None:
        primary = R.Registration(method, "failed")
        primary.problem("no_method", f"registration method {method!r} produced nothing")
    # declared disambiguation of an ambiguous result
    if primary.status == "ambiguous" and "choose" in cfg:
        k = int(cfg["choose"])
        if 0 < k <= len(primary.alternatives):
            primary.T = np.array(primary.alternatives[k - 1]["transform"])
        primary.status = "registered"
        primary.information = "declared"
        primary.evidence.append(f"ambiguity resolved by the project file: alternative {k} (choose = {k})")
    declared = primary.method in ("explicit", "points")
    for r in regs:
        if r is primary or r.T is None or primary.T is None or r.status == "failed":
            continue
        cands = [r.T] + ([np.array(a["transform"]) for a in r.alternatives] if r.status == "ambiguous" else [])
        cmps = []
        for Tc in cands:
            tmp = R.Registration(r.method, r.status, T=Tc)
            cmps.append(R.compare(primary, tmp, board))
        best = min(cmps, key=lambda c_: (not c_["normals_agree"], c_["max_displacement_mm"]))
        best["other_status"] = r.status
        primary.checks.append(best)
        agree = best["max_displacement_mm"] <= max(5 * tol, 0.1) and best["normals_agree"]
        if declared:
            if not agree:
                primary.problem("explicit_contradicted",
                                f"the declared {primary.method} placement disagrees with the {r.method} evidence by up to "
                                f"{best['max_displacement_mm']:.3f} mm and {best['rotation_deg']:.2f} degrees"
                                + ("" if best["normals_agree"] else " (the board is upside down relative to it)"))
                primary.status = "conflict"
            elif primary.status in ("declared_unverified", "registered"):
                primary.status = "registered" if primary.status != "failed" else primary.status
                primary.evidence.append(f"declared placement confirmed by {r.method}"
                                        + (" (one of its ambiguous placements)" if r.status == "ambiguous" else "")
                                        + f" within {best['max_displacement_mm']:.4f} mm")
        elif not agree and r.status == "registered":
            primary.evidence.append(f"{r.method} registration differs by {best['max_displacement_mm']:.3f} mm / "
                                    f"{best['rotation_deg']:.2f} deg (see the mounting check)")
    if "expect" in cfg and primary.T is not None:
        exp = R.register_explicit(board, cfg["expect"])
        cmp = R.compare(primary, exp, board)
        primary.checks.append({"expected_placement": cmp})
        if cmp["max_displacement_mm"] > max(5 * tol, 0.1) or not cmp["normals_agree"]:
            primary.problem("unexpected_placement", f"the board is registered {cmp['max_displacement_mm']:.3f} mm / "
                                                    f"{cmp['rotation_deg']:.2f} deg from the declared expected placement")
    return primary, regs


def _states(p, asm):
    for nm, st in p.states.items():
        sel, unmatched = asm.select_all(st["absent"])
        st["absent_paths"] = [s.path for s in sel]
        st["unmatched"] = unmatched


def run(project_path, overrides=None, only=None, log=print) -> dict:
    t0 = time.time()
    res = {"kind": "mcecad.result", "schema": 1, "created_utc": utc_now(), "versions": versions(),
           "status": "ok", "verdict": "INCONCLUSIVE", "project": {"file": os.path.abspath(project_path)}}
    try:
        _run(project_path, overrides or {}, only, res, log)
    except SetupError as e:
        res["status"] = "setup_error"
        res["verdict"] = "INCONCLUSIVE"
        res["setup_error"] = {"code": e.code, "message": str(e)}
    except InputError as e:
        res["status"] = "input_error"
        res["verdict"] = "INCONCLUSIVE"
        res["setup_error"] = {"code": "input_error", "message": str(e)}
    except Exception as e:  # noqa: BLE001
        res["status"] = "internal_error"
        res["verdict"] = "ERROR"
        res["internal_error"] = {"message": f"{type(e).__name__}: {e}", "traceback": traceback.format_exc()[-4000:]}
    res["seconds"] = round(time.time() - t0, 2)
    res["exit_code"] = exit_code(res)
    return res


def exit_code(res):
    if res["status"] == "internal_error":
        return EXIT["ERROR"]
    if res["status"] in ("setup_error", "input_error"):
        return EXIT["SETUP"]
    return EXIT.get(res["verdict"], 3)


def prepare(project_path, overrides=None, res=None, log=lambda *a: None):
    """Load, register, classify and build geometry; returns a Ctx, or None when registration blocks the checks
    (the reason is in res["blocked"])."""
    res = {} if res is None else res
    res.setdefault("project", {})
    overrides = overrides or {}
    p = load_project(project_path, overrides)
    res["project"].update({"name": p.name, "design_revision": p.design_revision})
    res["inputs"] = []
    for path, role in [(p.board_path, "board")] + [(e, "enclosure") for e in p.enclosure_paths]:
        if not os.path.isfile(path):
            raise SetupError(f"{role} file not found: {path}", "input_missing")
        res["inputs"].append({"role": role, "path": path, "sha256": occ.file_sha256(path), "bytes": os.path.getsize(path)})
    log(f"board {p.board_path}")
    board = load_board(p.board_path)
    bcfg = p.data.get("board", {})
    if "thickness_mm" in bcfg:
        board.notes.append(f"thickness {bcfg['thickness_mm']} mm declared in the project (board file: {board.thickness})")
        board.thickness_general = float(bcfg["thickness_mm"])
    res["board"] = board.summary()
    res["compatibility"] = compat.board_report(board)
    log(f"enclosure {', '.join(p.enclosure_paths)}")
    asm = Assembly.load(p.enclosure_paths)
    res["enclosure"] = {"files": [{"path": f.path, "sha256": f.sha256, "solids": len(f.solids), "load_seconds": f.load_seconds,
                                   **f.header} for f in asm.files]}
    for f in asm.files:
        units = f.header["declared_length_units"]
        if units and any(u["unit"] != "mm" for u in units):
            res["enclosure"].setdefault("notes", []).append(
                f"{os.path.basename(f.path)} declares {', '.join(u['unit'] for u in units)}; OpenCASCADE converts to mm")
    # declared adjustments of assembly solids (e.g. parts modeled on a different board surface)
    adj_log = []
    for a in p.data.get("adjust", []):
        sel, unmatched = asm.select_all(a["parts"])
        if unmatched:
            raise SetupError(f"[[adjust]] selectors that match nothing: {unmatched}", "selector_unmatched")
        for s_ in sel:
            s_.shape = occ.moved(s_.shape, occ.mat_translate(a["translate"]))
            s_.bbox = occ.bbox(s_.shape)
        adj_log.append({"parts": [s_.path for s_ in sel], "translate_mm": a["translate"], "basis": a.get("basis", "declared")})
    if adj_log:
        res["adjustments"] = adj_log
    # declared roles first
    roles = p.data.get("roles", {})
    unmatched_roles = {}
    for role in ("board", "board_parts", "modules", "fasteners", "ignore", "enclosure"):
        sel, unmatched = asm.select_all(roles.get(role, []))
        asm.set_role([x for x in sel if not x.role], role, "declared")      # the first declaration wins
        if unmatched:
            unmatched_roles[role] = unmatched
    if unmatched_roles:
        raise SetupError(f"[roles] selectors that match nothing: {unmatched_roles}", "selector_unmatched")
    infer_fasteners(asm)
    # unit sanity: an enclosure tens of times smaller or larger than the board is a unit error, not a design
    ext_e = max(max(s.bbox[3] for s in asm.solids) - min(s.bbox[0] for s in asm.solids),
                max(s.bbox[4] for s in asm.solids) - min(s.bbox[1] for s in asm.solids),
                max(s.bbox[5] for s in asm.solids) - min(s.bbox[2] for s in asm.solids)) if asm.solids else 0.0
    ob = board.outline.outer.bbox() if board.outline.outer else None
    if ob and ext_e > 0:
        ratio = ext_e / max(ob[2] - ob[0], ob[3] - ob[1])
        if ratio < 0.2 or ratio > 20:
            hit = min(R.UNIT_FACTORS, key=lambda fw: abs(np.log(ratio / fw[0])))
            res["unit_check"] = {"enclosure_extent_mm": round(ext_e, 4), "board_extent_mm": round(max(ob[2] - ob[0], ob[3] - ob[1]), 4),
                                 "ratio": round(ratio, 5), "nearest_unit_error": hit[1]}
    hole_kinds = tuple(bcfg.get("hole_kinds", ("mounting", "tooling", "locating")))
    bsolid, used_holes = geometry.board_solid(board, hole_kinds=hole_kinds)
    log("registration")
    reg, regs = _register(p, board, asm, bsolid)
    if res.get("unit_check") and not any(pr["code"] == "unit_mismatch" for pr in reg.problems):
        uc = res["unit_check"]
        reg.problem("unit_mismatch", f"the enclosure spans {uc['enclosure_extent_mm']} mm against a "
                                     f"{uc['board_extent_mm']} mm board (ratio {uc['ratio']}): {uc['nearest_unit_error']}")
        reg.status = "failed"
    res["registration"] = reg.as_dict()
    res["registration_methods"] = [r.as_dict() for r in regs if r is not reg]
    if reg.board_solid and not any(s.role == "board" for s in asm.solids):
        for s in asm.solids:
            if s.path == reg.board_solid:
                s.role, s.role_basis = "board", "inferred: registration matched it to the KiCad board"
    if reg.T is None or reg.status in ("failed", "conflict") or reg.status == "ambiguous":
        why = "; ".join(pr["message"] for pr in reg.problems) or reg.status
        others = [f"{r.method}: " + "; ".join(f"{pr['code']} ({pr['message']})" for pr in r.problems)
                  for r in regs if r is not reg and r.problems]
        if others:
            why += " | other methods: " + " | ".join(others)
        res["checks"] = []
        res["verdict"] = "INCONCLUSIVE"
        res["blocked"] = {"code": f"registration_{reg.status}", "message": f"no unambiguous registration: {why}"}
        res["roles"] = asm.roles_table()
        return None
    T = reg.T
    Tinv = np.linalg.inv(T)
    decl = component_declarations(p)
    step_used = set()

    def step_lookup(sel):
        found = asm.select(sel)
        out = []
        for s in found:
            step_used.add(s.path)
            out.append((s.path, occ.moved(s.shape, Tinv)))
        return out
    resolver = Resolver(p.board_path, p.data.get("inputs", {}).get("paths"))
    seat = bcfg.get("seat", "physical")
    seat_top = board.thickness - 0.005 if seat == "kicad_export" else None
    log("components")
    comps = geometry.build_components(board, resolver, decl, step_lookup,
                                      courtyard_height=bcfg.get("courtyard_height_mm"), seat_top=seat_top)
    for s in asm.solids:
        if s.path in step_used and not s.role:
            s.role, s.role_basis = "board_parts", "declared: used as component geometry"
    parts = identify_board_parts(asm, comps, T, board)
    for path, (ref, how) in parts.items():
        s = next(x for x in asm.solids if x.path == path)
        if not s.role and ref is not None:
            s.role = "board_parts"
            s.role_basis = f"inferred: {how} ({ref})"
        elif not s.role:
            s.role, s.role_basis = "enclosure", f"default (touches the board but matches no KiCad component: {how})"
    for s in asm.solids:
        if not s.role:
            s.role, s.role_basis = "enclosure", "default"
    _states(p, asm)
    res["roles"] = asm.roles_table()
    res["model_resolution"] = resolver.describe()
    res["coverage"] = geometry.coverage(comps)
    res["components"] = [c.as_dict() for c in comps.values()]
    tol = p.tolerances()
    band = float(p.checks().get("band_mm", BAND))
    ctx = Ctx(p, board, reg, asm, comps, bsolid, tol, band)
    ctx.parts_map = parts
    ctx.used_holes = used_holes
    return ctx


def _run(project_path, overrides, only, res, log):
    ctx = prepare(project_path, overrides, res, log)
    if ctx is None:
        return
    p, board, reg, asm, comps, bsolid = ctx.project, ctx.board, ctx.reg, ctx.asm, ctx.components, ctx.board_solid_b
    parts, used_holes = ctx.parts_map, ctx.used_holes
    T = reg.T
    Tinv = np.linalg.inv(T)
    band = ctx.band
    res["board_solid"] = {"holes_cut": used_holes, "thickness_mm": board.thickness,
                          "note": "component lead holes and vias are not cut: the solid is a conservative (larger) board"}
    checks = []
    cc = p.checks()

    def want(name, default=True):
        if only and name not in only:
            return False
        return name in cc or default

    def timed(name, fn):
        t = time.time()
        log(f"check {name}")
        try:
            r = fn()
        except occ.KernelError as e:
            r = CheckResult(name, name)
            r.error = f"kernel failure: {e}"
            f = Finding(f"{name}/kernel", name, "INCONCLUSIVE", "kernel failure")
            f.reason("evaluation_failure", str(e))
            r.findings.append(f)
        r.summary["seconds"] = round(time.time() - t, 2)
        checks.append(r)
        return r
    if want("board_interference"):
        timed("board_interference", lambda: static.board_interference(ctx, cc.get("board_interference", {})))
    if want("perimeter"):
        timed("perimeter", lambda: static.perimeter(ctx, cc.get("perimeter", {})))
    if want("underside", False) and "tht_protrusion_mm" in cc.get("underside", {}):
        u = cc["underside"]
        added = static.tht_protrusions(ctx, float(u["tht_protrusion_mm"]), u.get("basis", "declared"))
        res.setdefault("notes", []).append(f"declared {u['tht_protrusion_mm']} mm lead protrusions added under "
                                           f"{len(added)} through-hole parts without exact models: {', '.join(added)}")
    pairs = None
    need_pairs = want("components")
    if need_pairs:
        cut = max([float(cc.get(n, {}).get("min_mm", 0.0)) for n in ("components", "lid", "underside")] + [0.0]) + SPARE
        t = time.time()
        allow = [tuple(x) for x in cc.get("components", {}).get("allow_contact", [])]
        for m in p.data.get("mate", []):
            for sel in (m["module"] if isinstance(m["module"], list) else [m["module"]]):
                allow.append((m["board"], sel))
        res["allowed_contacts"] = [{"ref": a, "solid": b, "basis": "declared ([[mate]] or allow_contact)"} for a, b in allow]
        pairs = static.component_pairs(ctx, cut, allow=allow)
        res.setdefault("timing", {})["component_pairs_s"] = round(time.time() - t, 2)
    if want("components"):
        timed("components", lambda: static.component_clearance(ctx, cc.get("components", {}), pairs, "components",
                                                               "Components against every enclosure part"))
    if want("lid", False):
        timed("lid", lambda: static.component_clearance(ctx, cc["lid"], pairs, "lid", "Components against the lid (parts above "
                                                        "the board)", side_slice="above"))
    if want("underside", False):
        timed("underside", lambda: static.component_clearance(ctx, cc["underside"], pairs, "underside",
                                                              "Underside clearance (everything below the board)",
                                                              side_slice="below"))
    if want("available_height"):
        refs = cc.get("available_height", {}).get("refs") or [r for r, c in comps.items() if c.evidence in ("missing", "courtyard")]
        if refs:
            timed("available_height", lambda: static.available_height(ctx, cc.get("available_height", {}), refs))
    mres = None
    if want("mounting") and (board.mounting_holes() or "mounting" in cc):                 # (what the project asks for is answered, also on a board without such a hole)
        mres = timed("mounting", lambda: mounting.mounting(ctx, cc.get("mounting", {})))
    if want("support") and mres is None and "support" in cc:
        mres = mounting.mounting(ctx, cc.get("mounting", {}))                             # (it rests on what is seated there; not a check of its own here)
    if want("support") and mres is not None and (board.mounting_holes() or "support" in cc):
        timed("support", lambda: mounting.support(ctx, cc.get("support", {}), mres))
    if want("screw_access", False):
        sa = cc["screw_access"]
        if sa.get("states"):
            def multi():
                out = None
                for st in sa["states"]:
                    r = mounting.screw_access(ctx, {**sa, "state": st, "_multi": True})
                    if out is None:
                        out = r
                        out.requirement["states"] = list(sa["states"])
                    else:
                        out.findings += r.findings
                return out
            timed("screw_access", multi)
        else:
            timed("screw_access", lambda: mounting.screw_access(ctx, sa))
    if p.data.get("connector") and (not only or {"connector_access", "plug_insertion"} & set(only)):
        t = time.time()
        acc, plug = motion.connector_checks(ctx, p.data["connector"])
        acc.summary["seconds"] = round(time.time() - t, 2)
        checks.append(acc)
        if plug.findings:
            checks.append(plug)
    if want("install", False):
        timed("install", lambda: motion.install(ctx, cc["install"]))
    if want("keepouts"):
        timed("keepouts", lambda: static.keepouts(ctx, cc.get("keepouts", {})))
    if p.data.get("mate") and (not only or "module_mate" in only):
        timed("module_mate", lambda: consistency.mates(ctx, p.data["mate"]))
    if want("mcad_board") and (reg.board_solid or parts):
        timed("mcad_board", lambda: consistency.mcad_board(ctx, parts, cc.get("mcad_board", {})))
    if want("revision"):
        lock = None
        if p.lock_path and os.path.isfile(p.lock_path):
            with open(p.lock_path) as fh:
                lock = json.load(fh)
        timed("revision", lambda: consistency.revision(ctx, lock))
    suspect = {r for r, c_ in comps.items() if any("scale" in n for n in c_.notes)}
    if suspect:
        for c_ in checks:
            for f in c_.findings:
                refs = set((f.subjects or {}).get("components", [])) | {(f.subjects or {}).get("limit")}
                hit = sorted(refs & suspect)
                if hit and f.verdict == "PASS":
                    f.verdict = "INCONCLUSIVE"
                    f.reason("model_scale_suspect", f"relies on {', '.join(hit)}, whose model has a non-unity scale "
                                                    f"(unit consistency unconfirmed)")
    res["checks"] = [c.as_dict() for c in checks]
    for c in res["checks"]:
        for f in c["findings"]:
            pts = (f.get("location") or {}).get("points")
            if pts:
                q = occ.apply(Tinv, pts[0])
                f["location"]["board_xy_frame"] = [round(q[0], 4), round(q[1], 4), round(q[2], 4)]
    res["holes_brief"] = [{"name": h.name, "xy": [round(h.x, 4), round(h.y, 4)], "diameter_mm": h.diameter, "kind": h.kind}
                          for h in board.holes if h.kind in ("mounting", "tooling", "locating")]
    res["footprints_brief"] = [{"ref": r, "xy": [round(fp.x, 4), round(fp.y, 4)], "side": fp.side,
                                "region": [[round(x, 4), round(y, 4)] for x, y in comps[r].region_polygon()]}
                               for r, fp in board.footprints.items()]
    verdicts = [c.verdict for c in checks if c.verdict != "NOT_APPLICABLE"]
    res["verdict"] = max(verdicts, key=lambda v: ORDER[v]) if verdicts else "INCONCLUSIVE"
    lost = [f"[components.{r}]: the board has no part {r}" for r in component_declarations(p) if r not in board.footprints] + [
        f"[states.{s}] absent = {n!r}: no solid of the assembly has that name" for s in sorted(ctx.used_states) for n in p.states[s].get("unmatched", [])]
    if lost:
        res.setdefault("notes", []).extend(lost)
        if res["verdict"] == "PASS":
            res["verdict"] = "INCONCLUSIVE"
            res["blocked"] = {"code": "unknown_name", "message": "a name in the project file matches nothing: " + "; ".join(lost)}
    if reg.problems and res["verdict"] == "PASS":
        res["verdict"] = "INCONCLUSIVE"
        res["blocked"] = {"code": "registration_problems", "message": "; ".join(x["message"] for x in reg.problems)}
    res["information_summary"] = information_summary(res)
    res["viewer"] = {"frame": "assembly (STEP) frame, mm", "board_to_assembly": res["registration"]["transform_board_to_assembly"],
                     "scene_hint": "mcecad scene PROJECT --out scene.json writes display meshes and markers"}


def information_summary(res) -> dict:
    out = {"measured": set(), "declared": set(), "inferred": set(), "missing": set()}
    for c in res.get("checks", []):
        for f in c["findings"]:
            for k, v in f["information"].items():
                out.setdefault(k, set()).update(v)
    return {k: sorted(v) for k, v in out.items()}


def clean(o):
    """Replace non-finite floats by None so the JSON is strict."""
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if isinstance(o, np.ndarray):
        return clean(o.tolist())
    if isinstance(o, (np.floating,)):
        return clean(float(o))
    if isinstance(o, (np.integer,)):
        return int(o)
    return o


def write(res, path):
    res = clean(res)

    def conv(o):
        if isinstance(o, (np.floating,)):
            return float(o)
        if isinstance(o, (np.integer,)):
            return int(o)
        if isinstance(o, np.ndarray):
            return o.tolist()
        if isinstance(o, float) and not math.isfinite(o):
            return None
        if isinstance(o, (set, tuple)):
            return list(o)
        raise TypeError(f"not serialisable: {type(o)}")
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(res, fh, indent=1, default=conv, allow_nan=False)
    os.replace(tmp, path)
