"""Plain functions the Workbench server wires to its HTTP routes (contracts/MODULE_ADAPTERS.md, "HTTP routes").

    GET  /api/modules/status                      -> status()
    POST /api/modules/{name}/jobs                 -> submit(name, request)
    GET  /api/modules/jobs/{id}                   -> get(job_id)
    POST /api/modules/jobs/{id}/cancel            -> cancel(job_id)
    POST /api/modules/{name}/review {path}        -> review(name, path)
    POST /api/modules/autoscan/confirm {...}      -> autoscan_confirm(scan, project, ids, reason, edits, commit, ...)
    POST /api/modules/ecad/scene {project}        -> ecad_scene(project, result=None)
    POST /api/modules/printability/review_bundle  -> printability_review_bundle(model_id, solid, profile, ...)

Errors: ModuleError (a ValueError subclass with `.code`) for refused requests, LookupError for unknown jobs; the
server maps both to 4xx like the rest of the Workbench. Every function returns plain JSON-safe dicts.
"""
from __future__ import annotations

import atexit
import os
import shutil
import threading
from pathlib import Path

from . import autoscan as _autoscan
from . import ecad as _ecad
from .base import (MODULES, Config, Job, ModuleError, ModuleJobRunner, contains_key, make_run_dir, provenance_of,
                   read_result_once, runtime_identity)
from .printability import PrintabilityAdapter

STATUS_SCHEMA = "motioncheck.workbench-module-status/1"


class Registry:
    def __init__(self, cfg=None):
        self.cfg = cfg or Config.from_env()
        self.adapters = {"autoscan": _autoscan.AutoScanAdapter(), "ecad": _ecad.EcadAdapter(),
                         "printability": PrintabilityAdapter()}
        self.runners = {n: ModuleJobRunner(a, self.cfg) for n, a in self.adapters.items()}
        self.jobs = {}
        self.lock = threading.Lock()

    def shutdown(self, wait_s=60):
        for r in self.runners.values():
            r.shutdown(wait_s)


_REG = None
_REG_LOCK = threading.Lock()


def registry():
    global _REG
    with _REG_LOCK:
        if _REG is None:
            _REG = Registry()
        return _REG


def configure(cfg=None):
    """Replace the registry (tests, or a server that reloads its configuration). Stops the previous one first."""
    global _REG
    with _REG_LOCK:
        old, _REG = _REG, None
    if old is not None:
        old.shutdown()
    with _REG_LOCK:
        _REG = Registry(cfg)
        return _REG


def shutdown():
    """Cancel queued jobs, stop running ones (SIGTERM then SIGKILL of their process groups) and stop the workers."""
    global _REG
    with _REG_LOCK:
        old, _REG = _REG, None
    if old is not None:
        old.shutdown()


atexit.register(shutdown)


def _adapter(name):
    reg = registry()
    if name not in reg.adapters:
        raise ModuleError(f"unknown module {name!r} (one of {', '.join(MODULES)})", "unknown_module")
    return reg, reg.adapters[name]


# =============================================================================================
# status, jobs
# =============================================================================================

def status():
    reg = registry()
    cfg = reg.cfg
    mods = {}
    for name, ad in reg.adapters.items():
        v = ad.verify(cfg)
        mods[name] = {"name": name, "adapter_version": ad.adapter_version, "authority": ad.authority,
                      "available": v["available"], "reason": v["reason"], "root": v["root"],
                      "pinned_source_sha256": v["pinned_source_sha256"],
                      "actual_source_sha256": v["actual_source_sha256"],
                      "source_differences": {k: v[k] for k in ("changed", "missing", "added")},
                      "runtime": runtime_identity(cfg.python) if cfg.python else None,
                      "busy": reg.runners[name].current is not None,
                      "queued": len(reg.runners[name].queue)}
    return {"schema": STATUS_SCHEMA, "modules": mods,
            "config": {"modules_root": str(cfg.modules_root) if cfg.modules_root else None,
                       "pin_file": str(cfg.pin_file) if cfg.pin_file else None,
                       "python": str(cfg.python) if cfg.python else None,
                       "checker_repo": str(cfg.repo) if cfg.repo else None, "app_home": str(cfg.app_home),
                       "problems": cfg.problems}}


def _new_job(name, request):
    reg, ad = _adapter(name)
    rd = make_run_dir(reg.cfg.app_home, name)
    action = (request or {}).get("action") if isinstance(request, dict) else None
    job = Job(name, _safe_request(request), rd, action=action or ad.default_action)
    src = ad.verify(reg.cfg)
    job.source = {k: src.get(k) for k in ("available", "reason", "root", "pinned_source_sha256",
                                          "actual_source_sha256")}
    if not src["available"]:
        job.status = "unavailable"
        job.reason = src["reason"]
        job.finished_at = job.submitted_at
    else:
        try:
            job.plan = ad.build_job(request, rd, reg.cfg)
        except Exception:
            shutil.rmtree(rd, ignore_errors=True)
            raise
        job.action = job.plan.action
        job.runtime = runtime_identity(reg.cfg.python)
    with reg.lock:
        reg.jobs[job.id] = job
    reg.runners[name].submit(job)
    return job


def _safe_request(request):
    if not isinstance(request, dict):
        return request
    return {k: v for k, v in request.items() if k != "profile" or not isinstance(v, dict)} | (
        {"profile": "(inline profile object)"} if isinstance(request.get("profile"), dict) else {})


def submit(name, request):
    return _new_job(name, request).to_dict()


def _job(job_id):
    reg = registry()
    with reg.lock:
        job = reg.jobs.get(job_id)
    if job is None:
        raise LookupError(f"no module job {job_id} in this Workbench session")
    return job


def get(job_id):
    try:
        return _job(job_id).to_dict()
    except LookupError:
        pass
    # a job of an earlier session: its signed job.json on disk (read only)
    reg = registry()
    base = reg.cfg.app_home / "modules"
    for jp in sorted(base.glob("*/*/job.json")) if base.is_dir() else []:
        try:
            data, _sha, doc = read_result_once(jp)
        except ModuleError:
            continue
        if doc.get("job_id") == job_id:
            # Phase 14 lead: a job of an earlier session is history. Its record is re-verified, and its review is
            # never returned from disk: reopen its result through review() so the claim is recomputed from the bytes
            from .. import provenance as _prov
            pv = _prov.check_bytes(str(jp), data)                  # Phase 17: of the bytes returned here, read once
            doc["from_disk"] = True
            doc["record"] = {k: pv[k] for k in ("status", "why", "code")} if pv["status"] != "run" else \
                {"status": "run", "why": None, "job_id": pv["record"].get("job_id"),
                 "finished_at": pv["record"].get("finished_at")}
            doc["review"] = None
            doc["review_note"] = ("job of an earlier session: open its result file through Review to recompute "
                                  "provenance and staleness")
            return doc
    raise LookupError(f"no module job {job_id}")


def cancel(job_id):
    job = _job(job_id)
    registry().runners[job.module].cancel(job)
    return job.to_dict()


def wait(job_id, timeout_s=None):
    """Block until the job is terminal (or the timeout passes) and return it. For synchronous routes and tests."""
    job = _job(job_id)
    job.done.wait(timeout_s)
    return job.to_dict()


# =============================================================================================
# review of a result file
# =============================================================================================

def review(name, path):
    """Normalized review of a module result file: provenance (run / imported / altered) of the exact bytes read,
    staleness of its inputs, never a verdict."""
    reg, ad = _adapter(name)
    if not isinstance(path, str) or not path:
        raise ModuleError("path is required", "bad_request")
    p = Path(path).expanduser().resolve()
    data, sha, doc = read_result_once(p)
    if not ad.detect(doc):
        raise ModuleError(f"{p.name} is not a {name} result", "wrong_module")
    ctx = ad.context_for(p, sha, doc, data=data)
    pv = ctx["provenance"]
    owned_root = (reg.cfg.app_home / "modules").resolve()
    if pv["origin"] == "run":
        try:
            p.relative_to(owned_root)
        except ValueError:
            ctx["provenance"] = dict(pv, origin="imported", why="a copy of a run result outside this Workbench's run "
                                                                "directories: shown as recorded")
            ctx["job"] = None
    if ctx["provenance"]["origin"] != "run":
        ctx["job"] = None              # a foreign or altered file is described by its own words only
    rv = ad.normalize(doc, ctx)
    if contains_key(rv, "verdict"):
        raise ModuleError("internal: a module review must never carry a verdict field", "internal")
    return rv


# =============================================================================================
# module-specific routes
# =============================================================================================

def autoscan_confirm(scan, project=None, ids=None, reason=None, edits=None, commit=False, intent=None, by=None,
                     expect_draft_sha256=None):
    reg, ad = _adapter("autoscan")
    return _autoscan.confirm(ad, reg.cfg, review, scan=scan, project=project, intent=intent, ids=ids,
                             reason=reason, edits=edits, commit=commit, by=by,
                             expect_draft_sha256=expect_draft_sha256)


def autoscan_against(scan, project):
    """The suggestions and findings of a scan beside the checks that a project has on the same parts (autoscan.against)."""
    for x, what in ((scan, "scan"), (project, "project")):
        if not isinstance(x, str) or not os.path.isabs(x):
            raise ModuleError(f"{what} must be an absolute path", "bad_request")
    return _autoscan.against(review("autoscan", scan), str(Path(project).resolve()))


def ecad_scene(project, result=None, timeout_s=900):
    """`mcecad scene PROJECT --result RESULT` (display only), bound to the result. Without `result`, the most recent
    ECAD result this Workbench ran for the same project file is used (none: the scene has no markers)."""
    reg, _ad = _adapter("ecad")
    if result is None and isinstance(project, str):
        result = _latest_ecad_result(reg, str(Path(project).resolve()))
    job = _new_job("ecad", {"action": "scene", "project": project, "result": result})
    job.done.wait(timeout_s)
    binding = None
    if job.status == "complete":
        binding = _ecad.bind_scene(job, reg.cfg, review)
        job.extra["binding"] = binding
        job.seal()
    return {"job": job.to_dict(), "scene": job.plan.outputs.get("scene") if job.plan else None, "binding": binding}


def _latest_ecad_result(reg, project):
    best = None
    base = reg.cfg.app_home / "modules" / "ecad"
    for jp in base.glob("*/job.json") if base.is_dir() else []:
        try:
            data, sha, doc = read_result_once(jp)
        except ModuleError:
            continue
        if provenance_of(jp, sha, data)["origin"] != "run":
            continue
        if doc.get("action") == "check" and doc.get("project") == project and doc.get("status") == "complete" \
                and (doc.get("result") or {}).get("path"):
            if best is None or str(doc.get("finished_at")) > str(best.get("finished_at")):
                best = doc
    return best["result"]["path"] if best else None


def ecad_interchange(action, path, requirements=None, timeout_s=600):
    """`mcecad interchange export|findings|validate` (offline; no Circuitique import)."""
    req = {"action": f"interchange_{action}", "path": path}
    if requirements:
        req["requirements"] = requirements
    job = _new_job("ecad", req)
    job.done.wait(timeout_s)
    return job.to_dict()


def printability_review_bundle(model_id=None, solid=None, profile=None, priorities=None, cosmetic=None, files=None,
                               bundle_path=None, wait=True, timeout_s=1200):
    """The module's `review_bundle` on the Workbench's MeshBundle. In the server, `model_id` names an open model: its
    files are taken from the geometry cache and the runner must reproduce the same model id (same files, same
    tessellation policy) or the review is refused."""
    if files is None and bundle_path is None:
        if not model_id:
            raise ModuleError("model_id (an open model) or files is required", "bad_request")
        files = _files_of_open_model(model_id)
    req = {"action": "review_bundle", "solid": solid, "model_id": model_id, "files": files,
           "bundle_path": bundle_path, "profile": profile, "priorities": priorities, "cosmetic": cosmetic}
    req = {k: v for k, v in req.items() if v is not None}
    job = _new_job("printability", req)
    if not wait:
        return job.to_dict()
    job.done.wait(timeout_s)
    return job.to_dict()


def _files_of_open_model(model_id):
    try:
        from .. import geometry as _geo           # installed in the Workbench (the server process holds the model)
    except (ImportError, ValueError):
        raise ModuleError("no open model registry in this process: pass files (the STEP paths of the model)",
                          "bad_request") from None
    try:
        with _geo.LOCK:
            info = _geo.get_model(model_id).info
    except LookupError:
        raise ModuleError(f"model {model_id} is not open", "not_found") from None
    return [f["path"] for f in info["files"]]



def stop_on_signals(signals=None):
    """Optional, for the server's main thread: on SIGTERM/SIGHUP stop the module jobs first (they run in their own
    sessions, so a signal to the server's process group does not reach them, and SIGTERM skips atexit), then hand
    the signal to the handler that was installed before. Returns the previous handlers."""
    import os
    import signal
    sigs = signals or (signal.SIGTERM, signal.SIGHUP)
    prev = {}

    def handler(signum, frame):
        shutdown()
        p = prev.get(signum)
        if callable(p):
            p(signum, frame)
        elif p == signal.SIG_IGN:
            return
        else:
            os._exit(128 + signum)

    for s in sigs:
        prev[s] = signal.signal(s, handler)
    return prev
