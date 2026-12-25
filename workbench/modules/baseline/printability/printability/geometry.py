"""Read a selected part without healing or persisting input. World coordinates in mm."""
import hashlib
import io
import re
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

MAX_TRIANGLES = 220_000
MAX_BYTES = 32 << 20
DEFLECTION = .025
SCALES = {"micron": .001, "millimeter": 1, "centimeter": 10,
          "inch": 25.4, "foot": 304.8, "meter": 1000}


def read_stl(data, units):
    if units not in ("mm", "in", "cm", "m"):
        raise ValueError("STL is unitless. Declare mm, in, cm or m.")
    n = int.from_bytes(data[80:84], "little")
    if len(data) == 84 + 50*n:
        dtype = np.dtype([("n", "<3f"), ("t", "<9f"), ("attrib", "<u2")])
        triangles = np.frombuffer(data, dtype=dtype, offset=84)["t"].astype(float)
    else:
        text = data.decode("ascii").lower()
        pts = re.findall(r"^\s*vertex\s+(\S+)\s+(\S+)\s+(\S+)\s*$", text, re.M)
        if not pts or len(pts) != 3*text.count("endfacet") or "endsolid" not in text:
            raise ValueError("Malformed STL")
        triangles = np.array(pts, dtype=float)
    scale = dict(mm=1, cm=10, m=1000, **{"in": 25.4})[units]
    return triangles.reshape(-1, 3, 3)*scale, {"units": "STL declared " + units, "parts": ["STL mesh"]}


def transform(s):
    m = np.eye(4)
    if s:
        m[:, :3] = np.array(s.split(), dtype=float).reshape(4, 3)
    if not np.isfinite(m).all() or abs(np.linalg.det(m)) < 1e-14:
        raise ValueError("Singular 3MF transform")
    return m


def read_3mf(data, index):
    # Resolve production-extension components directly inside the archive, never extract.
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if len(z.filelist) > 2048 or sum(i.file_size for i in z.filelist) > 128 << 20:
            raise ValueError("Oversize 3MF")
        docs = {}
        def doc(name):
            if name not in docs:
                xml = z.read(name)
                if b"<!DOCTYPE" in xml.upper() or b"\x00" in xml:
                    raise ValueError("Unsupported 3MF XML")
                root = ET.fromstring(xml)
                scale = SCALES[root.get("unit", "millimeter")]
                docs[name] = root, scale, {o.get("id"):o for o in root.findall("{*}resources/{*}object")}
            return docs[name]
        main = "3D/3dmodel.model"
        root, scale, objects = doc(main)
        items = root.findall("{*}build/{*}item")
        if not 0 <= index < len(items):
            raise ValueError("No such 3MF build item")
        names = [f"Item {i+1} · " + (objects[it.get("objectid")].get("name") or
                 "object "+it.get("objectid")) for i,it in enumerate(items)]
        pieces = []
        visits = total = 0
        def visit(item, filename, parent, depth):
            nonlocal visits, total
            visits += 1
            if depth > 12 or visits > 512:
                raise ValueError("Excessive component nesting")
            path = next((v.lstrip("/") for k,v in item.attrib.items() if k.endswith("}path")), filename)
            _, local, objs = doc(path)
            if local != scale:
                raise ValueError("Mixed units across 3MF components")
            obj = objs[item.get("objectid")]
            m = transform(item.get("transform")) @ parent
            mesh = obj.find("{*}mesh")
            if mesh is None:
                comps = obj.findall("{*}components/{*}component")
                if not comps:
                    raise ValueError("Unsupported 3MF object")
                for c in comps:
                    visit(c, path, m, depth+1)
                return
            pts = np.array([[v.get(k) for k in "xyz"] for v in mesh.find("{*}vertices")], dtype=float)
            ind = np.array([[t.get(k) for k in ("v1","v2","v3")] for t in mesh.find("{*}triangles")], dtype=int)
            total += len(ind)
            if total > MAX_TRIANGLES or ind.min() < 0 or ind.max() >= len(pts):
                raise ValueError("Invalid or excessive 3MF indices")
            if np.linalg.det(m) < 0:
                ind = ind[:, ::-1]
            pieces.append(((pts @ m[:3,:3]+m[3,:3])*scale)[ind])
        visit(items[index], main, np.eye(4), 0)
        return np.concatenate(pieces), {"units":"3MF "+root.get("unit", "millimeter"),
            "parts":names, "components":len(pieces), "buildTransform":transform(items[index].get("transform")).tolist()}


def read_step(data, index):
    from OCP.collections import Sequence_TCollection_AsciiString as Seq
    from OCP.STEPControl import STEPControl_Reader
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID, TopAbs_REVERSED
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    from OCP.TopLoc import TopLoc_Location
    from OCP.BRep import BRep_Tool
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepBndLib import BRepBndLib
    from OCP.Bnd import Bnd_Box
    from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Plane
    from OCP.BRepTools import BRepTools
    reader = STEPControl_Reader()
    with tempfile.TemporaryDirectory(prefix="mc-step-") as d:
        f = Path(d)/"input.step"
        f.write_bytes(data)
        if reader.ReadFile(str(f)) != IFSelect_RetDone:
            raise ValueError("OCCT could not read STEP")
        lengths = Seq()
        reader.FileUnits(lengths, Seq(), Seq())
        units = [lengths.Value(i+1).ToCString() for i in range(lengths.Length())]
        if not units or len(set(units)) != 1:
            raise ValueError("Missing or mixed STEP length units")
        roots = reader.NbRootsForTransfer()
        if reader.TransferRoots() != roots:
            raise ValueError("Incomplete STEP root transfer")
    def explore(shape, kind):
        it = TopExp_Explorer(shape,kind)
        while it.More():
            yield it.Current()
            it.Next()
    shape = reader.OneShape()
    solids = list(explore(shape, TopAbs_SOLID))
    if not 0 <= index < len(solids):
        raise ValueError("No such STEP solid. Supply a closed solid.")
    body = solids[index]
    valid = bool(BRepCheck_Analyzer(body).IsValid())
    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(body, box, False, False)
    if not BRepMesh_IncrementalMesh(body, DEFLECTION, False, .16, False).IsDone():
        raise ValueError("Tessellation failed")
    ts, ids, kinds, cylinders = [], [], [], []
    for fid, raw in enumerate(explore(body,TopAbs_FACE),1):
        face = TopoDS.Face(raw)
        loc = TopLoc_Location()
        mesh = BRep_Tool.Triangulation_s(face, loc)
        if mesh is None or not mesh.NbTriangles():
            raise ValueError(f"Incomplete mesh on STEP face {fid}")
        xf = loc.Transformation()
        pts = np.asarray([mesh.Node(i+1).Transformed(xf).Coord() for i in range(mesh.NbNodes())])
        idx = np.array([mesh.Triangle(i+1).Get() for i in range(mesh.NbTriangles())])-1
        if face.Orientation() == TopAbs_REVERSED:
            idx = idx[:,::-1]
        ts.append(pts[idx])
        ids.extend([fid]*len(idx))
        if len(ids) > MAX_TRIANGLES:
            raise ValueError("STEP tessellation exceeds triangle limit")
        surf = BRepAdaptor_Surface(face)
        kind = surf.GetType()
        kinds.append("plane" if kind == GeomAbs_Plane else "cylinder" if kind == GeomAbs_Cylinder else "other")
        if kind == GeomAbs_Cylinder:
            cyl = surf.Cylinder()
            axis = np.array(cyl.Axis().Direction().Coord())
            center = np.array(cyl.Location().Coord())
            u,v,_,_ = BRepTools.UVBounds_s(face)
            cylinders.append(dict(face=fid, axis=axis, center=center, radius=cyl.Radius(), sweep=v-u))
    return np.concatenate(ts), dict(units="STEP "+str(units[0])+" → mm", validSolid=valid, roots=roots,
            parts=[f"Solid {i+1}" for i in range(len(solids))], boundsCAD=list(box.CornerMin().Coord())+list(box.CornerMax().Coord()),
            sourceFace=np.array(ids), kinds=kinds, cylinders=cylinders, deflection=DEFLECTION,
            angular=.16, sourceFaces=len(kinds), totalFileFaces=sum(1 for _ in explore(shape,TopAbs_FACE)))


def components(n, edges):
    if not len(edges):
        return np.arange(n)
    graph = coo_matrix((np.ones(len(edges), dtype=np.int8), edges.T), shape=(n,n))
    return connected_components(graph, directed=False, return_labels=True)[1]


def groups(labels, minimum=1):
    order = np.argsort(labels, kind="stable")
    boundaries = np.flatnonzero(np.diff(labels[order]))+1
    starts, stops = np.r_[0,boundaries], np.r_[boundaries,len(order)]
    for i in np.flatnonzero(stops-starts >= minimum):
        yield order[starts[i]:stops[i]]


class Part:
    def __init__(self, name, data, units=None, index=0):
        if not 0 < len(data) <= MAX_BYTES or type(index) != int or index < 0:
            raise ValueError("Supply a part up to 32 MiB with a valid item index")
        ext = Path(name).suffix.lower()
        if ext == ".stl" and index == 0:
            t, info = read_stl(data, units)
        elif ext == ".3mf":
            t, info = read_3mf(data, index)
        elif ext in (".stp",".step"):
            t, info = read_step(data, index)
        else:
            raise ValueError("Load STEP, STL or 3MF")
        self._init(name,data,index,t,info)

    def _init(self,name,data,index,t,info):
        if not 1 <= len(t) <= MAX_TRIANGLES or not np.isfinite(t).all() or np.max(np.abs(t)) > 1e6:
            raise ValueError("Empty, excessive or nonfinite geometry")
        self.info = info
        self.cylinders = info.pop("cylinders", [])
        face = info.pop("sourceFace", np.arange(len(t))+1)
        info.update(name=Path(name).name, sha256=hashlib.sha256(data).hexdigest(), index=index,
                    format=Path(name).suffix[1:].lower(), inputTriangles=len(t), frame="mm · source pose, +Z up")
        cross = np.cross(t[:,1]-t[:,0], t[:,2]-t[:,0])
        area = np.linalg.norm(cross,axis=1)*.5
        ok = area > 1e-11
        if not ok.any():
            raise ValueError("Only degenerate triangles")
        self.t, self.face, self.area = t[ok], face[ok], area[ok]
        self.normal = cross[ok]/(2*self.area[:,None])
        self.centers = self.t.mean(1)
        self.lo, self.hi = self.t.min((0,1)), self.t.max((0,1))
        # Topology uses coincident points rounded at 1e-6 mm. Ray coordinates remain unrounded.
        self.vertices, inv = np.unique(self.t.reshape(-1,3).round(6),axis=0,return_inverse=True)
        self.ind = inv.reshape(-1,3)
        edges = np.stack([self.ind,np.roll(self.ind,-1,axis=1)],axis=-1).reshape(-1,2)
        code = edges.min(1)*len(self.vertices)+edges.max(1)
        order = np.argsort(code)
        _,start,count = np.unique(code[order],return_index=True,return_counts=True)
        paired = start[count==2]
        mates = order[np.stack([paired,paired+1],axis=1)]
        bad_winding = (edges[mates[:,0],0]==edges[mates[:,1],0]).sum()
        self.edge = edges[mates[:,0]]
        self.adj = mates//3
        comp = components(len(self.t),self.adj)
        self.shell = comp
        vol = np.bincount(comp, weights=self.area*np.einsum("ij,ij->i", self.centers-self.lo,self.normal)/3)
        self.vol = vol
        closed = bool(np.all(count==2) and not bad_winding and vol.sum()>0 and np.all(ok))
        self.usable = closed and info.get("validSolid",True)
        info.update(triangles=len(self.t), degenerate=int((~ok).sum()), boundaryEdges=int((count==1).sum()),
            multiEdges=int((count>2).sum()), windingConflicts=int(bad_winding), shells=len(vol),
            signedVolume=float(vol.sum()), closed=closed, usable=self.usable, area=float(self.area.sum()),
            size=(self.hi-self.lo).tolist(), faceCoverage=int(len(np.unique(self.face))),
            selfIntersections="not tested", weldGrid=1e-6)
        self.mapping = hashlib.sha256(self.t.astype("<f8").tobytes()+self.face.astype("<i4").tobytes()).hexdigest()
        info["meshHash"] = self.mapping
        self.patch = components(len(self.t), self.adj[(self.normal[self.adj[:,0]]*
                                self.normal[self.adj[:,1]]).sum(1)>1-1.e-7])
