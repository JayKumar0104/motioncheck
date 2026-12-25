"""Confirm a rebinding of a part alias, or accept a requirement's binding (phase5/SPEC.md 1.5).

  motioncheck project rebind PROJECT.toml ALIAS --to SELECTOR [--input ROLE=FILE ...] --reason TEXT [--confirm]
  motioncheck project rebind PROJECT.toml --accept-binding REQ_OR_PROC/OP [--input ...] --reason TEXT [--confirm]

Without --confirm it prints what would change (old pin, new node, fingerprint comparison, the requirements and
tolerances affected) and writes nothing: exit 0, or 3 if --to does not name exactly one node. With --confirm it
updates the lock only; the project file is never edited:
  * ALIAS --to: the alias's pin is replaced by the new node and the lock's rebinds[] gains
    {"id": "rb<n>", "alias", "from": {"select", "input", "nodes"}, "to": {"selector", "node", "fingerprint"},
     "fingerprint_match", "reason", "confirmed_utc", "input_file", "input_sha256",
     "affected": {"requirements": [...], "tolerances": [...]}}.
    From then on the alias resolves through the rebind selector (identity.active_rebind), as long as its
    [parts] selectors are still the ones the rebind was confirmed against.
  * --accept-binding: re-pins that requirement's (or operation's) binding (SPEC 1.4) and appends
    {"id", "accept_binding": RULE, "before": <old binding sha256>, "after": <new>, "changes", "reason", ...}.
Exit codes: 0 done (or shown), 2 misuse, 3 nothing to rebind (no lock, unknown alias, --to not one node).
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timezone

from .errors import SetupError


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _err(msg, code=3):
    print(f"error: {msg}", file=sys.stderr)
    return code


def _fp_text(n):
    if not n:
        return "no fingerprint"
    c = n.get("centroid_mm") or []
    e = n.get("extents_mm") or []
    return (f"{n.get('solids')} solid(s), volume {float(n.get('volume_mm3') or 0):.4f} mm^3, extents "
            f"({', '.join(f'{x:.3f}' for x in e)}) mm, centroid ({', '.join(f'{x:.3f}' for x in c)}) mm")


def _compare_fp(old_nodes, new):
    """(fingerprint_match, text): same shape and place as a pinned node?"""
    from .identity import same_place, same_shape
    best = None
    for p in old_nodes or []:
        if same_place(p, new):
            return True, f"same shape and place as the pinned '{p.get('path')}'"
        if same_shape(p, new) and best is None:
            d = [round(b - a, 4) for a, b in zip(p.get("centroid_mm") or [], new.get("centroid_mm") or [])]
            best = f"same shape as the pinned '{p.get('path')}', moved by ({', '.join(f'{x:+.4f}' for x in d)}) mm"
    if best:
        return False, best
    if not old_nodes:
        return False, "no pinned node to compare with"
    return False, "a different shape than the pinned node(s): check that it is the same part"


def _setup(a):
    from .project import _load_for_parts, _read_lock
    prj, asm, slot_of = _load_for_parts(a)
    lock = _read_lock(prj.lock_path)
    return prj, asm, slot_of, lock


def _resolve(prj, asm, slot_of, lock):
    from .project import _resolve_parts, _resolve_tolerances
    matches = _resolve_parts(asm, prj, slot_of, lock)
    return matches, _resolve_tolerances(prj, matches)


def _rules(prj, asm, matches):
    """[(rule key, ReqDef, scene, matches)] of every requirement and (when the procedure lane's compiler is
    available) every procedure operation."""
    from .project import _rule_key
    out = [(r.id, r, asm, matches) for r in prj.requirements]
    if getattr(prj, "procedures", None):
        try:
            from .procedure import compiled_operations
            for req, scene, m in compiled_operations(prj, asm, matches):
                out.append((_rule_key(req), req, scene, m))
        except (ImportError, AttributeError) as e:
            print(f"note: procedure operations not considered ({type(e).__name__}: {e})", file=sys.stderr)
    return out


def _affected(prj, asm, matches, tols, alias):
    from .project import _account
    reqs = []
    for rk, req, scene, m in _rules(prj, asm, matches):
        acct = _account(prj, req, scene, m, tols, None)
        d = acct["deps"].get(alias)
        if d is not None and d["required"]:
            reqs.append(rk)
    tids = [t.id for t in prj.tolerances if alias in (t.parts or [])]
    return {"requirements": reqs, "tolerances": tids}


def _next_id(lock):
    used = {e.get("id") for e in lock.get("rebinds") or [] if isinstance(e, dict)}
    n = len(used) + 1
    while f"rb{n}" in used:
        n += 1
    return f"rb{n}"


def _upgraded(lock):
    from .identity import LOCK_SCHEMA
    out = dict(lock)
    out["schema"] = LOCK_SCHEMA
    out.setdefault("bindings", {})
    out.setdefault("rebinds", [])
    return out


def cmd_rebind(a):
    if bool(a.alias) == bool(a.accept_binding):
        return _err("give either ALIAS --to SELECTOR, or --accept-binding RULE (not both)", 2)
    if a.alias and not a.to:
        return _err("ALIAS needs --to SELECTOR (the node the alias should now name)", 2)
    if a.confirm and not (a.reason or "").strip():
        return _err("--confirm needs --reason TEXT (why; it is recorded in the lock)", 2)
    try:
        prj, asm, slot_of, lock = _setup(a)
    except SetupError as e:
        return _err(e.message)
    if lock is None:
        return _err(f"no lock file {prj.lock_path}: pin the project first (`motioncheck project pin {a.project}`); a "
                    "rebind replaces a pin")
    if a.alias:
        return _rebind_alias(a, prj, asm, slot_of, lock)
    return _accept_binding(a, prj, asm, slot_of, lock)


def _rebind_alias(a, prj, asm, slot_of, lock):
    from .identity import match_selector, write_lock
    from .project import _sha
    alias = a.alias
    if alias not in prj.parts:
        return _err(f"{alias!r} is not a part alias in [parts] ({', '.join(prj.parts) or 'none'})")
    pdef = prj.parts[alias]
    slot = slot_of[pdef.input]
    nodes, how = match_selector(asm, slot, a.to)
    file = dict(prj.inputs)[pdef.input]
    where = f"input '{pdef.input}' ({os.path.basename(file)})"
    matches, tols = _resolve(prj, asm, slot_of, lock)
    m = matches[alias]
    pin = (lock.get("parts") or {}).get(alias) or {}
    head = "rebind" if a.confirm else "rebind (dry run: nothing is written; add --confirm to write the lock)"
    print(f"{head}: '{alias}' in {prj.path}")
    print(f"  now:     select {', '.join(repr(s) for s in pdef.select)}: {m.status}, {m.identity} in {where}")
    if pin:
        for n in pin.get("nodes") or []:
            print(f"  pinned:  '{n.get('path')}': {_fp_text(n)}")
    else:
        print("  pinned:  (the alias is not pinned)")
    if len(nodes) != 1:
        print(f"  --to {a.to!r} names {len(nodes)} node(s) in {where}"
              + (": " + ", ".join(repr(n['path']) for n in nodes[:6]) if nodes else
                 (" (it names another input file)" if how == "slot" else "")) + "; a rebind needs exactly one")
        return 3
    new = nodes[0]
    match, fptext = _compare_fp(pin.get("nodes"), new)
    print(f"  new:     '{new['path']}' (matched by {how}): {_fp_text(new)}")
    print(f"  fingerprint: {fptext}")
    rb_id = _next_id(lock)
    sel = list(pdef.select)
    entry = {"id": rb_id, "alias": alias,
             "from": {"select": sel, "input": pdef.input, "nodes": [n.get("path") for n in pin.get("nodes") or []]},
             "to": {"selector": a.to, "node": new["path"],
                    "fingerprint": {k: new.get(k) for k in ("solids", "volume_mm3", "bbox_mm", "extents_mm",
                                                            "centroid_mm")}},
             "fingerprint_match": match, "reason": (a.reason or "").strip() or None,
             "confirmed_utc": None, "input_file": file, "input_sha256": _sha(file)}
    # what the rebind affects, judged with the rebind in place
    trial = _upgraded(lock)
    trial["rebinds"] = list(trial["rebinds"]) + [entry]
    m2, tols2 = _resolve(prj, asm, slot_of, trial)
    entry["affected"] = _affected(prj, asm, m2, tols2, alias)
    print(f"  requirements affected: {', '.join(entry['affected']['requirements']) or 'none'}")
    print(f"  tolerances affected:   {', '.join(entry['affected']['tolerances']) or 'none'}")
    if not match:
        print("  note: the new node does not have the pinned shape and place; confirm only if it is the same part")
    if not a.confirm:
        print(f"  would write: {prj.lock_path} (pin of '{alias}' replaced; rebinds[] gains {rb_id})")
        return 0
    entry["confirmed_utc"] = _now()
    out = _upgraded(lock)
    out["rebinds"] = list(out["rebinds"]) + [entry]
    node = {k: new[k] for k in ("selector", "path", "label", "solids", "volume_mm3", "bbox_mm", "extents_mm",
                                "centroid_mm")}
    out["parts"] = dict(out.get("parts") or {})
    out["parts"][alias] = {"input": pdef.input, "select": sel, "many": bool(pdef.many), "nodes": [node],
                           "rebind": rb_id}
    write_lock(prj.lock_path, out)
    print(f"confirmed {rb_id}: '{alias}' now resolves through {a.to!r}; wrote {prj.lock_path} (the project file is "
          "unchanged)")
    return 0


def _accept_binding(a, prj, asm, slot_of, lock):
    from .identity import write_lock
    from .project import _sha, binding_of, diff_bindings
    rk = a.accept_binding
    matches, tols = _resolve(prj, asm, slot_of, lock)
    found = [(k, req, scene, m) for k, req, scene, m in _rules(prj, asm, matches) if k == rk]
    if not found:
        return _err(f"{rk!r} is not a requirement id or PROCEDURE/OPERATION of {prj.path}")
    _, req, scene, m = found[0]
    new = binding_of(req, scene, m, tols, prj=prj)
    old = (lock.get("bindings") or {}).get(rk) if lock.get("schema") == 2 else None
    changes = diff_bindings(old, new) if old else []
    head = "accept binding" if a.confirm else "accept binding (dry run: nothing is written; add --confirm)"
    print(f"{head}: {rk} in {prj.path}")
    print(f"  pinned:  {old.get('sha256') if old else '(not pinned)'}")
    print(f"  now:     {new['sha256']}")
    for c in changes:
        print("  change:  " + ", ".join(f"{k} {v}" for k, v in c.items()))
    if old and not changes:
        print("  no membership, tolerance or datum change against the pinned binding")
    for role, members in new["roles"].items():
        print(f"  {role}: {len(members)} solid(s)")
    if not a.confirm:
        print(f"  would write: {prj.lock_path} (binding of {rk} re-pinned)")
        return 0
    out = _upgraded(lock)
    out["bindings"] = dict(out["bindings"])
    out["bindings"][rk] = new
    files = [{"role": r, "file": p, "sha256": _sha(p)} for r, p in prj.inputs]
    out["rebinds"] = list(out["rebinds"]) + [{
        "id": _next_id(out), "accept_binding": rk, "before": old.get("sha256") if old else None,
        "after": new["sha256"], "changes": changes, "reason": a.reason.strip(), "confirmed_utc": _now(),
        "input_file": files[0]["file"] if len(files) == 1 else [f["file"] for f in files],
        "input_sha256": files[0]["sha256"] if len(files) == 1 else [f["sha256"] for f in files]}]
    write_lock(prj.lock_path, out)
    print(f"confirmed: binding of {rk} re-pinned in {prj.lock_path}")
    return 0
