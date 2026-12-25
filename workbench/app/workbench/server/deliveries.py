"""Which STEP files a project has been checked with, and which earlier result a new one is to be compared with (Phase 19, second cold user, problem 5).

"Use this revision" takes a file over into the project. The next run then found its own trial as the last result, and compared December with December; November was gone. What tells
two deliveries apart is the content of the STEP files, not their place: the copy that was taken over is the same delivery. Only runs of this Workbench count
whose record vouches for exactly their bytes (provenance.py). Reads the results/ folder and the project's files; judges nothing."""
from __future__ import annotations

import json
import os

from . import ownership, provenance
from .custody import Snapshot
from .plainpage import when

MOST = 80                                    # results looked at, the newest first


def _runs(project, snap):
    from .report import _newest_first, _result_files
    for f in _newest_first(_result_files(project))[:MOST]:
        data = snap.read(f)
        if not data or b'"motioncheck.project_result"' not in data[:4096]:
            continue
        pv = provenance.check_bytes(f, data, snap)
        rec = pv.get("record") or {}
        if pv["status"] != "run" or not isinstance(rec.get("project"), str) or snap.resolve(rec["project"]) != snap.resolve(project):
            continue
        try:
            doc = json.loads(data)
        except ValueError:
            continue
        inputs = [i for i in doc.get("inputs") or [] if isinstance(i, dict) and isinstance(i.get("file"), str) and isinstance(i.get("sha256"), str)]
        if inputs:
            yield f, data, rec, (doc.get("verdict") or {}).get("overall"), inputs


def deliveries(project):
    """[{"result", "result_sha256", "verdict", "finished_at" (ISO, UTC), "files": [{"role", "name", "sha256"}], "as_now", "trial"}], the newest first: the runs of this project. `as_now`: was it
    made with the same STEP contents as the project holds now, wherever they lie? `trial`: with another file than the project declared then or declares now."""
    project = os.path.abspath(project)
    snap = Snapshot()
    declared = ownership.declared_inputs_from(project, snap.read(project) or b"")
    now = {role: snap.digest(p) for role, p in declared.items()}
    out = []
    for f, _data, rec, verdict, inputs in _runs(project, snap):
        out.append({"result": f, "result_sha256": snap.digest(f), "verdict": verdict, "finished_at": rec.get("finished_at"),
                    "files": [{"role": i.get("role"), "name": os.path.basename(i["file"]), "sha256": i["sha256"]} for i in inputs],
                    "as_now": {i.get("role"): i["sha256"] for i in inputs} == now,
                    "trial": any(snap.resolve(i["file"]) != snap.resolve(declared.get(i.get("role")) or "") for i in inputs)})
    return out


def baseline(project, without=None):
    """{"delivery", "say"}: the newest result of this project that was made with other STEP contents than it holds now, for the next run to be compared with; {"delivery": None, "say"} when
    there is none. `without`: a result that is not to be taken (the one that is compared itself)."""
    for d in deliveries(project):
        if not d["as_now"] and d["result"] != without:
            names = " and ".join(dict.fromkeys(x["name"] for x in d["files"]))
            at = when(d["finished_at"], zone=False)
            return {"delivery": d, "say": f"Compared with {names}, {d['verdict'] or 'no verdict'}{f', {at}' if at else ''}: the last result of another file."}
    return {"delivery": None, "say": "No earlier result of another file: there is nothing to compare with."}
