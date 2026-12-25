"""AutoScan adapter: `bin/autoscan scan` as a job (docs/INTEGRATION.md "Job contract"), its result normalized.

AutoScan is advisory: a scan has no PASS and issues no verdict. Exit 5 (budget, timeout, a failed stage) is `partial`
in the job, the review and everything the UI reads, with the stages that were not examined listed in coverage; a
scan the user cancelled is PARTIAL when AutoScan wrote its partial result (exit 5, labelled "CANCELLED by the user")
and `cancelled` when it was stopped before any result; its findings are never presented as complete. Confirmation goes only
through the module's own `autoscan confirm` (explicit ids and a reason; read-only roots refused; whole project loaded
by the checker before an atomic write); `commit:false` runs that same confirm against a disposable copy, so the
draft is exactly what would be written and nothing is written into the project.
"""
from __future__ import annotations

import difflib
import fnmatch
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tomllib
from pathlib import Path

from .base import (JobPlan, ModuleAdapter, ModuleError, base_env, input_record, make_run_dir, merge_inputs,
                   number, require_file, result_doc, sha256_file, staleness, utc_now)

PROFILES = ("screening", "geometry-only", "precision-machined", "fdm-printed", "electronics-enclosure")
SCHEMA = "motioncheck.autoscan/1"

# The check table of the pinned module (autoscan/findings.py CHECKS), the stages that evaluate each check (the
# `ctx.progress.begin(...)` calls in autoscan/checks/*.py, motion.py) and the profile values each check compares
# against (docs/PROFILES.md, first table). Display metadata only: findings, values and thresholds come from the scan.
CHECKS = {
    "C00": ("identity", ["geometry_checks"], []),
    "C01": ("invalid geometry", ["geometry_checks"], ["min_solid_volume_mm3", "min_solid_extent_mm",
                                                      "max_tolerance_mm"]),
    "C02": ("units and coordinates", ["load", "geometry_checks"], ["max_tolerance_mm"]),
    "C03": ("duplicate or coincident components", ["interference"], ["duplicate_fraction", "coincident_fraction"]),
    "C04": ("volumetric interference", ["pairs", "interference"], ["volume_tol_mm3", "contact_tol_mm", "near_band_mm",
                                                                   "press_fit_a", "press_fit_b_mm",
                                                                   "thread_ratio_lo", "thread_ratio_hi"]),
    "C05": ("insufficient clearance", ["clearance"], ["static_clearance_mm"]),
    "C06": ("near-coincident surfaces", ["clearance"], ["near_band_mm", "parallel_tol_deg"]),
    "C07": ("enclosed or inaccessible openings", ["openings"], ["corridor_length_mm", "mouth_zone_mm"]),
    "C08": ("mounting-hole misalignment", ["alignment"], ["alignment_tol_mm", "axis_parallel_tol_deg"]),
    "C09": ("fastener and tool access", ["tool_access"], ["tool_margin_mm", "tool_length_mm"]),
    "C10": ("obstructed insertion or removal directions", ["directions", "sequence", "motion_findings"],
            ["near_miss_mm", "max_directions", "witness_step_mm"]),
    "C11": ("potentially trapped components", ["directions", "sequence", "motion_findings"],
            ["max_directions", "sweep_max_evals"]),
    "C12": ("disconnected or unsupported components", ["connectivity"], ["contact_tol_mm"]),
    "C13": ("inconsistent repeated features", ["repeated"], ["repeat_rel_tol"]),
}
REPLAYABLE = {"exact_distance", "boolean_common", "point_inside", "face_gap", "corridor_common", "translation_witness",
              "hole_axes"}
PRIORITY_TEXT = {1: "P1 likely defect (measured)", 2: "P2 review (measured)",
                 3: "P3 review (inference or screening band)", 4: "P4 information (classified intended condition)"}


def _unit_of(name):
    for suf, unit in (("_mm3", "mm^3"), ("_mm2", "mm^2"), ("_mm", "mm"), ("_deg", "deg"), ("_fraction", "ratio")):
        if name.endswith(suf):
            return unit
    return None


class AutoScanAdapter(ModuleAdapter):
    name = "autoscan"
    default_action = "scan"
    adapter_version = "1.0.0"
    authority = "advisory"
    default_timeout_s = 3600.0

    def detect(self, doc):
        return doc.get("schema") == SCHEMA

    # ------------------------------------------------------------------------------------------ job
    def build_job(self, request, run_dir, cfg):
        if not isinstance(request, dict):
            raise ModuleError("request must be an object", "bad_request")
        files = request.get("files")
        if isinstance(files, str):
            files = [files]
        if not isinstance(files, list) or not files:
            raise ModuleError("files must be a non-empty list of absolute STEP paths", "bad_request")
        files = [require_file(f, "STEP file") for f in files]
        profile = request.get("profile")
        prof_input = None
        if profile is not None:
            if not isinstance(profile, str) or not profile:
                raise ModuleError("profile must be a profile name or an absolute .toml path", "bad_request")
            if profile not in PROFILES:
                profile = require_file(profile, "profile file")
                prof_input = input_record("profile", profile)
        intent = request.get("intent")
        if intent is not None:
            intent = require_file(intent, "intent file")
        budget = number(request.get("budget_s"), "budget_s", 0.0, 86400.0)
        timeout = number(request.get("timeout_s"), "timeout_s", 0.0, 86400.0) or self.default_timeout_s
        root = cfg.module_root(self.name)
        rd = Path(run_dir)
        out = {"result": str(rd / "result.json"), "cancel_file": str(rd / "result.cancel"),
               "progress": str(rd / "stderr.log")}
        argv = ["/bin/sh", str(root / "bin" / "autoscan"), "scan", *files, "--out", out["result"],
                "--progress", "jsonl", "--cancel-file", out["cancel_file"]]
        if profile:
            argv += ["--profile", profile]
        if intent:
            argv += ["--intent", intent]
        if budget is not None:
            argv += ["--budget-s", repr(budget)]
        if request.get("html"):
            out["html"] = str(rd / "result.html")
            argv += ["--html", out["html"]]
        env = base_env(cfg, run_dir, {"MOTIONCHECK_PYTHON": str(cfg.python), "MOTIONCHECK_REPO": str(cfg.repo)})
        inputs = [input_record("assembly", f) for f in files]
        if intent:
            inputs.append(input_record("intent", intent))
        if prof_input:
            inputs.append(prof_input)
        return JobPlan(argv=argv, cwd=str(run_dir), env=env, outputs=out, timeout_s=timeout, inputs=inputs,
                       project=None, action="scan", stop_grace_s=30.0,
                       meta={"profile": profile or "screening (module default)", "budget_s": budget})

    def request_stop(self, job):
        cf = job.plan.outputs.get("cancel_file")
        if cf:
            Path(cf).write_text(("cancelled by the user" if job.cancel_requested else "adapter timeout") + "\n")

    def classify(self, exit_code, outputs, started_at, job=None):
        doc = result_doc(outputs, job)
        run = (doc or {}).get("run") or {}
        cancelled = bool(job and job.cancel_requested)
        timed_out = bool(job and job.timed_out)
        if exit_code == 0 or exit_code == 1:
            if doc and run.get("complete") is True:
                return {"status": "complete", "reason": None}
            return {"status": "error", "reason": f"exit {exit_code} but the result is missing or not complete"}
        if exit_code == 5:
            stopped = run.get("stopped_because") or "a stage did not finish"
            if doc is None:
                return {"status": "error", "reason": "exit 5 (partial) but no result file was written"}
            if cancelled:
                # Phase 14 lead (LEAD.md "exit 5 is PARTIAL everywhere"; AutoScan SPEC A6): a scan the user stopped
                # that wrote its partial result is PARTIAL, labelled as cancelled by the user
                return {"status": "partial", "reason": f"PARTIAL: cancelled by the user ({stopped}); the scan stopped "
                                                       "early: its findings are incomplete and absence of a finding "
                                                       "means nothing"}
            if timed_out:
                return {"status": "partial", "reason": f"stopped by the adapter timeout ({job.plan.timeout_s:g} s): "
                                                       f"{stopped}; findings incomplete"}
            return {"status": "partial", "reason": f"PARTIAL scan ({stopped}); findings incomplete"}
        if exit_code == 3:
            return {"status": "error", "reason": f"input or setup error: {run.get('error') or 'see the log'}"}
        if exit_code == 2:
            return {"status": "error", "reason": "usage error (exit 2)"}
        if exit_code == 4:
            return {"status": "error", "reason": "internal error in AutoScan (exit 4): no valid result"}
        if exit_code is None:
            sig = job.signal if job else None
            if cancelled:
                return {"status": "cancelled", "reason": f"cancelled by the user; killed by signal {sig} before a "
                                                         "result was written: nothing was examined to completion "
                                                         "(absence of findings is not evidence)"}
            if timed_out:
                return {"status": "error", "reason": f"timeout after {job.plan.timeout_s:g} s: killed by signal "
                                                     f"{sig}; no result"}
            return {"status": "error", "reason": f"killed by signal {sig}"}
        return {"status": "error", "reason": f"unexpected exit code {exit_code}"}

    # ------------------------------------------------------------------------------------------ review
    def normalize(self, doc, ctx):
        jd = ctx.get("job") or {}
        run = doc.get("run") or {}
        if jd:
            status = jd.get("status")
            exit_code = jd.get("exit_code")
        else:                                    # a result file opened from elsewhere: its own words
            status = {"complete": "complete", "partial": "partial", "setup_error": "error"}.get(run.get("status"),
                                                                                              "error")
            exit_code = None
        if status not in ("complete", "partial", "cancelled", "error", "unavailable"):
            status = "error"
        rv = self.review_header(ctx, status, exit_code)
        tool = doc.get("tool") or {}
        rv["module"]["module_version"] = tool.get("version")
        rv["module"]["reported_source_sha256"] = tool.get("source_sha256")
        rv["module"]["checker"] = tool.get("checker")
        if not rv["started_at"]:
            rv["started_at"] = run.get("started_utc")
        rv["inputs"] = [{"role": f"assembly (slot {i.get('slot')})", "path": i.get("path"), "sha256": i.get("sha256"),
                         "units": {"declared": i.get("length_units"), "conversion": i.get("unit_conversion")}}
                        for i in doc.get("inputs") or []]
        if not rv["runtime"]:
            rv["runtime"] = {"python": tool.get("python"), "platform": tool.get("platform"), "note":
                             "reported by the result (not executed here)"}
        rv["autoscan"] = {"never_issues_pass": True, "run": {k: run.get(k) for k in
                                                              ("status", "complete", "seconds", "budget_s",
                                                               "stopped_because", "error")},
                          "summary": doc.get("summary"), "never_covered": doc.get("never_covered") or []}
        if run.get("status") == "setup_error":
            rv["coverage"] = {"checked": 0, "unresolved": 0, "skipped": None, "complete": False,
                              "notes": [f"setup error: {run.get('error')}: nothing was examined"],
                              "unexamined_stages": ["all"]}
            rv["findings_complete"] = False
            self._stale_prov(rv, ctx, doc)
            return rv
        prof = doc.get("profile") or {}
        vals, basis = prof.get("values") or {}, prof.get("basis") or {}
        rv["profile"] = {"name": prof.get("name"), "title": prof.get("title"), "sha256": prof.get("sha256"),
                         "source": prof.get("source"), "assumptions": prof.get("assumptions") or [],
                         "thresholds": [{"name": k, "value": v, "unit": _unit_of(k), "basis": basis.get(k)}
                                        for k, v in vals.items()],
                         "note": "screening values, not requirements"}
        cov = doc.get("coverage") or {}
        stages = cov.get("stages") or []
        unexamined = [{"stage": s.get("stage"), "title": s.get("title"), "status": s.get("status"),
                       "planned": s.get("planned"), "done": s.get("done"), "skipped": s.get("skipped"),
                       "notes": s.get("notes")} for s in stages if s.get("status") != "done"]
        complete = bool(cov.get("complete")) and status == "complete"
        notes = []
        if not complete:
            user_stop = status == "cancelled" or bool((jd or {}).get("cancel_requested"))
            notes.append(f"{'CANCELLED' if status == 'cancelled' else 'PARTIAL'} SCAN"
                         f"{' (CANCELLED by the user)' if user_stop and status != 'cancelled' else ''}: "
                         f"{(cov.get('evaluated_fraction') or 0) * 100:.0f} % of {cov.get('planned_units')} planned "
                         f"units evaluated ({cov.get('stopped_because') or run.get('stopped_because') or 'stopped'}); "
                         "absence of a finding means nothing here")
            for u in unexamined:
                notes.append(f"not examined: stage {u['stage']} ({u['status']}, {u['done']}/{u['planned']} done)")
        if cov.get("unresolved_units"):
            notes.append(f"{cov.get('unresolved_units')} evaluated unit(s) undecided (coverage findings)")
        rv["coverage"] = {"checked": cov.get("evaluated_units"), "planned": cov.get("planned_units"),
                          "unresolved": cov.get("unresolved_units"), "skipped": cov.get("skipped_units"),
                          "evaluated_fraction": cov.get("evaluated_fraction"), "complete": complete,
                          "stopped_because": cov.get("stopped_because") or run.get("stopped_because"),
                          "unexamined_stages": unexamined, "failed_stages": cov.get("failed_stages") or [],
                          "kernel_verification": {k: v for k, v in (cov.get("kernel_verification") or {}).items()
                                                  if not isinstance(v, list)},
                          "stages": [{k: s.get(k) for k in ("stage", "status", "planned", "done", "unresolved",
                                                            "skipped", "seconds")} for s in stages],
                          "notes": notes}
        rv["findings_complete"] = complete
        # all checks, each with its profile values and the state of the stages that evaluate it
        st = {s.get("stage"): s.get("status") for s in stages}
        by_check = {}
        for f in doc.get("findings") or []:
            by_check.setdefault(f.get("check"), []).append(f)
        checks = []
        for cid, (cname, cstages, cvals) in CHECKS.items():
            states = [st.get(s, "not run") for s in cstages]
            fs = by_check.get(cid, [])
            seen = {t.get("name") for f in fs for t in f.get("thresholds") or []}
            names = list(dict.fromkeys(cvals + sorted(n for n in seen if n)))
            checks.append({"check": cid, "name": cname, "stages": dict(zip(cstages, states)),
                           "evaluated": all(s == "done" for s in states),
                           "findings": len(fs),
                           "by_priority": {f"P{p}": sum(1 for f in fs if f.get("priority") == p) for p in (1, 2, 3, 4)},
                           "profile": prof.get("name"),
                           "thresholds": [{"name": n, "value": vals.get(n), "unit": _unit_of(n), "basis": basis.get(n)}
                                          for n in names if n in vals]})
        rv["checks"] = checks
        result_path = ctx["path"]
        rerun = " ".join(_q(x) for x in (jd.get("argv") or ["bin/autoscan", "scan"] +
                                         [i.get("path") for i in doc.get("inputs") or []]))
        rv["groups"] = [{"id": g.get("id"), "title": g.get("title"), "priority": g.get("priority"),
                         "check": g.get("check"), "classification": g.get("classification"), "kind": g.get("kind"),
                         "count": g.get("count"), "representative": g.get("representative"),
                         "finding_ids": g.get("members") or []} for g in doc.get("groups") or []]
        rv["findings"] = [self._finding(f, prof, result_path, rerun) for f in doc.get("findings") or []]
        _present_rotated_slides(rv, doc)          # Phase 15 W2: C11 on a rotated slide is a coverage gap, not a trap
        rv["proposals"] = [{"id": p.get("id"), "kind": p.get("kind"), "title": p.get("title"),
                            "status": p.get("status"), "authoritative": p.get("authoritative"),
                            "rationale": p.get("rationale"), "inferred": p.get("inferred"),
                            "fields": p.get("fields"), "construct": p.get("construct"),
                            "from_findings": p.get("from_findings"),
                            "validated": (p.get("validation") or {}).get("validated"),
                            "validation": p.get("validation"),
                            "confirmable": complete and (p.get("validation") or {}).get("validated") is not False,
                            "note": "a proposal is never saved without explicit ids and a reason "
                                    "(POST /api/modules/autoscan/confirm)"}
                           for p in doc.get("proposals") or []]
        rv["rejected_proposals"] = doc.get("rejected_proposals") or []
        rv["intent"] = doc.get("intent")
        rv["motion"] = _motion_brief(doc.get("motion"))
        self._stale_prov(rv, ctx, doc)
        return rv

    def _stale_prov(self, rv, ctx, doc):
        jd = ctx.get("job") or {}
        recorded = merge_inputs(jd.get("inputs"), [{"role": "assembly", "path": i.get("path"),
                                                    "sha256": i.get("sha256")} for i in doc.get("inputs") or []])
        rv["stale"] = staleness(recorded, ctx.get("job"))

    def _finding(self, f, prof, result_path, rerun):
        w = f.get("witness")
        q = (w or {}).get("query")
        replay = None
        if w:
            replay = (f"bin/autoscan replay {_q(result_path)} --finding {f.get('id')}" if q in REPLAYABLE else None)
        ths = f.get("thresholds") or []
        th = ths[0] if ths else None
        ack = f.get("acknowledged")
        ack_label = None
        if ack and not ack.get("stale"):
            ack_label = (f"acknowledged as intended by {ack.get('by')} ({ack.get('reason')}): kept visible at P4; "
                         f"was P{f.get('priority_before_acknowledgment')}")
        elif ack and ack.get("stale"):
            ack_label = f"acknowledgment no longer applies: {ack.get('note')}"
        unknowns = list(f.get("assumptions") or [])
        if f.get("needs_user_input") and f.get("user_input"):
            unknowns.append(f"needs your input: {f.get('user_input')}")
        return {"id": f.get("id"), "check": f.get("check"), "check_name": f.get("check_name"),
                "title": f.get("title"), "priority": f.get("priority"),
                "priority_label": PRIORITY_TEXT.get(f.get("priority")),
                "confidence": f.get("confidence"), "evidence_class": f.get("evidence"),
                "module_outcome": {"scope": "advisory", "kind": f.get("kind"),
                                   "classification": f.get("classification"),
                                   "label": "AutoScan review item (advisory): a finding, never a verdict"},
                "what_happened": f.get("explanation"),
                "where": {"solids": sorted({c.get("key") for c in f.get("components") or [] if c.get("key")} |
                                           {k for c in f.get("components") or [] for k in (c.get("solids") or [])}),
                          "components": f.get("components"),
                          "faces": f.get("faces") or [], "point_mm": f.get("location_mm"), **_two_points(w)},
                "measured": f.get("measured") or [],
                "threshold": ({"name": th.get("name"), "value": th.get("value"), "unit": _unit_of(th.get("name", "")),
                               "profile": th.get("profile"), "basis": th.get("basis")} if th else None),
                "thresholds": ths,
                "witness": ({"kind": q, "data": w, "replay": replay,
                             "replayable": q in REPLAYABLE} if w else None),
                "unknowns": unknowns,
                "action": f.get("action"),
                "rerun": rerun,
                "needs_user_input": f.get("needs_user_input"),
                "group": f.get("group"), "related": f.get("related") or [], "proposals": f.get("proposals") or [],
                "acknowledged": ack, "acknowledged_label": ack_label,
                "priority_before_acknowledgment": f.get("priority_before_acknowledgment"),
                "interference": f.get("interference")}


# =============================================================================================
# Phase 15 (W2): C11 "potentially trapped" on rotated slides and drawers
# =============================================================================================
# AutoScan tries single straight moves along at most 14 candidate directions: the world axes, away-normals of planar
# contacts, pin and bore axes, insertion and fastener axes. In-plane sliding directions of planar contacts are not
# candidates, so a rail, key or drawer that slides along a direction oblique to the world axes reads as "potentially
# trapped" (C11). The adapter does not change AutoScan or its result file; it presents such a C11 truthfully: when the
# trapped set has a planar contact between its members and that contact admits an in-plane sliding direction (along a
# wall of a member perpendicular to the contact) that is none of the directions AutoScan examined, the item is shown as
# coverage, "not assessed", with the untried directions, never as a trap. The geometry is the scanned file itself
# (same SHA-256 as the scan records); if it cannot be read, the item keeps AutoScan's own words with a caveat.

_SLIDE_CACHE = {}
_PERP = 1e-6          # |n . m| below this: the wall is perpendicular to the contact plane
_TRIED = 1e-9         # |t . v| above 1 - this: the direction t was examined


def _two_points(witness):
    """{"points_mm": [a, b]}: the two points between which a scan measured a gap, one on each part, for the window to draw it (Phase 19, request of the
    interface); {} when the witness is no measured distance, or does not hold two points. Between curved parts that is a gap that was found:
    a smaller one is not excluded."""
    w = witness if isinstance(witness, dict) else {}
    pts = w.get("points_mm")
    ok = w.get("query") == "exact_distance" and isinstance(pts, (list, tuple)) and len(pts) == 2 and all(
        isinstance(p, (list, tuple)) and len(p) == 3 and all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) for x in p) for p in pts)
    return {"points_mm": [list(map(float, p)) for p in pts]} if ok else {}


def _unit(v):
    import math
    n = math.sqrt(sum(c * c for c in v))
    return None if n < 1e-12 else tuple(c / n for c in v)


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _plane_normals(inputs):
    """{solid key: [unit normals of its planar faces]} for the scanned files, or None if any file is missing or its
    bytes differ from the scan's record. Keys follow AutoScan's inventory: '@<slot>:<path>'."""
    files = []
    for i in inputs:
        p, sha = i.get("path"), i.get("sha256")
        if not p or not sha or not os.path.isfile(p) or sha256_file(p) != sha:
            return None
        files.append(p)
    key = tuple((i.get("path"), i.get("sha256")) for i in inputs)
    if key in _SLIDE_CACHE:
        return _SLIDE_CACHE[key]
    try:
        from OCP.BRepAdaptor import BRepAdaptor_Surface
        from OCP.GeomAbs import GeomAbs_Plane
        from OCP.TopAbs import TopAbs_FACE
        from OCP.TopExp import TopExp_Explorer
        from OCP.TopoDS import TopoDS
        from motioncheck.step_loader import load_steps
        asm = load_steps(files)
    except Exception:  # noqa: BLE001 - geometry unavailable: the caller keeps AutoScan's own words
        return None
    to_face = getattr(TopoDS, "Face_s", None) or TopoDS.Face
    out = {}
    try:
        for leaf in asm.leaves:
            normals = []
            ex = TopExp_Explorer(leaf.shape, TopAbs_FACE)
            while ex.More():
                s = BRepAdaptor_Surface(to_face(ex.Current()))
                if s.GetType() == GeomAbs_Plane:
                    d = s.Plane().Axis().Direction()
                    normals.append((d.X(), d.Y(), d.Z()))
                ex.Next()
            for k in {f"@{leaf.slot}:{leaf.path}", f"@{leaf.slot}:{leaf.node_path}"}:
                out.setdefault(k, []).extend(normals)
    except Exception:  # noqa: BLE001 - geometry unreadable here: the caller keeps AutoScan's own words
        return None
    _SLIDE_CACHE[key] = out
    return out


def untried_slides(doc, members, normals):
    """In-plane sliding directions of the planar contacts between `members` that AutoScan did not examine (unit
    vectors, one per line, sign-normalized), from the scan's own motion record and the members' planar faces."""
    units = {u.get("unit"): u for u in ((doc.get("motion") or {}).get("units") or [])}
    tried, contacts = [], []
    for m in members:
        for d in (units.get(m) or {}).get("directions") or []:
            v = _unit(d.get("vector") or ())
            if v is None:
                continue
            tried.append(v)
            if any(isinstance(r, str) and r.startswith("away from planar contact with ") and
                   r[len("away from planar contact with "):] in members for r in d.get("reasons") or []):
                contacts.append(v)
    found = []
    for n in contacts:
        for m in members:
            for w in normals.get(m) or []:
                if abs(_dot(n, w)) > _PERP:
                    continue
                t = _unit(_cross(n, w))
                if t is None or any(abs(_dot(t, v)) > 1 - _TRIED for v in tried):
                    continue
                k = next((i for i, c in enumerate(t) if abs(c) > 1e-9), 0)
                t = tuple(round(c if t[k] > 0 else -c, 6) + 0.0 for c in t)
                if not any(abs(_dot(t, f)) > 1 - 1e-6 for f in found):
                    found.append(t)
    return found


def _present_rotated_slides(rv, doc):
    rv.setdefault("coverage", {}).setdefault("not_assessed", [])
    inputs = doc.get("inputs") or []
    normals = None
    for f in rv.get("findings") or []:
        if f.get("check") != "C11" or (f.get("module_outcome") or {}).get("classification") != "potentially_trapped":
            continue
        members = list((f.get("where") or {}).get("solids") or [])
        if len(members) < 2:
            continue
        if normals is None:
            normals = _plane_normals(inputs) or {}
        slides = untried_slides(doc, members, normals) if normals else None
        names = " and ".join(m.split(":", 1)[-1] for m in members)
        if slides is None:
            f.setdefault("unknowns", []).append(
                "AutoScan does not try in-plane sliding of planar contacts; the scanned geometry "
                "could not be re-read here, so whether a rotated slide explains this item is unknown")
            continue
        if not slides:
            continue
        dirs = "; ".join("(" + ", ".join(f"{c:.3f}" for c in t) + ")" for t in slides)
        recorded = {"title": f.get("title"), "priority": f.get("priority"),
                    "classification": (f.get("module_outcome") or {}).get("classification")}
        f.update({
            "title": f"Not assessed: {names} can slide along a direction AutoScan does not try",
            "check_name": "potentially trapped components: not assessed (coverage)",
            "priority": "coverage", "priority_label": "coverage: not assessed (not a finding of a trap)",
            "what_happened": (f"In-plane sliding of a rotated slide is not a candidate direction. The planar contact "
                              f"between {names} allows sliding along {dirs} (unit vectors, model frame), which is "
                              "oblique to the world axes, so AutoScan did not try it (it tries only the world axes, "
                              "away-normals of planar contacts, pin and bore axes, insertion and fastener axes). "
                              "Whether these parts separate is therefore not assessed. This is a coverage gap, not a "
                              "trapped part."),
            "module_outcome": {"scope": "advisory", "kind": "coverage", "classification": "not_assessed",
                               "label": "AutoScan coverage: not assessed (advisory; never a verdict)"},
            "untried_directions": [list(t) for t in slides],
            "recorded_by_autoscan": recorded,
            "action": ("Confirm by hand that the part slides out along that direction, or add a MotionCheck "
                       "straight insertion/removal check along it: only the checker issues a verdict."),
            "presentation": "C11 on a rotated slide presented as coverage"})
        f.setdefault("unknowns", []).append("in-plane sliding directions of planar contacts are not candidates in "
                                            "AutoScan")
        rv["coverage"]["not_assessed"].append({"finding": f.get("id"), "check": "C11", "members": members,
                                               "untried_directions": [list(t) for t in slides]})
        rv["coverage"].setdefault("notes", []).append(
            f"not assessed: {names} (C11): in-plane sliding along {dirs} is not a candidate direction")
        for g in rv.get("groups") or []:
            if f.get("id") in (g.get("finding_ids") or []):
                g["finding_ids"] = [i for i in g["finding_ids"] if i != f.get("id")]
                g["_emptied"] = not g["finding_ids"]
        cov = next((g for g in rv["groups"] if g.get("id") == "coverage:C11-not-assessed"), None)
        if cov is None:
            cov = {"id": "coverage:C11-not-assessed", "title": "Not assessed: rotated slide (coverage, not a trap)",
                   "priority": "coverage", "check": "C11", "classification": "not_assessed", "kind": "coverage",
                   "finding_ids": []}
            rv["groups"].append(cov)
        cov["finding_ids"].append(f.get("id"))
    rv["groups"] = [g for g in rv.get("groups") or [] if not g.pop("_emptied", False)]


def _motion_brief(m):
    if not isinstance(m, dict):
        return None
    units = []
    for u in m.get("units") or []:
        units.append({"unit": u.get("unit"), "kind": u.get("kind"), "solids": u.get("solids"),
                      "directions": [{"label": d.get("label"), "vector": d.get("vector"),
                                      "reasons": d.get("reasons"), "natural": d.get("natural"),
                                      "assembled_state": d.get("assembled_state"),
                                      "first_blocker": d.get("first_blocker")} for d in u.get("directions") or []]})
    return {"units": units, "not_removed": m.get("not_removed"), "sequence": m.get("sequence"),
            "method": m.get("method")}


def _q(s):
    s = str(s)
    return s if s and all(c.isalnum() or c in "/._-+:=@," for c in s) else "'" + s.replace("'", "'\\''") + "'"


# =============================================================================================
# confirm: the module's own `autoscan confirm`, dry-run on a disposable copy or committed
# =============================================================================================

_STAMP = __import__("re").compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:[+-]\d\d:\d\d|Z)?")


def draft_identity(draft, request=None):
    """Identity of a reviewed confirmation: the exact request (ids, reason, edits, author, the scan's bytes and the
    destinations; audit B08) and the draft files' text with AutoScan's own ISO confirmation timestamps normalized (a
    validation and the commit seconds later must be the same draft; any other change is not)."""
    h = hashlib.sha256()
    h.update(json.dumps(request or {}, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode() + b"\0")
    for role in sorted(draft or {}):
        h.update(role.encode() + b"\0" + _STAMP.sub("<time>", (draft[role] or {}).get("text") or "").encode() + b"\0")
    return h.hexdigest()


def confirm(adapter, cfg, review_fn, *, scan, project=None, intent=None, ids=None, reason=None, edits=None,
            commit=False, by=None, timeout_s=300, expect_draft_sha256=None):
    """Validate a confirmation and either return the draft (commit false: nothing is written into the project) or
    write through `autoscan confirm` (commit true). Returns {committed, draft, diff, validation, written, ...}."""
    if not isinstance(ids, list) or not ids or not all(isinstance(i, str) and i.strip() for i in ids):
        raise ModuleError("name the proposals to confirm explicitly: ids must be a non-empty list of proposal ids "
                          "(there is no accept-all)", "ids_required")
    if any(not i.startswith("P-") or "," in i for i in ids):
        raise ModuleError("proposal ids look like P-<10 hex>", "bad_request")
    if not isinstance(reason, str) or not reason.strip():
        raise ModuleError("a reason is required: a confirmation records why", "reason_required")
    if not isinstance(commit, bool):
        raise ModuleError("commit must be true or false", "bad_request")
    if commit:
        # Phase 14 lead: a commit writes exactly the draft the user reviewed. The draft is re-validated now (read-only
        # targets and foreign scans are refused there first); the commit must name that draft's identity and is
        # refused on any semantic difference (AutoScan's own confirmation timestamps excepted).
        again = confirm(adapter, cfg, review_fn, scan=scan, project=project, intent=intent, ids=ids, reason=reason,
                        edits=edits, commit=False, by=by, timeout_s=timeout_s)
        if not isinstance(expect_draft_sha256, str) or len(expect_draft_sha256) != 64:
            raise ModuleError("validate first: a commit must name the draft_sha256 of the draft you reviewed",
                              "draft_required")
        if again["draft_sha256"] != expect_draft_sha256:
            raise ModuleError("the draft changed since you reviewed it (project, scan or proposals changed): "
                              "validate again", "draft_changed")
    if project is None and intent is None:
        raise ModuleError("give a project file (requirements) and/or an intent file (acknowledgments)", "bad_request")
    scan = require_file(scan, "scan result")
    rv = review_fn("autoscan", scan)
    if rv["provenance"]["origin"] != "run":
        raise ModuleError(f"refusing a foreign scan: it is {rv['provenance']['origin']} "
                          f"({rv['provenance']['why']}); only scans this Workbench ran can be confirmed - rescan "
                          "first", "foreign_scan")
    if rv["status"] != "complete" or not rv.get("findings_complete"):
        raise ModuleError(f"this scan is {rv['status']}: its proposals may be incomplete; run a complete scan before "
                          "confirming anything", "partial_scan")
    if rv["stale"].get("stale") is not False:                 # (None: it is not known whether it is a scan of these bytes)
        raise ModuleError("this scan is stale (" + "; ".join(rv["stale"]["reasons"]) + "): scan the project's STEP file again, then confirm",
                          "stale_scan")
    sets = []
    for k, v in (edits or {}).items():
        if not isinstance(k, str) or "." not in k:
            raise ModuleError("edits are {\"P-ID.field\": value}", "bad_request")
        sets.append(f"{k}={json.dumps(v)}")
    targets = {}
    for role, p in (("project", project), ("intent", intent)):
        if p is None:
            continue
        if not isinstance(p, str) or not os.path.isabs(p):
            raise ModuleError(f"{role} must be an absolute path", "bad_request")
        p = str(Path(p).resolve())
        why = read_only_reason(cfg, p)
        if why:
            raise ModuleError(f"refusing to write {role} {p}: {why}", "read_only")
        targets[role] = p
    src = adapter.verify(cfg)
    if not src["available"]:
        raise ModuleError(f"AutoScan is unavailable: {src['reason']}", "unavailable")
    # the module's own guard (read-only roots it knows; files it did not create) - executed, not re-implemented
    for role, p in targets.items():
        why = _module_guard(cfg, p, role)
        if why:
            raise ModuleError(f"refusing to write {role} {p}: {why}", "read_only")
    copies = _project_copies(rv, targets["project"]) if "project" in targets else {}
    # after the files: a selection that was left from an older scan is unknown here, and that the project has another file is the reason to give
    known = {p["id"] for p in rv["proposals"]}
    unknown = [i for i in ids if i not in known]
    if unknown:
        raise ModuleError(f"this scan of {', '.join(Path(i['path']).name for i in rv['inputs'])} has no proposal {', '.join(unknown)} (was it selected "
                          "in another scan?): open the proposals of this scan, select there, then confirm", "unknown_ids")
    work = make_run_dir(cfg.app_home, "autoscan-confirm")
    try:
        if commit:
            dest = dict(targets)
        else:
            dest = {}
            for role, p in targets.items():
                d = work / role
                d.mkdir()
                q = d / Path(p).name
                for src_f, dst_f in ((p, q), (p + ".autoscan.json", str(q) + ".autoscan.json")):
                    if os.path.isfile(src_f):
                        shutil.copy2(src_f, dst_f)
                dest[role] = str(q)
        argv = ["/bin/sh", str(cfg.module_root("autoscan") / "bin" / "autoscan"), "confirm", scan,
                "--accept", ",".join(ids), "--reason", reason]
        if by:
            argv += ["--by", str(by)]
        if "project" in dest:
            argv += ["--project", dest["project"], "--place", str(Path(targets["project"]).parent)]
            for slot, f in copies.items():                    # the module takes each only when it holds the scanned bytes
                argv += ["--input", f"{slot}={f}"]
        if "intent" in dest:
            argv += ["--intent", dest["intent"]]
        for s in sets:
            argv += ["--set", s]
        env = base_env(cfg, work, {"MOTIONCHECK_PYTHON": str(cfg.python), "MOTIONCHECK_REPO": str(cfg.repo)})
        p = subprocess.run(argv, cwd=str(work), env=env, capture_output=True, text=True, timeout=timeout_s,
                           stdin=subprocess.DEVNULL, start_new_session=True)
        out = {"committed": False, "commit": commit, "scan": scan, "ids": ids, "reason": reason,
               "argv": argv if commit else None, "exit_code": p.returncode,
               "module_stdout": p.stdout[-4000:], "module_stderr": p.stderr[-4000:], "written": [],
               "draft": {}, "diff": {}, "validation": {}, "at": utc_now()}
        if p.returncode != 0:
            raise ModuleError(f"autoscan confirm refused: {(p.stderr or p.stdout).strip()[-600:]}", "module_refused")
        for role, d in dest.items():
            if not os.path.isfile(d):
                continue
            text = Path(d).read_text("utf-8")
            before = Path(targets[role]).read_text("utf-8") if (not commit and os.path.isfile(targets[role])) else ""
            out["draft"][role] = {"path": targets[role], "text": text, "sha256": sha256_file(d)}
            if not commit:
                out["diff"][role] = "".join(difflib.unified_diff(before.splitlines(True), text.splitlines(True),
                                                                 fromfile=targets[role] + " (now)",
                                                                 tofile=targets[role] + " (draft)"))
            if role == "project":
                out["validation"]["project"] = _validate_with_checker(cfg, d, work, Path(targets[role]).parent)
                if not out["validation"]["project"]["validated"]:
                    raise ModuleError("the draft project does not load with the checker's loader: "
                                      f"{out['validation']['project'].get('error')}", "invalid_project")
            else:
                out["validation"]["intent"] = {"validated": None, "by": "AutoScan intent file (tomllib parse by "
                                                                         "autoscan confirm)"}
        out["draft_sha256"] = draft_identity(out["draft"], request={
            "ids": sorted(ids), "reason": reason, "edits": edits or {}, "by": by, "project": targets.get("project"),
            "intent": targets.get("intent"), "scan_sha256": sha256_file(scan) if os.path.isfile(scan) else None})
        if commit:
            out["committed"] = True
            out["written"] = [{"path": d, "sha256": sha256_file(d)} for d in dest.values() if os.path.isfile(d)]
            out["written_matches_reviewed_draft"] = out["draft_sha256"] == expect_draft_sha256
        return out
    finally:
        shutil.rmtree(work, ignore_errors=True)


# =============================================================================================
# Phase 19 (critic, second look, D): a suggestion beside the checks that the project has already
# =============================================================================================
# The scan does not know the open project. It measured 0.200 mm between two parts, suggested a requirement of 0.300 mm from its own table, and said nothing of the 0.500 mm that a
# check of the project asks for on the same pair.

def _sides(construct):
    """(solids, solids or None for "every other part", at rest) of what a proposal would check; None when it is about no pair."""
    c = construct if isinstance(construct, dict) else {}
    one, two = (c.get("parts"), c.get("against")) if c.get("kind") == "clearance" else (c.get("moving"), c.get("obstacles")) if c.get("kind") == "move" else (None, None)
    one = [one] if isinstance(one, str) else one
    if not isinstance(one, list) or not one or not (two == "*" or isinstance(two, list) and two):
        return None
    return set(map(str, one)), None if two == "*" else set(map(str, two)), c["kind"] == "clearance"


def _selects(select, key):
    """Does a selector of a project name this solid of a scan ("@1:lid/rib")? By its path, its last part, a node above it, or a pattern."""
    path = key.split(":", 1)[-1]
    for s in select if isinstance(select, list) else [select]:
        s = re.sub(r"^@\d+:", "", str(s))
        if s in (path, path.rsplit("/", 1)[-1], path.split("#", 1)[0]) or path.startswith(s + "/") or fnmatch.fnmatchcase(path, s):
            return True
    return False


def _project_checks(project):
    """[(id, kind, at rest, asks mm, what one side selects, what the other does or None for "every other part", {part: what it selects} that the check does not look at, {part: ...} that its state has
    or None for all of them)] of the checks of a project that ask for a gap. A check says nothing of a part that its `exclude` names, or that is not there in the state it is made in: this
    used to say "your check asks for 0.400 mm between these parts" of such a pair too (independent review of the rc4 packages, W1, the class)."""
    try:
        with open(project, "rb") as fh:
            doc = tomllib.load(fh)
    except (OSError, ValueError):
        raise ModuleError(f"the project file {Path(project).name} cannot be read", "invalid_project") from None
    parts = {a: p.get("select") if isinstance(p, dict) else p for a, p in (doc.get("parts") or {}).items()} if isinstance(doc.get("parts"), dict) else {}
    groups = doc.get("groups") if isinstance(doc.get("groups"), dict) else {}

    def members(x):
        names = [x] if isinstance(x, str) else x if isinstance(x, list) else []
        return [str(m) for n in names for m in ((groups.get(n) or {}).get("members") or [n] if isinstance(n, str) and isinstance(groups.get(n), dict) else [n])]

    def selects(names):
        return {m: (lambda v: v if isinstance(v, list) else [v])(parts.get(m, m)) for m in names}

    def side(x):
        return None if x in ("*", ["*"]) else [s for v in selects(members(x)).values() for s in v]
    states = {str(s.get("id")): s for s in doc.get("state") or [] if isinstance(s, dict)} if isinstance(doc.get("state"), list) else {}

    def there(sid):
        """(the parts of a state or None for all, those that are gone in it), from the states that it was made from."""
        chain = []
        while sid in states and sid not in chain:
            chain.append(sid)
            sid = str(states[sid].get("from"))
        has, gone = None, []
        for s in map(states.get, reversed(chain)):
            if "present" in s:
                has = None if s["present"] in ("*", ["*"]) else members(s["present"])
            add, rem = members(s.get("add")), members(s.get("remove"))
            gone = [m for m in gone if m not in add] + rem
            has = None if has is None else [m for m in has if m not in rem] + add
        return has, gone
    out = []
    ops = [o for p in doc.get("procedure") or [] if isinstance(p, dict) for o in p.get("operation") or [] if isinstance(o, dict)]
    for q in [*(doc.get("requirement") or []), *ops]:
        asks = q.get("min_clearance_mm") if isinstance(q, dict) else None
        if isinstance(asks, bool) or not isinstance(asks, (int, float)):
            continue
        rest = q.get("kind") == "clearance"
        one, two = side(q.get("parts" if rest else "moving")), side(q.get("against" if rest else "obstacles", "*"))
        has, gone = there(str(q.get("state")))
        if one:
            out.append((str(q.get("id")), str(q.get("kind")), rest, float(asks), one, two, selects([*members(q.get("exclude")), *gone]), None if has is None else selects(has)))
    return out


def _beside(checks, one, two, rest, suggests, measured):
    """The checks of a project on the pair of a suggestion or a finding, those of the same kind first."""
    def covers(select, keys):
        return all(_selects(select, k) for k in keys)

    def every_other(select, keys):
        return not any(_selects(select, k) for k in keys)
    out = []
    for ident, kind, at_rest, asks, a, b, out_, has in checks:
        if any(any(_selects(v, k) for v in out_.values()) or has is not None and not any(_selects(v, k) for v in has.values()) for k in [*(one or ()), *(two or ())]):
            continue                                                                       # one of the two is no part of this check
        for x, y in ((one, two), (two, one)):
            if x is None or not covers(a, x) or (y is not None and not (every_other(a, y) if b is None else covers(b, y))) or (y is None and b is not None):
                continue
            short = round(asks - measured, 6) if at_rest and measured is not None else None
            less = y is None and (bool(out_) or has is not None)                           # the suggestion is about every other part, and the check is not
            weaker = at_rest == rest and suggests is not None and asks > suggests + 1e-9 and not less
            if not at_rest:
                say = f"Your check {ident} asks for {asks:.3f} mm between these parts during a motion."
            elif short is None:
                say = f"Your check {ident} asks for {asks:.3f} mm."
            else:
                say = f"Your check {ident} asks for {asks:.3f} mm: " + (f"{math.ceil(round(short * 1000, 6)) / 1000:.3f} mm are missing." if short > 0 else "that is kept where they are drawn.")
            if less:
                say += " It does not look at " + (", ".join(out_) if out_ else "the parts that are not there in its state") + "."
            out.append({"id": ident, "kind": kind, "at_rest": at_rest, "asks_mm": asks, "suggests_mm": suggests, "measured_mm": measured,
                        "missing_mm": max(short, 0.0) if short is not None else None, "weaker": weaker, "preselect": not weaker, "say": say,
                        "say_form": f"weaker than your check {ident}, {asks:.3f} mm" if weaker else None})
            break
    return sorted(out, key=lambda c: (c["at_rest"] != rest, -c["asks_mm"]))


def against(rv, project):
    """{"proposals": {id: [check, ...]}, "findings": {id: [check, ...]}, "same_file"}: which suggestions and findings of a scan are about a pair that a check of this project
    asks something for. `same_file`: was the project's own file scanned? Reads both files and nothing else."""
    checks, found, out = _project_checks(project), {}, {"proposals": {}, "findings": {}}
    scanned = {int(re.search(r"\d+", i["role"])[0]): i for i in rv["inputs"]}
    out["same_file"] = not isinstance(_fit(scanned, project), str)
    for f in rv["findings"]:
        w = (f.get("witness") or {}).get("data") or {}
        d = w.get("distance_mm") if w.get("query") == "exact_distance" else None
        found[f["id"]] = d if isinstance(d, (int, float)) and not isinstance(d, bool) else None
        if found[f["id"]] is not None and isinstance(w.get("a"), str) and isinstance(w.get("b"), str):
            mine = _beside(checks, {w["a"]}, {w["b"]}, True, None, found[f["id"]])
            if mine:
                out["findings"][f["id"]] = mine
    for p in rv["proposals"]:
        sides = _sides(p.get("construct"))
        if not sides:
            continue
        value = ((p.get("fields") or {}).get("min_clearance_mm") or {}).get("value")
        measured = next((found[i] for i in p.get("from_findings") or [] if found.get(i) is not None), None)
        mine = _beside(checks, *sides, value if isinstance(value, (int, float)) and not isinstance(value, bool) else None, measured)
        if mine:
            out["proposals"][p["id"]] = mine
    return out


def _named_steps(project):
    """[(role, path, SHA-256 or None)] of the STEP files that a project file names now."""
    try:
        with open(project, "rb") as fh:
            ins = tomllib.load(fh).get("inputs")
    except (OSError, ValueError):
        raise ModuleError(f"the project file {project} cannot be read: repair it, then confirm", "invalid_project") from None
    out = []
    for role, p in (ins.items() if isinstance(ins, dict) else ()):
        p = os.path.normpath(os.path.join(os.path.dirname(project), os.path.expanduser(str(p))))
        try:
            out.append((role, p, sha256_file(p)))
        except OSError:
            out.append((role, p, None))
    return out


def _project_copies(rv, target):
    """{slot: path}: the files of the project that a confirmation is meant for, each proven by its SHA-256 to be what was scanned. That
    project is the one beside the file that is written (NAME.toml, for NAME.confirmed.toml), and that file itself when an earlier
    confirmation wrote it. "Create project from STEP" copies the STEP file: a scan made before names the original, and a requirement
    that is confirmed from it is about the project's copy (owner item D10). A file with other bytes is never taken for it. Without a
    project ({}): the scanned files themselves."""
    scanned = {int(re.search(r"\d+", i["role"])[0]): i for i in rv["inputs"]}
    beside = re.sub(r"\.confirmed\.toml$", ".toml", target, flags=re.I)
    of_target, of_open = ({} if not os.path.isfile(p) else _fit(scanned, p) for p in (target, beside))
    if isinstance(of_target, str) and of_open and not isinstance(of_open, str):       # the open project went on with another file
        # (renamed, not moved away: it names its files from the folder it is in)
        was, now = Path(target).name, ", ".join(Path(p).name for p in of_open.values())
        raise ModuleError(f"this scan is of {now}, which {Path(beside).name} has now, but {was} was confirmed for another file (it has {_has(target)}) and "
                          f"stays about that one. To confirm for {now}, first rename {was} and {was}.autoscan.json in this folder, then confirm "
                          f"again. To add to {was} instead, open it, scan its STEP file, and confirm from that scan", "scan_of_other_files")
    if isinstance(of_target, str) or isinstance(of_open, str) and not of_target:
        raise ModuleError(of_target or of_open, "scan_of_other_files")
    return of_open if of_open and not isinstance(of_open, str) else of_target


def _has(project):
    return ", ".join(Path(p).name + (" (missing)" if sha is None else "") for _r, p, sha in _named_steps(project)) or "none"


def _fit(scanned, project):
    """{slot: the project's file with the scanned bytes}, or the sentence that says which scanned file the project does not have."""
    left, out = _named_steps(project), {}
    for slot, i in scanned.items():
        same = [x for x in left if x[2] is not None and x[2] == i["sha256"]]
        if not same:
            one = "its STEP file" if len(left) == 1 else "its STEP files"
            return (f"this scan is of {Path(i['path']).name} (SHA-256 {str(i['sha256'])[:12]}...), and {Path(project).name} has no file with this "
                    f"content (it has {_has(project)}): its copy was changed since, or the scan is of another project. Open this project, scan {one}, and "
                    "confirm from that scan")
        pick = next((x for x in same if os.path.realpath(x[1]) == os.path.realpath(i["path"])), same[0])
        left.remove(pick)
        out[slot] = pick[1]
    return out


_VALIDATE = r"""
import json, os, sys, tomllib
sys.path.insert(0, sys.argv[1])
from motioncheck.project import load_project
try:
    with open(sys.argv[2], "rb") as fh:                      # (a draft lies elsewhere than the project that it is meant to be)
        files = {r: os.path.join(sys.argv[3], p) for r, p in tomllib.load(fh)["inputs"].items()}
    load_project(sys.argv[2], files)
    print(json.dumps({"validated": True, "by": "motioncheck.project.load_project", "error": None}))
except SystemExit as e:
    print(json.dumps({"validated": False, "by": "motioncheck.project.load_project",
                      "error": getattr(e, "message", str(e))}))
except Exception as e:
    print(json.dumps({"validated": False, "by": "motioncheck.project.load_project", "error": f"{type(e).__name__}: {e}"}))
"""


def _validate_with_checker(cfg, path, work, place):
    env = base_env(cfg, work)
    p = subprocess.run([str(cfg.python), "-B", "-I", "-c", _VALIDATE, str(cfg.repo), str(path), str(place)], capture_output=True,
                       text=True, timeout=120, env=env, stdin=subprocess.DEVNULL, cwd=str(work))
    try:
        return json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"validated": False, "by": "motioncheck.project.load_project",
                "error": f"validator exit {p.returncode}: {p.stderr.strip()[-400:]}"}


_GUARD = r"""
import json, os, sys
sys.path[:0] = [sys.argv[1], sys.argv[2]]
os.environ["AUTOSCAN_MOTIONCHECK_REPO"] = sys.argv[2]
from autoscan.proposals import read_only_reason, MARK, INTENT_MARK
p, role = sys.argv[3], sys.argv[4]
why = read_only_reason(p)
if not why and os.path.exists(p):
    head = open(p, encoding="utf-8", errors="replace").read(400)
    if (MARK if role == "project" else INTENT_MARK) not in head:
        why = f"{p} was not created by `autoscan confirm` (AutoScan only modifies files it created)"
print(json.dumps({"why": why}))
"""


def _module_guard(cfg, path, role):
    work = make_run_dir(cfg.app_home, "autoscan-guard")
    try:
        p = subprocess.run([str(cfg.python), "-B", "-I", "-c", _GUARD, str(cfg.module_root("autoscan")),
                            str(cfg.repo), path, role], capture_output=True, text=True, timeout=120,
                           env=base_env(cfg, work), stdin=subprocess.DEVNULL, cwd=str(work))
        try:
            return json.loads(p.stdout.strip().splitlines()[-1])["why"]
        except (ValueError, IndexError, KeyError):
            return f"the module's read-only guard could not run (exit {p.returncode}): {p.stderr.strip()[-300:]}"
    finally:
        shutil.rmtree(work, ignore_errors=True)


def read_only_reason(cfg, path):
    """Adapter-side refusal before anything runs: module sources, the checker repository, the configured extra
    read-only roots, the Workbench's own READ_ONLY_ROOTS, and a directory the user cannot write."""
    p = Path(path).resolve()
    roots = []
    if cfg.modules_root:
        roots.append((cfg.modules_root, "the pinned module sources"))
    if cfg.repo:
        roots.append((cfg.repo, "the MotionCheck repository"))
    roots += [(r, "a configured read-only root (MC_READONLY_ROOTS)") for r in cfg.extra_read_only]
    try:
        from .. import workspace as _ws                    # installed in the Workbench
        roots += list(_ws.READ_ONLY_ROOTS)
    except (ImportError, ValueError):
        try:
            from workbench.server import workspace as _ws  # lane tests
            roots += list(_ws.READ_ONLY_ROOTS)
        except ImportError:
            pass
    for root, what in roots:
        try:
            p.relative_to(Path(root).resolve())
            return f"it is inside {what} ({root}), which is never modified"
        except (ValueError, OSError):
            continue
    d = p.parent
    while not d.exists() and d != d.parent:
        d = d.parent
    if not os.access(d, os.W_OK):
        return f"{d} is not writable (read-only location)"
    if p.exists() and not os.access(p, os.W_OK):
        return f"{p} is read-only"
    return None
