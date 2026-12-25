"""Printability adapter: the module's own `printability.adapter.review_bundle` on the Workbench's actual MeshBundle
(runner `runners/printability_bundle.py`, in a subprocess under the CAD interpreter), or its standalone
`python -m printability inspect FILE` (STEP, STL, 3MF).

Printability is advisory only: no print approval, no printer communication, no verdict. Face mapping is the module's:
an ambiguous key, a broken or partial face mapping or a changed model id is refused by the module (or by the runner's
model-id binding) and reported as an error with the refusal, never as an empty review.
"""
from __future__ import annotations

import base64
import collections
import json
from pathlib import Path

from .base import (JobPlan, ModuleAdapter, ModuleError, base_env, input_record, number, require_file, result_doc,
                   staleness)

RUNNER = Path(__file__).resolve().parent / "runners" / "printability_bundle.py"
REPORT_SCHEMA = "motioncheck.printability/1"
RUNNER_SCHEMA = "motioncheck.workbench-module-runner/1"
LEVEL_ORDER = {"violation": 2, "warning": 3, "note": 4}
# profile field each finding code compares against (docs/CAPABILITIES.md rows; analysis.py thresholds)
CODE_THRESHOLD = {"wall": ("wall", 1), "corner": ("wall", 1), "first": ("firstWidth", 1), "detail": ("width", 1),
                  "island": ("width", 1), "layers": ("layer", 2), "relief": ("layer", 2), "slender": ("aspect", 1),
                  "overhang": ("angle", 1), "bridge": ("bridge", 1), "hole": ("angle", None),
                  "small_hole": ("hole", 1), "boss": ("boss", 1), "skin": ("boss", 1), "contact": ("contact", 1),
                  "volume": ("bedX", 1)}
UNITS = {"wall": "mm", "firstWidth": "mm", "width": "mm", "layer": "mm", "aspect": "ratio", "angle": "deg",
         "bridge": "mm", "hole": "mm", "boss": "mm", "contact": "mm^2", "bedX": "mm", "bedY": "mm", "bedZ": "mm",
         "nozzle": "mm"}
# Known differences from a slicer, quoted verbatim from the pinned module documentation (the test suite checks the
# quotes against the files): docs/VALIDATION.md and docs/CAPABILITIES.md.
SLICER_DIFFERENCES = [
    ("docs/VALIDATION.md", "Both had 90 deposition layers. Revision A had 48 positive-XY-extrusion moves tagged "
                           "Overhang wall, B had zero. Neither had a Bridge feature tag. The 18 mm geometric roof is "
                           "real even though the toolpath used another category."),
    ("docs/CAPABILITIES.md", "Variable-width perimeter generation, adaptive layers, flow and nozzle wear are "
                             "unmodelled. First layer is assumed to have the configured nominal height."),
    ("docs/CAPABILITIES.md", "No tool here predicts print time, strength, adhesion, sag, dimensional accuracy or "
                             "finished quality."),
    ("docs/CAPABILITIES.md", "Include brim, purge area, safety margins and machine exclusions when slicing."),
]


class PrintabilityAdapter(ModuleAdapter):
    name = "printability"
    default_action = "review_bundle"
    adapter_version = "1.0.0"
    authority = "advisory"
    default_timeout_s = 1200.0

    def detect(self, doc):
        return doc.get("schema") in (RUNNER_SCHEMA, REPORT_SCHEMA)

    def build_job(self, request, run_dir, cfg):
        if not isinstance(request, dict):
            raise ModuleError("request must be an object", "bad_request")
        action = request.get("action", "review_bundle")
        rd = Path(run_dir)
        root = cfg.module_root(self.name)
        env = base_env(cfg, run_dir, {"PRINTABILITY_PYTHON": str(cfg.python)})
        timeout = number(request.get("timeout_s"), "timeout_s", 0.0, 86400.0) or self.default_timeout_s
        profile = request.get("profile")
        if isinstance(profile, str):
            if profile not in ("a1", "a1-petg"):
                raise ModuleError("profile is a module preset name (a1, a1-petg) or a profile object", "bad_request")
            with open(root / "profiles" / f"{profile}.json", encoding="utf-8") as fh:
                profile = json.load(fh)
        if profile is not None and not isinstance(profile, dict):
            raise ModuleError("profile must be an object", "bad_request")
        pri = request.get("priorities")
        if pri is not None and not isinstance(pri, dict):
            raise ModuleError("priorities must be an object", "bad_request")
        cos = request.get("cosmetic")
        if cos is not None and (not isinstance(cos, list) or not all(isinstance(i, int) for i in cos)):
            raise ModuleError("cosmetic must be a list of face numbers", "bad_request")
        if action == "review_bundle":
            solid = request.get("solid")
            if not isinstance(solid, str) or not solid:
                raise ModuleError("solid (the Workbench solid key) is required", "bad_request")
            out = {"result": str(rd / "result.json"), "bundle": str(rd / "bundle.json")}
            argv = [str(cfg.python), "-B", "-I", str(RUNNER), "--repo", str(cfg.repo), "--module", str(root),
                    "--out", out["result"], "--bundle-out", out["bundle"], "--solid", solid]
            inputs = []
            # Phase 15 W2: a saved MeshBundle may also come as `path` (the server's path policy applies to `path`)
            bpath = request.get("bundle_path") or (request.get("path") if isinstance(request.get("path"), str) and
                                                   request["path"].lower().endswith(".json") else None)
            if bpath:
                b = require_file(bpath, "MeshBundle file")
                argv += ["--bundle", b]
                inputs.append(input_record("mesh_bundle", b))
            else:
                files = request.get("files")
                if isinstance(files, str):
                    files = [files]
                if not isinstance(files, list) or not files:
                    raise ModuleError("files (STEP paths of the open model) or bundle_path is required", "bad_request")
                files = [require_file(f, "STEP file") for f in files]
                argv += ["--files", *files]
                inputs += [input_record("model", f, units="mm (Workbench geometry service)") for f in files]
            if request.get("model_id"):
                mid = request["model_id"]
                if not isinstance(mid, str) or not mid.isalnum():
                    raise ModuleError("model_id must be the Workbench model id", "bad_request")
                argv += ["--expect-model-id", mid]
            if profile is not None:
                argv += ["--profile", json.dumps(profile)]
            if pri is not None:
                argv += ["--priorities", json.dumps(pri)]
            if cos is not None:
                argv += ["--cosmetic", json.dumps(cos)]
            return JobPlan(argv=argv, cwd=str(run_dir), env=env, outputs=out, timeout_s=timeout, inputs=inputs,
                           project=None, action="review_bundle", meta={"solid": solid})
        if action == "inspect":
            f = require_file(request.get("file"), "part file")
            out = {"result": str(rd / "result.json")}
            argv = [str(cfg.python), "-B", "-m", "printability", "inspect", f]
            units = request.get("units")
            if units is not None:
                if units not in ("mm", "cm", "in", "m"):
                    raise ModuleError("units must be mm, cm, in or m", "bad_request")
                argv += ["--units", units]
            if request.get("index") is not None:
                if not isinstance(request["index"], int) or request["index"] < 0:
                    raise ModuleError("index must be a non-negative integer", "bad_request")
                argv += ["--index", str(request["index"])]
            if profile is not None:
                pf = rd / "profile.json"
                pf.write_text(json.dumps(profile), "utf-8")
                argv += ["--profile", str(pf)]
            if pri is not None:
                argv += ["--weights", json.dumps(pri)]
            if cos:
                argv += ["--cosmetic", *[str(i) for i in cos]]
            if request.get("display"):
                argv.append("--display")
            env["PYTHONPATH"] = str(root)
            return JobPlan(argv=argv, cwd=str(root), env=env, outputs=out, timeout_s=timeout,
                           inputs=[input_record("part", f, units=units)], project=None, action="inspect",
                           stdout_to=out["result"])
        raise ModuleError(f"unknown Printability action {action!r} (review_bundle, inspect)", "bad_request")

    def classify(self, exit_code, outputs, started_at, job=None):
        cancelled = bool(job and job.cancel_requested)
        if exit_code is None:
            if cancelled:
                return {"status": "cancelled", "reason": "cancelled by the user: no review"}
            if job and job.timed_out:
                return {"status": "error", "reason": f"timeout after {job.plan.timeout_s:g} s: no review"}
            return {"status": "error", "reason": f"killed by signal {job.signal if job else None}"}
        doc = result_doc(outputs, job)
        if exit_code == 0 and doc is not None:
            return {"status": "complete", "reason": "advisory review (no approval, no verdict)"}
        if exit_code == 3 and doc is not None and doc.get("refused"):
            amb = _ambiguity(doc)               # Phase 15 W2: the module's own words first, then why in plain words
            return {"status": "error", "reason": f"refused by {doc.get('refused_by') or 'the module'}: "
                                                 f"{doc.get('error')}" + (f" ({amb})" if amb else "")}
        if exit_code == 4:
            return {"status": "error", "reason": f"internal error: {(doc or {}).get('error')}"}
        if job and job.plan.action == "inspect" and exit_code != 0:
            return {"status": "error", "reason": f"printability inspect exit {exit_code} (refused or unreadable "
                                                 "input; see the log)"}
        return {"status": "error", "reason": f"exit {exit_code}: no valid review"}

    def produces_review(self, job):
        return job.status == "complete"

    # ------------------------------------------------------------------------------------------ review
    def normalize(self, doc, ctx):
        jd = ctx.get("job") or {}
        if doc.get("schema") == RUNNER_SCHEMA:
            ev = doc.get("event") or {}
            report = ev.get("report") or {}
            key = ev.get("key") or doc.get("solid")
            mode = "workbench_meshbundle"
        else:
            report, key, ev, mode = doc, None, {}, "standalone_file"
        status = jd.get("status") if jd else ("complete" if report.get("poses") else "error")
        if doc.get("refused"):
            status = "error"
        rv = self.review_header(ctx, status, jd.get("exit_code") if jd else None)
        rv["module"]["module_version"] = report.get("version")
        part = report.get("part") or {}
        prof = report.get("profile") or {}
        rules = (prof.get("sources") or {}).get("rules")
        rv["profile"] = {"name": f"{prof.get('name')} {prof.get('material')} ({prof.get('preset')})",
                         "values": {k: v for k, v in prof.items() if k != "sources"},
                         "sources": prof.get("sources"),
                         "thresholds": [{"name": k, "value": prof.get(k), "unit": UNITS.get(k),
                                         "basis": rules if k not in ("bedX", "bedY", "bedZ", "nozzle")
                                         else (prof.get("sources") or {}).get("machine")}
                                        for k in ("wall", "boss", "hole", "angle", "bridge", "aspect", "contact",
                                                  "layer", "width", "firstWidth", "nozzle", "bedX", "bedY", "bedZ")
                                        if k in prof],
                         "weights": report.get("weights"), "cosmetic": report.get("cosmetic")}
        if doc.get("refused") or not report:
            amb = _ambiguity(doc)
            rv["coverage"] = {"checked": 0, "unresolved": None, "skipped": None, "complete": False,
                              "notes": [f"refused: {amb}" if amb else f"refused: {doc.get('error')}",
                                        "nothing was reviewed: no findings, no coverage"]}
            rv["reason"] = f"Refused: {doc.get('error')}" + (f" ({amb})" if amb else "")
            rv["printability"] = {"refused": True, "error": doc.get("error"), "mode": mode, "ambiguous": bool(amb),
                                  "bundle": doc.get("bundle"), "model": doc.get("model")}
            rv["stale"] = staleness(jd.get("inputs"), ctx.get("job"))
            return rv
        cov = report.get("coverage") or {}
        diffs = [{"source": src, "text": txt} for src, txt in SLICER_DIFFERENCES]
        rv["coverage"] = {"checked": cov.get("valid"), "planned": cov.get("cells"),
                          "unresolved": (cov.get("cells") or 0) - (cov.get("valid") or 0) if cov else None,
                          "skipped": None, "complete": True,
                          "area_percent_with_accepted_depth": cov.get("areaPercent"),
                          "sampling": {k: cov.get(k) for k in ("target", "maxEdge", "p95Edge", "method")},
                          "uncertainty": cov.get("uncertainty"),
                          "notes": [cov.get("uncertainty"),
                                    f"{cov.get('areaPercent', 0):.2f} % of the area has an accepted depth sample; "
                                    "grey cells have none",
                                    "advisory only: a clean list gives no qualification; no print approval"] +
                                   [f"known slicer difference ({d['source']}): {d['text']}" for d in diffs]}
        poses = report.get("poses") or []
        rv["groups"], rv["findings"] = [], []
        for rank, p in enumerate(poses, 1):
            ids = []
            for n, f in enumerate(p.get("findings") or [], 1):
                fid = f"{p.get('key')}/{f.get('code')}/{n}"
                ids.append(fid)
                rv["findings"].append(self._finding(fid, f, p, prof, key, jd, rank))
            rv["groups"].append({"id": f"pose:{p.get('key')}", "title": f"pose {p.get('key')} (rank {rank}, "
                                 f"{'fits' if p.get('fits') else 'does NOT fit'} the build volume)",
                                 "priority": rank, "priority_basis": "the module's pose ranking (in-box first, then "
                                 "ascending weighted penalty)", "finding_ids": ids})
        rv["printability"] = {
            "mode": mode, "channel": ev.get("channel"), "model_id": ev.get("model_id"), "solid": key,
            "binding": report.get("binding"),
            "face_mapping": {"source": "Workbench MeshBundle face ranges (TopExp order, 1-based)" if mode ==
                             "workbench_meshbundle" else "module's own import", "complete": True,
                             "faces": part.get("faceCoverage"), "triangles": part.get("triangles"),
                             "mesh_hash": part.get("meshHash"), "units": part.get("units"),
                             "bundle": doc.get("bundle"), "model": doc.get("model"),
                             "note": "the module refuses ambiguous keys, missing ranges, zero-triangle faces and "
                                     "partial mappings; this review exists, so the mapping was complete"},
            "part": part,
            "poses": [{"rank": i, "key": p.get("key"), "frame": p.get("frame"), "low": p.get("low"),
                       "size": p.get("size"), "fits": p.get("fits"), "cost": p.get("cost"),
                       "penalties": p.get("penalties"),
                       "metrics": {k: p.get(k) for k in ("height", "contact", "exposure", "bridge", "holes",
                                                         "cosmetic")},
                       "findings": len(p.get("findings") or [])} for i, p in enumerate(poses, 1)],
            "minimum_depth_probe": report.get("minimum"),
            "overlays": self._overlays(report, doc),
            "uncertainty": cov.get("uncertainty"),
            "known_slicer_differences": diffs,
            "authority_note": "advisory: no print approval, no printer communication, no verdict"}
        rv["stale"] = staleness(jd.get("inputs"), ctx.get("job"))
        return rv

    def _overlays(self, report, doc):
        prefix = "/event/report" if doc.get("schema") == RUNNER_SCHEMA else ""
        disp = report.get("display") or {}
        out = {"display": {k: {"encoding": {"triangles": "<f4 xyz x3 per triangle", "face": "<u4 per triangle",
                                            "cells": "<f4 xyz x3 per cell", "source": "<u4 per cell",
                                            "edge": "<f4 per cell", "thickness": "<f4 per cell (-1 unknown)"}.get(k),
                               "base64_chars": len(v), "pointer": f"{prefix}/display/{k}"} for k, v in disp.items()},
               "poses": {}}
        for i, p in enumerate(report.get("poses") or []):
            sup = p.get("support")
            if not isinstance(sup, str):
                continue
            try:
                counts = collections.Counter(base64.b64decode(sup))
            except (ValueError, TypeError):
                counts = {}
            out["poses"][p.get("key")] = {"support": {"encoding": "u8 per cell", "pointer":
                                                      f"{prefix}/poses/{i}/support",
                                                      "classes": {"0": "ordinary", "1": "exposed",
                                                                  "2": "two bearings", "3": "bed"},
                                                      "cells_per_class": {str(k): counts.get(k, 0)
                                                                          for k in range(4)}}}
        return out

    def _finding(self, fid, f, pose, prof, key, jd, rank):
        code = f.get("code")
        meas = []
        probe = f.get("probe")
        if isinstance(probe, dict) and isinstance(probe.get("mm"), (int, float)):
            meas.append({"name": "sampled depth (ray)", "value": probe["mm"], "unit": "mm"})
            if isinstance(probe.get("edge"), (int, float)):
                meas.append({"name": "sampling cell edge (resolution)", "value": probe["edge"], "unit": "mm"})
        if isinstance(f.get("radial"), (int, float)):
            meas.append({"name": "radial difference", "value": f["radial"], "unit": "mm"})
        if isinstance(f.get("count"), int):
            meas.append({"name": "implicated source triangles", "value": f["count"], "unit": "count"})
        thr = None
        if code in CODE_THRESHOLD:
            k, mult = CODE_THRESHOLD[code]
            if k in prof and mult is not None:
                thr = {"value": prof[k] * mult, "unit": UNITS.get(k), "profile": prof.get("name"),
                       "basis": (f"profile field {k}" + (f" x {mult}" if mult != 1 else "") +
                                 " (docs/CAPABILITIES.md)")}
        unknowns = []
        if isinstance(probe, dict) and probe.get("uncertainty"):
            unknowns.append(probe["uncertainty"])
        if f.get("radialBasis"):
            unknowns.append(f["radialBasis"])
        if f.get("method") in ("Heuristic", "Sampled", "Sampled bearings", "mesh circle fit"):
            unknowns.append(f"method: {f.get('method')} (screening on the display mesh, not an exact measurement)")
        level = f.get("level")
        return {"id": fid, "check": code, "title": f.get("title"),
                "priority": LEVEL_ORDER.get(level, 3),
                "priority_basis": "display order from the module level (violation, warning, note)",
                "confidence": None, "evidence_class": f.get("method"),
                "module_outcome": {"level": level, "scope": "advisory (printability): no approval, no verdict"},
                "pose": pose.get("key"), "pose_rank": rank,
                "what_happened": f.get("detail"),
                "where": {"solids": [key] if key else [], "faces": ([{"solid": key, "face_index": f.get("face")}]
                                                                     if f.get("face") is not None else []),
                          "point_mm": f.get("point"), "triangle": f.get("triangle"), "line_mm": f.get("line")},
                "measured": meas, "threshold": thr,
                "witness": {"kind": "probe" if probe else ("line" if f.get("line") else "triangles"),
                            "data": {k: f.get(k) for k in ("probe", "line", "point", "triangle", "face") if
                                     f.get(k) is not None},
                            "replay": " ".join(jd.get("argv") or []) or None},
                "unknowns": unknowns, "action": f.get("action"),
                "rerun": " ".join(jd.get("argv") or []) or None}


def _ambiguity(doc):
    """Phase 15 W2: the reason of an ambiguous face mapping in plain words, or None. The module's own refusal ("Need one
    identified solid in a current model") is kept in `error`; this names why: the key names several solids."""
    b = (doc or {}).get("bundle") or {}
    n = b.get("solid_entries_for_key")
    if isinstance(n, int) and n != 1:
        return (f"ambiguous mapping: the solid key {doc.get('solid')!r} names {n} solids in the MeshBundle, so its "
                "faces cannot be mapped to one solid; the module refused it (no review)" if n > 1 else
                f"the solid key {doc.get('solid')!r} is not in the MeshBundle; the module refused it (no review)")
    return None
