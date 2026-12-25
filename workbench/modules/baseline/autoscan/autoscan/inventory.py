"""Milestone 1: geometry inventory (SPEC section 2).

STEP files are loaded with the checker's own loader (motioncheck.step_loader.load_steps), so solid keys, selectors,
placements and face indices are the checker's and the Workbench's. On top of the loaded assembly this module builds:
per-solid exact properties and validity, definitions (geometrically equal solids), the hierarchy, per-file units and
coordinate facts (motioncheck.doctor.StepText), and the Workbench's deterministic feature recognition.
"""
from __future__ import annotations

import collections
import hashlib
import math
import os

import numpy as np

from . import occ

LOADER_NOTE = "motioncheck.step_loader.load_steps (the checker's loader, imported unchanged)"


class SolidRec:
    """One solid of the scene. idx is the position in loader order (stable for the same files)."""

    def __init__(self, idx, leaf, key, selector):
        self.idx, self.leaf, self.key, self.selector = idx, leaf, key, selector
        self.shape = leaf.shape
        self.slot, self.path, self.label = leaf.slot, leaf.path, leaf.label
        self.component = f"@{leaf.slot}:{leaf.node_path}"
        self.box = occ.outer_box(self.shape)
        self.obox = None
        self.volume = self.area = self.centroid = None
        self.moments = None
        self.axes = None
        self.tolerance = None
        self.valid = None
        self.free_edges = None
        self.untrusted = False          # point classification against it is meaningless (open or inside-out)
        self.face_types = None
        self.definition = None
        self._faces = None
        self._fgeom = None
        self._findex = None
        self._fboxes = None

    # lazily built exact face data ----------------------------------------------------------------------
    @property
    def faces(self):
        if self._faces is None:
            self._faces = occ.faces_of(self.shape)
        return self._faces

    @property
    def fgeom(self):
        if self._fgeom is None:
            self._fgeom = [occ.face_geom(i, f) for i, f in enumerate(self.faces, 1)]
        return self._fgeom

    @property
    def findex(self):
        if self._findex is None:
            self._findex = occ.FaceIndex(self.faces)
        return self._findex

    @property
    def face_boxes(self):
        if self._fboxes is None:
            self._fboxes = np.array([occ.outer_box(f) for f in self.faces], dtype=float).reshape(-1, 6)
        return self._fboxes

    def size(self):
        b = self.obox if self.obox is not None else self.box
        return float(np.max(b[3:] - b[:3]))

    def ref(self, role=None):
        d = {"key": self.key, "selector": self.selector, "label": self.label, "component": self.component}
        if role:
            d["role"] = role
        return d


class Inventory:
    def __init__(self):
        self.asm = None
        self.files = []
        self.solids = []
        self.by_key = {}
        self.components = collections.OrderedDict()     # component -> [solid idx]
        self.definitions = []
        self.features = None
        self.holes_by_solid = collections.defaultdict(list)
        self.screws_by_solid = {}
        self.model_box = None
        self.warnings = []
        self.duplicate_keys = []
        self.tree = None
        self.feature_error = None


# ------------------------------------------------------------------------------------------------------------ files

def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def file_facts(path, slot):
    """Header, units and the raw vertex extent from the STEP text (motioncheck.doctor.StepText, unchanged)."""
    from motioncheck.doctor import StepText, classify
    info = {"slot": slot, "path": path, "bytes": os.path.getsize(path), "sha256": _sha256(path)}
    try:
        st = StepText(path)
    except Exception as e:  # noqa: BLE001 - reported, never fatal here (the loader decides loadability)
        info["text_error"] = f"{type(e).__name__}: {e}"
        return info, None
    vendor, schema, synthetic = classify(st.header)
    info.update({"is_step": st.is_step, "schema": schema, "originating_system": vendor,
                 "header_originating_system": st.header.get("originating_system", ""),
                 "preprocessor": st.header.get("preprocessor_version", ""),
                 "length_units": [{"unit": u, "mm_per_unit": f} for u, f in st.length_units()],
                 "raw_vertex_extent": st.raw_extent(),
                 "bodies_in_text": {"solid": sum(1 for b in st.bodies() if b[0] == "solid"),
                                    "surface": sum(1 for b in st.bodies() if b[0] == "surface")}})
    return info, st


# ------------------------------------------------------------------------------------------------------------ load

def load(paths, progress):
    """Load the STEP files (stage 'load') and build the solid records. Raises SetupError (SystemExit subclass) for
    unreadable inputs: the CLI turns it into exit 3 with a structured result."""
    from motioncheck.project_types import solid_key
    from motioncheck.step_loader import load_steps
    inv = Inventory()
    st = progress.begin("load", "Loading STEP files", planned=len(paths))
    for slot, p in enumerate(paths, 1):
        info, _text = file_facts(p, slot)
        inv.files.append(info)
    asm = load_steps(list(paths) if len(paths) > 1 else paths[0])
    inv.asm = asm
    lc = asm.load_check or {}
    for f in inv.files:
        f["placement_check"] = lc if len(paths) == 1 else next(
            (x for x in lc.get("files", []) if x.get("file") == f["path"]), lc)
    inv.non_solid = list(asm.non_solid)
    progress.tick(len(paths))
    sel = _selectors(asm)
    seen = {}
    for i, lf in enumerate(asm.leaves):
        k = solid_key(lf)
        if k in seen:
            inv.duplicate_keys.append(k)
        seen[k] = i
        rec = SolidRec(i, lf, k, sel[(lf.slot, lf.node_path)])
        inv.solids.append(rec)
        inv.by_key.setdefault(k, rec)
        inv.components.setdefault(rec.component, []).append(i)
    inv.tree = _tree(asm, sel)
    progress.end()
    return inv


def _selectors(asm):
    """{(slot, node_path): selector}: the checker's Assembly.selector_for rule (the path, prefixed with @slot: when the
    same path exists in another input file), computed once (as workbench.server.geometry._selectors does)."""
    nodes = asm.nodes()
    slots_of = {}
    for sl, p in nodes:
        slots_of.setdefault(p, set()).add(sl)
    return {(sl, p): (f"@{sl}:{p}" if slots_of[p] - {sl} else p) for sl, p in nodes}


def _tree(asm, sel):
    from motioncheck.project_types import solid_key
    occurrences = {(lf.slot, lf.node_path) for lf in asm.leaves}
    root = {"id": "root", "label": "scene", "kind": "scene", "children": []}
    files = {}
    for slot, path, _sha in (asm.files or [(1, asm.source, asm.sha256)]):
        files[slot] = {"id": f"@{slot}", "label": os.path.basename(path), "kind": "file", "children": []}
        root["children"].append(files[slot])
    made = {}
    for lf in asm.leaves:
        parent = files[lf.slot]
        for p in lf.node_chain():
            nid = f"@{lf.slot}:{p}"
            n = made.get(nid)
            if n is None:
                n = made[nid] = {"id": nid, "label": p.rsplit("/", 1)[-1], "path": p,
                                 "kind": "component" if (lf.slot, p) in occurrences else "assembly",
                                 "selector": sel[(lf.slot, p)], "children": [], "solids": []}
                parent["children"].append(n)
            parent = n
        parent["solids"].append(solid_key(lf))
    return root


# ------------------------------------------------------------------------------------------------------------ props

def measure(inv, progress, control):
    """Per-solid exact properties (stage 'inventory')."""
    progress.begin("inventory", "Measuring solids (exact volume, area, validity)", planned=len(inv.solids))
    from .progress import Cancelled
    try:
        for s in inv.solids:
            control.check()
            try:
                vol, cen, mat = occ.volume_props(s.shape)
                s.volume, s.centroid = vol, cen
                s.area = occ.area(s.shape)
                ev, evec = np.linalg.eigh(mat) if vol else (np.zeros(3), np.eye(3))
                s.moments, s.axes = [float(x) for x in ev], evec.T
                s.obox = occ.optimal_box(s.shape)
                s.tolerance = occ.max_tolerance(s.shape)
                s.valid = occ.is_valid(s.shape)
                s.free_edges = occ.free_edge_count(s.shape)
                s.face_types = collections.Counter(g.surface or "other" for g in s.fgeom)
                if s.free_edges or not (s.volume and s.volume > 0.0):
                    s.untrusted = True          # open or inside-out: never classify points against it
                    occ.distrust(s.shape)
                progress.tick()
            except Exception as e:  # noqa: BLE001 - one solid's failure is recorded, never silent
                progress.current.errors.append({"solid": s.key, "error": f"{type(e).__name__}: {e}"})
                s.untrusted = True
                occ.distrust(s.shape)
                progress.tick(unresolved=1)
    except Cancelled:
        progress.end("partial")
        raise
    progress.end()
    boxes = [s.obox if s.obox is not None else s.box for s in inv.solids]
    if boxes:
        a = np.array(boxes)
        inv.model_box = np.concatenate([a[:, :3].min(axis=0), a[:, 3:].max(axis=0)])
    _definitions(inv)


def _signature(s):
    return (tuple(sorted((s.face_types or {}).items())), s.volume or 0.0, s.area or 0.0, tuple(s.moments or ()))


def _same_def(a, b):
    ta, va, aa, ma = a
    tb, vb, ab, mb = b
    if ta != tb:
        return False
    if abs(va - vb) > 1e-5 * max(abs(va), abs(vb)) + 1e-6:
        return False
    if abs(aa - ab) > 1e-5 * max(abs(aa), abs(ab)) + 1e-6:
        return False
    if len(ma) != len(mb):
        return False
    scale = max([abs(x) for x in ma + mb] + [1e-12])
    return all(abs(x - y) <= 1e-4 * scale + 1e-9 for x, y in zip(ma, mb))


def _definitions(inv):
    """Group solids into definitions: equal face-type counts, volume and area (relative 1e-5) and principal moments
    (relative 1e-4): equal up to the volume integration's own precision on B-spline geometry. Equality is up to a rigid
    motion or a reflection (mirror-image parts share a definition)."""
    sigs = [(_signature(s), s.idx) for s in inv.solids if s.volume is not None]
    sigs.sort(key=lambda t: t[0][1])
    parent = {i: i for _, i in sigs}

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for a in range(len(sigs)):
        sa, ia = sigs[a]
        for b in range(a + 1, len(sigs)):
            sb, ib = sigs[b]
            if sb[1] - sa[1] > 1e-5 * max(abs(sa[1]), abs(sb[1])) + 1e-6:
                break
            if _same_def(sa, sb):
                ra, rb = find(ia), find(ib)
                if ra != rb:
                    parent[max(ra, rb)] = min(ra, rb)
    groups = collections.OrderedDict()
    for s in inv.solids:
        if s.volume is None:
            continue
        groups.setdefault(find(s.idx), []).append(s.idx)
    inv.definitions = []
    for n, (_root, members) in enumerate(sorted(groups.items(), key=lambda kv: min(kv[1])), 1):
        did = f"D{n}"
        for i in members:
            inv.solids[i].definition = did
        first = inv.solids[members[0]]
        shared = len({occ.partner_key(inv.solids[i].shape) for i in members}) == 1 and len(members) > 1
        inv.definitions.append({"id": did, "instances": [inv.solids[i].key for i in members], "count": len(members),
                                "volume_mm3": first.volume, "label": first.label,
                                "shared_shape_definition": shared})


# ------------------------------------------------------------------------------------------------------------ features

def recognize_features(inv, progress, budget_s=120.0):
    """The Workbench's deterministic feature recognizer (workbench.server.features.recognize, phase 12, unchanged).
    It reads a model from the Workbench's model cache; AutoScan registers its already-loaded assembly there under a
    private id (no tessellation is made). Failure leaves features empty and is reported as a coverage gap."""
    progress.begin("features", "Recognising features (holes, fasteners, patterns)", planned=1)
    try:
        from workbench.server import features as F
        from workbench.server import geometry as G
        mid = "autoscan-" + hashlib.sha256("|".join(f["sha256"] for f in inv.files).encode()).hexdigest()[:20]
        m = G._Model(mid, inv.asm)
        m.info = {"solids": [{"key": s.key, "selector": s.selector, "volume_mm3": s.volume,
                              "bbox_mm": [float(x) for x in (s.obox if s.obox is not None else s.box)]}
                             for s in inv.solids if inv.by_key.get(s.key) is s],
                  "files": [{"path": f["path"], "sha256": f["sha256"]} for f in inv.files]}
        with G.LOCK:
            G._CACHE[mid] = m
        rep = F.recognize(mid, budget_s=budget_s)
        with G.LOCK:
            G._CACHE.pop(mid, None)
            F.clear_cache()
        inv.features = rep
        for h in rep.get("holes", []):
            inv.holes_by_solid[h["solid"]].append(h)
        for sc in rep.get("screw_candidates", []):
            inv.screws_by_solid[sc["solid"]] = sc
        status = "partial" if rep.get("truncated") else "done"
        progress.tick()
        progress.end(status, note=("feature recognition truncated by its budget: " + "; ".join(rep.get("notes", [])[-3:]))
                     if status == "partial" else None)
    except Exception as e:  # noqa: BLE001 - feature-dependent checks are then reported as not run
        inv.feature_error = f"{type(e).__name__}: {e}"
        inv.features = None
        progress.fail(inv.feature_error)


def features_summary(inv):
    rep = inv.features
    if rep is None:
        return {"available": False, "error": inv.feature_error}
    keys = ("holes", "hole_groups", "screw_candidates", "pcb_patterns", "mounting_surfaces", "hinge_candidates",
            "slide_candidates", "unsupported")
    return {"available": True, "source": "workbench.server.features.recognize (unchanged)",
            "label": rep.get("label"), "method": rep.get("method"), "truncated": rep.get("truncated"),
            "counts": {k: len(rep.get(k, [])) for k in keys}, "notes": rep.get("notes", []),
            "errors": rep.get("errors", [])}


# ------------------------------------------------------------------------------------------------------------ JSON

def solid_json(s):
    return {"key": s.key, "selector": s.selector, "label": s.label, "component": s.component, "slot": s.slot,
            "path": s.path, "definition": s.definition,
            "volume_mm3": s.volume, "area_mm2": s.area, "centroid_mm": list(s.centroid) if s.centroid else None,
            "bbox_mm": [round(float(x), 6) for x in (s.obox if s.obox is not None else s.box)],
            "principal_moments": s.moments, "faces": len(s.faces),
            "face_types": dict(sorted((s.face_types or {}).items())), "max_tolerance_mm": s.tolerance,
            "valid": s.valid, "free_edges": s.free_edges}


def to_json(inv):
    comps = []
    for c, idxs in inv.components.items():
        s0 = inv.solids[idxs[0]]
        comps.append({"component": c, "selector": s0.selector, "label": s0.leaf.node_path.rsplit("/", 1)[-1],
                      "solids": [inv.solids[i].key for i in idxs],
                      "depth": s0.leaf.node_path.count("/") + 1})
    rep_defs = [d for d in inv.definitions if d["count"] > 1]
    mb = inv.model_box
    return {
        "loader": LOADER_NOTE,
        "files": inv.files,
        "non_solid_bodies": inv.non_solid,
        "counts": {"files": len(inv.files), "solids": len(inv.solids), "components": len(inv.components),
                   "definitions": len(inv.definitions), "repeated_definitions": len(rep_defs),
                   "faces": sum(len(s.faces) for s in inv.solids),
                   "multi_solid_components": sum(1 for v in inv.components.values() if len(v) > 1),
                   "max_depth": max((c["depth"] for c in comps), default=0)},
        "model_bbox_mm": [round(float(x), 6) for x in mb] if mb is not None else None,
        "solids": [solid_json(s) for s in inv.solids],
        "components": comps,
        "definitions": inv.definitions,
        "tree": inv.tree,
        "features": features_summary(inv),
        "duplicate_solid_keys": sorted(set(inv.duplicate_keys)),
    }


def face_ref(s, idx):
    if not idx:
        return None
    g = s.fgeom[idx - 1]
    return {"solid": s.key, "face_index": int(idx), "surface": g.surface}


def model_diag(inv):
    if inv.model_box is None:
        return 0.0
    return float(math.dist(inv.model_box[:3], inv.model_box[3:]))
