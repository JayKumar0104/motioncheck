"""Part identity and re-export matching (phase3/SPEC.md section 2).

Every [parts] alias is resolved inside its own input file with the loader's selector rules
(step_loader.Assembly.resolve: exact occurrence path, then label incl. the importer's sanitized
spelling, then glob; a matched assembly node selects its whole subtree, only the outermost matched
nodes count). A pinned lock file then tells whether the part that the alias names today is the part
it named when the project was pinned.

Public API
----------
fingerprint(leaves) -> dict
    {"solids", "volume_mm3", "bbox_mm", "extents_mm", "centroid_mm"} of a set of solids:
    solid count, total volume (|volume| per solid), tight bounding box [xmin, ymin, zmin, xmax,
    ymax, zmax] (BRepBndLib.AddOptimal, no triangulation, no tolerance enlargement), its extents
    (max - min per axis) and the volume-weighted centroid. Lengths rounded to 1e-4 mm, volume to
    1e-4 mm^3. For a many alias AliasMatch.fingerprint also carries "nodes": one entry per matched
    node ({"selector", "path", "label", **fingerprint}).
same_shape(a, b), same_place(a, b), deltas(pinned, current)
    SPEC 2.2 equality: same shape = equal solid count, |dV| <= 0.1% of the pinned volume + 1e-3
    mm^3, every extent within 0.01 mm; same place = same shape and centroid distance <= 0.01 mm
    (Euclidean). All bounds inclusive.
resolve_parts(asm, part_defs, slot_of, lock, *, project=None) -> {alias: AliasMatch}
    status   matched | missing | ambiguous                         (SPEC 2.1)
    identity unchanged | moved | changed | match_changed | count_changed | not_pinned (SPEC 2.2);
             "unresolved" when the status is missing or ambiguous and the alias is pinned (there
             is no single current match to compare; see lanes/identity/PROPOSALS.md P1).
    AliasMatch.leaves holds the matched solids only when status == "matched"; nodes lists whatever
    matched. Candidates are suggestions; nothing is ever substituted.
make_lock(asm, matches, inputs, *, now=None) -> dict
    inputs: {role: path}, {role: {"file", "sha256"}}, [{"role", "file", "sha256"}] or
    [(role, file, sha256)]; a missing sha256 is computed from the file. Writes a schema-1 lock
    (parts only); `motioncheck project pin` upgrades it to schema 2 (bindings, rebinds).
read_lock(path) -> dict | None      (None when the file does not exist; SetupError if malformed)
write_lock(path, lock)

Phase 5 (phase5/SPEC.md 1.4, 1.5)
---------------------------------
* Lock schema 2 = schema 1 plus "bindings" ({rule: binding}, project.binding_of) and "rebinds"
  (confirmed rebinds and accepted bindings, rebind.py). Schema-1 locks are still read (bindings
  then count as not pinned).
* A confirmed rebind (`active_rebind`) makes the alias resolve through the rebind's selector
  instead of its [parts] selectors, as long as those selectors are still the ones the rebind was
  confirmed against; the match then carries `binding_source = "rebind rb<n>"` and `rebind`.
  Every other match has `binding_source = "selector"`.
* identity "partial": the alias matched, but a selector of its `select` list matched nothing
  (SPEC 1.1). match_changed takes precedence; partial takes precedence over count_changed.
* Candidates carry "slot" and "solid_keys" (the @slot:path keys of the candidate's solids).

Lock file (PROJECT.lock.json), schema 1
---------------------------------------
{
  "schema": 1,
  "pinned_at": "2026-12-08T12:00:00Z",                # UTC
  "inputs": {"enclosure": {"file": "enclosure_revA.step", "sha256": "..."}, ...},
  "parts": {
    "liner": {"input": "enclosure", "select": ["usb-liner"], "many": false,
              "nodes": [{"selector": "usb-liner", "path": "usb-liner", "label": "usb-liner",
                         "solids": 1, "volume_mm3": 1234.5678,
                         "bbox_mm": [x0, y0, z0, x1, y1, z1], "extents_mm": [dx, dy, dz],
                         "centroid_mm": [cx, cy, cz]}]},
    ...}
}
Only aliases whose status is "matched" are pinned (a match_changed alias is pinned as it matches
now: re-pinning accepts the new match). "selector" and "path" are the node's occurrence path,
which is an exact selector inside that input (write it as-is in [parts]; no @slot prefix needed
because aliases are resolved inside their own input).

How a match is compared with its pin (node by node)
---------------------------------------------------
Pinned and current nodes are paired by path, then (unpaired ones) by same shape and same place
(a rename of the node or of an enclosing assembly keeps the identity "unchanged"; the message
says so). A single alias always pairs its one current node with its one pinned node. For a pair
that is not "same place": if another occurrence of the same input (not an ancestor or descendant
of the current node) has the pinned fingerprint (same shape and same place), the node is
match_changed; else moved (same shape) or changed. A pinned node of a many alias left unpaired is
match_changed if its fingerprint is found elsewhere in the input (the selector no longer selects
it), else removed. Alias identity, first that applies: match_changed, count_changed (many alias,
node count differs), changed (incl. a membership change at equal count), moved, unchanged.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import math
import os
import re
import tempfile
from datetime import datetime, timezone

from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps

from .errors import SetupError
from .project_types import AliasMatch, PartDef
from .step_loader import _sanitized, _strip_index, limits

SCHEMA = 1              # what make_lock writes (parts only)
LOCK_SCHEMA = 2         # what `project pin` writes: parts + bindings + rebinds (phase5/SPEC.md 1.4)
READ_SCHEMAS = (1, 2)
VOL_REL = 1e-3          # 0.1 %
VOL_ABS = 1e-3          # mm^3
EXT_TOL = 0.01          # mm, per extent
CEN_TOL = 0.01          # mm, centroid distance
ND = 4                  # decimals kept for lengths (mm) and volume (mm^3)
MAX_FP_CANDIDATES = 10
MAX_NAME_CANDIDATES = 20
MAX_AMBIGUOUS_CANDIDATES = 50


# ---- fingerprints ---------------------------------------------------------------------------

def _leaf_props(leaf, cache):
    """(|volume|, centroid, tight bbox) of one solid, cached per leaf object."""
    key = id(leaf)
    hit = cache.get(key)
    if hit is not None and hit[0] is leaf:
        return hit[1]
    p = GProp_GProps()
    BRepGProp.VolumeProperties_s(leaf.shape, p)
    c = p.CentreOfMass()
    b = Bnd_Box()
    BRepBndLib.AddOptimal_s(leaf.shape, b, False, False)
    props = (abs(p.Mass()), (c.X(), c.Y(), c.Z()), limits(b))
    cache[key] = (leaf, props)
    return props


def _cache_of(asm):
    """Per-assembly property cache (leaves live as long as their assembly)."""
    if asm is None:
        return {}
    c = getattr(asm, "_identity_props", None)
    if c is None:
        c = {}
        try:
            setattr(asm, "_identity_props", c)
        except AttributeError:      # pragma: no cover - slotted assembly
            pass
    return c


def _r(v):
    return round(float(v), ND) + 0.0     # + 0.0 turns -0.0 into 0.0


def fingerprint(leaves, *, _cache=None) -> dict:
    """SPEC 2.2 fingerprint of a set of solids (see module docstring)."""
    cache = {} if _cache is None else _cache
    leaves = list(leaves)
    vol, mx, my, mz = 0.0, 0.0, 0.0, 0.0
    lo, hi = [math.inf] * 3, [-math.inf] * 3
    for lf in leaves:
        v, c, b = _leaf_props(lf, cache)
        vol += v
        mx, my, mz = mx + v * c[0], my + v * c[1], mz + v * c[2]
        for i in range(3):
            lo[i] = min(lo[i], b[i])
            hi[i] = max(hi[i], b[i + 3])
    if not leaves:
        return {"solids": 0, "volume_mm3": 0.0, "bbox_mm": None, "extents_mm": None, "centroid_mm": None}
    if vol > 0:
        cen = (mx / vol, my / vol, mz / vol)
    else:                            # degenerate (zero-volume) solids: use the box centre
        cen = tuple((lo[i] + hi[i]) / 2 for i in range(3))
    return {"solids": len(leaves), "volume_mm3": _r(vol),
            "bbox_mm": [_r(v) for v in lo + hi],
            "extents_mm": [_r(hi[i] - lo[i]) for i in range(3)],
            "centroid_mm": [_r(v) for v in cen]}


MEMBER_FP_KEYS = ("solids", "volume_mm3", "extents_mm", "centroid_mm")


def member_fingerprint(leaf, scene=None) -> dict:
    """Fingerprint of one solid for a binding member (phase5/SPEC.md 1.4): solid count, volume, extents
    and centroid (same rounding as fingerprint()); cached per scene."""
    fp = fingerprint([leaf], _cache=_cache_of(scene))
    return {k: fp[k] for k in MEMBER_FP_KEYS}


def same_shape(a, b) -> bool:
    """SPEC 2.2: equal solid count, volume within 0.1% (of a, the pinned side) + 1e-3 mm^3,
    every bounding-box extent within 0.01 mm."""
    if not a or not b or a.get("solids") != b.get("solids"):
        return False
    if a.get("extents_mm") is None or b.get("extents_mm") is None:
        return a.get("extents_mm") is None and b.get("extents_mm") is None
    va, vb = float(a["volume_mm3"]), float(b["volume_mm3"])
    if abs(va - vb) > VOL_REL * abs(va) + VOL_ABS:
        return False
    return all(abs(x - y) <= EXT_TOL for x, y in zip(a["extents_mm"], b["extents_mm"]))


def same_place(a, b) -> bool:
    """Same shape and centroids within 0.01 mm (Euclidean distance)."""
    if not same_shape(a, b):
        return False
    if a.get("centroid_mm") is None or b.get("centroid_mm") is None:
        return a.get("centroid_mm") is None and b.get("centroid_mm") is None
    return _dist(a["centroid_mm"], b["centroid_mm"]) <= CEN_TOL


def _dist(p, q):
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(p, q)))


def deltas(pinned, current) -> dict:
    """Current minus pinned: centroid, extents, volume, solid count."""
    out = {"solids_before": pinned.get("solids"), "solids_after": current.get("solids")}
    if pinned.get("centroid_mm") and current.get("centroid_mm"):
        d = [_r(c - p) for p, c in zip(pinned["centroid_mm"], current["centroid_mm"])]
        out["centroid_delta_mm"] = d
        out["distance_mm"] = _r(math.sqrt(sum(x * x for x in d)))
    if pinned.get("extents_mm") and current.get("extents_mm"):
        out["extents_delta_mm"] = [_r(c - p) for p, c in zip(pinned["extents_mm"], current["extents_mm"])]
    vp, vc = float(pinned.get("volume_mm3") or 0.0), float(current.get("volume_mm3") or 0.0)
    out["volume_before_mm3"], out["volume_after_mm3"] = _r(vp), _r(vc)
    out["volume_delta_mm3"] = _r(vc - vp)
    out["volume_delta_pct"] = round(100.0 * (vc - vp) / vp, 3) if vp else None
    return out


# ---- selector matching (mirrors step_loader.Assembly.resolve, scoped to one slot) -----------

class _Scene:
    """Node index of one assembly plus lazily computed node fingerprints."""

    def __init__(self, asm):
        self.asm = asm
        self.idx = asm.nodes()
        self.cache = _cache_of(asm)
        self._fp = {}
        self.files = {sl: f for sl, f, _ in getattr(asm, "files", [])}

    def keys(self, slot):
        return [k for k in self.idx if k[0] == slot]

    def fp(self, key):
        f = self._fp.get(key)
        if f is None:
            f = self._fp[key] = fingerprint(self.idx[key], _cache=self.cache)
        return f

    def label(self, key):
        for lf in self.idx[key]:
            if lf.node_path == key[1]:
                return lf.label
        return _strip_index(key[1].rsplit("/", 1)[-1])

    def bbox(self, key):
        return self.fp(key)["bbox_mm"]

    def file(self, slot):
        f = self.files.get(slot)
        return os.path.basename(f) if f else f"input {slot}"

    def match(self, slot, pat):
        """Outermost nodes of `slot` matched by `pat` and how (path | label | glob), exactly as
        Assembly.resolve() would select them with an @slot: prefix."""
        keys = self.keys(slot)
        hit = [k for k in keys if k[1] == pat]
        how = "path"
        if not hit:
            labs = {pat, _sanitized(pat)}
            hit = [k for k in keys if _strip_index(k[1].rsplit("/", 1)[-1]) in labs]
            how = "label"
        if not hit and any(ch in pat for ch in "*?["):
            import fnmatch
            hit = [k for k in keys if fnmatch.fnmatchcase(k[1], pat)
                   or fnmatch.fnmatchcase(_strip_index(k[1].rsplit("/", 1)[-1]), pat)]
            how = "glob"
        top = _outermost(hit)
        if top:
            # Guard: the loader's own resolver must select exactly the same solids.
            mine = {id(lf) for k in top for lf in self.idx[k]}
            theirs = {id(lf) for lf in self.asm.resolve(f"@{slot}:{pat}")}
            if mine != theirs:        # pragma: no cover - only if the loader's rules change
                raise RuntimeError(f"identity: selector {pat!r} in input {slot} selects different solids "
                                   "than step_loader.resolve(); the two must be kept in step")
        return top, how


def _outermost(keys):
    keys = sorted(set(keys), key=lambda k: (k[0], k[1].count("/"), k[1]))
    return [k for k in keys if not any(o[0] == k[0] and k[1].startswith(o[1] + "/") for o in keys if o != k)]


def _related(a, b):
    return a == b or a.startswith(b + "/") or b.startswith(a + "/")


# ---- name similarity for missing-part candidates ---------------------------------------------

_VERSION = re.compile(r"_v\d+$")


def _norm(s):
    s = re.sub(r"[\s._()\-/:<>#]+", "_", s.lower()).strip("_")
    return s


def _terms(name):
    n = _norm(name)
    out = {n}
    stripped = _VERSION.sub("", n)
    if stripped:
        out.add(stripped)
    return {t for t in out if len(t) >= 2}


def _selector_terms(pat):
    """Text of a selector for name similarity: its last path segment without an occurrence
    index; for a glob, its longest literal run."""
    last = _strip_index(pat.rsplit("/", 1)[-1])
    if any(ch in last for ch in "*?["):
        runs = [r for r in re.split(r"\[[^\]]*\]|[*?]", last) if r]
        last = max(runs, key=lambda r: len(_norm(r)), default="")
    return _terms(last)


def _similar(sel_terms, name):
    for t in sel_terms:
        for n in _terms(name):
            if len(n) >= 3 and len(t) >= 3 and (t in n or n in t):
                return True
    return False


# ---- resolution -----------------------------------------------------------------------------

def _node_rec(scene, key):
    return {"slot": key[0], "node_path": key[1], "selector": key[1], "path": key[1],
            "label": scene.label(key), "solids": len(scene.idx[key])}


def _fp_node(scene, key):
    return {"selector": key[1], "path": key[1], "label": scene.label(key), **scene.fp(key)}


def _fmt_vec(v):
    return "(" + ", ".join(f"{x:+.3f}" for x in v) + ")"


def _pin_cmd(project):
    return f"`motioncheck project pin {project or 'PROJECT.toml'}`"


def _collapse(scene, keys, prefer_label=None):
    """Keep one node per identical solid set (an assembly node with a single child has the
    child's fingerprint): the one labelled like the pin, else the outermost."""
    groups = {}
    for k in keys:
        groups.setdefault(frozenset(id(lf) for lf in scene.idx[k]), []).append(k)
    out = []
    for g in groups.values():
        g.sort(key=lambda k: (k[1].count("/"), k[1]))
        pick = next((k for k in g if prefer_label and scene.label(k) == prefer_label), g[0])
        out.append(pick)
    order = {k: i for i, k in enumerate(keys)}
    return sorted(out, key=order.get)


def _pin_lookalikes(scene, slot, pnode, exclude=()):
    """Nodes of `slot` whose fingerprint equals the pinned node's (same shape), same place
    first, then by centroid distance. `exclude`: current node paths whose relatives are skipped."""
    hits = []
    for k in scene.keys(slot):
        if any(_related(k[1], e) for e in exclude):
            continue
        f = scene.fp(k)
        if same_shape(pnode, f):
            hits.append((0 if same_place(pnode, f) else 1, _dist(pnode["centroid_mm"], f["centroid_mm"]), k))
    hits.sort(key=lambda h: (h[0], h[1], h[2][1].count("/"), h[2][1]))
    keys = _collapse(scene, [h[2] for h in hits], prefer_label=pnode.get("label"))
    rank = {h[2]: (h[0], h[1]) for h in hits}
    return [(k, rank[k][0] == 0, rank[k][1]) for k in keys]


MAX_CAND_SOLID_KEYS = 200


def _cand(scene, key, reason, **extra):
    return {"selector": key[1], "path": key[1], "label": scene.label(key), "solids": len(scene.idx[key]),
            "reason": reason, "bbox_mm": scene.bbox(key), "slot": key[0],
            "solid_keys": [f"@{lf.slot}:{lf.path}" for lf in scene.idx[key][:MAX_CAND_SOLID_KEYS]], **extra}


def active_rebind(lock, alias, pdef):
    """The confirmed rebind (phase5/SPEC.md 1.5) through which `alias` resolves now, or None.
    Only the latest rebind of the alias counts, and only while the alias's [parts] selectors (and
    input) are still those the rebind was confirmed against: editing the selector in the project file
    is a definition change, after which the selector is used again."""
    for e in reversed((lock or {}).get("rebinds") or []):
        if not isinstance(e, dict) or e.get("alias") != alias or not isinstance(e.get("to"), dict):
            continue
        frm = e.get("from") if isinstance(e.get("from"), dict) else {}
        sel = [pdef.select] if isinstance(pdef.select, str) else list(pdef.select)
        if list(frm.get("select") or []) != sel or frm.get("input", pdef.input) != pdef.input:
            return None
        if not e["to"].get("selector"):
            return None
        return e
    return None


def resolve_parts(asm, part_defs: dict, slot_of: dict, lock: dict | None, *, project: str | None = None) -> dict:
    """SPEC 2.1 + 2.2. part_defs: {alias: PartDef}; slot_of: {role: slot}; lock: read_lock()
    output or None. `project` (optional) is the project file name used in next_step texts."""
    scene = _Scene(asm)
    pinned_parts = (lock or {}).get("parts") or {}
    pinned_inputs = (lock or {}).get("inputs") or {}
    out = {}
    for alias, pdef in part_defs.items():
        if pdef.input not in slot_of:
            raise SetupError(f"part {alias!r}: input {pdef.input!r} is not declared in [inputs]",
                             code="unknown_input")
        rb = active_rebind(lock, alias, pdef)
        eff = pdef if rb is None else PartDef(alias=alias, input=pdef.input, select=[rb["to"]["selector"]],
                                               many=pdef.many)
        am = _resolve_one(scene, alias, eff, slot_of[pdef.input], pinned_parts.get(alias),
                          pinned_inputs, lock, project)
        am.binding_source = "selector"
        am.rebind = None
        if rb is not None:
            am.select = [pdef.select] if isinstance(pdef.select, str) else list(pdef.select)
            am.binding_source = f"rebind {rb.get('id')}"
            am.rebind = {"id": rb.get("id"), "selector": rb["to"]["selector"], "reason": rb.get("reason"),
                         "confirmed_utc": rb.get("confirmed_utc"),
                         "from_nodes": list(((rb.get("from") or {}).get("nodes")) or []),
                         "to_node": (rb.get("to") or {}).get("node")}
            lead = (f"'{alias}' resolves through confirmed rebind {rb.get('id')} (selector "
                    f"{rb['to']['selector']!r}, instead of {', '.join(repr(s) for s in am.select)}).")
            am.message = lead + (" " + am.message if am.message else "")
        out[alias] = am
    return out


def _resolve_one(scene, alias, pdef, slot, pin, pinned_inputs, lock, project):
    select = [pdef.select] if isinstance(pdef.select, str) else list(pdef.select)
    fname = scene.file(slot)
    where = f"input '{pdef.input}' ({fname})"
    per_sel, keys, notes = [], [], []
    for sel in select:
        pat = sel
        m = re.match(r"^@(\d+):(.*)$", sel)
        if m:
            if int(m.group(1)) != slot:
                per_sel.append((sel, [], "slot"))
                notes.append(f"selector {sel!r} names input file {m.group(1)}, but '{alias}' is resolved "
                             f"inside {where} only (input {slot}); drop the @{m.group(1)}: prefix")
                continue
            pat = m.group(2)
        top, how = scene.match(slot, pat)
        per_sel.append((sel, top, how))
        keys.extend(top)
    keys = _outermost(keys)
    # keep first-appearance order (selector order, then the loader's depth/path order)
    first = {}
    for _, top, _ in per_sel:
        for k in top:
            first.setdefault(k, len(first))
    keys.sort(key=lambda k: first.get(k, 1 << 30))

    am = AliasMatch(alias=alias, input=pdef.input, select=select, many=bool(pdef.many),
                    status="matched", identity="not_pinned",
                    nodes=[_node_rec(scene, k) for k in keys])
    if pin is not None:
        am.pinned = {**pin, "pinned_at": (lock or {}).get("pinned_at"),
                     "input_file": (pinned_inputs.get(pin.get("input")) or {}).get("file"),
                     "input_sha256": (pinned_inputs.get(pin.get("input")) or {}).get("sha256")}

    if not keys:
        am.status = "missing"
        am.identity = "unresolved" if pin is not None else "not_pinned"
        _missing(scene, am, slot, select, pin, where, notes, project)
        return am
    if not am.many and len(keys) > 1:
        am.status = "ambiguous"
        am.identity = "unresolved" if pin is not None else "not_pinned"
        _ambiguous(scene, am, slot, keys, per_sel, pin, where, project)
        return am

    seen, leaves = set(), []
    for k in keys:
        for lf in scene.idx[k]:
            if id(lf) not in seen:
                seen.add(id(lf))
                leaves.append(lf)
    am.leaves = leaves
    fp = dict(fingerprint(leaves, _cache=scene.cache))
    if am.many:
        fp["nodes"] = [_fp_node(scene, k) for k in keys]
    am.fingerprint = fp
    empty = [s for s, top, _ in per_sel if not top]
    if empty:
        notes.append("selector " + ", ".join(repr(s) for s in empty) + " matched nothing")

    if pin is None:
        am.identity = "not_pinned"
        am.message = "; ".join(notes) or None
        am.next_step = (f"record the parts this project names with {_pin_cmd(project)}, so that later "
                        "re-exports are checked against them (renamed, moved, changed or re-ordered parts)")
    else:
        hows = {}
        for sel, top, how in per_sel:
            for k in top:
                hows.setdefault(k[1], (sel, how))
        _identity(scene, am, slot, keys, pin, where, notes, project, hows)
    if empty and am.identity != "match_changed":
        _partial(scene, am, slot, keys, empty, where, project)
    return am


def _partial(scene, am, slot, keys, empty, where, project):
    """phase5/SPEC.md 1.1: the alias matched, but a selector of its list matched nothing. Its matched
    solids are real, but its membership is not what the project file states: requirements using it are
    evaluated on what it matched and cannot PASS until this is resolved."""
    before = am.identity
    am.identity = "partial"
    sel_terms = set()
    for s in empty:
        sel_terms |= _selector_terms(re.sub(r"^@\d+:", "", s))
    names = [k for k in scene.keys(slot) if not any(_related(k[1], c[1]) for c in keys)
             and (_similar(sel_terms, scene.label(k)) or _similar(sel_terms, k[1].rsplit("/", 1)[-1]))]
    names = _collapse(scene, names)
    best = max(sel_terms, key=len, default="")
    names.sort(key=lambda k: (-difflib.SequenceMatcher(None, best, _norm(scene.label(k))).ratio(), k[1]))
    have = {c["path"] for c in am.candidates}
    for k in names[:MAX_NAME_CANDIDATES]:
        if k[1] not in have:
            am.candidates.append(_cand(scene, k, f"similar name to {', '.join(repr(s) for s in empty)}",
                                       pinned_match=False))
    sel_txt = ", ".join(repr(s) for s in empty)
    msg = (f"'{am.alias}': selector {sel_txt} of its list matched nothing in {where}; the alias matched "
           f"{len(keys)} node(s) through its other selector(s). Requirements using it are evaluated on what it "
           "matched, but cannot PASS until every selector matches (partially matched).")
    if before not in ("not_pinned", "unchanged") and am.message:
        msg += f" Against the pin ({before}): {am.message}"
    am.message = msg
    am.next_step = (f"Fix the selector {sel_txt} in [parts] {am.alias} (or the name in CAD), or remove it from the "
                    f"list if the part was removed on purpose; then re-pin with {_pin_cmd(project)}."
                    + (" Candidates with similar names are listed." if names else ""))


def _missing(scene, am, slot, select, pin, where, notes, project):
    best = {}            # node -> (not same place, centroid distance, pinned node): its closest pin
    if pin is not None:
        for pnode in pin.get("nodes") or []:
            for k, place, d in _pin_lookalikes(scene, slot, pnode):
                rank = (not place, d)
                if k not in best or rank < best[k][:2]:
                    best[k] = (not place, d, pnode)
    cands, seen = [], {}
    for k, (moved, d, pnode) in sorted(best.items(), key=lambda kv: (kv[1][0], kv[1][1], kv[0][1])):
        if len(cands) >= MAX_FP_CANDIDATES:
            break
        if not moved:
            reason = f"same shape and place as the pinned '{pnode['path']}'"
        else:
            delta = [c - p for p, c in zip(pnode["centroid_mm"], scene.fp(k)["centroid_mm"])]
            reason = f"same shape as the pinned '{pnode['path']}', moved by {_fmt_vec(delta)} mm"
        seen[k] = len(cands)
        cands.append(_cand(scene, k, reason, pinned_match=not moved))
    n_fp = len(cands)
    sel_terms = set()
    for s in select:
        sel_terms |= _selector_terms(re.sub(r"^@\d+:", "", s))
    names = [k for k in scene.keys(slot)
             if _similar(sel_terms, scene.label(k)) or _similar(sel_terms, k[1].rsplit("/", 1)[-1])]
    names = _collapse(scene, names)
    best = max(sel_terms, key=len, default="")
    names.sort(key=lambda k: (-difflib.SequenceMatcher(None, best, _norm(scene.label(k))).ratio(), k[1]))
    for k in names:
        if k in seen:
            cands[seen[k]]["reason"] += "; similar name"
            continue
        if len(cands) - n_fp >= MAX_NAME_CANDIDATES:
            break
        seen[k] = len(cands)
        cands.append(_cand(scene, k, "similar name", pinned_match=False))
    am.candidates = cands

    sel_txt = ", ".join(repr(s) for s in select)
    lead = f"'{am.alias}': {sel_txt} matches nothing in {where}"
    exact = [c for c in cands if c.get("pinned_match")]
    if notes:
        lead += " (" + "; ".join(notes) + ")"
    if exact:
        names_txt = ", ".join(f"'{c['path']}'" for c in exact[:6])
        what = "The part pinned for this alias is" if len(exact) == 1 else "The parts pinned for this alias are"
        has = "has" if len(exact) == 1 else "have"
        msg = (f"{lead}. {what} still in the file under another name: "
               f"{names_txt} {has} the same shape and place as the pin. It was probably renamed in CAD "
               "(or an enclosing assembly was) before this export.")
        if am.many and len(exact) > 1:
            sel = "[" + ", ".join(f"\"{c['selector']}\"" for c in exact) + "]"
        else:
            sel = f"\"{exact[0]['selector']}\""
        one = len(exact) == 1
        nxt = (f"If {names_txt} {'is the same part' if one else 'are the same parts'}, either rename "
               f"{'it' if one else 'them'} back in CAD and export again, or change [parts] {am.alias} to "
               f"select = {sel}. The checker does not substitute {'it' if one else 'them'} on its own; "
               "requirements using this alias are not evaluated until then.")
    elif cands and n_fp:
        msg = (f"{lead}. No occurrence has the pinned shape at the pinned place; {n_fp} occurrence(s) have the "
               "pinned shape elsewhere (listed first in candidates), the rest have similar names.")
        nxt = ("Find the part in `motioncheck project parts` (candidates list selectors and boxes), then "
               "fix the selector in [parts] or the name in CAD. If the part was deliberately removed, "
               f"remove the alias and the requirements using it, then re-pin with {_pin_cmd(project)}.")
    elif cands:
        msg = f"{lead}. Occurrences with similar names: " + ", ".join(f"'{c['path']}'" for c in cands[:5]) + "."
        nxt = ("If one of them is the part, copy its selector into [parts] (or rename it in CAD); "
               "the checker does not pick one on its own.")
        if pin is not None:
            msg += " None of them has the pinned shape."
    else:
        msg = f"{lead}, and no occurrence has the pinned shape or a similar name." if pin is not None else \
            f"{lead}, and no occurrence has a similar name."
        nxt = (f"List the parts with `motioncheck project parts {project or 'PROJECT.toml'}` and copy a selector "
               "into [parts]. If the part is not in this export, export it (as a solid) and run again.")
    am.message, am.next_step = msg, nxt


def _ambiguous(scene, am, slot, keys, per_sel, pin, where, project):
    pnode = (pin.get("nodes") or [None])[0] if pin and len(pin.get("nodes") or []) == 1 else None
    hows = {}
    for sel, top, how in per_sel:
        for k in top:
            hows.setdefault(k, f"matches {sel!r} by {how}")
    cands = []
    for k in keys:
        is_pin = bool(pnode) and same_place(pnode, scene.fp(k))
        reason = hows.get(k, "matched")
        if is_pin:
            reason += "; same shape and place as pinned"
        cands.append(_cand(scene, k, reason, pinned_match=is_pin))
    cands.sort(key=lambda c: not c["pinned_match"])      # stable: the pinned one first
    am.candidates = cands[:MAX_AMBIGUOUS_CANDIDATES]
    listed = ", ".join(f"'{c['path']}'" for c in cands[:6]) + (", ..." if len(cands) > 6 else "")
    msg = (f"'{am.alias}': {', '.join(repr(s) for s in am.select)} matches {len(keys)} occurrences in {where}: "
           f"{listed}. A part alias must name exactly one.")
    pins = [c for c in cands if c["pinned_match"]]
    if pins:
        msg += f" '{pins[0]['path']}' has the pinned shape and place."
    if pnode is not None and any("by label" in h or "by glob" in h for h in hows.values()):
        msg += " When pinned it matched one; a part with the same name was probably added (or copied) in CAD since."
    elif any("by label" in h for h in hows.values()):
        msg += " Several parts share this name (CAD default names such as 'Part 1' often do)."
    example = pins[0]["selector"] if pins else cands[0]["selector"]
    am.message = msg
    am.next_step = (f"Give the parts distinct names in CAD, or set [parts] {am.alias} to the exact selector of the "
                    f"one you mean (e.g. select = \"{example}\"; indices like [2] follow the export order and can "
                    "change on the next export). If the alias should cover all of them, set many = true and "
                    f"re-pin with {_pin_cmd(project)}. The checker does not choose one on its own.")


def _identity(scene, am, slot, keys, pin, where, notes, project, hows):
    pnodes = list(pin.get("nodes") or [])
    cur_fp = {k: scene.fp(k) for k in keys}
    pairs, un_p, un_c = [], list(range(len(pnodes))), list(keys)
    # 1. by path
    for i in list(un_p):
        k = next((c for c in un_c if c[1] == pnodes[i].get("path")), None)
        if k is not None:
            pairs.append((i, k))
            un_p.remove(i)
            un_c.remove(k)
    # 2. by same shape and place (renamed node or enclosing assembly)
    for i in list(un_p):
        k = next((c for c in un_c if same_place(pnodes[i], cur_fp[c])), None)
        if k is not None:
            pairs.append((i, k))
            un_p.remove(i)
            un_c.remove(k)
    # 3. a single alias always pairs its one node with its one pin
    if not am.many and len(un_p) == 1 and len(un_c) == 1:
        pairs.append((un_p.pop(), un_c.pop()))

    current_paths = [k[1] for k in keys]
    node_rows, cands, renamed = [], [], []
    for i, k in sorted(pairs, key=lambda p: p[0]):
        pn, f = pnodes[i], cur_fp[k]
        row = {"path": k[1], "pinned_path": pn.get("path")}
        if same_place(pn, f):
            row["identity"] = "unchanged"
            if pn.get("path") != k[1]:
                renamed.append((pn.get("path"), k[1]))
        else:
            others = [(o, place) for o, place, _ in _pin_lookalikes(scene, slot, pn, exclude=[k[1]]) if place]
            row.update(deltas(pn, f))
            if others:
                row["identity"] = "match_changed"
                row["pinned_now_at"] = [o[1] for o, _ in others]
                for o, _ in others:
                    cands.append(_cand(scene, o, f"same shape and place as the pinned '{pn.get('path')}'",
                                       pinned_match=True))
            else:
                row["identity"] = "moved" if same_shape(pn, f) else "changed"
        node_rows.append(row)
    removed = []
    for i in un_p:
        pn = pnodes[i]
        others = [o for o, place, _ in _pin_lookalikes(scene, slot, pn, exclude=current_paths) if place]
        row = {"path": None, "pinned_path": pn.get("path")}
        if others:
            row["identity"] = "match_changed"
            row["pinned_now_at"] = [o[1] for o in others]
            for o in others:
                cands.append(_cand(scene, o, f"same shape and place as the pinned '{pn.get('path')}' "
                                   "(no longer selected)", pinned_match=True))
        else:
            row["identity"] = "removed"
            removed.append(pn.get("path"))
        node_rows.append(row)
    added = [k[1] for k in un_c]
    for p in added:
        node_rows.append({"path": p, "pinned_path": None, "identity": "added"})

    ids = {r["identity"] for r in node_rows}
    if "match_changed" in ids:
        ident = "match_changed"
    elif am.many and len(keys) != len(pnodes):
        ident = "count_changed"
    elif "changed" in ids or removed or added:
        ident = "changed"
    elif "moved" in ids:
        ident = "moved"
    else:
        ident = "unchanged"
    am.identity = ident
    am.candidates = _dedupe(cands)

    if ident == "unchanged":
        am.changes = None
    elif not am.many and len(node_rows) == 1:
        r = dict(node_rows[0])
        r.pop("identity", None)
        am.changes = r
    else:
        am.changes = {"count_before": len(pnodes), "count_after": len(keys), "added": added,
                      "removed": removed, "nodes": node_rows}
    _identity_text(am, ident, node_rows, renamed, removed, added, len(pnodes), len(keys), where, notes, project, hows)


def _dedupe(cands):
    out, seen = [], set()
    for c in cands:
        if c["path"] not in seen:
            seen.add(c["path"])
            out.append(c)
    return out


def _describe_change(r):
    bits = []
    if r.get("solids_before") != r.get("solids_after"):
        bits.append(f"solids {r.get('solids_before')} -> {r.get('solids_after')}")
    if r.get("volume_delta_mm3") is not None and r.get("volume_delta_pct") is not None:
        bits.append(f"volume {r['volume_before_mm3']:.3f} -> {r['volume_after_mm3']:.3f} mm^3 "
                    f"({r['volume_delta_pct']:+.2f}%)")
    if r.get("extents_delta_mm") and any(abs(x) > EXT_TOL for x in r["extents_delta_mm"]):
        bits.append(f"extents changed by {_fmt_vec(r['extents_delta_mm'])} mm")
    if r.get("centroid_delta_mm") and r.get("distance_mm", 0) > CEN_TOL:
        bits.append(f"centroid moved by {_fmt_vec(r['centroid_delta_mm'])} mm")
    return ", ".join(bits) or "small changes beyond the 0.01 mm / 0.1% limits"


def _identity_text(am, ident, rows, renamed, removed, added, n_pin, n_cur, where, notes, project, hows):
    a = f"'{am.alias}'"
    pin = _pin_cmd(project)
    extra = ("; " + "; ".join(notes)) if notes else ""
    ren = ""
    if renamed:
        ren = " Renamed since the pin (same shape and place, so the same part): " + ", ".join(
            f"'{p}' -> '{c}'" for p, c in renamed) + "."
    if ident == "unchanged":
        am.message = (ren.strip() + extra) or None
        am.next_step = (f"Nothing to fix. To record the new names, re-pin with {pin}." if renamed else None)
        return
    if ident == "match_changed":
        mc = [r for r in rows if r["identity"] == "match_changed"]
        parts = []
        for r in mc:
            now = ", ".join(f"'{p}'" for p in r["pinned_now_at"])
            if r["path"] and r["path"] == r["pinned_path"]:
                parts.append(f"'{r['path']}' now names a different occurrence than when pinned; the pinned one "
                             f"(same shape and place) is now {now}")
            elif r["path"]:
                sel, how = hows.get(r["path"], (None, None))
                by = f" ({sel!r} matches it by {how})" if sel else ""
                still = ("which is still in the file (same shape and place)" if r["pinned_now_at"] == [r["pinned_path"]]
                         else f"which is still in the file as {now} (same shape and place)")
                parts.append(f"the selector now matches '{r['path']}'{by} instead of the pinned '{r['pinned_path']}', "
                             + still)
                if how == "path":
                    parts[-1] += (". A part whose path equals the selector was probably added: an exact path "
                                  "wins over a label")
            else:
                parts.append(f"the pinned '{r['pinned_path']}' is still in the file as {now}, but the selector "
                             "no longer selects it")
        all_in = am.many and all(set(r["pinned_now_at"]) <= {k["path"] for k in am.nodes} for r in mc)
        am.message = (f"{a} in {where}: " + "; ".join(parts) + ". The export order or the names probably changed. "
                      "Requirements using this alias are not evaluated." + extra
                      + (" (The alias still selects the same set of occurrences, but their names were exchanged, "
                         "so per-item results would be attributed to the wrong occurrence.)" if all_in else ""))
        first = mc[0]["pinned_now_at"][0]
        am.next_step = (f"Give the parts distinct names in CAD so the selector no longer depends on the export "
                        f"order, or change the selector in [parts] {am.alias} (the pinned part is now '{first}'). "
                        f"If the new match is the part you mean, accept it with {pin}.")
        return
    if ident == "count_changed":
        bits = []
        if removed:
            bits.append("no longer selected: " + ", ".join(f"'{p}'" for p in removed))
        if added:
            bits.append("newly selected: " + ", ".join(f"'{p}'" for p in added))
        chg = [r for r in rows if r["identity"] in ("moved", "changed")]
        if chg:
            bits.append(f"{len(chg)} other node(s) moved or changed")
        am.message = (f"{a} selected {n_pin} node(s) when pinned and selects {n_cur} now in {where}"
                      + (" (" + "; ".join(bits) + ")" if bits else "") + ". Requirements using it are evaluated, "
                      "but cannot PASS until this is confirmed (at least INCONCLUSIVE; a FAIL stays FAIL)." + extra)
        am.next_step = ("If parts were added or removed on purpose, re-pin with " + pin + ". If a part was renamed "
                        "so that the selector no longer covers it (or now covers an extra one), rename it in CAD "
                        "or adjust the selector list in [parts].")
        return
    if not am.many:
        r = am.changes or {}
        if ident == "moved":
            am.message = (f"{a} in {where} has the pinned shape but moved by {_fmt_vec(r['centroid_delta_mm'])} mm "
                          f"({r['distance_mm']:.3f} mm). Requirements are evaluated at the new position." + ren + extra)
            am.next_step = (f"Nothing to fix if the move is intended; accept it as the new reference with {pin}. If "
                            "not, move the part back in CAD.")
        else:
            am.message = (f"{a} in {where} changed shape since the pin: {_describe_change(r)}. Requirements are "
                          "evaluated on the new shape." + ren + extra)
            if r.get("path") != r.get("pinned_path"):
                am.message += f" The selector now matches '{r.get('path')}' (pinned: '{r.get('pinned_path')}')."
            am.next_step = (f"Nothing to fix if this revision changes the part on purpose; accept it with {pin}. If "
                            f"not, check with `motioncheck project parts` that the selector still names the right "
                            "part.")
        return
    moved = [r for r in rows if r["identity"] == "moved"]
    chg = [r for r in rows if r["identity"] == "changed"]
    bits = [f"'{r['path']}' moved by {_fmt_vec(r['centroid_delta_mm'])} mm" for r in moved[:4]]
    bits += [f"'{r['path']}' changed ({_describe_change(r)})" for r in chg[:4]]
    if removed:
        bits.append("no longer selected: " + ", ".join(f"'{p}'" for p in removed))
    if added:
        bits.append("newly selected: " + ", ".join(f"'{p}'" for p in added))
    am.message = f"{a} in {where}: " + "; ".join(bits) + ". Requirements are evaluated on the current parts." + ren + extra
    am.next_step = (f"Nothing to fix if this is intended; accept it with {pin}. If not, check the selector "
                    "with `motioncheck project parts`.")


# ---- lock file ------------------------------------------------------------------------------

def _sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def _norm_inputs(inputs):
    """Accepts {role: path}, {role: {"file", "sha256"?}}, [{"role", "file", "sha256"?}] or
    [(role, file[, sha256])]."""
    if isinstance(inputs, dict):
        items = inputs.items()
    else:
        items = []
        for d in inputs:
            if isinstance(d, (tuple, list)):
                items.append((d[0], {"file": os.fspath(d[1]), "sha256": d[2] if len(d) > 2 else None}))
            else:
                items.append((d["role"], d))
    out = {}
    for role, v in items:
        if isinstance(v, (str, os.PathLike)):
            v = {"file": os.fspath(v)}
        f = v.get("file")
        sha = v.get("sha256") or (_sha(v.get("path") or f) if (v.get("path") or f) else None)
        out[role] = {"file": f, "sha256": sha}
    return out


def make_lock(asm, matches: dict, inputs, *, now: datetime | None = None) -> dict:
    """Lock for every matched alias (module docstring). `inputs` gives each role's file and,
    optionally, its sha256 (computed from the file when absent)."""
    scene = _Scene(asm)
    parts = {}
    for alias, m in matches.items():
        if m.status != "matched":
            continue
        nodes = []
        for n in m.nodes:
            key = (n["slot"], n["node_path"])
            nodes.append(_fp_node(scene, key))
        parts[alias] = {"input": m.input, "select": list(m.select), "many": bool(m.many), "nodes": nodes}
    t = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    return {"schema": SCHEMA, "pinned_at": t.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "inputs": _norm_inputs(inputs), "parts": parts}


def match_selector(asm, slot, selector):
    """The outermost nodes `selector` names inside input `slot`, exactly as resolve_parts would select
    them, as pin-style node records ({"selector", "path", "label", fingerprint...} plus "slot" and
    "solid_keys"), and how they matched (path | label | glob | slot)."""
    scene = _Scene(asm)
    pat = selector
    m = re.match(r"^@(\d+):(.*)$", selector)
    if m:
        if int(m.group(1)) != slot:
            return [], "slot"
        pat = m.group(2)
    top, how = scene.match(slot, pat)
    out = []
    for k in top:
        out.append({**_fp_node(scene, k), "slot": k[0],
                    "solid_keys": [f"@{lf.slot}:{lf.path}" for lf in scene.idx[k][:MAX_CAND_SOLID_KEYS]]})
    return out, how


_NODE_KEYS = ("path", "solids", "volume_mm3", "extents_mm", "centroid_mm")


def read_lock(path) -> dict | None:
    """The lock at `path`, or None if there is none. A lock that cannot be used raises
    SetupError (code lock_invalid) rather than being silently ignored."""
    if not os.path.exists(path):
        return None

    def bad(why):
        return SetupError(f"lock file {path} cannot be used: {why}", code="lock_invalid",
                          next_step="delete it and pin again with `motioncheck project pin PROJECT.toml` "
                                    "(on the revision you trust)")
    try:
        with open(path, encoding="utf-8") as fh:
            lock = json.load(fh)
    except (OSError, ValueError) as e:
        raise bad(str(e))
    if not isinstance(lock, dict):
        raise bad("not a JSON object")
    if lock.get("schema") not in READ_SCHEMAS:
        raise bad(f"schema {lock.get('schema')!r}, expected one of {', '.join(map(str, READ_SCHEMAS))}")
    if not isinstance(lock.get("parts"), dict) or not isinstance(lock.get("inputs", {}), dict):
        raise bad("'parts' and 'inputs' must be objects")
    if lock["schema"] == LOCK_SCHEMA:
        if not isinstance(lock.get("bindings"), dict) or not isinstance(lock.get("rebinds"), list):
            raise bad("a schema-2 lock needs 'bindings' (an object) and 'rebinds' (a list)")
        for rid, b in lock["bindings"].items():
            if not isinstance(b, dict) or not isinstance(b.get("roles"), dict):
                raise bad(f"binding {rid!r} has no 'roles'")
        for e in lock["rebinds"]:
            if not isinstance(e, dict) or not e.get("id"):
                raise bad("every rebinds[] entry needs an id")
    for alias, e in lock["parts"].items():
        if not isinstance(e, dict) or not isinstance(e.get("nodes"), list) or not e["nodes"]:
            raise bad(f"part {alias!r} has no nodes")
        for n in e["nodes"]:
            miss = [k for k in _NODE_KEYS if not isinstance(n, dict) or k not in n]
            if miss:
                raise bad(f"part {alias!r}: a node lacks {', '.join(miss)}")
    return lock


def write_lock(path, lock):
    """Write atomically (a half-written lock is never left behind)."""
    d = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(prefix=".lock-", suffix=".json", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(lock, fh, indent=1, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return path
