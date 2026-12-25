"""The scan pipeline: stages in order, coverage, cancellation, and the `motioncheck.autoscan/1` result.

A stage that is cancelled or exhausts the budget ends `partial`; the stages after it are `skipped`; the result is
`partial` everywhere (SPEC A6). A stage that raises an unexpected error is `failed`, its error is recorded, the other
stages still run, and the result is `partial` too: an error never counts as a clean scan (SPEC A5).
"""
from __future__ import annotations

import datetime
import hashlib
import math
import os
import platform
import sys
import time
import tomllib
import traceback

from . import __version__, inventory, pairs, profiles
from .checks import Ctx, geometry, holes, motion_checks, pairwise, repeated
from .findings import Findings, group, sort_findings, summary
from .progress import Cancelled, Control, Progress

SCHEMA = "motioncheck.autoscan/1"
NEVER_COVERED = [
    "unrestricted assembly planning: only single units moving by single straight translations along candidate "
    "directions are examined",
    "curved, rotary or multi-step paths; tilting; flexible parts (cables, springs, snap fits)",
    "forces, friction, gravity, stability, deformation and thermal effects",
    "threads, thread engagement length and fastener strength (a modelled fastener is a solid)",
    "tolerances and variation: every value is at the CAD pose of the exported geometry",
    "surface bodies and anything not exported as a closed solid",
    "secondary clearances inside a pair that touches or interferes elsewhere (one condition per pair)",
    "design intent: every inferred intent is a suggestion until confirmed",
]


def source_identity():
    here = os.path.dirname(os.path.abspath(__file__))
    h = hashlib.sha256()
    for root, _dirs, files in sorted(os.walk(here)):
        for f in sorted(files):
            if f.endswith((".py", ".toml")):
                p = os.path.join(root, f)
                h.update(os.path.relpath(p, here).encode())
                with open(p, "rb") as fh:
                    h.update(fh.read())
    return h.hexdigest()


def checker_identity():
    out = {}
    try:
        import motioncheck
        import motioncheck.step_loader as sl
        out["motioncheck_package"] = os.path.dirname(os.path.abspath(motioncheck.__file__))
        out["motioncheck_version"] = getattr(motioncheck, "__version__", None)
        for name, mod in (("step_loader.py", sl),):
            with open(mod.__file__, "rb") as fh:
                out[f"sha256_{name}"] = hashlib.sha256(fh.read()).hexdigest()
        from workbench.server import features as F
        with open(F.__file__, "rb") as fh:
            out["sha256_workbench_features.py"] = hashlib.sha256(fh.read()).hexdigest()
    except Exception as e:  # noqa: BLE001
        out["error"] = f"{type(e).__name__}: {e}"
    return out


def load_intent(path):
    if not path:
        return {}
    with open(path, "rb") as fh:
        d = tomllib.loads(fh.read().decode())
    extra = set(d) - {"intent", "acknowledge", "group"}
    if extra:
        raise ValueError(f"{path}: unknown section(s) {sorted(extra)}")
    return {"path": os.path.abspath(path), "acknowledge": d.get("acknowledge", []),
            "groups": [{"name": g.get("name"), "components": g.get("components", []), "by": g.get("by"),
                        "reason": g.get("reason")} for g in d.get("group", [])]}


def _apply_intent(F, intent):
    acks = intent.get("acknowledge") or []
    applied, stale = [], []
    for a in acks:
        comps = sorted(a.get("components", []))
        for f in F.items:
            if f["check"] != a.get("check") or f["classification"] != a.get("classification"):
                continue
            if sorted(c["key"] for c in f["components"]) != comps:
                continue
            want = a.get("measured_value")
            got = f["measured"][0]["value"] if f["measured"] else None
            same = (want is None and got is None) or (isinstance(want, (int, float)) and isinstance(got, (int, float))
                                                       and abs(want - got) <= 1e-3 * max(abs(want), 1e-9) + 1e-9)
            if same:
                f["acknowledged"] = {"by": a.get("by"), "date": a.get("date"), "reason": a.get("reason"),
                                     "proposal": a.get("proposal"), "intent_file": intent["path"]}
                f["priority_before_acknowledgment"] = f["priority"]
                f["priority"] = 4
                f["needs_user_input"] = False
                applied.append(f["id"])
            else:
                f["acknowledged"] = {"stale": True, "by": a.get("by"), "date": a.get("date"),
                                     "note": f"acknowledged with value {want}, now {got}: the geometry changed, so the "
                                             "acknowledgment does not apply"}
                stale.append(f["id"])
    return {"path": intent.get("path"), "acknowledgments": len(acks), "applied_to": applied, "stale": stale,
            "groups": intent.get("groups", [])}


STAGES_AFTER_PAIRS = [
    ("geometry_checks", "Checking validity, identity, units and coordinates", geometry.run),
    ("interference", "Classifying interference", pairwise.run_interference),
    ("connectivity", "Contact graph", pairwise.run_connectivity),
    ("clearance", "Clearance, fits and near-coincident surfaces", pairwise.run_clearance),
    ("alignment", "Mounting-hole alignment", holes.run_alignment),
    ("motion", "Removal directions and sequence", motion_checks.run),
    ("tool_access", "Fastener tool access", None),
    ("openings", "Opening access corridors", holes.run_openings),
    ("repeated", "Consistency of repeated features", repeated.run),
]


def scan(paths, *, profile=None, intent_path=None, budget_s=None, cancel_file=None, progress_mode="text",
         stream=None, listeners=(), skip_stages=(), control=None):
    t_wall = time.time()
    started = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    prof = profile if isinstance(profile, profiles.Profile) else profiles.load(profile)
    ctl = control or Control(budget_s=budget_s, cancel_file=cancel_file)
    prog = Progress(progress_mode, stream=stream, control=ctl)
    prog.listeners.extend(listeners)
    intent = load_intent(intent_path)
    paths = [os.path.abspath(os.path.expanduser(p)) for p in paths]
    from . import occ as _occ
    for k in _occ.STATS:
        _occ.STATS[k] = 0
    _occ.reset_trust()
    inv = inventory.load(paths, prog)             # SetupError propagates: the CLI reports it (exit 3)
    F = Findings(inv, prof)
    ctx = Ctx(inv, prof, F, prog, ctl, intent=intent)
    stopped = None
    try:
        inventory.measure(inv, prog, ctl)
        inventory.recognize_features(inv, prog)
        ctx.pairs, ctx.radius, ok = pairs.run(inv, prof, prog, ctl)
        if not ok:
            raise Cancelled(ctl.reason)
    except Cancelled as e:
        stopped = str(e) or ctl.reason or "cancelled"
    remaining = [] if stopped else list(STAGES_AFTER_PAIRS)
    if stopped:
        for name, title, _fn in STAGES_AFTER_PAIRS:
            prog.skip(name, title, 1, f"not run: {stopped}")
    for n, (name, title, fn) in enumerate(remaining):
        if name in skip_stages:
            prog.skip(name, title, 1, "disabled by option")
            continue
        try:
            if name == "tool_access":
                removable = None
                if ctx.motion is not None and getattr(ctx.motion, "order", None):
                    removable = {}
                    for u, _k, _st in ctx.motion.order:
                        for k in u.solids:
                            removable[inv.solids[k].key] = True
                holes.run_tool_access(ctx, removable)
            else:
                fn(ctx)
        except Cancelled as e:
            stopped = str(e) or ctl.reason or "cancelled"
            if prog.current is not None:
                prog.end("partial", note="stopped: " + stopped)
            for name2, title2, _f in remaining[n + 1:]:
                prog.skip(name2, title2, 1, f"not run: {stopped}")
            break
        except Exception as e:  # noqa: BLE001 - a stage error is recorded and makes the scan partial
            err = f"{type(e).__name__}: {e}"
            tb = traceback.format_exc(limit=6)
            if prog.current is not None:
                prog.current.errors.append({"error": err, "traceback": tb})
                prog.end("failed")
            else:
                prog.skip(name, title, 1, f"failed before starting: {err}")
                prog.stages[-1].status = "failed"
                prog.stages[-1].errors.append({"error": err, "traceback": tb})
    intent_report = _apply_intent(F, intent) if intent else None
    # proposals (pure: they read findings and geometry facts, never decide anything)
    from . import proposals as PR
    try:
        props = PR.generate(ctx)
    except Exception as e:  # noqa: BLE001
        props = []
        prog.skip("proposals", "Proposed requirements", 1, f"failed: {type(e).__name__}: {e}")
        prog.stages[-1].status = "failed"
    sort_findings(F.items)
    groups = group(F.items, inv)
    cov = prog.coverage()
    complete = cov["complete"]
    status = "complete" if complete else "partial"
    if stopped:
        cov["stopped_because"] = stopped
    cov["kernel_verification"] = dict(_occ.STATS, note="Booleans a finding rests on, recomputed in a rotated frame; "
                                      "'unresolved' = withheld after disagreement or contradiction (never read as "
                                      "zero); 'aligned_rechecks' = results at or below the volume tolerance rechecked "
                                      "in a frame aligned with the geometry's axis, 'aligned_accepted' = of those, "
                                      "general-frame results replaced by two agreeing aligned-frame values; "
                                      "'zero_contradicted' = a Boolean result at or below the tolerance disproved by "
                                      "an exact ball inside both solids",
                                      proofs=getattr(ctx, "kernel_proofs", []),
                                      withheld=getattr(ctx, "kernel_notes", []),
                                      aligned=list(_occ.ALIGNED),
                                      untrusted_for_classification=sorted(
                                          s.key for s in inv.solids if getattr(s, "untrusted", False)))
    summ = summary(F.items, groups)
    inv_json = inventory.to_json(inv)
    inv_json["relationships"] = {
        "pairs": [pairs.pair_json(inv, pr) for pr in sorted(ctx.pairs.values(), key=lambda p: (p.i, p.j))
                  if pr.status != "far"],
        "coaxial_fits": ctx.fits,
        "other": ctx.relationships,
    }
    result = {
        "schema": SCHEMA,
        "tool": {"name": "motioncheck-autoscan", "version": __version__, "source_sha256": source_identity(),
                 "checker": checker_identity(), "python": sys.version.split()[0], "platform": platform.platform()},
        "run": {"status": status, "complete": complete, "started_utc": started,
                "seconds": round(time.time() - t_wall, 3), "budget_s": budget_s, "stopped_because": stopped,
                "argv": list(sys.argv)},
        "inputs": [{k: f.get(k) for k in ("slot", "path", "sha256", "bytes", "schema", "originating_system",
                                          "length_units", "unit_conversion", "loaded_extent_mm", "placement_check",
                                          "bodies_in_text")} for f in inv.files],
        "profile": prof.to_json(),
        "coverage": cov,
        "summary": summ,
        "findings": F.items,
        "groups": groups,
        "proposals": props,
        "rejected_proposals": getattr(ctx, "rejected_proposals", []),
        "intent": intent_report,
        "inventory": inv_json,
        "motion": motion_checks.motion_json(ctx),
        "never_covered": NEVER_COVERED,
    }
    return _clean(result)


def _clean(x):
    """JSON-safe: numpy scalars to Python, non-finite floats to None."""
    import numpy as np
    if isinstance(x, dict):
        return {str(k): _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    if isinstance(x, (np.floating,)):
        x = float(x)
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, (np.bool_,)):
        return bool(x)
    if isinstance(x, np.ndarray):
        return [_clean(v) for v in x.tolist()]
    if isinstance(x, float) and not math.isfinite(x):
        return None
    return x
