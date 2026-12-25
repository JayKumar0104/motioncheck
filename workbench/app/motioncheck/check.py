"""Run one rule: load the assembly, resolve the parts, search each (mover, obstacle) pair and
assemble a self-describing result: verdict, reasons, the blocking or limiting geometry, where
to look in CAD, and coverage. Every way a run can go wrong ends as a structured INCONCLUSIVE
result, so a broken input never looks like a PASS and always leaves JSON behind."""
from __future__ import annotations

import math
import platform
import re
import time

from . import __version__
from .engine import PairSearch, Settings, _distance, _translate
from .errors import EvaluationError, SetupError
from .mating import MatingSearch, opt_limits, ordinary_dimension
from .rules import Rule
from .step_loader import bbox_tuple, load_steps

VERDICT_ORDER = {"PASS": 0, "INCONCLUSIVE": 1, "FAIL": 2}
SETTING_KEYS = ("band", "accuracy", "contact_tol", "overlap_vol_tol", "s_resolution", "boundary_res",
                "max_evals", "accuracy_budget", "margin", "uniform_step", "witness_budget", "axial_eps")


def _tool():
    import OCP
    return {"name": "motioncheck", "version": __version__,
            "kernel": f"OCP {OCP.__version__}" if hasattr(OCP, "__version__") else "OCP",
            "python": platform.python_version()}


def setup_result(rule_file, err: SetupError, rule: Rule | None = None, seconds=0.0):
    """The JSON for a run that could not be evaluated as written."""
    reason = err.as_reason()
    reason.setdefault("next_step", f"edit the rule file ({rule_file}) and fix the value named above; "
                                   "README 'Rule file' shows every key and its allowed range")
    return {
        "tool": _tool(),
        "rule": {"file": rule_file, "sha256": getattr(rule, "sha256", None), "name": getattr(rule, "name", None)},
        "mode": getattr(rule, "mode", None),
        "verdict": "INCONCLUSIVE",
        "reasons": [reason],
        "summary": {"headline": f"INCONCLUSIVE: {reason['message']}", "next_steps": [reason.get("next_step")]
                    if reason.get("next_step") else []},
        "closest_approach": None, "first_violation": None, "contact_intervals": [], "pairs": [],
        "coverage": {"poses_evaluated": 0, "pairs_evaluated": 0, "pairs_pruned": 0},
        "seconds": round(seconds, 2),
    }


def run_rule(rule: Rule, *, uniform_step=None, progress=print, asm=None, keep=None):
    """Run one rule. `asm` reuses an already loaded scene (a project loads its inputs once);
    `keep`, a dict, receives the run's internals (leaves, pair results, settings) for the
    tolerance analysis (phase3/SPEC.md section 4). Neither changes the result."""
    t0 = time.time()
    try:
        return _run(rule, uniform_step, progress, t0, asm, keep if keep is not None else {})
    except SetupError as e:
        return setup_result(rule.path, e, rule, time.time() - t0)


def _run(rule, uniform_step, progress, t0, asm=None, keep=None):
    keep = {} if keep is None else keep
    asm = asm if asm is not None else load_steps(rule.assembly)
    if not asm.load_check.get("ok"):
        raise SetupError(f"STEP placement cross-check failed: {asm.load_check}", code="evaluation_failure",
                         next_step="re-export the assembly; the importer's placements disagree with OCCT's")
    moving = asm.select(rule.moving, what="moving part", single=True)
    moving_ids = {id(x) for x in moving}
    excluded = {id(x) for x in asm.select(rule.exclude, what="exclude")} if rule.exclude else set()
    keep.update(asm=asm, moving=moving, excluded=excluded)
    if rule.mode == "usb":
        return _run_usb(rule, asm, moving, moving_ids, excluded, uniform_step, progress, t0, keep)
    stops = {}
    run_reasons = []
    for pats, scope in rule.allowed_contact:
        try:
            chosen = asm.select(pats, what="allowed_contact part", single=True)
        except SetupError as e:
            if "ambiguous" not in e.message:
                raise
            # Which part is the stop is unknown, but an overlap is a FAIL with any part in any scope.
            # Treat every match as a possible stop; the run can FAIL on a witness, never PASS.
            chosen = asm.select(pats, what="allowed_contact part")
            run_reasons.append({**e.as_reason(), "status": "INCONCLUSIVE",
                                "message": e.message + "; every match was checked as a possible stop, so "
                                "only a definite overlap or non-terminal violation can decide the run"})
        for lf in chosen:
            if id(lf) in moving_ids:
                raise SetupError(f"allowed_contact {pats} selects the moving part itself ({lf.path})",
                                 next_step="name the stationary part the mover seats against, e.g. the receptacle")
            if id(lf) in excluded:
                raise SetupError(f"allowed_contact {pats} selects {lf.path}, which [clearance] exclude removes",
                                 next_step="a declared stop must be checked; remove it from exclude")
            stops[id(lf)] = (scope, lf)
    obstacles = [o for o in asm.select(rule.obstacles, what="obstacle")
                 if id(o) not in moving_ids and id(o) not in excluded]
    for sid, (_, lf) in stops.items():
        if sid not in {id(o) for o in obstacles}:
            obstacles.append(lf)
    if not obstacles:
        raise SetupError("no obstacle is left to check: the obstacle list selects only the moving part or "
                         "excluded parts",
                         next_step='use obstacles = ["*"] for every other part, or list the parts to check')
    req_for = {}
    for pats, req in rule.overrides:
        for lf in asm.select(pats, what="override"):
            req_for[id(lf)] = req

    st = _settings(rule, uniform_step)

    s_lo, s_hi = rule.start, rule.start + rule.travel
    pairs = []
    keep.update(obstacles=obstacles, stops=[lf for _, lf in stops.values()], receptacle=[], pairs=pairs,
                settings=st, req_for=req_for)
    for m in moving:
        for o in obstacles:
            scope = stops.get(id(o), (None,))[0]
            req = req_for.get(id(o), rule.min_clearance)
            ps = PairSearch((m.path, m.shape), (o.path, o.shape), rule.direction, s_lo, s_hi, req, st, scope,
                            probes=rule.probes)
            res = ps.run()
            res.bbox_moving, res.bbox_obstacle = list(bbox_tuple(m.shape)), list(bbox_tuple(o.shape))
            if not scope:
                _attach_dimension(res, m, o, rule, s_lo)
            if res.pruned_bound is None:
                if scope:
                    cl = ("seat certified" if res.status == "PASS" else
                          ", ".join(sorted({x["code"] for x in res.reasons})) or res.status)
                    progress(f"  {m.path} vs {o.path} [declared stop]: {res.status}, {cl} "
                             f"({res.evals} poses, {res.seconds}s)")
                else:
                    cl = (f"lowest {res.closest.d:.4f} mm at stroke {res.closest.s - s_lo:.4f}" if res.closest
                          else "no evaluated pose")
                    progress(f"  {m.path} vs {o.path}: {res.status}, {cl} ({res.evals} poses, {res.seconds}s)")
            pairs.append(res)
    # A multi-solid mover seats as a whole: if any of its solids reaches a declared stop, the
    # solids that never touch it are judged as ordinary pairs (full requirement, no exemption).
    for sid, (scope, stop_lf) in stops.items():
        stop_pairs = [(i, p) for i, p in enumerate(pairs) if p.obstacle == stop_lf.path and p.allowed_contact]
        if len(stop_pairs) > 1 and any(p.stop and p.stop["seat_distance_mm"] <= st.contact_tol
                                       for _, p in stop_pairs):
            for i, p in stop_pairs:
                if any(r["code"] == "stop_not_reached" for r in p.reasons):
                    m = next(lf for lf in moving if lf.path == p.moving)
                    ps = PairSearch((m.path, m.shape), (stop_lf.path, stop_lf.shape), rule.direction, s_lo, s_hi,
                                    req_for.get(sid, rule.min_clearance), st, None, probes=rule.probes)
                    pairs[i] = ps.run()
                    pairs[i].bbox_moving = list(bbox_tuple(m.shape))
                    pairs[i].bbox_obstacle = list(bbox_tuple(stop_lf.shape))
                    pairs[i].reason = (pairs[i].reason + "; " if pairs[i].reason else "") + \
                        "judged as an ordinary pair: another solid of the mover seats on this stop"
    # Insertion rules: is the plug already inside other parts' boxes at the start of the stroke?
    # Motion before the start is not checked, so a start inside the enclosure is worth saying.
    start_inside = []
    if stops:
        lo_box = [_shift_box(bbox_tuple(m.shape), rule.direction, s_lo) for m in moving]
        for o in obstacles:
            if id(o) in stops:
                continue
            ob = bbox_tuple(o.shape)
            if any(_boxes_overlap(mb, ob) for mb in lo_box):
                start_inside.append(o.path)
    selection = {
        "moving": [_describe(asm, lf) for lf in moving],
        "stops": [{**_describe(asm, lf), "scope": scope} for scope, lf in stops.values()],
        "obstacles": len(obstacles), "excluded": len(excluded),
        "note": "selectors like plug[2] index occurrences in export order; re-check them after re-exporting",
    }
    res = _result(rule, asm, st, pairs, s_lo, s_hi, time.time() - t0, selection, run_reasons)
    res["mode"] = "general"
    res["start_pose"] = {"inside_bounding_boxes_of": start_inside}
    if start_inside:
        names = ", ".join(_leaf(p) for p in start_inside[:6]) + (" ..." if len(start_inside) > 6 else "")
        res["summary"]["lines"].append(
            f"note: at the start of the stroke the plug already lies inside the bounding box of {names}; motion "
            "before the start is not checked, so make sure the stroke starts with the plug fully outside")
    return res


def _settings(rule, uniform_step):
    st = Settings(min_clearance=rule.min_clearance)
    for k, v in rule.search.items():
        setattr(st, k, v)
    if uniform_step:
        if not (uniform_step > 0 and uniform_step < float("inf")):
            raise SetupError(f"--uniform-step must be a positive number, got {uniform_step}")
        st.uniform_step = uniform_step
    if rule.band is not None:
        st.band = float(rule.band)
    return st


def _attach_dimension(res, m, o, rule, s_lo):
    """An ordinary pair that FAILs gets the spec-section-4 'what to change' block."""
    res.dimension = None
    if res.status != "FAIL" or not res.violations:
        return
    run = min(res.violations, key=lambda v: v["s_from"])
    try:
        res.dimension = ordinary_dimension(m.shape, o.shape, m.path, o.path, rule.direction, run,
                                           res.requirement, s_lo, closest=res.closest, samples=res.samples)
    except EvaluationError:
        res.dimension = None


def _union_box(shapes, u, s):
    lims = [opt_limits(_translate(x, u, s)) for x in shapes]
    return tuple([min(b[i] for b in lims) for i in range(3)] + [max(b[i + 3] for b in lims) for i in range(3)])


def _free_travel(m_shape, r_shape, u, s0, d0, ct, limit=50.0, steps=400):
    """How much further than s0 the plug can travel before it touches (sphere tracing: clearance
    changes by at most 1 mm per mm, so stepping by the current distance never jumps a contact)."""
    s, d = s0, d0
    for _ in range(steps):
        if d <= ct:
            return s - s0
        s += d
        if s - s0 > limit:
            return None
        r = _distance(_translate(m_shape, u, s), r_shape)
        if r is None:
            return None
        d = r[0]
    return None


def _run_usb(rule, asm, moving, moving_ids, excluded, uniform_step, progress, t0, keep=None):
    keep = {} if keep is None else keep
    """USB mode (phase2/SPEC.md section 2): approach outside, mating pairs with the receptacle,
    ordinary pairs with everything else, and a measured seat at seated_at."""
    rec = asm.select(rule.receptacle, what="receptacle", single=True)
    for lf in rec:
        if id(lf) in moving_ids:
            raise SetupError(f"[usb] receptacle {rule.receptacle} selects the plug itself ({lf.path})",
                             next_step="name the stationary receptacle the plug mates with")
        if id(lf) in excluded:
            raise SetupError(f"[usb] receptacle {rule.receptacle} selects {lf.path}, which [clearance] exclude removes",
                             next_step="the receptacle must be checked; remove it from exclude")
    rec_ids = {id(x) for x in rec}
    obstacles = [o for o in asm.select(rule.obstacles, what="obstacle")
                 if id(o) not in moving_ids and id(o) not in excluded]
    for lf in rec:
        if id(lf) not in {id(o) for o in obstacles}:
            obstacles.append(lf)
    req_for = {}
    for pats, req in rule.overrides:
        for lf in asm.select(pats, what="override"):
            req_for[id(lf)] = req
    st = _settings(rule, uniform_step)
    u = rule.direction
    s_lo, s_hi = rule.start, rule.start + rule.travel
    keep.update(obstacles=obstacles, stops=[], receptacle=rec, settings=st, req_for=req_for, pairs=[])
    selection = {
        "moving": [_describe(asm, lf) for lf in moving],
        "receptacle": [_describe(asm, lf) for lf in rec],
        "stops": [], "obstacles": len(obstacles), "excluded": len(excluded),
        "note": "selectors like plug[2] index occurrences in export order; re-check them after re-exporting",
    }
    usb = {"receptacle": [lf.path for lf in rec], "seated_at": rule.seated_at,
           "approach": {"start": s_lo, "outside": True, "inside_boxes_of": []},
           "seat": {"reached": None, "touching": [], "short_by_mm": None}}

    # 1. the approach must start with the plug outside every obstacle's box
    pb = _union_box([m.shape for m in moving], u, s_lo)
    inside, extra = [], []
    for o in obstacles:
        ob = opt_limits(o.shape)
        if _boxes_overlap(pb, ob):
            inside.append(o.path)
            lead = max(c[0] * u[0] + c[1] * u[1] + c[2] * u[2] for c in _corners(pb))
            face = min(c[0] * u[0] + c[1] * u[1] + c[2] * u[2] for c in _corners(ob))
            extra.append(lead - face)
    if inside:
        new_start = math.floor((s_lo - max(extra) - 2.0) * 10) / 10      # same 2 mm margin as init --usb
        names = ", ".join(_leaf(p) for p in inside[:6]) + (" ..." if len(inside) > 6 else "")
        usb["approach"].update(outside=False, inside_boxes_of=inside)
        reason = {"code": "approach_starts_inside", "status": "INCONCLUSIVE",
                  "message": f"at the start of the approach (STEP offset {s_lo:g}) the plug's bounding box overlaps "
                             f"the box of {names}; the approach must start with the plug fully outside, because "
                             "motion before the start is not checked",
                  "interval": [s_lo, s_lo], "parts": inside,
                  "next_step": f"start the approach further out: start = {new_start:g}, travel = "
                               f"{rule.seated_at - new_start:g} (seated_at stays {rule.seated_at:g}); if the plug "
                               "should start here, check the direction sign"}
        res = _result(rule, asm, st, [], s_lo, s_hi, time.time() - t0, selection, [reason])
        res["mode"], res["usb"] = "usb", usb
        res["summary"] = summarize(res)
        return res

    # 2. pairs
    pairs = keep["pairs"]
    for m in moving:
        for o in obstacles:
            if id(o) in rec_ids:
                res = MatingSearch((m.path, m.shape), (o.path, o.shape), u, s_lo, s_hi, st).run()
                mt = res.mating
                cl = (f"{mt['certificate']} certificate, engagement {mt['engagement_mm']:.3f} mm"
                      + (f", lateral fit {mt['lateral_fit_mm']:.3f} mm" if mt.get("lateral_fit_mm") is not None else "")
                      if res.status == "PASS" else ", ".join(sorted({x["code"] for x in res.reasons})))
                progress(f"  {m.path} vs {o.path} [mating]: {res.status}, {cl} ({res.evals} poses, {res.seconds}s)")
            else:
                req = req_for.get(id(o), rule.min_clearance)
                res = PairSearch((m.path, m.shape), (o.path, o.shape), u, s_lo, s_hi, req, st, None,
                                 probes=rule.probes).run()
                _attach_dimension(res, m, o, rule, s_lo)
                if res.pruned_bound is None:
                    cl = (f"lowest {res.closest.d:.4f} mm at stroke {res.closest.s - s_lo:.4f}" if res.closest
                          else "no evaluated pose")
                    progress(f"  {m.path} vs {o.path}: {res.status}, {cl} ({res.evals} poses, {res.seconds}s)")
            res.bbox_moving, res.bbox_obstacle = list(bbox_tuple(m.shape)), list(bbox_tuple(o.shape))
            pairs.append(res)

    # 3. the seat: at least one plug solid touches the receptacle at seated_at
    tol, ct = st.overlap_vol_tol, st.contact_tol
    mating = [p for p in pairs if p.allowed_contact == "usb_mating"]
    touching = [[p.moving, p.obstacle, p.mating["seat_distance_mm"]] for p in mating
                if p.mating["seat_distance_mm"] is not None and p.mating["seat_distance_mm"] <= ct
                and p.mating["seat_overlap_mm3"] is not None and p.mating["seat_overlap_mm3"] <= tol]
    overlapping = [p for p in mating if (p.mating["seat_overlap_mm3"] or 0.0) > tol]
    run_reasons = []
    usb["seat"].update(reached=bool(touching), touching=touching)
    if not touching and not overlapping and mating and all(p.mating["seat_distance_mm"] is not None for p in mating):
        by_pair = []
        for p in mating:
            m = next(lf for lf in moving if lf.path == p.moving)
            r = next(lf for lf in rec if lf.path == p.obstacle)
            try:
                by_pair.append(_free_travel(m.shape, r.shape, u, s_hi, p.mating["seat_distance_mm"], ct))
            except EvaluationError:
                by_pair.append(None)
        found = [x for x in by_pair if x is not None]
        short = round(min(found), 6) if found else None
        dmin = min(p.mating["seat_distance_mm"] for p in mating)
        usb["seat"]["short_by_mm"] = short
        rname = _leaf(rec[0].path)
        run_reasons.append({
            "code": "seat_not_reached", "status": "INCONCLUSIVE",
            "message": (f"at seated_at = {rule.seated_at:g} the plug does not touch {rname}: nearest {dmin:.4f} mm"
                        + (f"; it can travel {short:.4f} mm further before it touches" if short is not None
                           else "; it does not touch the receptacle within 50 mm further along the axis")),
            "interval": [s_hi, s_hi], "s": s_hi,
            "next_step": ("if the plug is drawn seated, redraw it touching the receptacle"
                          + (f", or set seated_at = {rule.seated_at + short:g} and travel = "
                             f"{rule.seated_at + short - s_lo:g}" if short is not None else "")
                          + "; if it should seat at seated_at, check the receptacle's depth and position in CAD")})
    elif not mating:
        usb["seat"]["reached"] = False
    res = _result(rule, asm, st, pairs, s_lo, s_hi, time.time() - t0, selection, run_reasons)
    res["mode"], res["usb"] = "usb", usb
    res["summary"] = summarize(res)
    return res


def _corners(b):
    return [(x, y, z) for x in (b[0], b[3]) for y in (b[1], b[4]) for z in (b[2], b[5])]


def _shift_box(b, u, s):
    return tuple(v + u[i % 3] * s for i, v in enumerate(b))


def _boxes_overlap(a, b, eps=1e-6):
    return all(min(a[i + 3], b[i + 3]) - max(a[i], b[i]) > eps for i in range(3))


def _describe(asm, lf):
    return {"selector": asm.selector_for(lf.slot, lf.node_path), "path": lf.path, "slot": lf.slot,
            "file": lf.file, "bbox_mm": list(bbox_tuple(lf.shape))}


def _pose(rule, s):
    return [round(c * s, 6) for c in rule.direction]


def _sample(rule, smp, s_lo):
    return {"distance_mm": round(smp.d, 6), "travel_mm": round(smp.s, 6), "stroke_mm": round(smp.s - s_lo, 6),
            "translation_mm": _pose(rule, smp.s),
            "point_on_moving": [round(v, 4) for v in smp.p_moving] if smp.p_moving else None,
            "point_on_obstacle": [round(v, 4) for v in smp.p_obstacle] if smp.p_obstacle else None,
            "overlap_mm3": None if smp.overlap is None else round(smp.overlap, 6),
            **({"probe": True} if smp.probe else {})}


def _merge(iv):
    """Merge touching intervals into ranges."""
    out = []
    for a, b in sorted(iv):
        if out and a <= out[-1][1] + 1e-12:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [[round(a, 6), round(b, 6)] for a, b in out]


def _run_out(run, rule, s_lo):
    out = {k: (round(v, 6) if isinstance(v, float) else v) for k, v in run.items()
           if k not in ("first", "approach")}
    for k in ("bracket_from", "bracket_to"):
        if k in out:
            out[k] = [round(x, 6) for x in out[k]]
    out["stroke_from_mm"] = round(run["s_from"] - s_lo, 6)
    out["stroke_to_mm"] = round(run["s_to"] - s_lo, 6)
    w = run.get("approach") or run.get("first")
    if w is not None:
        out["witness"] = _sample(rule, w, s_lo)
        out["witness"]["note"] = ("last clear pose before this stretch: the two points about to meet"
                                  if run.get("approach") is not None else "first pose of this stretch")
    return out


def _plateaus(samples, value, tol=1e-6):
    """Maximal runs of consecutive evaluated poses within tol of value (not bridged across
    poses that are farther away)."""
    runs, cur = [], None
    for x in samples:
        if x.d <= value + tol:
            cur = [x.s, x.s] if cur is None else [cur[0], x.s]
        elif cur is not None:
            runs.append(cur)
            cur = None
    if cur is not None:
        runs.append(cur)
    return [[round(a, 6), round(b, 6)] for a, b in runs]


def _result(rule, asm, st, pairs, s_lo, s_hi, seconds, selection, run_reasons=()):
    evaluated = [p for p in pairs if p.pruned_bound is None]
    verdict = max([p.status for p in pairs] + [r["status"] for r in run_reasons],
                  key=VERDICT_ORDER.get, default="PASS")
    checked = [p for p in evaluated if p.closest is not None and not p.allowed_contact]
    closest = None
    if checked:
        p = min(checked, key=lambda p: (p.closest.d, p.closest.s))
        runs = _plateaus(p.samples, p.closest.d)
        closest = {"moving": p.moving, "obstacle": p.obstacle, "requirement_mm": p.requirement,
                   **_sample(rule, p.closest, s_lo), "certified_lower_bound_mm": p.certified_lower_bound,
                   "proven_lower_bound_after_band_mm": round(max(0.0, p.certified_lower_bound - st.band), 6),
                   "attained_over_travel_mm": [runs[0][0], runs[-1][1]] if len(runs) == 1 else
                   [min(r[0] for r in runs), max(r[1] for r in runs)],
                   "attained_runs_travel_mm": runs,
                   "value_kind": "lowest evaluated distance (exact B-rep at that pose); between poses only the "
                                 "proven lower bound is guaranteed"}
    first_violation = None
    viol = [(v["s_from"], p, v) for p in pairs for v in p.violations]
    if viol:
        s, p, v = min(viol, key=lambda t: t[0])
        first_violation = {"moving": p.moving, "obstacle": p.obstacle, "kind": v["kind"],
                           "travel_bracket_note": "the boundary lies inside bracket_mm",
                           "travel_mm": round(s, 6), "stroke_mm": round(s - s_lo, 6),
                           "bracket_mm": [round(x, 6) for x in v["bracket_from"]],
                           "translation_mm": _pose(rule, s)}
    pruned_min = min((p.pruned_bound for p in pairs if p.pruned_bound is not None), default=None)

    def pair_out(p):
        d = {"moving": p.moving, "obstacle": p.obstacle, "status": p.status, "reason": p.reason,
             "requirement_mm": p.requirement, "allowed_contact": p.allowed_contact,
             "reasons": p.reasons, "bbox_moving": getattr(p, "bbox_moving", None),
             "bbox_obstacle": getattr(p, "bbox_obstacle", None),
             "dimension": getattr(p, "dimension", None)}
        if getattr(p, "mating", None) is not None:
            d["mating"] = p.mating
        if p.pruned_bound is not None:
            d["pruned"] = {"bounding_box_lower_bound_mm": p.pruned_bound}
            return d
        sp = [b.s - a.s for a, b in zip(p.samples, p.samples[1:])]
        probes = sorted([x for x in p.samples if x.probe] + list(p.probes), key=lambda x: x.s)
        d.update({
            "closest": _sample(rule, p.closest, s_lo) if p.closest else None,
            "end_of_travel_window": None if not p.exempt else {
                "window_mm": [round(x, 6) for x in p.exempt["window"]],
                "window_start_bracket_mm": [round(x, 6) for x in p.exempt["window_bracket"]],
                "min_distance_mm": round(p.exempt["min_distance"], 6), "at_travel_mm": round(p.exempt["at_s"], 6)},
            "stop_certificate": p.stop,
            "contact_intervals": [_run_out(v, rule, s_lo) for v in p.contact_runs],
            "certified_lower_bound_mm": p.certified_lower_bound,
            "violations": [_run_out(v, rule, s_lo) for v in p.violations],
            "allowed_contacts": [_run_out(v, rule, s_lo) for v in p.allowed_contacts],
            "coverage": {"poses_evaluated": p.evals,
                         "spacing_mm": [round(min(sp), 6), round(max(sp), 6)] if sp else None,
                         "could_hide_violation_mm": _merge(p.unproven),
                         "not_proven_above_band_mm": _merge(p.unproven_near),
                         "faces_used_moving_obstacle": list(p.faces_used)},
            "probes": [_sample(rule, x, s_lo) for x in probes],
            "seconds": p.seconds,
            "profile": [[round(x.s, 6), round(x.d, 6)] for x in p.samples],
        })
        return d

    total_poses = sum(p.evals for p in evaluated)
    unproven = sum(len(_merge(p.unproven + p.unproven_near)) for p in evaluated if p.status != "FAIL")
    contacts = [{"moving": p.moving, "obstacle": p.obstacle, **_run_out(v, rule, s_lo)}
                for p in evaluated for v in p.contact_runs]
    pair_reasons = [{"moving": p.moving, "obstacle": p.obstacle, **r} for p in pairs for r in p.reasons]
    # chronological: failures first, each kind in stroke order (the first listed is the first to happen)
    pair_reasons.sort(key=lambda r: (VERDICT_ORDER.get(r.get("status"), 0) * -1,
                                     r.get("s") if isinstance(r.get("s"), (int, float)) else
                                     (r["interval"][0] if r.get("interval") else float("inf"))))
    reasons = list(run_reasons) + pair_reasons
    if st.uniform_step:
        method = (f"fixed-step sampling every {st.uniform_step} mm, no refinement; the 1 mm/mm bound "
                  f"is used only to state what the samples prove")
    else:
        method = ("adaptive sampling with a proven bound: the part translates at unit speed, so clearance "
                  "changes by at most 1 mm per mm of travel; every interval between evaluated poses is "
                  "either proven to meet the requirement, bracketed as a violation, or reported unproven; "
                  "a declared stop is certified by axial separation and a measured seat, never by sampling")
    result = {
        "tool": _tool(),
        "rule": {"file": rule.path, "sha256": rule.sha256, "name": rule.name},
        "assembly": {"file": asm.source, "sha256": asm.sha256, "root": asm.root_label,
                     "files": asm.load_check.get("files"),
                     "solids": len(asm.leaves), "placement_cross_check": asm.load_check},
        "selection": selection,
        "motion": {"moving": sorted({p.moving for p in pairs}), "direction": list(rule.direction),
                   "travel_mm": [s_lo, s_hi]},
        "stroke": {"start_travel_mm": s_lo, "end_travel_mm": s_hi, "length_mm": round(s_hi - s_lo, 6),
                   "note": "travel_mm is the offset from the pose drawn in the STEP; stroke_mm = travel_mm - start "
                           "is the distance from the start of the motion"},
        "requirement": {"min_clearance_mm": rule.min_clearance, "band_mm": st.band, "basis": rule.basis,
                        "overrides": [[pats, req] for pats, req in rule.overrides],
                        "allowed_contact": [[pats, scope] for pats, scope in rule.allowed_contact]},
        "verdict": verdict,
        "reasons": reasons,
        "closest_approach": closest,
        "first_violation": first_violation,
        "contact_intervals": contacts,
        "coverage": {"method": method, "poses_evaluated": total_poses,
                     "pairs_evaluated": len(evaluated), "pairs_pruned": len(pairs) - len(evaluated),
                     "pruned_pairs_lower_bound_mm": pruned_min,
                     "unproven_intervals": unproven,
                     "distance": "exact B-rep (OCCT BRepExtrema) on faces near the swept path; overlap by B-rep common volume",
                     "declared_delta_mm": st.band,
                     "not_computed": "penetration depth (interference is reported as common volume, not depth)"},
        "settings": {k: getattr(st, k) for k in SETTING_KEYS},
        "pairs": [pair_out(p) for p in pairs if p.pruned_bound is None]
                 + [pair_out(p) for p in pairs if p.pruned_bound is not None],
        "seconds": round(seconds, 2),
    }
    result["summary"] = summarize(result)
    return result


def _fmt_xyz(p):
    return "(" + ", ".join(f"{v:.2f}" for v in p) + ")"


def _axis_name(u):
    names = "XYZ"
    big = [i for i, c in enumerate(u) if abs(c) > 1e-9]
    if len(big) == 1:
        return f"{'+' if u[big[0]] > 0 else '-'}{names[big[0]]}"
    return "(" + ", ".join(f"{c:.3f}" for c in u) + ")"


def summarize(res):
    """Plain-language lead for the console and for learners: verdict, the blocking or limiting
    pair, how far into the stroke, where to look in CAD, what dimension to change, and what to
    do next."""
    u = res["motion"]["direction"]
    axis = _axis_name(u)
    T = res["requirement"]["min_clearance_mm"]
    basis = res["requirement"].get("basis")
    usb = res.get("usb")
    s0 = res["stroke"]["start_travel_mm"]
    lines, next_steps, inspect, dimension = [], [], None, None
    v = res["verdict"]
    blocking = None
    if v == "FAIL":
        fv = res["first_violation"]
        blocking = {"moving": fv["moving"], "obstacle": fv["obstacle"]}
        fp = next((p for p in res["pairs"] if p["moving"] == fv["moving"] and p["obstacle"] == fv["obstacle"]), {})
        dimension = fp.get("dimension")
        if fp.get("mating") is not None:
            before = res["stroke"]["length_mm"] - fv["stroke_mm"]
            lines.append(f"FAIL: {_leaf(fv['moving'])} is blocked by {_leaf(fv['obstacle'])} {before:.3f} mm before "
                         f"the seat")
            lines.append(f"first interference about {fv['stroke_mm']:.3f} mm into the {axis} stroke (the seat is at "
                         f"{res['stroke']['length_mm']:g} mm); contact with the receptacle is allowed, overlap is not")
            if dimension and dimension.get("xyz_mm"):
                inspect = {"obstacle": fv["obstacle"], "xyz_mm": dimension["xyz_mm"], "mover_xyz_mm": None,
                           "at_stroke_mm": fv["stroke_mm"]}
        else:
            lines.append(f"FAIL: {_leaf(fv['moving'])} / {_leaf(fv['obstacle'])}")
            what = ("first interference (positive overlap volume)" if fv["kind"] == "interference"
                    else "first clearance violation")
            against = "" if fv["kind"] == "interference" else f", against the {T} mm requirement"
            lines.append(f"{what} about {fv['stroke_mm']:.3f} mm into the {axis} stroke "
                         f"(boundary between {fv['bracket_mm'][0] - s0:.3f} and "
                         f"{fv['bracket_mm'][1] - s0:.3f} mm){against}")
            hits = [c for c in res["contact_intervals"] if c["obstacle"] == fv["obstacle"] and c["moving"] == fv["moving"]
                    and not c["kind"].startswith("contact in end-of-travel")]
            first_hit = min(hits, key=lambda c: c["s_from"]) if hits else None
            inter = [c for c in hits if c["kind"] == "interference"]
            if first_hit:
                lines.append(f"first {('contact' if first_hit['kind'].startswith('contact') else 'interference')} "
                             f"near {first_hit['stroke_from_mm']:.3f} mm into the stroke "
                             f"(between {first_hit['bracket_from'][0] - s0:.3f} and "
                             f"{first_hit['bracket_from'][1] - s0:.3f} mm)")
                w = first_hit.get("witness")
                if w and w.get("point_on_obstacle"):
                    inspect = {"obstacle": fv["obstacle"], "xyz_mm": w["point_on_obstacle"],
                               "mover_xyz_mm": w["point_on_moving"], "at_stroke_mm": w["stroke_mm"]}
            if inter:
                vmax = max(c["overlap_max"] for c in inter)
                lines.append(f"sampled overlap up to {vmax:.2f} mm^3 between {inter[0]['stroke_from_mm']:.3f} and "
                             f"{inter[-1]['stroke_to_mm']:.3f} mm (volumes at evaluated poses, not a depth)")
            if inspect is None:
                for p in res["pairs"]:
                    if p["obstacle"] == fv["obstacle"] and p.get("closest") and p["closest"].get("point_on_obstacle"):
                        inspect = {"obstacle": fv["obstacle"], "xyz_mm": p["closest"]["point_on_obstacle"],
                                   "mover_xyz_mm": p["closest"]["point_on_moving"],
                                   "at_stroke_mm": p["closest"]["stroke_mm"]}
        if dimension:
            lines.append("change: " + dimension["text"])
        if usb is not None and fp.get("mating") is None and _RECEPTACLE_LIKE.search(_leaf(fv["obstacle"])):
            next_steps.append(f"{_leaf(fv['obstacle'])} looks like a connector but is not this rule's receptacle "
                              f"({', '.join(_leaf(x) for x in usb['receptacle'])}): if the plug mates with "
                              f"{_leaf(fv['obstacle'])}, the rule is wrong, not the CAD; name it in [usb] receptacle")
        off = fv["travel_mm"]
        next_steps.append(f"in CAD, move {_leaf(fv['moving'])} {off:+.3f} mm along {axis} from its drawn pose (STEP "
                          f"offset of the first violation, {fv['stroke_mm']:.3f} mm into the stroke) and look at "
                          f"{_leaf(fv['obstacle'])} there; the change line says which face to move and by how much. "
                          f"Re-export in the same frame and rerun this rule")
    elif v == "PASS":
        ca = res["closest_approach"]
        if ca:
            blocking = {"moving": ca["moving"], "obstacle": ca["obstacle"]}
            lines.append(f"PASS: limiting pair {_leaf(ca['moving'])} / {_leaf(ca['obstacle'])}")
            lines.append(f"lowest evaluated clearance {ca['distance_mm']:.4f} mm about {ca['stroke_mm']:.3f} mm into "
                         f"the {axis} stroke (STEP offset {ca['travel_mm']:.3f} mm); proven >= "
                         f"{ca['proven_lower_bound_after_band_mm']:.4f} mm everywhere after the "
                         f"+/-{res['requirement']['band_mm']} mm allowance; requirement {T} mm")
            inspect = {"obstacle": ca["obstacle"], "xyz_mm": ca["point_on_obstacle"],
                       "mover_xyz_mm": ca["point_on_moving"], "at_stroke_mm": ca["stroke_mm"]}
        else:
            lines.append("PASS: every pair is proven clear by its bounding box")
        for p in res["pairs"]:
            if p.get("allowed_contact") == "end_of_travel" and p.get("stop_certificate"):
                lines.append(f"seated against {_leaf(p['obstacle'])}: {p['stop_certificate'].get('certificate')}")
    else:
        lines.append("INCONCLUSIVE: the run could not prove the stroke clear and found no definite failure")
        for r in res["reasons"]:
            if r.get("status") != "INCONCLUSIVE":
                continue
            where = ""
            if r.get("interval"):
                a, b = r["interval"]
                where = f" [stroke {a - s0:.3f}..{b - s0:.3f} mm]"
            who = f"{_leaf(r.get('moving', ''))} / {_leaf(r.get('obstacle', ''))}: " if r.get("obstacle") else ""
            lines.append(f"{who}{r['code']}{where}: "
                         f"{r['message']}")
            if r.get("next_step") and r["next_step"] not in next_steps:
                next_steps.append(r["next_step"])
    if usb is not None and v != "INCONCLUSIVE" or (usb is not None and usb["seat"].get("reached")):
        for p in res["pairs"]:
            mt = p.get("mating")
            if not mt or p["status"] != "PASS":
                continue
            fit = (f", lateral fit {mt['lateral_fit_mm']:.3f} mm" if mt.get("lateral_fit_mm") is not None else "")
            slide = (f", sliding contact over stroke {mt['sliding_contact'][0]:.3f}..{mt['sliding_contact'][1]:.3f} mm"
                     if mt.get("sliding_contact") else "")
            lines.append(f"mating {_leaf(p['moving'])} -> {_leaf(p['obstacle'])}: no interference "
                         f"({mt['certificate']} certificate), engagement {mt['engagement_mm']:.3f} mm{fit}{slide}")
        if usb["seat"].get("reached"):
            who = ", ".join(f"{_leaf(a)} on {_leaf(b)}" for a, b, _ in usb["seat"]["touching"])
            lines.append(f"seated at STEP offset {usb['seated_at']:g}: {who} touching")
    if basis:
        lines.append(f"requirement {T} mm: {basis}")
    st_ = res["stroke"]
    lines.append(f"stroke checked: {st_['length_mm']:g} mm along {axis}, from STEP offset {st_['start_travel_mm']:g} "
                 f"to {st_['end_travel_mm']:g} mm; only this stretch of motion is covered")
    if inspect:
        plane_axis = axis[-1] if len(axis) == 2 else None
        coord = inspect["xyz_mm"][("XYZ".index(plane_axis))] if plane_axis else None
        inspect["how"] = (f"in CAD, measure or section {_leaf(inspect['obstacle'])} near assembly XYZ "
                          f"{_fmt_xyz(inspect['xyz_mm'])} mm"
                          + (f"; a section plane {plane_axis} = {coord:.2f} mm passes through it" if plane_axis else ""))
    return {"headline": lines[0], "lines": lines, "blocking_or_limiting": blocking, "inspect": inspect,
            "dimension": dimension if v == "FAIL" else None, "next_steps": next_steps}


_RECEPTACLE_LIKE = re.compile(r"usb|micro|type.?c|receptacle|socket|conn|^j\d+$", re.I)


def _leaf(path):
    return path.split("/")[-1] if path else path
