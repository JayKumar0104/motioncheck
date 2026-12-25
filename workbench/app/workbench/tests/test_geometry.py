"""Lane G: workbench.server.geometry (phase11/SPEC.md 3.1-3.3, A2, A3).

Run from the repository root:  bin/py -m unittest discover -s workbench/tests -p 'test_geometry.py'

Every expectation is checked against the checker's own code paths, recomputed here on a fresh load: the selectors
`motioncheck parts` prints, solid_key(leaf), TopExp_Explorer face order (motioncheck.seat._faces_of), BRepGProp and
BRepBndLib.AddOptimal on the un-meshed shapes, and the face references inside result JSON written by the checker.
"""
from __future__ import annotations

import contextlib
import io
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
import unittest

import numpy as np

from workbench.server import geometry as G

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
QUICK = os.path.join(ROOT, "examples/quickstart/quickstart.step")
QUICK_TOML = os.path.join(ROOT, "examples/quickstart/quickstart.toml")
ENC_SRC = os.path.join(ROOT, "examples/phase10/enclosure/enclosure_source.step")
ENC_INT = os.path.join(ROOT, "examples/phase10/enclosure/enclosure_interior.step")
DEMO = os.path.join(ROOT, "workbench/examples/enclosure/enclosure")
DEMO_INT_JSON = os.path.join(DEMO, "enclosure_interior.json")

_TMP = None


def setUpModule():
    global _TMP
    _TMP = tempfile.mkdtemp(prefix="wb-geom-")


def tearDownModule():
    if _TMP:
        shutil.rmtree(_TMP, ignore_errors=True)


# =============================================================================================
# helpers
# =============================================================================================

def printed_selectors(paths):
    """The selectors `motioncheck parts FILE...` prints (same entry point as bin/motioncheck, run in-process)."""
    from motioncheck.cli import main
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = main(["parts", *paths])
    assert rc == 0, buf.getvalue()
    sels = []
    for ln in buf.getvalue().splitlines():
        m = re.match(r"^  (.+?)  \((\d+)\)  \[", ln)
        if m:
            sels.append(m.group(1))
    assert sels, buf.getvalue()
    return sels


def walk(node):
    yield node
    for c in node["children"]:
        yield from walk(c)


def fresh(paths):
    """A separate, never-meshed Assembly from the checker's loader."""
    from motioncheck.step_loader import load_steps
    return load_steps(list(paths))


def explorer_faces(shape):
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    face = getattr(TopoDS, "Face_s", None) or TopoDS.Face
    out = []
    e = TopExp_Explorer(shape, TopAbs_FACE)
    while e.More():
        out.append(face(e.Current()))
        e.Next()
    return out


def mesh_arrays(s):
    P = G.decode(s["positions"], "<f4").reshape(-1, 3).astype(np.float64)
    N = G.decode(s["normals"], "<f4").reshape(-1, 3).astype(np.float64)
    I = G.decode(s["indices"], "<u4").astype(np.int64)
    E = G.decode(s["edges"], "<f4").reshape(-1, 3).astype(np.float64)
    return P, N, I, E


def face_refs(obj, path="$"):
    """Every {solid, face_index: int} object in a result JSON, with its JSON path."""
    if isinstance(obj, dict):
        if isinstance(obj.get("solid"), str) and isinstance(obj.get("face_index"), int) \
                and not isinstance(obj.get("face_index"), bool):
            yield path, obj
        for k, v in obj.items():
            yield from face_refs(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from face_refs(v, f"{path}[{i}]")


def is_datum_ref(path):
    """motioncheck/datums.py numbers faces from 0 (its own _faces enumerates from 0), unlike every other face
    reference (motioncheck.seat._faces_of, from 1). Those references are checked separately (test below)."""
    return ".datums[" in path and (path.endswith(".measured_on") or ".candidates[" in path)


def make_nested_step(path):
    """Nested, rotated sub-assemblies, duplicate labels, a multi-solid part and a surface-only body."""
    import build123d as bd
    MIN = (bd.Align.MIN, bd.Align.MIN, bd.Align.MIN)

    def box(label, x, y, z, dx, dy, dz):
        b = bd.Box(dx, dy, dz, align=MIN).moved(bd.Location((x, y, z)))
        b.label = label
        return b
    leg1, leg2 = box("leg", 0, 0, 0, 2, 2, 10), box("leg", 8, 0, 0, 2, 2, 10)
    pin = bd.Cylinder(1.5, 12).moved(bd.Location((5, 5, 6)))
    pin.label = "pin"
    ball = bd.Sphere(2).moved(bd.Location((5, 5, 14)))
    ball.label = "ball"
    frame = bd.Compound(children=[leg1, leg2, pin, ball])
    frame.label = "frame"
    frame.location = bd.Location((40, 10, 5), (0, 0, 30))
    hw = bd.Compound(children=[box("nut", 0, 0, 0, 3, 3, 2)])
    hw.label = "hw"
    hw.location = bd.Location((0, 0, 20), (90, 0, 0))
    kit = bd.Compound(children=[hw, box("washer", 5, 5, 0, 1, 1, 1)])
    kit.label = "kit"
    kit.location = bd.Location((-20, 0, 0), (0, 0, 45))
    pair = bd.Compound([bd.Box(4, 4, 4).moved(bd.Location((0, -20, 2))),
                        bd.Cone(3, 1, 5).moved(bd.Location((10, -20, 2)))])
    pair.label = "pair"
    torus = bd.Torus(6, 1).moved(bd.Location((0, 30, 0)))
    torus.label = "ring"
    sheet = bd.Face.make_rect(6, 6).moved(bd.Location((0, 0, 50)))
    sheet.label = "sheet"
    top = bd.Compound(children=[frame, kit, pair, torus, box("lid", -10, -10, 30, 60, 40, 2), sheet])
    top.label = "top"
    bd.export_step(top, path, timestamp="2026-01-01T00:00:00")
    return path


# =============================================================================================
# A2: tree, selectors, solid keys, solid metadata
# =============================================================================================

class TreeMixin:
    PATHS: list = []

    @classmethod
    def setUpClass(cls):
        cls.info = G.load_model(cls.PATHS)
        cls.mid = cls.info["model_id"]
        cls.asm = fresh(cls.PATHS)

    def test_info_is_json(self):
        json.dumps(self.info)
        for k in ("model_id", "files", "root", "solids", "non_solid", "load_check", "bbox_mm", "tessellation",
                  "warnings", "seconds"):
            self.assertIn(k, self.info)
        t = self.info["tessellation"]
        self.assertEqual(t["note"], "display mesh; not used for verdicts")
        self.assertTrue(0.005 <= t["linear_deflection_mm"] <= 0.2)
        self.assertAlmostEqual(t["angular_deflection_rad"], 0.3)
        self.assertEqual([f["slot"] for f in self.info["files"]], list(range(1, len(self.PATHS) + 1)))
        for f, p in zip(self.info["files"], self.PATHS):
            self.assertEqual(f["path"], os.path.abspath(p))
            self.assertEqual(f["sha256"], G._sha256(p))
            self.assertEqual(f["solids"], sum(1 for lf in self.asm.leaves if lf.slot == f["slot"]))

    def test_every_printed_selector_is_in_the_tree(self):
        tree_sels = {n["selector"] for n in walk(self.info["root"]) if n["selector"] is not None}
        for s in printed_selectors(self.PATHS):
            self.assertIn(s, tree_sels)

    def test_tree_nodes_match_checker_selection(self):
        from motioncheck.project_types import solid_key
        seen_parts = {}
        for n in walk(self.info["root"]):
            if n["kind"] in ("file",) or n["id"] == "root":
                self.assertIsNone(n["selector"])
                continue
            self.assertEqual(n["selector"], self.asm.selector_for(n["slot"], n["path"]))
            got = [solid_key(lf) for lf in self.asm.resolve(n["selector"], single=True)]
            self.assertEqual(sorted(got), sorted(n["solids"]), n["id"])
            if n["kind"] == "part":
                for k in n["solids"]:
                    self.assertNotIn(k, seen_parts, f"{k} is in two part nodes")
                    seen_parts[k] = n["id"]
                self.assertTrue(all(lf.node_path == n["path"] for lf in self.asm.leaves
                                    if solid_key(lf) in n["solids"]))
            for c in n["children"]:
                self.assertTrue(c["path"].startswith(n["path"] + "/"), (n["path"], c["path"]))
        self.assertEqual(sorted(seen_parts), sorted(solid_key(lf) for lf in self.asm.leaves))

    def test_solid_keys_and_metadata(self):
        from OCP.BRepGProp import BRepGProp
        from OCP.GProp import GProp_GProps
        from motioncheck.project_types import solid_key
        self.assertEqual([s["key"] for s in self.info["solids"]], [solid_key(lf) for lf in self.asm.leaves])
        for s, lf in zip(self.info["solids"], self.asm.leaves):
            self.assertEqual((s["slot"], s["path"], s["label"], s["node_path"]),
                             (lf.slot, lf.path, lf.label, lf.node_path))
            self.assertEqual(s["selector"], self.asm.selector_for(lf.slot, lf.node_path))
            self.assertEqual(s["faces"], len(explorer_faces(lf.shape)))
            p = GProp_GProps()
            BRepGProp.VolumeProperties_s(lf.shape, p)
            self.assertAlmostEqual(s["volume_mm3"], p.Mass(), delta=1e-9 * max(1.0, abs(p.Mass())))
            c = p.CentreOfMass()
            np.testing.assert_allclose(s["centroid_mm"], [c.X(), c.Y(), c.Z()], atol=1e-9)
            self.assertEqual(s["bbox_mm"], G.exact_bbox(lf.shape))
            for i in range(3):
                self.assertLessEqual(self.info["bbox_mm"][i], s["bbox_mm"][i])
                self.assertGreaterEqual(self.info["bbox_mm"][i + 3], s["bbox_mm"][i + 3])


class TestTreeQuickstart(TreeMixin, unittest.TestCase):
    PATHS = [QUICK]


class TestTreeEnclosureTwoFiles(TreeMixin, unittest.TestCase):
    PATHS = [ENC_SRC, ENC_INT]

    def test_two_slots_are_prefixed(self):
        sels = {n["selector"] for n in walk(self.info["root"])}
        self.assertIn("@1:door", sels)
        self.assertIn("@2:door", sels)
        self.assertEqual([c["kind"] for c in self.info["root"]["children"]], ["file", "file"])
        self.assertTrue(self.info["load_check"]["ok"])


class TestTreeEnclosureInterior(TreeMixin, unittest.TestCase):
    PATHS = [ENC_INT]


class TestTreeNested(TreeMixin, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.PATHS = [make_nested_step(os.path.join(_TMP, "nested.step"))]
        super().setUpClass()

    def test_nested_kinds_multisolid_and_non_solid(self):
        nodes = {n["id"]: n for n in walk(self.info["root"])}
        self.assertEqual(nodes["@1:frame"]["kind"], "assembly")
        self.assertEqual(nodes["@1:kit/hw"]["kind"], "assembly")
        self.assertEqual(nodes["@1:kit/hw/nut"]["kind"], "part")
        self.assertEqual(nodes["@1:frame/leg[2]"]["selector"], "frame/leg[2]")
        self.assertEqual(nodes["@1:pair"]["solids"], ["@1:pair", "@1:pair#1"])
        self.assertEqual(nodes["@1:pair"]["kind"], "part")
        self.assertEqual(sorted(nodes["@1:kit"]["solids"]), ["@1:kit/hw/nut", "@1:kit/washer"])
        keys = [s["key"] for s in self.info["solids"]]
        self.assertIn("@1:pair#1", keys)
        self.assertEqual(self.info["non_solid"], ["sheet"])
        self.assertTrue(any("sheet" in w for w in self.info["warnings"]))


# =============================================================================================
# 3.2: the display mesh and its exact face mapping
# =============================================================================================

class MeshMixin:
    PATHS: list = []

    @classmethod
    def setUpClass(cls):
        cls.info = G.load_model(cls.PATHS)
        cls.mid = cls.info["model_id"]
        cls.bundle = G.mesh_bundle(cls.mid)
        cls.defl = cls.info["tessellation"]["linear_deflection_mm"]
        cls.asm = fresh(cls.PATHS)

    def test_bundle_structure(self):
        json.dumps(self.bundle)
        self.assertEqual(self.bundle["model_id"], self.mid)
        self.assertEqual([s["key"] for s in self.bundle["solids"]], [s["key"] for s in self.info["solids"]])
        for s, meta in zip(self.bundle["solids"], self.info["solids"]):
            P, N, I, E = mesh_arrays(s)
            self.assertEqual(len(P), len(N))
            self.assertEqual(len(I) % 3, 0)
            self.assertEqual(len(E) % 2, 0)
            self.assertTrue(len(I) == 0 or I.max() < len(P))
            self.assertEqual([f["face_index"] for f in s["faces"]], list(range(1, meta["faces"] + 1)))
            pos = 0
            for f in s["faces"]:
                self.assertEqual(f["start"], pos)
                self.assertEqual(f["count"] % 3, 0)
                self.assertGreater(f["count"], 0, f"{s['key']} face {f['face_index']} has no triangles")
                self.assertIn(f["surface"], ("plane", "cylinder", "cone", "sphere", "torus", "bspline", "other"))
                pos += f["count"]
            self.assertEqual(pos, len(I))
            np.testing.assert_allclose(np.linalg.norm(N, axis=1), 1.0, atol=1e-5)

    def test_face_vertices_lie_in_exact_face_bbox(self):
        """Face mapping (SPEC 3.2): the vertices of mesh face i lie in the exact bbox of explorer face i."""
        from motioncheck.project_types import solid_key
        tol = self.defl + 1e-5
        by_key = {s["key"]: s for s in self.bundle["solids"]}
        for lf in self.asm.leaves:
            s = by_key[solid_key(lf)]
            P, _N, I, _E = mesh_arrays(s)
            faces = explorer_faces(lf.shape)
            self.assertEqual(len(faces), len(s["faces"]))
            for fe, face in zip(s["faces"], faces):
                V = P[I[fe["start"]:fe["start"] + fe["count"]]]
                bb = np.array(G.exact_bbox(face))
                self.assertTrue(np.all(V >= bb[:3] - tol) and np.all(V <= bb[3:] + tol),
                                f"{s['key']} face {fe['face_index']}: mesh outside its exact bbox")
                self.assertEqual(fe["surface"], G.surface_kind(face))

    def test_orientation_normals_and_volume(self):
        """Winding is outward (divergence-theorem volume > 0 and close to the exact volume), vertex normals agree with
        triangle normals, and on planar faces they equal the checker's outward plane normal."""
        from motioncheck.seat import _plane_of
        from motioncheck.project_types import solid_key
        by_key = {s["key"]: s for s in self.bundle["solids"]}
        meta = {s["key"]: s for s in self.info["solids"]}
        for lf in self.asm.leaves:
            key = solid_key(lf)
            s = by_key[key]
            P, N, I, _E = mesh_arrays(s)
            T = I.reshape(-1, 3)
            a, b, c = P[T[:, 0]], P[T[:, 1]], P[T[:, 2]]
            cr = np.cross(b - a, c - a)
            vol = float(np.einsum("ij,ij->i", a, cr).sum() / 6.0)
            exact = meta[key]["volume_mm3"]
            area = float(np.linalg.norm(cr, axis=1).sum() / 2.0)
            self.assertGreater(vol, 0.0, key)
            self.assertLessEqual(abs(vol - exact), 2.0 * self.defl * area + 1e-6, (key, vol, exact))
            # vertex normals vs triangle normals (per vertex of each non-degenerate triangle)
            ok = np.linalg.norm(cr, axis=1) > 1e-12
            tn = cr[ok] / np.linalg.norm(cr[ok], axis=1)[:, None]
            for j in range(3):
                d = np.einsum("ij,ij->i", tn, N[T[ok, j]])
                self.assertGreater(float(np.mean(d > 0.0)), 0.99, key)
            for fe, face in zip(s["faces"], explorer_faces(lf.shape)):
                pl = _plane_of(face)
                if pl is None:
                    continue
                idx = np.unique(I[fe["start"]:fe["start"] + fe["count"]])
                np.testing.assert_allclose(N[idx], np.tile(pl[0], (len(idx), 1)), atol=1e-5)

    def test_edges_lie_on_the_solid(self):
        by_key = {s["key"]: s for s in self.bundle["solids"]}
        for meta in self.info["solids"]:
            s = by_key[meta["key"]]
            _P, _N, _I, E = mesh_arrays(s)
            if any(f["surface"] == "plane" for f in s["faces"]):
                self.assertGreater(s["edge_count"], 0, meta["key"])
            else:       # a sphere or torus has only seam and degenerate edges: nothing to draw
                self.assertGreaterEqual(s["edge_count"], 0)
            self.assertEqual(s["segment_count"] * 2, len(E))
            bb = np.array(meta["bbox_mm"])
            tol = self.defl + 1e-5
            self.assertTrue(np.all(E >= bb[:3] - tol) and np.all(E <= bb[3:] + tol), meta["key"])

    def test_meshes_removed_from_the_exact_shapes(self):
        """Tessellation is display only: after loading, the B-rep used for exact queries carries no triangulation."""
        from OCP.BRep import BRep_Tool
        from OCP.TopLoc import TopLoc_Location
        m = G.get_model(self.mid)
        for key in m.leaves:
            for f in m.faces_of(key):
                self.assertIsNone(BRep_Tool.Triangulation_s(f, TopLoc_Location()), key)


class TestMeshQuickstart(MeshMixin, unittest.TestCase):
    PATHS = [QUICK]


class TestMeshEnclosure(MeshMixin, unittest.TestCase):
    PATHS = [ENC_SRC, ENC_INT]


class TestMeshNested(MeshMixin, unittest.TestCase):
    """Rotated nested placements, a multi-solid part, cone, sphere and torus faces."""

    @classmethod
    def setUpClass(cls):
        p = os.path.join(_TMP, "nested_mesh.step")
        if not os.path.exists(p):
            make_nested_step(p)
        cls.PATHS = [p]
        super().setUpClass()


# =============================================================================================
# A3: face references inside result JSON written by the checker
# =============================================================================================

def here(path):
    """The STEP file a shipped example result was made from: beside the result now, not where it was recorded."""
    return path if os.path.isfile(path) else os.path.join(DEMO, os.path.basename(path))


class FaceRefMixin:
    def check_refs(self, result):
        files = [here(x["file"]) for x in sorted(result["inputs"], key=lambda x: x["slot"])]
        info = G.load_model(files)
        mid = info["model_id"]
        defl = info["tessellation"]["linear_deflection_mm"]
        sol = {s["key"]: s for s in G.mesh_bundle(mid)["solids"]}
        n = typed = 0
        for path, ref in face_refs(result):
            if is_datum_ref(path):
                continue
            n += 1
            fi = G.face_info(mid, ref["solid"], ref["face_index"])
            s = sol[ref["solid"]]
            fe = s["faces"][ref["face_index"] - 1]
            self.assertEqual(fe["face_index"], ref["face_index"])
            P, _N, I, _E = mesh_arrays(s)
            V = P[I[fe["start"]:fe["start"] + fe["count"]]]
            self.assertGreater(len(V), 0, path)
            c = np.array(fi["centroid_mm"])
            self.assertTrue(np.all(c >= V.min(0) - defl - 1e-6) and np.all(c <= V.max(0) + defl + 1e-6),
                            f"{path}: exact centroid {c} outside mesh face {ref}")
            if ref.get("surface") is not None:
                typed += 1
                self.assertEqual(ref["surface"], fi["checker_surface"], path)
            if ref.get("area_mm2") is not None:
                self.assertAlmostEqual(ref["area_mm2"], fi["area_mm2"], delta=1e-5, msg=path)
            if ref.get("bbox_mm") is not None:
                np.testing.assert_allclose(ref["bbox_mm"], fi["bbox_mm"], atol=1e-3, err_msg=path)
            if ref.get("normal") is not None:
                np.testing.assert_allclose(ref["normal"], fi["plane"]["normal"], atol=1e-9, err_msg=path)
            if ref.get("radius_mm") is not None and "cylinder" in fi:
                self.assertAlmostEqual(ref["radius_mm"], fi["cylinder"]["radius_mm"], delta=1e-6, msg=path)
        return mid, n, typed


class TestEnclosureResultFaceRefs(FaceRefMixin, unittest.TestCase):
    def test_enclosure_interior_refs(self):
        with open(DEMO_INT_JSON) as fh:
            res = json.load(fh)
        mid, n, typed = self.check_refs(res)
        self.assertGreaterEqual(n, 20)
        self.assertGreaterEqual(typed, 3)
        fb = res["procedures"][0]["first_blocked"]["where"]["faces"]
        self.assertEqual((fb["moving"]["solid"], fb["moving"]["face_index"]), ("@1:door", 2))
        self.assertEqual((fb["base"]["solid"], fb["base"]["face_index"]), ("@1:enclosure", 17))
        G.face_info(mid, "@1:door", 2)
        G.face_info(mid, "@1:enclosure", 17)
        hp = G.face_info(mid, "@1:hinge_pin", 1)
        self.assertEqual(hp["surface"], "cylinder")
        self.assertEqual(hp["checker_surface"], "cylinder")
        self.assertAlmostEqual(hp["cylinder"]["radius_mm"], 1.5, places=9)
        np.testing.assert_allclose(hp["cylinder"]["axis_direction"], [0, 0, 1], atol=1e-12)
        np.testing.assert_allclose(hp["cylinder"]["axis_point_mm"][:2], [125.0, -2.0], atol=1e-9)
        self.assertTrue(hp["cylinder"]["convex"])
        self.assertAlmostEqual(hp["area_mm2"], 848.230016, places=5)

    def test_all_demo_project_results(self):
        import glob
        count = 0
        for fn in sorted(glob.glob(os.path.join(DEMO, "*.json"))):
            with open(fn) as fh:
                res = json.load(fh)
            if res.get("kind") != "motioncheck.project_result":
                continue
            _mid, n, _t = self.check_refs(res)
            self.assertGreater(n, 0, fn)
            count += 1
        self.assertGreaterEqual(count, 5)

    def test_datum_face_index_is_zero_based(self):
        """Documents a checker convention mismatch: datums.measured_on.face_index counts from 0
        (motioncheck/datums.py `_faces`), every other face reference from 1. The screw datums of this result read
        face 0 (the radius-2.75 cylinder) and face 2 (the plane at y=42.6 with outward normal -y): those are faces 1
        and 3 in the 1-based numbering of the mesh and of face_info."""
        with open(DEMO_INT_JSON) as fh:
            res = json.load(fh)
        info = G.load_model([here(x["file"]) for x in res["inputs"]])
        mid = info["model_id"]
        datums = res["procedures"][0]["operations"][1]["datums"]
        ax, pl = datums[0], datums[1]
        self.assertEqual((ax["measured_on"]["face_index"], pl["measured_on"]["face_index"]), (0, 2))
        f1 = G.face_info(mid, "@1:screw", ax["measured_on"]["face_index"] + 1)
        self.assertEqual(f1["surface"], "cylinder")
        self.assertAlmostEqual(f1["cylinder"]["radius_mm"], ax["measured_on"]["radius_mm"], places=9)
        f3 = G.face_info(mid, "@1:screw", pl["measured_on"]["face_index"] + 1)
        np.testing.assert_allclose(f3["plane"]["normal"], pl["normal"], atol=1e-12)
        self.assertAlmostEqual(f3["plane"]["point_mm"][1], pl["point_mm"][1], places=9)
        f2 = G.face_info(mid, "@1:screw", 2)           # the 1-based reading would name a different face
        self.assertGreater(np.linalg.norm(np.subtract(f2["plane"]["normal"], pl["normal"])), 1.0)


class TestQuickstartResultFaceRefs(FaceRefMixin, unittest.TestCase):
    """Runs the checker on the quick example (about 2 s) and resolves every face reference of its result."""

    def test_quickstart_refs(self):
        out = os.path.join(_TMP, "qs", "result.json")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        r = subprocess.run([os.path.join(ROOT, "bin", "motioncheck"), "project", "check", QUICK_TOML, "--out", out],
                           capture_output=True, text=True, timeout=600)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)      # expected FAIL (examples/quickstart/expected.json)
        with open(out) as fh:
            res = json.load(fh)
        self.assertEqual(res["verdict"]["overall"] if isinstance(res["verdict"], dict) else res["verdict"], "FAIL")
        _mid, n, typed = self.check_refs(res)
        self.assertGreaterEqual(n, 40)
        self.assertGreaterEqual(typed, 4)


# =============================================================================================
# face_info
# =============================================================================================

class TestFaceInfo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.info = G.load_model([ENC_INT])
        cls.mid = cls.info["model_id"]
        cls.asm = fresh([ENC_INT])

    def test_matches_fresh_exact_queries(self):
        from OCP.BRepGProp import BRepGProp
        from OCP.GProp import GProp_GProps
        from motioncheck.seat import _plane_of, _surface_name
        from motioncheck.project_types import solid_key
        for lf in self.asm.leaves:
            for i, f in enumerate(explorer_faces(lf.shape), 1):
                fi = G.face_info(self.mid, solid_key(lf), i)
                json.dumps(fi)
                self.assertEqual(fi["method"], "exact B-rep")
                self.assertEqual(fi["checker_surface"], _surface_name(f))
                p = GProp_GProps()
                BRepGProp.SurfaceProperties_s(f, p)
                self.assertAlmostEqual(fi["area_mm2"], p.Mass(), delta=1e-9 * max(1.0, p.Mass()))
                self.assertEqual(fi["bbox_mm"], G.exact_bbox(f))
                pl = _plane_of(f)
                if pl is not None:
                    self.assertEqual(fi["surface"], "plane")
                    np.testing.assert_allclose(fi["plane"]["normal"], pl[0], atol=0)
                    self.assertAlmostEqual(fi["plane"]["offset_mm"], float(np.dot(pl[0], pl[1])), places=12)

    def test_nested_surface_params(self):
        p = os.path.join(_TMP, "nested_fi.step")
        make_nested_step(p)
        mid = G.load_model([p])["model_id"]
        kinds = {}
        m = G.get_model(mid)
        for key in m.leaves:
            for i in range(1, len(m.faces_of(key)) + 1):
                fi = G.face_info(mid, key, i)
                kinds.setdefault(fi["surface"], fi)
        self.assertTrue({"plane", "cylinder", "cone", "sphere", "torus"} <= set(kinds), set(kinds))
        self.assertAlmostEqual(kinds["sphere"]["sphere"]["radius_mm"], 2.0, places=9)
        self.assertAlmostEqual(kinds["torus"]["torus"]["major_radius_mm"], 6.0, places=9)
        self.assertAlmostEqual(kinds["torus"]["torus"]["minor_radius_mm"], 1.0, places=9)
        self.assertIn("half_angle_deg", kinds["cone"]["cone"])
        self.assertAlmostEqual(kinds["cylinder"]["cylinder"]["radius_mm"], 1.5, places=9)
        # the pin sits in the frame rotated 30 deg about z: its axis stays +-z, its point is placed
        pin = G.face_info(mid, "@1:frame/pin", 1)
        self.assertEqual(pin["surface"], "cylinder")
        self.assertAlmostEqual(abs(pin["cylinder"]["axis_direction"][2]), 1.0, places=12)
        c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
        want = [40 + 5 * c - 5 * s, 10 + 5 * s + 5 * c]
        np.testing.assert_allclose(pin["cylinder"]["axis_point_mm"][:2], want, atol=1e-9)


# =============================================================================================
# cache, errors, threads
# =============================================================================================

class TestCacheAndErrors(unittest.TestCase):
    def test_model_id_is_stable_and_cached(self):
        a = G.load_model([QUICK])
        b = G.load_model([os.path.relpath(QUICK)] if os.getcwd() == ROOT else [QUICK])
        self.assertEqual(a["model_id"], b["model_id"])
        self.assertTrue(b["cached"])
        self.assertEqual(a["root"], b["root"])
        self.assertIs(G.mesh_bundle(a["model_id"]), G.mesh_bundle(b["model_id"]))
        c = G.load_model([ENC_SRC, ENC_INT])
        d = G.load_model([ENC_INT, ENC_SRC])
        self.assertNotEqual(c["model_id"], d["model_id"])     # slots follow the order of the files

    def test_eviction(self):
        old = G.MAX_MODELS
        try:
            G.MAX_MODELS = 1
            G.clear_cache()            # Phase 15: independent of what earlier tests left in the shared model cache
            a = G.load_model([QUICK])["model_id"]
            G.load_model([ENC_INT])
            with self.assertRaises(LookupError):
                G.mesh_bundle(a)
        finally:
            G.MAX_MODELS = old

    def test_bad_input(self):
        mid = G.load_model([ENC_INT])["model_id"]
        with self.assertRaises(ValueError):
            G.load_model([])
        with self.assertRaises(ValueError):
            G.load_model([3])
        with self.assertRaises(LookupError):
            G.load_model([os.path.join(_TMP, "missing.step")])
        junk = os.path.join(_TMP, "junk.step")
        with open(junk, "w") as fh:
            fh.write("this is not a STEP file\n")
        with self.assertRaises(ValueError):
            G.load_model([junk])
        with self.assertRaises(LookupError):
            G.mesh_bundle("nope")
        with self.assertRaises(LookupError):
            G.face_info("nope", "@1:door", 1)
        with self.assertRaises(LookupError):
            G.face_info(mid, "@1:nothing", 1)
        with self.assertRaises(LookupError):
            G.face_info(mid, "door", 1)                 # a selector is not a solid key
        with self.assertRaises(LookupError):
            G.face_info(mid, "@1:door", 0)
        with self.assertRaises(LookupError):
            G.face_info(mid, "@1:door", 12)             # the door has 11 faces
        with self.assertRaises(ValueError):
            G.face_info(mid, "@1:door", "2")
        with self.assertRaises(ValueError):
            G.face_info(mid, "@1:door", 1.5)
        with self.assertRaises(ValueError):
            G.face_info(mid, "@1:door", True)
        with self.assertRaises(ValueError):
            G.face_info(mid, None, 1)
        self.assertEqual(G.face_info(mid, "@1:door", 11)["face_index"], 11)
        self.assertEqual(G.get_leaf(mid, "@1:door").path, "door")

    def test_face_that_fails_to_mesh_keeps_its_entry(self):
        """SPEC 3.2: a face without triangles keeps its entry with count 0 plus a ModelInfo warning."""
        p = os.path.join(_TMP, "nested_fail.step")
        make_nested_step(p)
        mid = G.model_id_for([G._sha256(p)])
        with G.LOCK:
            G._CACHE.pop(mid, None)
        real = G.BRep_Tool
        target = {"n": 0}

        class Shim:
            def __getattr__(self, name):
                return getattr(real, name)

            @staticmethod
            def Triangulation_s(face, loc):
                target["n"] += 1
                return None if target["n"] == 3 else real.Triangulation_s(face, loc)
        try:
            G.BRep_Tool = Shim()
            info = G.load_model([p])
        finally:
            G.BRep_Tool = real
        self.assertEqual(info["model_id"], mid)
        first = G.mesh_bundle(mid)["solids"][0]
        self.assertEqual(first["faces"][2]["face_index"], 3)
        self.assertEqual(first["faces"][2]["count"], 0)
        self.assertEqual(len(first["faces"]), info["solids"][0]["faces"])
        self.assertTrue(any(first["key"] in w and "face(s) 3" in w for w in info["warnings"]), info["warnings"])
        self.assertGreater(first["edge_count"], 0)       # its edges are still drawn (discretised from the curves)
        with G.LOCK:
            G._CACHE.pop(mid, None)                     # leave no half-meshed model behind for other tests

    def test_threads(self):
        mid = G.load_model([ENC_INT])["model_id"]
        want = [G.face_info(mid, "@1:enclosure", i)["area_mm2"] for i in range(1, 29)]
        errs, got = [], {}

        def work(t):
            try:
                got[t] = [G.face_info(mid, "@1:enclosure", i)["area_mm2"] for i in range(1, 29)]
                G.load_model([ENC_INT])
            except Exception as e:  # noqa: BLE001
                errs.append(e)
        ths = [threading.Thread(target=work, args=(t,)) for t in range(6)]
        for t in ths:
            t.start()
        for t in ths:
            t.join()
        self.assertEqual(errs, [])
        for v in got.values():
            self.assertEqual(v, want)


if __name__ == "__main__":
    unittest.main()
