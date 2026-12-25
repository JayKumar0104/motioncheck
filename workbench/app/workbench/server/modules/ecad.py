"""ECAD adapter: `bin/mcecad check|scene|interchange` as jobs; the `mcecad.result` normalized.

ECAD outcomes are module-specific: the module's own words (PASS / FAIL / INCONCLUSIVE) are kept inside
`module_outcome`, labelled "module-specific (motioncheck-ecad)", and never promoted to an assembly or project verdict.
No review or job emitted here has a `verdict` key. Missing component models stay listed as missing (never empty space),
unverified datums and representative models stay as unknowns. The scene is the module's own `mcecad scene` output
(display only), bound to the result it was drawn with.
"""
from __future__ import annotations

import math
import os
import tomllib
from pathlib import Path

from .. import bounds
from .base import (JobPlan, ModuleAdapter, ModuleError, base_env, input_record, merge_inputs, number, require_file,
                   result_doc, staleness, write_json_atomic)

KIND = "mcecad.result"
OUTCOME_ORDER = {"FAIL": 1, "ERROR": 1, "INCONCLUSIVE": 2, "PASS": 4, "NOT_APPLICABLE": 4}
UNKNOWN_CODES = {"missing_model", "approximate_geometry", "not_proven", "envelope_overlap", "near_threshold", "tolerance_unresolved",
                 "registration_uncertain", "model_scale_suspect", "screw_unknown", "seating_unknown", "unsupported",
                 "plug_geometry_missing", "coverage_gap", "unverified_datums", "evaluation_failure",
                 "fastener_seat_mismatch", "module_not_found", "unknown_ref", "transform_missing"}
SCOPE = "module-specific (motioncheck-ecad): not an assembly or project verdict"
PROVES = {"certified", "proved_with_cells"}                # the codes of the module's reasons that are nothing but a proof


def _q(s):
    s = str(s)
    return s if s and all(c.isalnum() or c in "/._-+:=@," for c in s) else "'" + s.replace("'", "'\\''") + "'"


def project_inputs(project):
    """[{role, path, sha256}] of the project file and the files its [inputs] and plugs name (hashed now)."""
    recs = [input_record("project", project)]
    try:
        with open(project, "rb") as fh:
            t = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise ModuleError(f"the ECAD project is not readable TOML: {e}", "bad_request") from None
    base = Path(project).parent

    def add(role, v):
        for x in (v if isinstance(v, list) else [v]):
            if isinstance(x, str) and x.strip():
                p = Path(x).expanduser()
                p = p if p.is_absolute() else (base / p)
                recs.append(input_record(role, str(p.resolve())))
    ins = t.get("inputs") or {}
    for k, v in ins.items():
        if k in ("board", "enclosure"):
            add(k, v)
    for c in t.get("connector") or []:
        plug = (c or {}).get("plug") or {}
        if isinstance(plug, dict) and plug.get("step"):
            add(f"plug {c.get('ref')}", plug["step"])
    for ref, comp in (t.get("components") or {}).items():
        if isinstance(comp, dict) and isinstance(comp.get("model"), str):
            add(f"model {ref}", comp["model"])
    return recs


class EcadAdapter(ModuleAdapter):
    name = "ecad"
    default_action = "check"
    adapter_version = "1.0.0"
    authority = "module_specific"
    default_timeout_s = 3600.0

    def detect(self, doc):
        return doc.get("kind") == KIND

    def build_job(self, request, run_dir, cfg):
        if not isinstance(request, dict):
            raise ModuleError("request must be an object", "bad_request")
        action = request.get("action", "check")
        root = cfg.module_root(self.name)
        rd = Path(run_dir)
        env = base_env(cfg, run_dir, {"MCECAD_PYTHON": str(cfg.python), "MOTIONCHECK_PYTHON": str(cfg.python)})
        mc = ["/bin/sh", str(root / "bin" / "mcecad")]
        timeout = number(request.get("timeout_s"), "timeout_s", 0.0, 86400.0) or self.default_timeout_s
        if action == "check":
            project = require_file(request.get("project"), "ECAD project")
            out = {"result": str(rd / "result.json")}
            argv = mc + ["check", project, "--out", out["result"], "--brief"]
            if request.get("only"):
                only = request["only"]
                if not isinstance(only, str) or not all(c.isalnum() or c in "_," for c in only):
                    raise ModuleError("only must be comma-separated check names", "bad_request")
                argv += ["--only", only]
            if request.get("html"):
                out["html"] = str(rd / "result.html")
                argv += ["--html", out["html"]]
            return JobPlan(argv=argv, cwd=str(run_dir), env=env, outputs=out, timeout_s=timeout,
                           inputs=project_inputs(project), project=project, action="check")
        if action == "scene":
            project = require_file(request.get("project"), "ECAD project")
            out = {"scene": str(rd / "scene.json")}
            argv = mc + ["scene", project, "--out", out["scene"]]
            inputs = project_inputs(project)
            res = request.get("result")
            if res:
                res = require_file(res, "ECAD result")
                argv += ["--result", res]
                inputs.append(input_record("result", res))
            return JobPlan(argv=argv, cwd=str(run_dir), env=env, outputs=out, timeout_s=min(timeout, 1800),
                           inputs=inputs, project=project, action="scene", meta={"result": res})
        if action in ("interchange_export", "interchange_findings", "interchange_validate"):
            path = require_file(request.get("path"), "interchange input")
            out = {"interchange": str(rd / "interchange.json")}
            verb = action.split("_", 1)[1]
            argv = mc + ["interchange", verb, path]
            if verb != "validate":
                argv += ["--out", out["interchange"]]
            else:
                out = {"validate_log": str(rd / "stdout.log")}
            inputs = [input_record("board" if verb == "export" else ("result" if verb == "findings"
                                                                     else "interchange"), path)]
            if request.get("requirements") and verb == "export":
                req = require_file(request["requirements"], "Circuitique requirements")
                argv += ["--requirements", req]
                inputs.append(input_record("requirements", req))
            return JobPlan(argv=argv, cwd=str(run_dir), env=env, outputs=out, timeout_s=min(timeout, 600),
                           inputs=inputs, project=None, action=action)
        raise ModuleError(f"unknown ECAD action {action!r} (check, scene, interchange_export, interchange_findings, "
                          "interchange_validate)", "bad_request")

    def produces_review(self, job):
        return job.plan.action == "check"

    def classify(self, exit_code, outputs, started_at, job=None):
        action = job.plan.action if job else "check"
        cancelled = bool(job and job.cancel_requested)
        if exit_code is None:
            sig = job.signal if job else None
            if cancelled:
                return {"status": "cancelled", "reason": f"cancelled by the user (signal {sig}): no result"}
            if job and job.timed_out:
                return {"status": "error", "reason": f"timeout after {job.plan.timeout_s:g} s (signal {sig}): no "
                                                     "result"}
            return {"status": "error", "reason": f"killed by signal {sig}"}
        if action != "check":
            key = next(iter(outputs))
            ok = exit_code == 0 and (key == "validate_log" or os.path.isfile(outputs[key]))
            return {"status": "complete" if ok else "error",
                    "reason": None if ok else f"mcecad {action} exit {exit_code}"}
        doc = result_doc(outputs, job)
        st = (doc or {}).get("status")
        if exit_code in (0, 1, 3) and doc is not None and st == "ok":
            return {"status": "complete", "reason": f"module-specific outcome {doc.get('verdict')} (exit {exit_code}); "
                                                    "not an assembly verdict"}
        if exit_code == 3 and st in ("setup_error", "input_error"):
            msg = (((doc or {}).get("blocked") or {}).get("message") or ((doc or {}).get(st) or {}).get("message")
                   or ((doc or {}).get("setup_error") or {}).get("message") or "see the job log")
            return {"status": "error", "reason": f"ECAD {st}: {msg}"}
        if exit_code == 2:
            return {"status": "error", "reason": "usage or unreadable input (exit 2)"}
        if exit_code == 4 or st == "internal_error":
            return {"status": "error", "reason": "internal error in motioncheck-ecad (exit 4)"}
        return {"status": "error", "reason": f"exit {exit_code}, status {st!r}: no valid result"}

    # ------------------------------------------------------------------------------------------ review
    def normalize(self, doc, ctx):
        jd = ctx.get("job") or {}
        if jd:
            status, exit_code = jd.get("status"), jd.get("exit_code")
        else:
            status = "complete" if doc.get("status") == "ok" else "error"
            exit_code = doc.get("exit_code")
        rv = self.review_header(ctx, status, exit_code)
        ver = doc.get("versions") or {}
        rv["module"]["module_version"] = ver.get("tool_version")
        rv["module_outcome"] = {"value": doc.get("verdict"), "scope": SCOPE, "exit_code": doc.get("exit_code"),
                                "blocked": doc.get("blocked")}
        if not rv["started_at"]:
            rv["started_at"] = doc.get("created_utc")
        enc_units = {f.get("path"): f.get("declared_length_units") for f in (doc.get("enclosure") or {}).get("files")
                     or []}
        rv["inputs"] = [{"role": i.get("role"), "path": i.get("path"), "sha256": i.get("sha256"),
                         "units": ("mm (KiCad board file)" if i.get("role") == "board"
                                   else enc_units.get(i.get("path")))} for i in doc.get("inputs") or []]
        proj = doc.get("project") or {}
        if not rv["runtime"]:
            rv["runtime"] = {"python": ver.get("python"), "ocp": ver.get("ocp"), "kicad_cli": ver.get("kicad_cli"),
                             "note": "reported by the result (not executed here)"}
        else:
            rv["runtime"] = dict(rv["runtime"], module_reported=ver)
        reg = doc.get("registration") or {}
        cov = doc.get("coverage") or {}
        checks = []
        thresholds = []
        for c in doc.get("checks") or []:
            req = c.get("requirement")
            checks.append({"check": c.get("check"), "title": c.get("title"),
                           "module_outcome": {"value": c.get("verdict"), "scope": SCOPE},
                           "counts": c.get("counts"), "requirement": req, "summary": c.get("summary"),
                           "notes": c.get("notes")})
            if isinstance(req, dict) and isinstance(req.get("value_mm"), (int, float)):
                thresholds.append({"name": f"{c.get('check')}.{req.get('kind')}", "value": req.get("value_mm"),
                                   "unit": "mm", "basis": req.get("basis")})
        rv["profile"] = {"name": f"project {proj.get('name')} (declared requirements)", "project": proj,
                         "thresholds": thresholds,
                         "note": "every requirement and tolerance is the project's own declaration"}
        missing = cov.get("missing") or []
        refs = cov.get("refs") or {}
        notes = []
        if missing:
            notes.append(f"{len(missing)} component(s) without a usable model: listed as missing, never treated as "
                         "empty space")
        if refs.get("courtyard"):
            notes.append(f"approximated by courtyard only: {', '.join(refs['courtyard'])}")
        if refs.get("envelope"):
            notes.append(f"declared envelopes (conservative): {', '.join(refs['envelope'])}")
        if doc.get("blocked"):
            notes.append(f"BLOCKED {doc['blocked'].get('code')}: {doc['blocked'].get('message')}")
        notes += list(doc.get("notes") or [])
        n_find = sum(len(c.get("findings") or []) for c in doc.get("checks") or [])
        n_inc = sum(1 for c in doc.get("checks") or [] for f in c.get("findings") or []
                    if f.get("verdict") == "INCONCLUSIVE")
        rv["coverage"] = {"checked": n_find, "unresolved": n_inc, "skipped": None,
                          "complete": status == "complete" and not doc.get("blocked"),
                          "components": {"total_footprints": cov.get("total_footprints"),
                                         "with_body": cov.get("with_body"), "by_evidence": cov.get("by_evidence"),
                                         "refs": refs, "exact_fraction_of_bodied": cov.get("exact_fraction_of_bodied")},
                          "missing_components": missing, "notes": notes}
        rv["groups"] = [{"id": c.get("check"), "title": c.get("title") or c.get("check"),
                         "priority": OUTCOME_ORDER.get(c.get("verdict"), 2),
                         "module_outcome": {"value": c.get("verdict"), "scope": SCOPE},
                         "finding_ids": [f.get("id") for f in c.get("findings") or []]} for c in doc.get("checks") or []]
        rerun = " ".join(_q(x) for x in (jd.get("argv") or ["bin/mcecad", "check", proj.get("file") or "PROJECT"]))
        rv["findings"] = []
        for c in doc.get("checks") or []:
            for f in c.get("findings") or []:
                rv["findings"].append(self._finding(f, c, proj, rerun))
        rv["ecad"] = {
            "registration": {k: reg.get(k) for k in ("method", "status", "transform_board_to_assembly", "axes",
                                                     "rms_mm", "max_residual_mm", "uncertainty_mm", "residuals",
                                                     "alternatives", "problems", "evidence", "board_solid_thickness_mm",
                                                     "information")},
            "registration_methods": doc.get("registration_methods"),
            "units": {"board": "mm (KiCad board file)", "enclosure": enc_units,
                      "frame": (doc.get("viewer") or {}).get("frame")},
            "board": {k: (doc.get("board") or {}).get(k) for k in ("identity", "thickness_mm", "thickness_basis",
                                                                 "notes")},
            "holes": doc.get("holes_brief") or [],
            "connectors": [f for f in rv["findings"] if f["check"] in ("connector_access", "plug_insertion", "mates")],
            "checks": checks,
            "information_summary": doc.get("information_summary"),
            "scope": SCOPE}
        recorded = merge_inputs(jd.get("inputs"), [{"role": i.get("role"), "path": i.get("path"),
                                                    "sha256": i.get("sha256")} for i in doc.get("inputs") or []])
        rv["stale"] = staleness(recorded, ctx.get("job"))
        if rv["provenance"]["origin"] != "run" or rv["stale"].get("stale") is not False:
            for f in rv["findings"]:
                _nothing_proved(f)
        return rv

    def _finding(self, f, check, proj, rerun):
        out = f.get("verdict")
        reasons = f.get("reasons") or []
        info = f.get("information") or {}
        meas = []
        m = f.get("measured") or {}
        m = {k: _least(v, bounds.BOX) if "lower_bound" in k and k.endswith("_mm") else v for k, v in m.items()}
        for k, v in m.items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                meas.append({"name": k, "value": v, "unit": "mm" if k.endswith("_mm") else
                             ("mm^3" if k.endswith("_mm3") else None), **({"bound": "lower"} if "lower_bound" in k else {})})
        tol = f.get("tolerance") or {}
        if isinstance(f.get("margin_mm"), (int, float)):
            meas.append({"name": "margin_mm (of what decides, against its limit)", "value": f["margin_mm"], "unit": "mm"})
        if isinstance(tol.get("worst_checked_mm"), (int, float)):
            meas.append({"name": "adverse: worst checked tolerance scenario", "value": tol["worst_checked_mm"],
                         "unit": "mm"})
        if isinstance(tol.get("proved_bound_mm"), (int, float)):
            tol = {**tol, "proved_bound_mm": _least(tol["proved_bound_mm"])}
            meas.append({"name": "proved lower bound over the tolerance box", "value": tol["proved_bound_mm"],
                         "unit": "mm", "bound": "lower"})
        req = f.get("requirement") or check.get("requirement") or {}
        thr = None
        if isinstance(req, dict) and isinstance(req.get("value_mm"), (int, float)):
            thr = {"value": req["value_mm"], "unit": "mm", "profile": proj.get("name"), "basis": req.get("basis"),
                   "kind": req.get("kind")}
        unknowns = [f"missing: {x}" for x in info.get("missing") or []]
        unknowns += [f"inferred: {x}" for x in info.get("inferred") or []]
        left = [str(x) for x in info.get("not_checked") or []]                    # what the check did not look at, and why (mcecad checks/base.py `scoped`)
        unknowns += [f"not checked: {x}" for x in left]
        unknowns += [f"{r.get('code')}: {r.get('message')}" for r in reasons if r.get("code") in UNKNOWN_CODES]
        loc = f.get("location") or {}
        pts = loc.get("points") or []
        subj = f.get("subjects") or {}
        ev = f.get("evidence") or {}
        return {"id": f.get("id"), "check": f.get("check") or check.get("check"), "title": f.get("title"),
                "priority": OUTCOME_ORDER.get(out, 2),
                "priority_basis": "display order from the module outcome (FAIL first, then INCONCLUSIVE, PASS last)",
                "confidence": None, "evidence_class": ev.get("class"),
                "module_outcome": {"value": out, "scope": SCOPE, "reasons": reasons},
                "what_happened": ("; ".join(r.get("message", "") for r in reasons) or str(f.get("title"))) + (
                    f". Not checked: {_by_reason(left)}" if left else ""),
                "where": {"solids": subj.get("assembly_solids") or [], "faces": [],
                          "point_mm": pts[0] if pts else None, "points_mm": pts,
                          "board_xy_mm": loc.get("board_xy_frame"), "refdes": subj.get("components") or [],
                          "holes": subj.get("holes") or [], "limit": subj.get("limit"),
                          "axis_assembly": loc.get("axis_assembly"),
                          # the place at which the pair decides, when that is not the board as drawn: how far it is moved there (frame of the assembly), what moves with it; the points are there, too
                          **({"shift_mm": loc["shift_mm"], "shifted": loc.get("shifted") or []} if loc.get("shift_mm") else {})},
                "measured": meas, "measured_raw": dict(m),
                "threshold": thr,
                "tolerance": {"stack": tol.get("stack"), "proved_bound_mm": tol.get("proved_bound_mm"),
                              "worst_checked_mm": tol.get("worst_checked_mm"),
                              "registration_uncertainty_mm": tol.get("registration_uncertainty_mm"),
                              "nominal_mm": m.get("clearance_mm")} if tol else None,
                "witness": {"kind": "exact_geometry" if ev.get("class") == "exact" else (ev.get("class") or "none"),
                            "data": {"evidence": ev, "location": loc, "viewer": f.get("viewer")},
                            "replay": f"{rerun} --only {f.get('check') or check.get('check')}"},
                "information": info,
                "unknowns": unknowns,
                "action": f.get("action") or None,
                "rerun": rerun}


def _by_reason(left):
    """["PATH: why", ...] in one line, by reason: many screws must not hide the one part that the project itself has left out. (The full list stands under `unknowns`.)"""
    why = {}
    for x in left:
        name, _, reason = x.rpartition(": ")
        why.setdefault(reason, []).append(name)
    return "; ".join(", ".join(n[:4]) + (f" and {len(n) - 4} more" if len(n) > 4 else "") + f" ({w})" for w, n in why.items())


def _least(x, box=0):
    """A bound of the module, which may be rounded to nearest, as one that is not above the truth (bounds.py). `box`: in a sweep, a pair that is
    far away counts with the distance of its boxes, which can be a little too large for a free-form shape."""
    if not isinstance(x, (int, float)) or isinstance(x, bool) or not math.isfinite(x):
        return None
    return bounds.down(bounds.least(x, bounds.SIX, bounds.Kernel().distance(100), box))


WITHHELD = "proved when it was run; withheld: this ECAD result is not current for these files, run the ECAD check again"


def _nothing_proved(f):
    """Phase 19: a result of another place, or of files that have changed since, proves nothing about the ones that are here now. Its
    measured values and its outcome stay, as recorded."""
    f["measured"] = [x for x in f["measured"] if x.get("bound") != "lower"]
    f["measured_raw"] = {k: v for k, v in f["measured_raw"].items() if "lower_bound" not in k}
    if f["tolerance"]:
        f["tolerance"]["proved_bound_mm"] = None
    f["proved_withheld"] = WITHHELD
    reasons = [{**r, "message": WITHHELD if r.get("code") in PROVES else bounds.unsaid(r.get("message", ""), "(withheld)")}
               for r in f["module_outcome"]["reasons"]]
    f["module_outcome"]["reasons"] = reasons
    f["what_happened"] = "; ".join(r["message"] for r in reasons) or f["title"]


def bind_scene(job, cfg, review_fn):
    """After a scene job: the module's scene output bound to the result it was drawn with (written as binding.json
    beside the scene and signed with the scene). Phase 17: the scene is read once and its record vouches for those
    bytes; the project is named by the digest it had when the scene was ordered, not by a later one."""
    from .base import custody, provenance
    scene = job.plan.outputs.get("scene")
    sha = custody.Snapshot().digest(custody.absolute(scene)) if scene else None
    if sha is None:
        return None
    res = job.plan.meta.get("result")
    asked = {i.get("role"): i.get("sha256") for i in job.plan.inputs}
    binding = {"schema": "motioncheck.workbench-module-scene-binding/1", "scene": {"path": scene, "sha256": sha},
               "project": {"path": job.plan.project, "sha256": asked.get("project")},
               "display_only": True, "result": None,
               "note": "display geometry from `mcecad scene`; it carries no outcome of its own"}
    if res:
        rv = review_fn("ecad", res)
        if rv["raw"]["sha256"] != asked.get("result"):
            binding["note"] += "; the result file changed since the scene was ordered: markers may be of another run"
        binding["result"] = {"path": res, "sha256": rv["raw"]["sha256"], "origin": rv["provenance"]["origin"],
                             "module_outcome": rv.get("module_outcome"), "stale": rv["stale"],
                             "job_id": rv.get("job_id"),
                             "same_project": (rv.get("profile") or {}).get("project", {}).get("file") ==
                             job.plan.project}
    else:
        binding["note"] += "; no ECAD result of this Workbench was given: markers are absent"
    bp = Path(job.run_dir) / "binding.json"
    try:
        for f, digest in ((bp, write_json_atomic(bp, binding)), (scene, sha)):
            provenance.sign(f, job_id=job.id, argv=job.plan.argv, verdict=None, project=job.plan.project,
                            result_sha256=digest)
    except OSError:
        pass
    return binding
