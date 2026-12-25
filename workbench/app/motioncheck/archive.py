"""Run archive (phase5/SPEC.md 4.3): `motioncheck project check ... --archive DIR`.

    write_archive(res, prj, out_dir) -> path of DIR/<run_id>/

The folder holds result.json (the result as written by --out), report.html (the engineering page),
project.toml and lock.json (byte copies of the project file and its lock, when present), manifest.json
and MANIFEST.sha256 (sha256 of every other file in the folder, `shasum -a 256 -c` format).

manifest.json: {"kind": "motioncheck.run_archive", "schema": 1, "run_id", "created_utc", "design_revision",
"tool": {"name", "version", "kernel", "python", "source_sha256", "source_files"}, "project": {"file", "sha256",
"archived_as"}, "lock": {"file", "sha256", "archived_as"} | null, "inputs": [{"role", "slot", "file", "sha256",
"bytes"}], "rules": [{"id", "kind", "definition_sha256", "semantic_sha256", "binding_sha256", "overall",
"proof"}] (requirements, then procedure operations as PROC/OP), "procedures": [{"id", "verdict"}], "verdict"}.

run_id = <UTC yyyymmddThhmmssZ>-<first 8 hex of the sha256 of result.json>. source_sha256 hashes the
checker's own source: every motioncheck/**/*.py, sorted by relative path, as "path\\0bytes\\0" records.
The STEP inputs are not copied (their sha256 and size are recorded); the archive never changes a verdict.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import platform
import shutil

from . import words

KIND = "motioncheck.run_archive"


def _d(x):
    return x if isinstance(x, dict) else {}


def _sha_bytes(b):
    return hashlib.sha256(b).hexdigest()


def _sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def source_sha256():
    """(sha256, file count) over the checker's own Python source."""
    root = os.path.dirname(os.path.abspath(__file__))
    files = []
    for d, dirs, names in os.walk(root):
        dirs[:] = sorted(x for x in dirs if x != "__pycache__")
        for n in names:
            if n.endswith(".py"):
                files.append(os.path.relpath(os.path.join(d, n), root))
    h = hashlib.sha256()
    for rel in sorted(files):
        h.update(rel.replace(os.sep, "/").encode() + b"\0")
        with open(os.path.join(root, rel), "rb") as fh:
            h.update(fh.read())
        h.update(b"\0")
    return h.hexdigest(), len(files)


def _worst(*vs):
    order = {"PASS": 0, "INCONCLUSIVE": 1, "FAIL": 2}
    vs = [v for v in vs if v in order]
    return max(vs, key=order.get) if vs else None


def _rule(q, rid=None):
    rec = _d(q.get("record"))
    tol = q.get("tolerance") if isinstance(q.get("tolerance"), dict) else {}
    return {"id": rid or q.get("id"), "kind": q.get("kind"),
            "definition_sha256": q.get("definition_sha256") or rec.get("definition_sha256"),
            "semantic_sha256": q.get("semantic_sha256") or rec.get("semantic_sha256"),
            "binding_sha256": q.get("binding_sha256") or rec.get("binding_sha256"),
            "overall": q.get("overall") or _worst(q.get("verdict"), tol.get("verdict")),
            "proof": rec.get("proof")}


def manifest_rules(res):
    out = [_rule(q) for q in res.get("requirements") or [] if isinstance(q, dict)]
    for pr in res.get("procedures") or []:
        for op in _d(pr).get("operations") or []:
            op = _d(op)
            q = _d(op.get("requirement"))
            r = _rule(q, f"{pr.get('id')}/{op.get('id')}")
            r["kind"] = op.get("kind") or r["kind"]
            out.append(r)
    return out


def result_bytes(res):
    """The result serialized exactly as `project check --out` writes it."""
    return json.dumps(words.texts(res), indent=1).encode()


def write_archive(res, prj, out_dir) -> str:
    raw = result_bytes(res)
    now = datetime.datetime.now(datetime.timezone.utc)
    run_id = f"{now.strftime('%Y%m%dT%H%M%SZ')}-{_sha_bytes(raw)[:8]}"
    base = os.path.join(os.path.abspath(out_dir), run_id)
    path, n = base, 1
    while os.path.exists(path):
        n += 1
        path = f"{base}-{n}"
    os.makedirs(path)
    with open(os.path.join(path, "result.json"), "wb") as fh:
        fh.write(raw)
    try:
        from .project_report import render_project
        doc = json.loads(raw)
        page = words.out(render_project(doc), doc)            # the page is made to be sent; result.json and the manifest beside it keep the full paths
    except Exception as e:  # noqa: BLE001 - the archive still records the run
        page = f"<!DOCTYPE html><html><body><p>report could not be rendered: {type(e).__name__}: {e}</p></body></html>"
    with open(os.path.join(path, "report.html"), "w", encoding="utf-8") as fh:
        fh.write(page)
    pfile = getattr(prj, "path", None) or _d(res.get("project")).get("file")
    project = {"file": pfile, "sha256": None, "archived_as": None}
    if pfile and os.path.exists(pfile):
        shutil.copyfile(pfile, os.path.join(path, "project.toml"))
        project.update(sha256=_sha_file(pfile), archived_as="project.toml")
    lfile = getattr(prj, "lock_path", None) or _d(res.get("lock")).get("file")
    lock = None
    if lfile and os.path.exists(lfile):
        shutil.copyfile(lfile, os.path.join(path, "lock.json"))
        lock = {"file": lfile, "sha256": _sha_file(lfile), "archived_as": "lock.json"}
    inputs = []
    for i in res.get("inputs") or []:
        i = _d(i)
        f = i.get("file")
        inputs.append({"role": i.get("role"), "slot": i.get("slot"), "file": f, "sha256": i.get("sha256"),
                       "bytes": os.path.getsize(f) if isinstance(f, str) and os.path.exists(f) else None})
    src, nsrc = source_sha256()
    tool = _d(res.get("tool"))
    manifest = {
        "kind": KIND, "schema": 1, "run_id": run_id, "created_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "design_revision": res.get("design_revision", getattr(prj, "design_revision", None)),
        "tool": {"name": tool.get("name", "motioncheck"), "version": tool.get("version"), "kernel": tool.get("kernel"),
                 "python": tool.get("python") or platform.python_version(), "source_sha256": src, "source_files": nsrc},
        "project": project, "lock": lock, "inputs": inputs,
        "result": {"file": "result.json", "sha256": _sha_bytes(raw)},
        "rules": manifest_rules(res),
        "procedures": [{"id": _d(p).get("id"), "verdict": _d(p).get("verdict")} for p in res.get("procedures") or []],
        "verdict": res.get("verdict"),
        **({"not_proven": res["not_proven"]} if res.get("not_proven") else {}),
    }
    with open(os.path.join(path, "manifest.json"), "w") as fh:
        json.dump(manifest, fh, indent=1)
    names = sorted(n for n in os.listdir(path) if n != "MANIFEST.sha256")
    with open(os.path.join(path, "MANIFEST.sha256"), "w") as fh:
        for name in names:
            fh.write(f"{_sha_file(os.path.join(path, name))}  {name}\n")
    return path
