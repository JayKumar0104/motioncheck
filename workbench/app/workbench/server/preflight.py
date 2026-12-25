"""Pre-run destination check (Phase 15, W2): may a check's result be written where the run would write it?

POST /api/preflight/destination {"project": ".../NAME.toml", "out": ".../results/X.json" (optional)}

Read-only: it creates, opens for writing and changes nothing. It answers the question the UI asks before it submits a
check, so the reason appears inline next to the destination. It is advisory: POST /api/jobs still applies its own
refusals (read-only roots, folders this account cannot write, an existing file, a wrong suffix) exactly as before, so
a destination that changes between this answer and the submission is still refused there.

Phase 16 (W3): in viewer-only mode (no qualified result channel) the first reason is `viewer_only`.

Answer: {"schema": "motioncheck.workbench-preflight/1", "ok": bool, "out": path, "folder": path,
"folder_exists": bool, "will_create": [folders the run would create], "writable": bool, "reasons": [{code, message}]}
"""
from __future__ import annotations

import os
from pathlib import Path

SCHEMA = "motioncheck.workbench-preflight/1"


def _nearest_existing(p: Path) -> Path:
    q = p
    while not q.exists() and q.parent != q:
        q = q.parent
    return q


def destination(project=None, out=None, *, default_out=None, viewer_only=None):
    """Judge the destination of a project check. `project` and `out` are absolute, already path-policed strings (the
    route applies the server's path policy first); `default_out(project)` names the run's default destination when
    `out` is not given. `viewer_only`: the reason the server has no qualified result channel (Phase 16, W3), stated
    first, since no run can start. Never raises for file-system state: every problem is a reason."""
    from . import workspace
    reasons = []

    def why(code, message):
        reasons.append({"code": code, "message": message})

    if viewer_only:
        why("viewer_only", f"Viewer-only: no check can run here ({viewer_only})")

    if not out:
        if not project:
            raise ValueError("project or out is required")
        out = default_out(project) if default_out else str(Path(project).parent / "results" / "result.json")
    target = Path(out)
    folder = target.parent
    short = f"{folder.parent.name}/{folder.name}/" if folder.parent.name else f"{folder.name}/"
    near = _nearest_existing(folder)
    will_create = []
    q = folder
    while q != near and q.parent != q:
        will_create.append(str(q))
        q = q.parent
    will_create.reverse()
    if target.suffix.lower() != ".json":
        why("bad_suffix", f"{target.name}: a result is written as a .json file")
    for what, p in (("project", project), ("destination", str(target))):
        ro = workspace.read_only_reason(p) if p else None
        if ro:
            why("read_only_root", f"Cannot write the run's result: {ro}")
            break
    if target.exists():
        why("exists", f"{target.name} already exists in {short}; the Workbench never overwrites a file")
    writable = False
    if near.exists() and not near.is_dir():
        why("not_a_folder", f"{near.name} is a file, so the results folder {folder.name}/ cannot be created there")
    elif near.exists():
        writable = os.access(near, os.W_OK | os.X_OK)
        if not writable:
            if near == folder:
                why("not_writable", f"The results folder {short} exists but this account cannot write it "
                                    "(read-only on disk). Make it writable, or open the project as a working copy.")
            else:
                why("not_writable", f"The results folder {short} does not exist and cannot be created: its parent "
                                    f"{near.name}/ is read-only for this account.")
    else:
        why("missing", f"No existing folder above {folder}")
    return {"schema": SCHEMA, "ok": not reasons, "out": str(target), "folder": str(folder),
            "folder_exists": folder.is_dir(), "will_create": will_create, "writable": writable,
            "reasons": reasons}
