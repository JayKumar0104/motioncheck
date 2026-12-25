"""Project TOML -> ProjectSummary (phase11/SPEC.md 3.6). Lane E.

    summarize(path) -> {path, name, inputs: [{role, file, exists}], parts: [{alias, input, select}],
                        requirements: [{id, kind}], procedures: [{id, operations: [{id, kind, state}]}],
                        tolerances: [{id, kind}], raw_errors: [string]}

Read-only `tomllib` parsing for display. It is no substitute for the checker's validation: `motioncheck project
check` reports setup errors when it runs, and nothing here decides whether a project is valid.

- Input paths are resolved as the checker resolves them (motioncheck/project.py load_project): `~` is expanded and a
  relative path is joined to the TOML file's folder. `file` is that resolved path, `declared` the text as written,
  `exists` whether it is a file now.
- `select` is always a list of selectors (a single string becomes a one-item list, as the checker does).
- A file that is not valid TOML, or a section of an unexpected shape, never raises: the problem goes to
  `raw_errors` and the rest is summarised as far as it can be read. Only an unreadable path raises (OSError).

Extensions beyond the SPEC (extra keys): units, description, design_revision, groups [{name, members}],
states [{id, from}], inputs[].declared, input_sha256 {role: of the bytes now; null when unreadable} (Phase 19: a trial
is told from the project's own file by its bytes), parts[].many, requirements[].basis, procedures[].basis,
operations[].required, sha256 of the file bytes.
"""
from __future__ import annotations

import hashlib
import os
import tomllib

from .jobs import sha256_file


def _list(x):
    return x if isinstance(x, list) else []


def _resolve(base, p):
    q = os.path.expanduser(p)
    return q if os.path.isabs(q) else os.path.normpath(os.path.join(base, q))


def summarize(path):
    path = os.path.abspath(os.path.expanduser(path))
    with open(path, "rb") as fh:                    # OSError for an unreadable path (the only raise)
        blob = fh.read()
    out = {"path": path, "sha256": hashlib.sha256(blob).hexdigest(), "name": None, "inputs": [], "parts": [],
           "requirements": [], "procedures": [], "tolerances": [], "groups": [], "states": [], "input_sha256": {}, "raw_errors": []}
    errs = out["raw_errors"]
    try:
        d = tomllib.loads(blob.decode("utf-8"))
    except UnicodeDecodeError as e:
        errs.append(f"{os.path.basename(path)}: not UTF-8 text: {e}")
        return out
    except tomllib.TOMLDecodeError as e:
        errs.append(f"{os.path.basename(path)}: not valid TOML: {e}")
        return out
    base = os.path.dirname(path)

    pj = d.get("project")
    if isinstance(pj, dict):
        out["name"] = pj.get("name") if isinstance(pj.get("name"), str) else None
        for k in ("units", "description", "design_revision"):
            if pj.get(k) is not None:
                out[k] = pj.get(k)
    else:
        errs.append("[project] section is missing or not a table")

    ins = d.get("inputs")
    if isinstance(ins, dict):
        for role, p in ins.items():
            if isinstance(p, str) and p:
                f = _resolve(base, p)
                out["inputs"].append({"role": role, "file": f, "declared": p, "exists": os.path.isfile(f)})
                out["input_sha256"][role] = sha256_file(f)
            else:
                out["inputs"].append({"role": role, "file": None, "declared": p, "exists": False})
                errs.append(f"[inputs] {role}: not a file path ({p!r})")
    elif ins is not None:
        errs.append("[inputs] is not a table of role = \"file.step\"")
    else:
        errs.append("[inputs] section is missing")

    parts = d.get("parts")
    if isinstance(parts, dict):
        for alias, pd in parts.items():
            if not isinstance(pd, dict):
                errs.append(f"[parts] {alias}: not a table")
                out["parts"].append({"alias": alias, "input": None, "select": []})
                continue
            sel = pd.get("select")
            sel = [sel] if isinstance(sel, str) else [x for x in _list(sel) if isinstance(x, str)]
            e = {"alias": alias, "input": pd.get("input"), "select": sel}
            if "many" in pd:
                e["many"] = pd.get("many")
            out["parts"].append(e)
    elif parts is not None:
        errs.append("[parts] is not a table")

    groups = d.get("groups")
    if isinstance(groups, dict):
        for name, g in groups.items():
            mem = _list(g.get("members")) if isinstance(g, dict) else []
            out["groups"].append({"name": name, "members": [m for m in mem if isinstance(m, str)]})
    elif groups is not None:
        errs.append("[groups] is not a table")

    def entries(key, what):
        v = d.get(key)
        if v is None:
            return []
        if not isinstance(v, list) or not all(isinstance(x, dict) for x in v):
            errs.append(f"[[{key}]] is not an array of tables ({what})")
            return [x for x in _list(v) if isinstance(x, dict)]
        return v

    for i, q in enumerate(entries("requirement", "requirements")):
        e = {"id": q.get("id"), "kind": q.get("kind")}
        if q.get("basis") is not None:
            e["basis"] = q.get("basis")
        if not isinstance(q.get("id"), str):
            errs.append(f"[[requirement]] #{i + 1}: no id")
        out["requirements"].append(e)
    for i, t in enumerate(entries("tolerance", "tolerances")):
        out["tolerances"].append({"id": t.get("id"), "kind": t.get("kind")})
        if not isinstance(t.get("id"), str):
            errs.append(f"[[tolerance]] #{i + 1}: no id")
    for s in entries("state", "states"):
        out["states"].append({"id": s.get("id"), "from": s.get("from")})
    for i, pr in enumerate(entries("procedure", "procedures")):
        ops = []
        raw_ops = pr.get("operation")
        if raw_ops is not None and not (isinstance(raw_ops, list) and all(isinstance(o, dict) for o in raw_ops)):
            errs.append(f"[[procedure]] {pr.get('id')}: [[procedure.operation]] is not an array of tables")
        for o in _list(raw_ops):
            if isinstance(o, dict):
                e = {"id": o.get("id"), "kind": o.get("kind"), "state": o.get("state")}
                if "required" in o:
                    e["required"] = o.get("required")
                ops.append(e)
        e = {"id": pr.get("id"), "operations": ops}
        if pr.get("basis") is not None:
            e["basis"] = pr.get("basis")
        if not isinstance(pr.get("id"), str):
            errs.append(f"[[procedure]] #{i + 1}: no id")
        out["procedures"].append(e)
    return out
