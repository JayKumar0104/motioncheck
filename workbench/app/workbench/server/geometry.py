"""Geometry service of the Workbench (phase11/SPEC.md 3.1-3.3). Lane G.

STEP files -> the checker's own Assembly (motioncheck.step_loader.load_steps, exactly as `motioncheck parts` and every
check load them), so names, solid keys, selectors and placements are the checker's. On top of it:

- `load_model(paths)`    ModelInfo: tree (file -> assembly nodes -> parts), solid metadata (exact volume, bbox,
                         centroid), non-solid bodies, the loader's placement cross-check, the display tessellation used;
- `mesh_bundle(id)`      MeshBundle: per solid, per face triangles in TopExp_Explorer(leaf.shape, TopAbs_FACE) order
                         (face_index from 1, the order of motioncheck.seat._faces_of that every result JSON uses), plus
                         the visible B-rep edges as line segments;
- `face_info(id, k, i)`  FaceInfo: exact surface type and parameters, area, centroid and bbox of one face;
- `get_leaf`, `get_face`, `get_model` for measure.py;
- `contents_of(path)`    what a STEP file holds that the importer does not hand over (contents.py, Phase 17): the loader does
                         not mention it, so load_model warns, and a check of such a file is never current (watch.py). A child
                         process looks (channel.survey). A file with records that cannot be read as they are written, or that
                         the importer does not come back from, is not loaded in this process at all.

Tessellation is display only (SPEC 0.3). Meshes are made once at load time, read into arrays, and then removed from
the shapes again (BRepTools.Clean), so every exact query in this process runs on the same un-meshed B-rep the checker
uses. All OCCT work runs under one module-level lock (`LOCK`), shared with measure.py: the HTTP server is threaded and
OCCT objects are not.

Errors: unknown model, solid or face -> LookupError; malformed input -> ValueError (the server maps both to 4xx).
"""
from __future__ import annotations

import base64
import collections
import copy
import hashlib
import json
import math
import os
import tempfile
import threading
import time

import numpy as np

from OCP.Bnd import Bnd_Box
from OCP.BRep import BRep_Builder, BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepGProp import BRepGProp
from OCP.BRepLib import BRepLib_ToolTriangulatedShape
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepTools import BRepTools
from OCP.GCPnts import GCPnts_TangentialDeflection
from OCP.GeomAbs import (GeomAbs_BezierSurface, GeomAbs_BSplineSurface, GeomAbs_Cone, GeomAbs_Cylinder,
                         GeomAbs_OffsetSurface, GeomAbs_OtherSurface, GeomAbs_Plane, GeomAbs_Sphere,
                         GeomAbs_SurfaceOfExtrusion, GeomAbs_SurfaceOfRevolution, GeomAbs_Torus)
from OCP.GProp import GProp_GProps
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_REVERSED
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS, TopoDS_Compound

from motioncheck.errors import SetupError
from motioncheck.project_types import solid_key
from motioncheck import stepfile

stepfile.install()                          # before the loader is taken: what is wrong with a file that holds no shape
from motioncheck.step_loader import load_steps  # noqa: E402

from . import channel, checker, contents  # noqa: E402
from .watch import Watch  # noqa: E402

_face = getattr(TopoDS, "Face_s", None) or TopoDS.Face
_edge = getattr(TopoDS, "Edge_s", None) or TopoDS.Edge

# One lock for every OCCT call in the Workbench server process (geometry and measure).
LOCK = threading.RLock()
_SURVEY = threading.Lock()                  # one survey at a time; it is another process that uses the kernel

# Display tessellation policy. Part of model_id: a policy change gives new ids.
TESS_POLICY = {
    "version": 1,
    "linear_relative_to_bbox_diagonal": 0.001,
    "linear_min_mm": 0.005,
    "linear_max_mm": 0.2,
    "angular_rad": 0.3,
}
TESS_NOTE = "display mesh; not used for verdicts"
MAX_MODELS = 4
_CONTENTS = collections.OrderedDict()       # (SHA-256 of a STEP file, checker.identity()) -> contents.Contents or None

SURFACE_KIND = {GeomAbs_Plane: "plane", GeomAbs_Cylinder: "cylinder", GeomAbs_Cone: "cone", GeomAbs_Sphere: "sphere",
                GeomAbs_Torus: "torus", GeomAbs_BSplineSurface: "bspline", GeomAbs_BezierSurface: "bspline"}
_GEOMABS_NAME = {GeomAbs_Plane: "plane", GeomAbs_Cylinder: "cylinder", GeomAbs_Cone: "cone",
                 GeomAbs_Sphere: "sphere", GeomAbs_Torus: "torus", GeomAbs_BezierSurface: "bezier",
                 GeomAbs_BSplineSurface: "bspline", GeomAbs_SurfaceOfRevolution: "surface_of_revolution",
                 GeomAbs_SurfaceOfExtrusion: "surface_of_extrusion", GeomAbs_OffsetSurface: "offset",
                 GeomAbs_OtherSurface: "other"}

_CACHE: "collections.OrderedDict[str, _Model]" = collections.OrderedDict()


# =============================================================================================
# small helpers
# =============================================================================================

def _xyz(p):
    return [float(p.X()), float(p.Y()), float(p.Z())]


def _box_limits(b):
    lo, hi = b.CornerMin(), b.CornerMax()
    return [lo.X(), lo.Y(), lo.Z(), hi.X(), hi.Y(), hi.Z()]


def exact_bbox(shape):
    """Tight bounding box from the B-rep geometry (no triangulation, no tolerance enlargement)."""
    b = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, b, False, False)
    return _box_limits(b)


def outer_bbox(shape):
    """A box that holds the shape, for a valid lower bound for distances: BRepBndLib.Add, geometry only. Of a tilted ring that
    box is up to 2 % too small (referee.py), so for a shape with such a face it is enlarged to hold its control points."""
    from . import closest
    b, f = Bnd_Box(), closest.Boundary(shape)
    BRepBndLib.Add_s(shape, b, False)
    if f.free:
        if f.build().unknown:
            b.Enlarge(0.05 * math.sqrt(b.SquareExtent()))
        else:
            lo, hi = f.box()
            b.Update(*(float(x) for x in (*lo, *hi)))
    return b


def _b64(arr, dtype):
    return base64.b64encode(np.ascontiguousarray(arr, dtype=dtype).tobytes()).decode("ascii")


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _faces(shape):
    """Faces in TopExp_Explorer(shape, TopAbs_FACE) order (motioncheck.seat._faces_of; index = position + 1). No
    de-duplication: the explorer's order is the face numbering every result JSON uses."""
    out = []
    e = TopExp_Explorer(shape, TopAbs_FACE)
    while e.More():
        out.append(_face(e.Current()))
        e.Next()
    return out


class _ShapeSet:
    """Set of shapes by OCCT IsSame (same TShape and location; orientation ignored). TopoDS_Shape.__hash__ follows
    TopTools_ShapeMapHasher, but `==` is Python identity in OCP 8, so buckets are checked with IsSame."""

    def __init__(self):
        self._b = {}

    def add(self, s):
        """True when s was not in the set yet."""
        bucket = self._b.setdefault(hash(s), [])
        for t in bucket:
            if t.IsSame(s):
                return False
        bucket.append(s)
        return True

    def items(self):
        return [s for b in self._b.values() for s in b]


def surface_kind(face):
    """MeshBundle surface vocabulary: plane|cylinder|cone|sphere|torus|bspline|other."""
    try:
        return SURFACE_KIND.get(BRepAdaptor_Surface(face).GetType(), "other")
    except Exception:  # noqa: BLE001 - an unreadable face is drawn as "other", never dropped
        return "other"


def checker_surface_name(face):
    """The checker's own name for the surface (motioncheck.seat._surface_name), as result JSON writes it."""
    from motioncheck.seat import _surface_name
    return _surface_name(face)


def _units_in_file(path):
    try:
        from motioncheck.project import _units_in_file as units
        return units(path)
    except Exception:  # noqa: BLE001 - units are informational here; the checker reports them in its own runs
        return []


# =============================================================================================
# the model cache
# =============================================================================================

class _Model:
    __slots__ = ("model_id", "asm", "info", "bundle", "leaves", "faces", "boxes", "deflection", "boundaries")

    def __init__(self, model_id, asm):
        self.model_id = model_id
        self.asm = asm
        self.leaves = collections.OrderedDict((solid_key(lf), lf) for lf in asm.leaves)
        self.faces = {}     # key -> [TopoDS_Face] in explorer order (assembly frame, CAD pose)
        self.boxes = {}     # key -> conservative Bnd_Box at the CAD pose
        self.boundaries = {}    # (key, face index or None) -> closest.Boundary at the CAD pose (measure.py)
        self.info = None
        self.bundle = None
        self.deflection = None

    def faces_of(self, key):
        fs = self.faces.get(key)
        if fs is None:
            fs = self.faces[key] = _faces(self.leaf(key).shape)
        return fs

    def leaf(self, key):
        if not isinstance(key, str):
            raise ValueError(f"a solid key must be a string like '@1:door', not {key!r}")
        lf = self.leaves.get(key)
        if lf is None:
            near = [k for k in self.leaves if key.split(":", 1)[-1].lower() in k.lower()][:8]
            raise LookupError(f"unknown solid {key!r} in model {self.model_id}"
                              + (f" (did you mean {', '.join(near)}?)" if near else
                                 f" (it has {len(self.leaves)} solids, e.g. {', '.join(list(self.leaves)[:5])})"))
        return lf

    def face(self, key, face_index):
        fs = self.faces_of(key)
        if isinstance(face_index, bool) or not isinstance(face_index, (int, np.integer)):
            if isinstance(face_index, float) and face_index.is_integer():
                face_index = int(face_index)
            else:
                raise ValueError(f"face_index must be an integer from 1, not {face_index!r}")
        face_index = int(face_index)
        if not 1 <= face_index <= len(fs):
            raise LookupError(f"face_index {face_index} is out of range for {key}: it has faces 1..{len(fs)} "
                              "(TopExp_Explorer order, from 1)")
        return fs[face_index - 1]

    def box(self, key):
        b = self.boxes.get(key)
        if b is None:
            b = self.boxes[key] = outer_bbox(self.leaf(key).shape)
        return b


def get_model(model_id) -> _Model:
    if not isinstance(model_id, str):
        raise ValueError(f"model_id must be a string, not {model_id!r}")
    with LOCK:
        m = _CACHE.get(model_id)
        if m is None:
            raise LookupError(f"unknown model_id {model_id!r}: load the STEP files again (POST /api/model/load); "
                              f"the server keeps the {MAX_MODELS} most recent models")
        _CACHE.move_to_end(model_id)
        return m


def get_leaf(model_id, key):
    """The checker's Leaf (shape in the assembly frame, CAD pose) for a solid key."""
    with LOCK:
        return get_model(model_id).leaf(key)


def get_face(model_id, key, face_index):
    """TopoDS_Face number face_index (from 1, explorer order) of a solid, in the assembly frame at the CAD pose."""
    with LOCK:
        return get_model(model_id).face(key, face_index)


def model_id_for(shas):
    blob = json.dumps({"files": list(shas), "tessellation": TESS_POLICY}, sort_keys=True).encode()
    return hashlib.sha256(blob).hexdigest()[:24]


def clear_cache():
    with LOCK:
        _CACHE.clear()


# =============================================================================================
# load_model
# =============================================================================================

def _check_paths(paths):
    if isinstance(paths, str):
        paths = [paths]
    if not isinstance(paths, (list, tuple)) or not paths:
        raise ValueError("files must be a non-empty list of STEP file paths")
    out = []
    for p in paths:
        if not isinstance(p, str) or not p.strip():
            raise ValueError(f"a STEP path must be a non-empty string, not {p!r}")
        ap = os.path.abspath(os.path.expanduser(p))
        if not os.path.isfile(ap):
            raise LookupError(f"no such STEP file: {p}")
        out.append(ap)
    return out


def contents_of(path, sha256=None):
    """contents.Contents of a STEP file, looked at once per content; None when it cannot be parsed (the loader says so).
    What is kept under a digest was read from exactly the bytes with that digest: a private copy of them, never a second
    read of the path; and by the files of this Workbench that are here now: they are watched meanwhile, because a run
    rests on this answer (once more, when something happens to them just then). With `sha256`: of the file with that digest, or a ValueError."""
    with open(path, "rb") as fh:
        data = fh.read()
    sha = hashlib.sha256(data).hexdigest()
    if sha != (sha256 or sha):
        raise ValueError(f"cannot load {path}: it changed while it was loaded; load it again")
    with _SURVEY:
        for last in (False, True):
            key = sha, checker.identity()
            if key in _CONTENTS:
                break
            with tempfile.TemporaryDirectory(prefix="mcwb-") as d, Watch(checker.paths()) as w:
                for p in checker.places():
                    w.add(p)
                copy_ = os.path.join(d, "input.step")
                with open(copy_, "xb") as fh:
                    fh.write(data)
                found = channel.survey(copy_)
                if checker.identity() == key[1] and not w.changes():
                    _CONTENTS[key] = found
                elif last:
                    raise ValueError(f"cannot load {path}: files of this Workbench changed while it was looked at; try again")
        while len(_CONTENTS) > 64:
            _CONTENTS.popitem(last=False)
        return _CONTENTS[key]


def _surveyed(files):
    """{path: contents_of(path)} of [(path, SHA-256)]. Phase 17: the importer can crash on such a file, and it draws parts
    where they are not."""
    out = {}
    for path, sha in dict(files).items():
        c = out[path] = contents_of(path, sha)
        if c is not None and (c.damaged or c.meshes):                       # the second: nothing to draw or to measure
            raise ValueError(f"cannot load {path}: it {c.left_over()[0][1]}")
    return out


def load_model(paths) -> dict:
    """ModelInfo (SPEC 3.1) for one or more STEP files, loaded as the checker loads them (slot = position, from 1)."""
    t0 = time.time()
    apaths = _check_paths(paths)
    shas = [_sha256(p) for p in apaths]
    mid = model_id_for(shas)
    with LOCK:
        known = mid in _CACHE
    found = None if known else _surveyed(zip(apaths, shas))         # another process: meanwhile the lock is free
    with LOCK:
        m = _CACHE.get(mid)
        if m is not None:
            _CACHE.move_to_end(mid)
            info = copy.deepcopy(m.info)
            for f, p in zip(info["files"], apaths):
                f["path"] = p
            info["seconds"] = round(time.time() - t0, 3)
            info["cached"] = True
            return info
        found = found or _surveyed(zip(apaths, shas))               # it was there, and has just been dropped
        try:
            asm = load_steps(apaths)
        except SetupError as e:      # a SystemExit subclass: never let it escape into the server thread
            raise ValueError(f"cannot load {', '.join(apaths)}: {e.message}") from None
        for path, sha, read in zip(apaths, shas, [f[2] for f in asm.files or [(1, asm.source, asm.sha256)]]):
            if read != sha:
                raise ValueError(f"cannot load {path}: it changed while it was loaded; load it again")
        m = _Model(mid, asm)
        warnings = []
        n_leaves = len(m.asm.leaves)
        if len(m.leaves) != n_leaves:
            # review12 D6: two solids with one occurrence path (a product literally named `bracket[2]` next to the
            # second `bracket`) share the checker's solid key; only one of them can be listed, drawn or checked
            seen, dup = set(), []
            for lf in m.asm.leaves:
                k = solid_key(lf)
                if k in seen:
                    dup.append(k)
                seen.add(k)
            warnings.append(f"{n_leaves - len(m.leaves)} solid(s) share an occurrence path with another solid "
                            f"({', '.join(sorted(set(dup)))}): only one of each is listed and drawn, and the checker "
                            "cannot tell them apart either. Rename the parts in CAD (no product name ending in [n]) "
                            "and re-export before checking them")
        solids_meta, total = _solid_meta(m, warnings)
        diag = math.dist(total[:3], total[3:]) if total else 0.0
        lin = min(TESS_POLICY["linear_max_mm"],
                  max(TESS_POLICY["linear_min_mm"], TESS_POLICY["linear_relative_to_bbox_diagonal"] * diag))
        ang = TESS_POLICY["angular_rad"]
        m.deflection = (lin, ang)
        t_mesh = time.time()
        m.bundle = _mesh(m, lin, ang, warnings)
        t_mesh = time.time() - t_mesh
        lc = asm.load_check or {}
        if not m.leaves:
            warnings.append("these files hold no solid: nothing can be drawn, measured or checked")
        if not lc.get("ok", False):
            warnings.append("the loader's placement cross-check failed (load_check.ok is false): solid placements "
                            "may not match OCCT's own composition; see load_check")
        if asm.non_solid:
            warnings.append(f"{len(asm.non_solid)} bod{'y has' if len(asm.non_solid) == 1 else 'ies have'} faces but "
                            "no solid (surface bodies): not drawn, not measured and not checked: "
                            + ", ".join(asm.non_solid[:10]) + (" ..." if len(asm.non_solid) > 10 else ""))
        for path, c in found.items():                           # Phase 17: what the loader does not mention
            if c is not None:
                warnings.extend(f"{os.path.basename(path)} {what}" for _, what in c.left_over())
                if c.empty:
                    warnings.append(f"{len(c.empty)} component{'s' if len(c.empty) > 1 else ''} of "
                                    f"{os.path.basename(path)} without any geometry that could be read, or of curves and "
                                    "points alone: not drawn, not "
                                    f"measured and not checked: {contents.few(c.empty, 10)}")
        files = []
        for slot, path, sha in (asm.files or [(1, asm.source, asm.sha256)]):
            files.append({"slot": slot, "path": apaths[slot - 1], "sha256": sha, "units": _units_in_file(path),
                          "solids": sum(1 for lf in asm.leaves if lf.slot == slot)})
        m.info = {
            "model_id": mid,
            "files": files,
            "root": _tree(asm),
            "solids": solids_meta,
            "non_solid": list(asm.non_solid),
            "load_check": lc,
            "bbox_mm": total,
            "tessellation": {"linear_deflection_mm": lin, "angular_deflection_rad": ang, "relative": False,
                             "policy": (f"linear {TESS_POLICY['linear_relative_to_bbox_diagonal'] * 100:g}% of the "
                                        f"model bbox diagonal ({diag:.3f} mm), clamped to "
                                        f"[{TESS_POLICY['linear_min_mm']}, {TESS_POLICY['linear_max_mm']}] mm"),
                             "note": TESS_NOTE, "mesh_seconds": round(t_mesh, 3)},
            "warnings": warnings,
            "seconds": round(time.time() - t0, 3),
            "cached": False,
        }
        _CACHE[mid] = m
        while len(_CACHE) > MAX_MODELS:
            _CACHE.popitem(last=False)
        return copy.deepcopy(m.info)


def _solid_meta(m, warnings):
    out, total = [], None
    asm = m.asm
    sel = _selectors(asm)
    for key, lf in m.leaves.items():
        props = GProp_GProps()
        BRepGProp.VolumeProperties_s(lf.shape, props)
        vol = props.Mass()
        cen = _xyz(props.CentreOfMass()) if abs(vol) > 0 else None
        bb = exact_bbox(lf.shape)
        total = bb[:] if total is None else [min(total[i], bb[i]) for i in range(3)] + \
            [max(total[i], bb[i]) for i in range(3, 6)]
        if vol <= 0:
            warnings.append(f"{key} has a non-positive volume ({vol:.6g} mm^3): an open or inside-out solid")
        out.append({"key": key, "slot": lf.slot, "path": lf.path, "label": lf.label, "node_path": lf.node_path,
                    "selector": sel[(lf.slot, lf.node_path)], "faces": len(m.faces_of(key)),
                    "volume_mm3": vol, "bbox_mm": bb, "centroid_mm": cen})
    return out, total


def _selectors(asm):
    """{(slot, node_path): selector} for every node: the same rule as Assembly.selector_for (the path, prefixed with
    @slot: when the same path exists in another input file), computed once instead of per node (selector_for rebuilds
    the node index on every call). Tests assert equality with selector_for on every node."""
    nodes = asm.nodes()
    slots_of = {}
    for sl, p in nodes:
        slots_of.setdefault(p, set()).add(sl)
    return {(sl, p): (f"@{sl}:{p}" if slots_of[p] - {sl} else p) for sl, p in nodes}


def _tree(asm):
    """root (the scene) -> one node per input file -> assembly nodes -> parts (occurrences), in export order. Every
    node lists the solid keys its selector selects (an assembly node selects its whole subtree, as in the checker)."""
    nodes = asm.nodes()
    sel = _selectors(asm)
    occurrences = {(lf.slot, lf.node_path) for lf in asm.leaves}
    files = asm.files or [(1, asm.source, asm.sha256)]
    root = {"id": "root", "label": "scene", "path": "", "slot": 0, "kind": "assembly", "selector": None,
            "children": [], "solids": [solid_key(lf) for lf in asm.leaves]}
    file_nodes = {}
    for slot, path, _sha in files:
        fn = {"id": f"@{slot}", "label": os.path.basename(path), "path": "", "slot": slot, "kind": "file",
              "selector": None, "children": [], "solids": [solid_key(lf) for lf in asm.leaves if lf.slot == slot]}
        file_nodes[slot] = fn
        root["children"].append(fn)
    made = {}
    for lf in asm.leaves:
        parent = file_nodes[lf.slot]
        for p in lf.node_chain():
            nid = f"@{lf.slot}:{p}"
            n = made.get(nid)
            if n is None:
                n = made[nid] = {"id": nid, "label": p.rsplit("/", 1)[-1], "path": p, "slot": lf.slot,
                                 "kind": "part" if (lf.slot, p) in occurrences else "assembly",
                                 "selector": sel[(lf.slot, p)], "children": [],
                                 "solids": [solid_key(x) for x in nodes[(lf.slot, p)]]}
                parent["children"].append(n)
            parent = n
    return root


# =============================================================================================
# tessellation (display only)
# =============================================================================================

def _mesh(m, lin, ang, warnings):
    """Mesh every distinct solid once (instances share their TShape), read the triangles of every leaf face with the
    leaf's own placement applied, then remove the triangulations again (BRepTools.Clean) so the exact queries run on
    the un-meshed B-rep."""
    bases = _ShapeSet()
    for lf in m.leaves.values():
        bases.add(lf.shape.Located(TopLoc_Location()))
    comp = TopoDS_Compound()
    bb = BRep_Builder()
    bb.MakeCompound(comp)
    for s in bases.items():
        bb.Add(comp, s)
    try:
        BRepMesh_IncrementalMesh(comp, lin, False, ang, True)
        solids = [_mesh_solid(m, key, lin, ang, warnings) for key in m.leaves]
    finally:
        BRepTools.Clean_s(comp)
    return {"model_id": m.model_id, "solids": solids}


def _mesh_solid(m, key, lin, ang, warnings):
    pos_parts, nrm_parts, idx_parts, faces = [], [], [], []
    edges, n_edges = [], 0
    base = 0
    nidx = 0
    seen_edges = _ShapeSet()
    failed = []
    scaled = False
    for i, f in enumerate(m.faces_of(key), 1):
        kind = surface_kind(f)
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(f, loc)
        P = None
        if tri is None or tri.NbTriangles() == 0:
            failed.append(i)
            faces.append({"face_index": i, "start": nidx, "count": 0, "surface": kind})
        else:
            tr = loc.Transformation()
            if abs(tr.ScaleFactor() - 1.0) > 1e-9:
                scaled = True
            M = np.array([[tr.Value(r, c) for c in range(1, 5)] for r in range(1, 4)])
            R = np.array([[tr.HVectorialPart().Value(r, c) for c in range(1, 4)] for r in range(1, 4)])
            if not tri.HasNormals():
                BRepLib_ToolTriangulatedShape.ComputeNormals_s(f, tri)
            nn, nt = tri.NbNodes(), tri.NbTriangles()
            P0 = np.array([tri.Node(j).Coord() for j in range(1, nn + 1)], dtype=np.float64)
            N0 = np.array([tri.Normal(j).Coord() for j in range(1, nn + 1)], dtype=np.float64)
            T = np.array([tri.Triangle(j).Get() for j in range(1, nt + 1)], dtype=np.int64) - 1
            P = P0 @ M[:, :3].T + M[:, 3]
            N = N0 @ R.T
            if f.Orientation() == TopAbs_REVERSED:
                N = -N
                T = T[:, [0, 2, 1]]
            pos_parts.append(P)
            nrm_parts.append(N)
            idx_parts.append((T + base).reshape(-1))
            faces.append({"face_index": i, "start": nidx, "count": int(T.size), "surface": kind})
            nidx += int(T.size)
            base += nn
        # visible B-rep edges of this face not drawn yet: no seams, no degenerate edges
        e = TopExp_Explorer(f, TopAbs_EDGE)
        while e.More():
            ed = _edge(e.Current())
            e.Next()
            if BRep_Tool.Degenerated_s(ed) or BRep_Tool.IsClosed_s(ed, f):
                continue
            if not seen_edges.add(ed):
                continue
            pts = None
            if P is not None:
                poly = BRep_Tool.PolygonOnTriangulation_s(ed, tri, loc)
                if poly is not None and poly.NbNodes() >= 2:
                    pts = P[[poly.Node(j) - 1 for j in range(1, poly.NbNodes() + 1)]]
            if pts is None:
                pts = _discretize_edge(ed, lin, ang)
            if pts is not None and len(pts) >= 2:
                seg = np.empty((len(pts) - 1, 2, 3))
                seg[:, 0] = pts[:-1]
                seg[:, 1] = pts[1:]
                edges.append(seg.reshape(-1, 3))
                n_edges += 1
    if failed:
        warnings.append(f"{key}: face(s) {', '.join(map(str, failed))} could not be triangulated; they keep their "
                        "MeshBundle entry with count 0 (not drawn, still measurable exactly)")
    if scaled:
        warnings.append(f"{key}: its placement carries a scale factor, which the importer does not apply as the file means it: "
                        "neither its picture nor a distance to it can be relied on")
    pos = np.concatenate(pos_parts) if pos_parts else np.zeros((0, 3))
    nrm = np.concatenate(nrm_parts) if nrm_parts else np.zeros((0, 3))
    idx = np.concatenate(idx_parts) if idx_parts else np.zeros((0,), dtype=np.int64)
    eds = np.concatenate(edges) if edges else np.zeros((0, 3))
    return {"key": key,
            "positions": _b64(pos, "<f4"), "normals": _b64(nrm, "<f4"), "indices": _b64(idx, "<u4"),
            "faces": faces,
            "edges": _b64(eds, "<f4"), "edge_count": n_edges,
            "vertex_count": int(len(pos)), "triangle_count": int(len(idx) // 3), "segment_count": int(len(eds) // 2)}


def _discretize_edge(ed, lin, ang):
    try:
        c = BRepAdaptor_Curve(ed)
        d = GCPnts_TangentialDeflection(c, ang, lin)
        n = d.NbPoints()
        if n < 2:
            return None
        return np.array([d.Value(j).Coord() for j in range(1, n + 1)], dtype=np.float64)
    except Exception:  # noqa: BLE001 - an edge that cannot be drawn is skipped (display only)
        return None


def mesh_bundle(model_id) -> dict:
    """MeshBundle (SPEC 3.2) of a loaded model. Display only."""
    with LOCK:
        return get_model(model_id).bundle


def decode(b64, dtype):
    """Inverse of the MeshBundle encoding (for tests and tools): base64 -> numpy array."""
    return np.frombuffer(base64.b64decode(b64), dtype=dtype)


# =============================================================================================
# exact face properties
# =============================================================================================

def face_info(model_id, solid, face_index) -> dict:
    """FaceInfo (SPEC 3.3), exact, at the CAD pose in the assembly frame."""
    with LOCK:
        m = get_model(model_id)
        f = m.face(solid, face_index)
        return face_properties(f, solid, int(face_index))


def face_properties(f, solid, face_index):
    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(f, props)
    area = props.Mass()
    out = {"solid": solid, "face_index": face_index, "surface": surface_kind(f),
           "checker_surface": checker_surface_name(f),
           "orientation": "reversed" if f.Orientation() == TopAbs_REVERSED else "forward",
           "area_mm2": area, "centroid_mm": _xyz(props.CentreOfMass()) if area > 0 else None,
           "bbox_mm": exact_bbox(f), "method": "exact B-rep"}
    try:
        s = BRepAdaptor_Surface(f)
        t = s.GetType()
        out["geom_type"] = _GEOMABS_NAME.get(t, "other")
        u0, u1, v0, v1 = s.FirstUParameter(), s.LastUParameter(), s.FirstVParameter(), s.LastVParameter()
        out["uv_bounds"] = [u0, u1, v0, v1]
        if t == GeomAbs_Plane:
            from motioncheck.seat import _plane_of
            pl = _plane_of(f)
            if pl is not None:
                n, p = pl
                out["plane"] = {"normal": [float(x) for x in n], "point_mm": [float(x) for x in p],
                                "offset_mm": float(sum(a * b for a, b in zip(n, p))),
                                "note": "normal is the outward normal (oriented by the face orientation); "
                                        "offset_mm = normal . point"}
        elif t == GeomAbs_Cylinder:
            cy = s.Cylinder()
            ax = cy.Axis()
            rec = {"radius_mm": cy.Radius(), "axis_point_mm": _xyz(ax.Location()),
                   "axis_direction": _xyz(ax.Direction())}
            try:
                from motioncheck.swing import _cyl_info
                rec["convex"] = bool(_cyl_info(f)[3])
                rec["convex_note"] = "convex: material inside the cylinder (a pin or boss); false: a hole"
            except Exception:  # noqa: BLE001
                pass
            out["cylinder"] = rec
        elif t == GeomAbs_Cone:
            co = s.Cone()
            ax = co.Axis()
            out["cone"] = {"apex_mm": _xyz(co.Apex()), "axis_point_mm": _xyz(ax.Location()),
                           "axis_direction": _xyz(ax.Direction()), "half_angle_deg": math.degrees(co.SemiAngle()),
                           "ref_radius_mm": co.RefRadius()}
        elif t == GeomAbs_Sphere:
            sp = s.Sphere()
            out["sphere"] = {"center_mm": _xyz(sp.Location()), "radius_mm": sp.Radius()}
        elif t == GeomAbs_Torus:
            to = s.Torus()
            ax = to.Axis()
            out["torus"] = {"center_mm": _xyz(ax.Location()), "axis_direction": _xyz(ax.Direction()),
                            "major_radius_mm": to.MajorRadius(), "minor_radius_mm": to.MinorRadius()}
        elif t in (GeomAbs_BSplineSurface, GeomAbs_BezierSurface):
            out["bspline"] = {"u_degree": s.UDegree(), "v_degree": s.VDegree(), "u_poles": s.NbUPoles(),
                              "v_poles": s.NbVPoles(), "rational": bool(s.IsURational() or s.IsVRational())}
    except Exception as e:  # noqa: BLE001 - parameters are extra; area, centroid and bbox above stay exact
        out["params_error"] = f"{type(e).__name__}: {e}"
    return out
