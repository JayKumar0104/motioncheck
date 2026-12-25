"""What a STEP file holds that the importer did not hand over (Phase 17).

The pinned checker lists the solids that come out of the kernel's importer. What does not come out it passes over without
a word: a body of a kind the importer does not read (CSG, extruded and revolved solids, a bare block or shell, an entity it
does not know), a broken body, a part that is used once more without a place, a part that is kept in another file. And what
it cannot read as it is written it replaces: a part whose place is a broken reference comes out at the origin. A wall in the
path of a move could be lost like that, and the move PASS. So the file is read once more, by the same kernel, and everything
in it has to be accounted for:

- `other_files`  the files it refers to (entity DOCUMENT_FILE). The importer looks for parts in them, and their content is in
                 no digest of a result; that one of them is only a drawing cannot be told for certain;
- `damaged`      records that the parser could not read as they are written, of everything a shape or its place rests on; records
                 that are in the file and that it did not read, or not in their order; and more of it after the first end mark,
                 where it stops (a note or a signature is not more of it). Such a file is not imported here (the importer can
                 crash on it);
- `meshes`       components with a face that has no exact surface behind it: a tessellated body. Nothing can measure it;
- `unread`       what gave no body: solids of the file that gave no solid, items of a shape that gave none of their faces,
                 or are of another kind that can be a body (NO_BODY names the kinds that cannot); surface models and the
                 primitives of CSG wherever they are; and bodies that no other record refers to (not a shell or a face: alone it
                 is a building block that was left behind);
- `apart`        solids that the importer took apart: one shell in the file, several in the body it hands over. It turns such pieces
                 against each other as it sees fit, so what is inside of the body is its guess;
- `both`         solids with a face on a ring that crosses itself (its tube is thicker than the ring), of which the importer took
                 both parts: when two circles are its only borders they do not say which part is meant. The crowned side of a
                 roller 8 mm high came out 100 mm high;
- `unplaced`     uses of a part that did not come out, or that the file places nowhere or twice; shapes with solids that are
                 no part's, and mapped copies of such shapes that no shape lists (a view of a drawing may: it shows bodies and
                 has none); solids that came out less often than the file uses them;
- `empty`        components of the assembly without any geometry that could be read, or of curves and points alone (an axis drawn
                 beside a body of the same part needs nothing, nor do curves in an assembly's own shape), also those that the
                 assembly only lists. They may be meant (a skeleton, an origin), so they are named, and not in `left_over()`;
- `beside`       components with solids and, beside them, surfaces that belong to no solid;
- `surfaces`     components of surfaces alone, and `solids`, how many hold solids: the checker lists both itself.

The same file, byte for byte, serves motioncheck-core and the Workbench. Nothing here changes what the checker sees.
"""
from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter

RULES = 6           # of what has to be accounted for: a record that says "nothing was passed over" says by which rules
# What a record is, by the entity it is or is derived from (names of the importer's classes)
SOLID = {"StepShape_SolidModel", "StepVisual_TessellatedSolid"}                       # must have given a solid
FACE = {"StepShape_Face", "StepVisual_TessellatedFace"}
SURFACE = FACE | {"StepShape_ShellBasedSurfaceModel", "StepShape_FaceBasedSurfaceModel", "StepShape_ConnectedFaceSet",
                  "StepGeom_Surface", "StepVisual_TessellatedShell", "StepVisual_TessellatedSurfaceSet"}   # its faces
SET = {"StepShape_GeometricSet", "StepVisual_TessellatedGeometricSet"}                 # what its members must have given
MODEL = {"StepShape_ShellBasedSurfaceModel", "StepShape_FaceBasedSurfaceModel", "StepVisual_TessellatedShell",
         "StepShape_GeometricSet"}                                                     # those also outside of any shape
NO_BODY = {"StepGeom_Placement", "StepGeom_Point", "StepGeom_Direction", "StepGeom_Vector", "StepGeom_Curve",
           "StepGeom_CartesianTransformationOperator", "StepShape_GeometricCurveSet", "StepShape_Vertex", "StepShape_Edge",
           "StepShape_Loop", "StepShape_Path", "StepShape_ConnectedEdgeSet", "StepShape_EdgeBasedWireframeModel",
           "StepGeom_Plane", "StepGeom_CylindricalSurface", "StepGeom_ConicalSurface"}      # without an edge: references
PRIMITIVE = {"StepShape_Block", "StepShape_Sphere", "StepShape_Torus", "StepShape_RightCircularCone", "StepShape_CsgPrimitive",
             "StepShape_RightCircularCylinder", "StepShape_RightAngularWedge", "StepShape_BooleanResult",
             "StepShape_HalfSpaceSolid"}                                               # never read, wherever they are
GEOMETRY = {"StepGeom_GeometricRepresentationItem", "StepShape_TopologicalRepresentationItem"}   # any other: unread
STRUCTURE = {"primitive": None, "shape": "StepShape_ShapeRepresentation", "file": "StepBasic_DocumentFile",
             "unknown": "StepData_UndefinedEntity", "mapped": "StepRepr_MappedItem",
             "not_a_use": "StepRepr_SpecifiedHigherUsageOccurrence",       # speaks about uses that are there anyway
             "use": "StepRepr_AssemblyComponentUsage", "part": "StepBasic_ProductDefinition",
             "plain": "StepRepr_Representation",                           # any other list of items: values, mostly
             "defined": "StepShape_ShapeDefinitionRepresentation", "related": "StepRepr_ShapeRepresentationRelationship",
             "moved": "StepRepr_RepresentationRelationshipWithTransformation",
             "placed": "StepShape_ContextDependentShapeRepresentation", "axes": "StepGeom_Axis2Placement3d"}
RESTS = GEOMETRY | {STRUCTURE[k] for k in ("shape", "mapped", "use", "part", "defined", "related", "moved", "placed")} | {
    "StepRepr_RepresentationMap", "StepRepr_ItemDefinedTransformation",
    "StepRepr_FunctionallyDefinedTransformation", "StepRepr_ProductDefinitionShape", "StepBasic_ProductDefinitionFormation",
    "StepBasic_Product", "StepRepr_RepresentationContext", "StepBasic_NamedUnit", "StepBasic_MeasureWithUnit"}
TESSELLATED = {"StepVisual_TessellatedItem", "StepVisual_CoordinatesList", STRUCTURE["shape"]}   # other StepVisual: a look
VIEW_WORDS = {"CAMERA", "DRAUGHTING", "PRESENTATION", "VIEW"}      # in the type of a record that shows bodies and has none
# words in the name of an entity that nobody knows and no shape lists, but that says itself that it is a body or a part
BODY_WORDS = set("ASSEMBLY BLOCK BOOLEAN BREP COMPONENT CONE CSG CYLINDER ELLIPSOID ENVELOPE EXTRUDED FACETED HEXAHEDRON "
                 "KEEPOUT MESH PRIMITIVE PRODUCT PYRAMID REVOLVED SHELL SOLID SPHERE SWEPT TESSELLATED TETRAHEDRON "
                 "TORUS TRIANGULATED USAGE VOLUME WEDGE".split())
_MEMBERS = (("NbSbsmBoundary", "SbsmBoundaryValue"), ("NbFbsmFaces", "FbsmFacesValue"), ("NbCfsFaces", "CfsFacesValue"),
            ("NbElements", "ElementsValue"), ("NbItems", "ItemsValue"))


class Contents:
    """What `survey` found in one file; [] and 0 where there is nothing to say."""
    __slots__ = ("other_files", "damaged", "meshes", "unread", "apart", "both", "unplaced", "empty", "beside", "solids", "surfaces")

    def __init__(self, other_files=(), damaged=()):
        self.other_files, self.damaged = list(other_files), list(damaged)
        self.meshes, self.unread, self.apart, self.both, self.unplaced, self.empty, self.beside, self.surfaces = (
            [] for _ in range(8))
        self.solids = 0

    def left_over(self, ignored=()):
        """[(code, what no check would see and what to do about it)], [] when the file is accounted for. `ignored`: the
        paths of the components that somebody has ignored, with everything in them."""
        out = []
        if self.other_files:
            out.append(("external_files", f"refers to other files ({few(self.other_files)}), which no result records, and a part "
                                          "may be in one of them: export the assembly as one STEP file, without references to "
                                          "other files or documents"))
        if self.damaged:
            out.append(("unread_geometry", f"holds records that cannot be read as they are written ({few(self.damaged)}): "
                                           "the importer loses such a body, or puts it at another place: export the file "
                                           "again, every body as a boundary-representation solid and every part with its "
                                           "place"))
        if self.meshes:
            out.append(("unread_geometry", f"has bodies that are a mesh without exact surfaces ({few(self.meshes)}), which "
                                           "nothing can measure: export every body as a boundary-representation solid, and "
                                           "no tessellated geometry beside it"))
        if self.unread:
            out.append(("unread_geometry", f"holds geometry that the importer does not read ({few(self.unread)}): export "
                                           "these bodies as boundary-representation solids, or leave them out"))
        if self.apart:
            out.append(("unread_geometry", f"has solids whose boundary is written as one shell and is in several pieces "
                                           f"({few(self.apart)}): what is inside of them would be the importer's guess. Export the "
                                           "file again, every body with one connected shell, and its cavities as voids"))
        if self.both:
            out.append(("unread_geometry", f"has a face on a ring that crosses itself, of which the importer took both parts "
                                           f"({few(self.both)}): the body is another one than the file means. Export that face as "
                                           "a turned surface with a spline as its profile, or, if it has none, with a seam"))
        if self.unplaced:
            out.append(("unplaced_parts", f"uses parts that the importer did not put where the file says, or left out "
                                          f"({few(self.unplaced)}): export the assembly again, every part with its place"))
        loose = [p for p in self.beside if p not in ignored]
        if loose:
            out.append(("loose_surfaces", f"has surface bodies beside the solids of {few(loose)}, which are not checked: "
                                          "leave them out of the export"))
        return out


def few(names, most=6):
    """The first names of a list, and how many more there are."""
    return ", ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "")


def parse(path):
    """(reader, model) of a STEP file: parsed, nothing translated. (reader, None) when it cannot be read: the loader says
    why."""
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    reader = STEPCAFControl_Reader()
    if reader.ReadFile(str(path)) != IFSelect_RetDone:
        return reader, None
    return reader, reader.Reader().StepModel()


def survey(reader, model, path):
    """The Contents of the file at `path`, parsed before. A file that takes parts from other files is not read any further
    (the importer would open them by itself), and neither is one that is damaged. A file whose records cannot even be
    related to each other counts as damaged: nothing in it is accounted for."""
    try:
        return _survey(reader, model, path)
    except Exception as e:  # noqa: BLE001 - not knowing is never "nothing left over"
        return Contents(damaged=[f"its records cannot be accounted for: {type(e).__name__}: {e}"])


def look(path):
    """parse() and survey(): the Contents of a STEP file, or None when it cannot be read."""
    reader, model = parse(path)
    return None if model is None else survey(reader, model, path)


def _survey(reader, model, path):
    known = _Kinds()
    found = {k: [] for k in ("solid", "model", "view", *STRUCTURE)}
    for i in range(1, model.NbEntities() + 1):
        e = model.Value(i)
        k = known.of(e)
        if k in found:
            found[k].append(e)
        elif known.is_model(e):
            found["model"].append(e)
        elif known.is_view(e):
            found["view"].append(e)
    files = {_text(e.Id()) or "a file without a name" for e in found["file"]}
    if files:
        return Contents(sorted(files))
    listed = {id(x): x for s in found["shape"] for m in _members(s) for x in _inside(m, known) if x is not None}
    odd = sorted({_type(e) for e in found["unknown"] if id(e) in listed or any(map(_says_body, _types(e)))})
    numbers, after = _written(path)
    unlike = _unlike(model, numbers)
    named = _Names(model, [] if unlike else numbers)
    out = Contents(damaged=[f"{t}, which the importer does not know" for t in odd] + _damaged(model, known, found["axes"], named))
    if _in_itself(_mapped(found["shape"] + found["plain"], known)):
        out.damaged.append("a shape that contains itself")
    if part := _in_itself(_used(found["use"])):
        out.damaged.append(f"{_part(part)}, which is used in itself")
    out.damaged += unlike + ["more of it after its end mark"] * after
    if out.damaged:
        out.unplaced = _counted(found["use"])
        return out

    doc, tool = _imported(reader)
    given, came, handed, apart, both = _Source(reader), Counter(), _instances(found["use"], reader, tool), {}, {}
    for bodies, times in _walk(tool, out, set(handed.values())):
        for body in bodies:
            e = given.entity(body)
            if e is not None:
                came[id(e)] += times
                if _shells(body) > 1 + (e.NbVoids() if hasattr(e, "NbVoids") else 0):
                    apart[id(e)] = e
                if _both_parts(body):
                    both[id(e)] = e
    out.apart, out.both = named.all(apart.values()), named.all(both.values())

    def lost(e):
        """What of an item of a shape is a body and was not handed over: [entity]."""
        k = known.of(e)
        if k == "set":
            return [x for m in _members(e) for x in lost(m)]
        if k in ("surface", "face"):
            faces = [x for x in _inside(e, known) if known.of(x) == "face"]
            return [] if (all(id(x) in came for x in faces) if faces else id(e) in came) else [e]
        return [e] if k in ("other", "primitive") else []
    for e in found["unknown"]:                                          # a representation of a type nobody knows
        types = [set(t.split("_")) for t in _types(e)]
        if any(VIEW_WORDS & t for t in types):
            found["view"].append(e)
        elif any("REPRESENTATION" in t for t in types):
            found["plain"].append(e)
    left = [e for e in found["solid"] if id(e) not in came]
    left += [x for s in found["shape"] + found["plain"] for m in _listed(s) if m is not None for x in lost(m)]
    left += [x for e in found["model"] for x in lost(e)] + found["primitive"] + _nobodys(reader, known)
    out.unread = named.all({id(e): e for e in left}.values())
    uses = _Uses(found, known)
    out.empty += uses.only_listed()
    out.unplaced = uses.not_placed(handed) or uses.too_rare(came)
    del doc
    return out


class _Kinds:
    """What a record is, by its type and what that is derived from (the tables above); looked at once per type."""

    def __init__(self):
        self._of, self._rests, self._blocks, self._models, self._views = {}, {}, {}, {}, {}

    def of(self, e):
        """"solid", "face", "surface", "set", "other" (geometry of another kind), a key of STRUCTURE, or None."""
        t = e.DynamicType()
        n = t.Name()
        if n not in self._of:
            up = set()
            while t is not None:
                up.add(t.Name())
                t = t.Parent()
            look = n.startswith("StepVisual_") and not up & TESSELLATED
            self._rests[n] = bool(up & (RESTS | TESSELLATED)) and not look
            self._blocks[n] = "StepShape_TopologicalRepresentationItem" in up
            self._models[n] = bool(up & MODEL)
            self._views[n] = look and STRUCTURE["plain"] in up
            self._of[n] = ("solid" if up & SOLID else "primitive" if up & PRIMITIVE else
                           next((k for k, base in STRUCTURE.items() if base in up and not (look and k == "plain")), None) or (
                None if up & NO_BODY else "set" if up & SET else "face" if up & FACE else "surface" if up & SURFACE else
                None if n.startswith("StepVisual_") or not up & GEOMETRY else "other"))
        return self._of[n]

    def rests(self, e):
        """Does a shape, or where it is, rest on records of this kind?"""
        self.of(e)
        return self._rests[e.DynamicType().Name()]

    def is_model(self, e):
        """Is it a surface model, or a set of geometry, which is a body of its own wherever it is?"""
        return self._models[e.DynamicType().Name()]

    def is_view(self, e):
        """Is it a representation of how something looks?"""
        return self._views[e.DynamicType().Name()]

    def stands(self, e):
        """Can a record of this kind stand for a body by itself?"""
        return self.of(e) in ("solid", "face", "surface", "set", "other", "primitive") and \
            not self._blocks[e.DynamicType().Name()]


def _unlike(model, numbers):
    """[] when the parser has read exactly the records that are written in the file (`numbers`), in their order, else what
    is different. Counting them would not do: where two readers do not agree about the end of a text, one record can be
    hidden and another one made up. (The model knows the number of each record, but the binding cannot ask for it: the
    model has to look for the number, and starts at the place where it should be.)"""
    n = model.NbEntities()
    if len(numbers) != n:
        return [f"{len(numbers)} records, of which the importer reads {n}"]
    i = next((i for i, k in enumerate(numbers, 1) if model.NextNumberForLabel(f"#{k}", i - 1, True) != i), None)
    return [] if i is None else [f"record #{numbers[i - 1]}, which the importer does not read as it is written"]


class _Names:
    """What records are called in a message; one without a name of its own by its number in the file, too. `numbers`: of all
    records, in the order in which the model has them; [] when that is not known."""

    def __init__(self, model, numbers):
        self.model, self.numbers = model, numbers

    def all(self, entities):
        entities, where = list(entities), {}
        nameless = {id(e) for e in entities if not _own_name(e)}
        for i, number in enumerate(self.numbers if nameless else (), 1):
            e = self.model.Value(i)
            if id(e) in nameless:
                where[id(e)] = f" #{number}"
        return [_named(e, where.get(id(e), "")) for e in entities]


def _counted(uses):
    """Parts that are used by quantity or otherwise without an occurrence of their own, which nothing can place."""
    out = []
    for u in uses:
        if u.DynamicType().Name() != "StepRepr_NextAssemblyUsageOccurrence":
            try:
                out.append(f"{_part(u.RelatedProductDefinition())}: counted, without a place for each")
            except Exception:  # noqa: BLE001 - the file is damaged
                out.append("a part: counted, without a place for each")
    return out


def _damaged(model, known, axes, named):
    """What the parser could not read as it is written: anything about the file as a whole (a record that is not one, a
    number used twice, a reference to nothing), and any value of a record that geometry rests on, except a text. And axes
    that do not say where they are."""
    out, whole = [], model.GlobalCheck()
    for i in range(1, whole.NbFails() + 1):
        out.append((None, _plain(str(whole.CFail(i, True)))))
    reports = model.Reports(False)
    while reports.More():
        r = reports.Value()
        reports.Next()
        e, check = r.Concerned(), r.Check()
        if e is not None and known.rests(e):
            for i in range(1, check.NbFails() + 1):
                said = str(check.CFail(i, True))
                if not said.rstrip().endswith("not a quoted String") and "is unresolved" not in said:
                    out.append((e, _plain(said)))
    out += [(a, why) for a in axes for why in [_odd_axes(a, True)] if why]
    names = iter(named.all(e for e, _ in out if e is not None))
    return list(dict.fromkeys(why if e is None else f"{next(names)}: {why}" for e, why in out))


def _mapped(shapes, known):
    """{id: (representation, the ones it holds a mapped copy of)}"""
    return {id(s): (s, [x.MappingSource().MappedRepresentation() for x in _members(s) if x is not None and
                        known.of(x) == "mapped" and x.MappingSource() is not None]) for s in shapes}


def _used(uses):
    """{id: (part, the parts that are used in it)}"""
    of = {}
    for u in uses:
        whole, part = u.RelatingProductDefinition(), u.RelatedProductDefinition()
        if whole is not None and part is not None:
            of.setdefault(id(whole), (whole, []))[1].append(part)
    return of


def _in_itself(of):
    """One of these things that holds itself, directly or through others, or None. No importer can build it (this one does not come
    back from it, or ends the process)."""
    done, on = set(), []                                                                 # finished; on the way, with the rest to do
    for i, (s, held) in of.items():
        if i in done:
            continue
        on.append((i, iter(held)))
        way = {i}
        while on:
            i, rest = on[-1]
            x = next((x for x in rest if x is not None and id(x) in of and id(x) not in done), None)
            if x is None:
                on.pop()
                way.discard(i)
                done.add(i)
            elif id(x) in way:
                return x
            else:
                way.add(id(x))
                on.append((id(x), iter(of[id(x)][1])))
    return None


def _plain(said):
    """A message of the parser, shorter."""
    said = " ".join(said.split())
    for pattern, text in ((r"Unresolved Reference, Ent\.Id\.#(\d+) .*\(Id\.(#\d+)\)", r"#\1 refers to \2, which is not there"),
                          (r"Unresolved Reference, .*\(Id\.(#\d+)\)", r"a reference to \1, which is not there"),
                          (r"Ident defined SEVERAL TIMES : (#\d+)", r"\1 is there more than once"),
                          (r"Undefined Parsing: (Line \d+): Incorrect syntax.*", r"\1 is no record"),
                          (r"Parameter n0\.[\d.]+ \(([\w.]+)\) ?:? ?(.*)", r"\1 \2")):
        if re.fullmatch(pattern, said):
            return re.sub(pattern, text, said)
    return said


def _imported(reader):
    """(document, its shape tool): the file translated as the checker's loader does it. The document has to be kept."""
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDocStd import TDocStd_Document
    from OCP.XCAFDoc import XCAFDoc_DocumentTool
    doc = TDocStd_Document(TCollection_ExtendedString("XCAF"))
    tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    reader.Transfer(doc)
    return doc, tool


def _instances(uses, reader, tool):
    """{id of a use of a part: the component of the assembly that it came out as}, for the ones that did."""
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.STEPConstruct import STEPConstruct_Tool
    out, labels, process = {}, reader.GetShapeLabelMap(), STEPConstruct_Tool(reader.Reader().WS())
    for u in uses:
        if hasattr(u, "ReferenceDesignator") and u.DynamicType().Name() == "StepRepr_NextAssemblyUsageOccurrence":
            label = STEPCAFControl_Reader.FindInstance_s(u, tool, process, labels)
            if not label.IsNull():
                out[id(u)] = _entry(label)
    return out


def _shells(body):
    """How many shells a solid has; 0 for a face or a shell."""
    from OCP.TopAbs import TopAbs_SHELL, TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    n, x = 0, TopExp_Explorer(body, TopAbs_SHELL)
    while body.ShapeType() == TopAbs_SOLID and x.More():
        n += 1
        x.Next()
    return n


def _both_parts(body):
    """Has the body a face on a ring whose tube is thicker than the ring, that lies on both sides of its axis? The distance from
    the axis is R + r cos v; within one face it must not change its sign."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Torus
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    x, as_face = TopExp_Explorer(body, TopAbs_FACE), getattr(TopoDS, "Face_s", None) or TopoDS.Face
    while x.More():
        s = BRepAdaptor_Surface(as_face(x.Current()), True)
        x.Next()
        if s.GetType() == GeomAbs_Torus and s.Torus().MajorRadius() < s.Torus().MinorRadius():
            ring, lo, hi = s.Torus(), s.FirstVParameter(), s.LastVParameter()
            turns = range(math.ceil(lo / math.pi), math.floor(hi / math.pi) + 1)
            r = [ring.MajorRadius() + ring.MinorRadius() * math.cos(v) for v in (lo, hi, *(i * math.pi for i in turns))]
            if min(r) < -1e-6 and max(r) > 1e-6:
                return True
    return False


def _nobodys(reader, known):
    """Bodies that no other record refers to: they belong to nothing, and nobody would hear of them."""
    from OCP.Interface import Interface_ShareFlags
    flags = Interface_ShareFlags(reader.Reader().WS().Graph())
    tops = (flags.Root(i) for i in range(1, flags.NbRoots() + 1))
    return [e for e in tops if known.stands(e)]


class _Source:
    """The record a translated body came from. The binding returns the same object for the same record while it is held, here
    and in the lists of `survey` (if it did not, everything would count as unread and the file be refused)."""

    def __init__(self, reader):
        from OCP.TopLoc import TopLoc_Location
        self._from, self._nowhere = reader.Reader().WS().TransferReader(), TopLoc_Location()
        self._held = []

    def entity(self, body):
        e = self._from.EntityFromShapeResult(body.Located(self._nowhere), 1)
        e = self._from.EntityFromShapeResult(body, 1) if e is None else e
        self._held.append(e)
        return e


class _Uses:
    """The assembly as the records state it: which part uses which, where, and which solids that makes."""

    def __init__(self, found, known):
        self._known, self._uses, self._parts = known, [], {id(p): p for p in found["part"]}
        self._wholes, self._times = {}, {}                                               # part -> what it is used in
        for u in found["use"]:
            part, whole = u.RelatedProductDefinition(), u.RelatingProductDefinition()
            self._uses.append((u, part, whole))
            self._wholes.setdefault(id(part), []).append(id(whole))
        self._shapes = {}                                                                # part -> its shapes
        for d in found["defined"]:
            p = d.Definition().PropertyDefinition()
            p = p.Definition().ProductDefinition() if p is not None else None
            if p is not None and d.UsedRepresentation() is not None:
                self._shapes.setdefault(id(p), []).append(d.UsedRepresentation())
        self._places, placed = {}, {}                                                    # use -> its places
        for c in found["placed"]:
            r, p = c.RepresentationRelation(), c.RepresentedProductRelation()
            u = p.Definition().ProductDefinitionRelationship() if p is not None else None
            placed[id(r)] = r
            if u is not None:
                self._places.setdefault(id(u), []).append(r)
        self._same, self._free = {}, []                                                  # shapes of one and the same thing
        for r in found["related"] + found["moved"]:
            if id(r) in placed:
                continue
            if hasattr(r, "TransformationOperator"):
                self._free.append(r)
            else:
                for a, b in ((r.Rep1(), r.Rep2()), (r.Rep2(), r.Rep1())):
                    self._same.setdefault(id(a), []).append(b)
        self._mapped, self._solids, self._listed = found["mapped"], found["solid"], found["shape"]
        self._shown = {id(x) for e in found["view"] for x in _listed(e)}
        self._bodies = {}

    def _whole(self):
        """Parts that consist of others."""
        return {id(whole) for _, _, whole in self._uses if whole is not None}

    def only_listed(self):
        """The names of parts without any shape, used or not: the importer leaves them out."""
        with_shape = set(self._shapes) | self._whole()
        return sorted({_part(p) for i, p in self._parts.items() if i not in with_shape})

    def not_placed(self, handed):
        """Uses of a part with a shape that did not come out (`handed`: the ones that did), or whose place says nothing or two
        things."""
        out, with_shape = [], set(self._shapes) | self._whole()
        for u, part, _ in self._uses:
            if part is not None and id(part) not in with_shape:
                continue                                                                 # only_listed() names it
            places = self._places.get(id(u), [])
            why = ("not handed over" if id(u) not in handed else
                   f"placed {len(places)} times" if len(places) > 1 else
                   next((w for r in places if hasattr(r, "TransformationOperator")
                         for w in [_no_place(r.TransformationOperator())] if w), None))
            if why:
                out.append(f"{_part(part) if part is not None else 'a part that is not in it'} "
                           f"(use {_text(u.Id()) or _text(u.Name()) or 'without a name'!r}): {why}")
        out += ["a shape that is placed beside another one without being a part"] * bool(self._free)
        mine, shapes = {id(s) for own in self._shapes.values() for s in self._related(own)}, []
        listed = {id(x) for s in self._listed for x in _members(s)} | self._shown
        for m in self._mapped:
            shapes.append(m.MappingSource().MappedRepresentation() if m.MappingSource() is not None else None)
            if id(m) not in listed and self._of_shape(shapes[-1]):
                out.append("a mapped copy of a shape with solids that no shape lists")
        mine |= {id(s) for s in self._related(shapes)}
        out += ["a shape with solids that belongs to no part"] * any(
            id(s) not in mine and self._of_shape(s) for s in self._listed)
        for m in self._mapped:
            origin = m.MappingSource().MappingOrigin() if m.MappingSource() is not None else None
            why = _odd_axes(origin) or (_odd_operator(m.MappingTarget(), origin) if
                                        hasattr(m.MappingTarget(), "LocalOrigin") else _odd_axes(m.MappingTarget()))
            if why:
                out.append(f"a mapped copy of a shape: {why}")
        return out

    def too_rare(self, came):
        """Solids that came out, but not as often as the assembly uses them. `came`: record -> how often."""
        times = Counter()
        for i in self._parts:
            for s in self._related(self._shapes.get(i, [])):
                for e, n in self._of_shape(s).items():
                    times[e] += n * self._often(i)
        return [f"{_named(e)}: {came[id(e)]} of {times[id(e)]} times" for e in self._solids
                if 0 < came[id(e)] < times[id(e)]]

    def _often(self, part):
        """How often a part is in the whole."""
        if part not in self._times:
            self._times[part] = 0                                                        # for one that would hold itself
            self._times[part] = sum(map(self._often, self._wholes[part])) if part in self._wholes else 1
        return self._times[part]

    def _related(self, shapes):
        out, todo = {}, list(shapes)
        while todo:
            s = todo.pop()
            if s is not None and id(s) not in out:
                out[id(s)] = s
                todo.extend(self._same.get(id(s), []))
        return out.values()

    def _of_shape(self, shape, above=()):
        """Counter of the solids a shape lists, mapped copies included."""
        if shape is None or id(shape) in above:
            return Counter()
        if id(shape) not in self._bodies:
            n = Counter()
            for x in _members(shape):
                k = self._known.of(x) if x is not None else None
                if k == "solid":
                    n[id(x)] += 1
                elif k == "mapped" and x.MappingSource() is not None:
                    n += self._of_shape(x.MappingSource().MappedRepresentation(), (*above, id(shape)))
            self._bodies[id(shape)] = n
        return self._bodies[id(shape)]


def _no_place(how):
    """Why a transformation says no place, or None."""
    t = how.ItemDefinedTransformation()
    if t is None:
        return "its place is not a pair of axes"
    return _odd_axes(t.TransformItem1()) or _odd_axes(t.TransformItem2())


def _numbers(e, count, value):
    return [getattr(e, value)(i) for i in range(1, getattr(e, count)() + 1)]


def _directions(*of):
    """The numbers of directions, None for one that is not given."""
    return [None if d is None else _numbers(d, "NbDirectionRatios", "DirectionRatiosValue") for d in of]


def _odd_operator(op, origin):
    """Why a transformation operator is no plain place, or None: it turns and shifts, from the common axes, and does nothing
    else. (The importer puts a scaled copy elsewhere, in its old size, and leaves the origin of the map out.)"""
    at = _numbers(op.LocalOrigin(), "NbCoordinates", "CoordinatesValue") if op.LocalOrigin() is not None else []
    if len(at) != 3 or not all(map(math.isfinite, at)):
        return "its place is not a point in space"
    has3 = hasattr(op, "HasAxis3") and op.HasAxis3()
    x, y, z = _directions(op.Axis1() if op.HasAxis1() else None, op.Axis2() if op.HasAxis2() else None,
                          op.Axis3() if has3 else None)
    x, y, z = x or [1.0, 0.0, 0.0], y or [0.0, 1.0, 0.0], z or [0.0, 0.0, 1.0]
    if any(len(d) != 3 or not all(map(math.isfinite, d)) or math.hypot(*d) < 1e-12 for d in (x, y, z)):
        return "a direction of its place is none"
    x, y, z = ([c / math.hypot(*d) for c in d] for d in (x, y, z))
    cross = [x[1] * y[2] - x[2] * y[1], x[2] * y[0] - x[0] * y[2], x[0] * y[1] - x[1] * y[0]]
    if (op.HasScale() and op.Scale() != 1.0) or math.dist(cross, z) > 1e-9:
        return "it is scaled, mirrored or skewed"
    where = _numbers(origin.Location(), "NbCoordinates", "CoordinatesValue")
    up, first = _directions(origin.Axis() if origin.HasAxis() else None,
                            origin.RefDirection() if origin.HasRefDirection() else None)
    if any(where) or (up or [0.0, 0.0, 1.0]) != [0.0, 0.0, 1.0] or (first or [1.0, 0.0, 0.0]) != [1.0, 0.0, 0.0]:
        return "its place is a transformation from axes of its own"
    return None


def _odd_axes(a, only_where=False):
    """Why an axis placement places nothing, or None: a point in space, and directions that are some."""
    if a is None or a.DynamicType().Name() != "StepGeom_Axis2Placement3d":
        return "its place is not an axis placement"
    at = _numbers(a.Location(), "NbCoordinates", "CoordinatesValue") if a.Location() is not None else []
    if len(at) != 3 or not all(map(math.isfinite, at)):
        return "its place is not a point in space"
    if only_where:
        return None
    z, x = _directions(a.Axis() if a.HasAxis() else None, a.RefDirection() if a.HasRefDirection() else None)
    z = z or [0.0, 0.0, 1.0]
    for d in (z, x):
        if d is not None and (len(d) != 3 or not all(map(math.isfinite, d)) or math.hypot(*d) < 1e-12):
            return "a direction of its place is none"
    if x is not None and math.hypot(z[1] * x[2] - z[2] * x[1], z[2] * x[0] - z[0] * x[2], z[0] * x[1] - z[1] * x[0]) \
            < 1e-9 * math.hypot(*z) * math.hypot(*x):
        return "the directions of its place are parallel"
    return None


def _part(p):
    """The name of a part as the loader writes it."""
    product = p.Formation().OfProduct() if p.Formation() is not None else None
    return _label((_text(product.Name()) or _text(product.Id())) if product is not None else "") or "unnamed"


def _label(s):
    """A name as the loader writes it."""
    s = "".join(ch for ch in s if unicodedata.category(ch)[0] != "C")
    return s.translate(str.maketrans(" .()", "____"))


def _members(e):
    """The records a representation, a set, a shell or a surface model lists."""
    for count, value in _MEMBERS:
        if hasattr(e, count):
            for i in range(1, getattr(e, count)() + 1):
                x = getattr(e, value)(i)
                yield x.Value() if hasattr(x, "CaseNum") else x                # one of several types: the record in it


def _listed(e):
    """The records a representation lists. One of a type nobody knows: whatever it refers to, in lists and lists of lists."""
    if e.DynamicType().Name() != STRUCTURE["unknown"]:
        yield from _members(e)
        return
    while e is not None:
        has = e.UndefinedContent()
        for i in range(1, has.NbParams() + 1 if has is not None else 0):
            x = has.ParamEntity(i) if has.IsParamEntity(i) else None
            if x is not None and x.DynamicType().Name() == STRUCTURE["unknown"] and x.IsSub():
                yield from _listed(x)
            elif x is not None:
                yield x
        e = e.Next() if e.IsComplex() else None


def _inside(e, known):
    """An item of a shape and everything it lists, down to the faces."""
    yield e
    if e is not None and known.of(e) in ("set", "surface"):
        for x in _members(e):
            yield from _inside(x, known)


def _entry(label):
    from OCP.TCollection import TCollection_AsciiString
    from OCP.TDF import TDF_Tool
    entry = TCollection_AsciiString()
    TDF_Tool.Entry_s(label, entry)
    return entry.ToCString()


class _Has:
    """What a part has: a body or parts of its own (`more`), and components with neither a solid nor a face (`bare`)."""

    def __init__(self, among):
        self.more, self.bare = False, []
        among.append(self)


def _walk(tool, out, instances):
    """Follow the assembly as the checker's loader does (motioncheck/step_loader.py over build123d's import_step): sort its
    components into `out`, and return the bodies of each different one and how often it is there: its solids, and the faces
    and shells beside them. `instances`: the components that are uses of a part; what else is below a part is its own.
    Curves and points beside a body of the same part need nothing, nor do those of an assembly's own shape. A part of curves
    alone is one that somebody has to know of, and it is named like an empty one."""
    from OCP.BRep import BRep_Tool
    from OCP.collections import Sequence_TDF_Label
    from OCP.TCollection import TCollection_AsciiString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDF import TDF_Label
    from OCP.TopAbs import TopAbs_FACE, TopAbs_SHAPE, TopAbs_SHELL, TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    known, times, parts = {}, Counter(), []

    def name(label):
        a, what = TDataStd_Name(), TDataStd_Name.GetID_s()
        return _label(TCollection_AsciiString(a.Get()).ToCString() if label.IsAttribute(what) and label.FindAttribute(what, a)
                      else "")                                 # (asked for one that is not there, the kernel crashes)

    def found(shape, what, outside=TopAbs_SHAPE):
        x = TopExp_Explorer(shape, what, outside)
        while x.More():
            yield x.Current()
            x.Next()

    def sort_of(label):
        """What the component `label` refers to holds: "solid", "beside", "surface", "mesh", "bare" (nothing with a face) or
        "empty" (nothing); looked at once."""
        key = _entry(label)
        times[key] += 1
        if key not in known:
            shape = tool.GetShape_s(label)
            if shape is None or shape.IsNull():
                known[key] = "empty", []
            else:
                mine, loose = list(found(shape, TopAbs_SOLID)), list(found(shape, TopAbs_FACE, TopAbs_SOLID))
                known[key] = ("mesh" if any(BRep_Tool.Surface_s(TopoDS.Face(f)) is None for f in found(shape, TopAbs_FACE))
                              else ("beside" if loose else "solid") if mine else "surface" if loose else "bare",
                              [*mine, *loose, *found(shape, TopAbs_SHELL, TopAbs_SOLID)])
        return known[key][0]

    def walk(parent, trail, part):
        """`part`: what the components below `parent` belong to, unless they are uses of parts."""
        labels = Sequence_TDF_Label()
        if parent is None:
            tool.GetFreeShapes(labels)
        else:
            tool.GetComponents_s(parent, labels)
        kids = []
        for i in range(1, labels.Length() + 1):
            ref = labels.Value(i)
            if tool.IsReference_s(ref):
                ref = TDF_Label()
                tool.GetReferredShape_s(labels.Value(i), ref)
            kids.append((name(ref) or "unnamed", ref, parent is None or _entry(labels.Value(i)) in instances))
        if parent is None and len(kids) == 1 and tool.IsAssembly_s(kids[0][1]):
            walk(kids[0][1], [], _Has(parts))                      # the root of an assembly is not part of its paths
            return
        names, nth = [n for n, _, _ in kids], {}
        for n, ref, used in kids:
            if used and part is not None:
                part.more = True
            own = n.replace("/", "_")                              # "/" separates the parts of a path
            nth[own] = nth.get(own, 0) + 1
            at = trail + [own if names.count(n) == 1 else f"{own}[{nth[own]}]"]
            mine = _Has(parts) if used else part                   # whose component it is
            if tool.IsAssembly_s(ref):
                walk(ref, at, mine)
                continue
            path, what = "/".join(at), sort_of(ref)
            mine.more = mine.more or what not in ("bare", "empty")
            if what == "empty":
                out.empty.append(path)
            elif what == "mesh":
                out.meshes.append(path)
            elif what == "surface":
                out.surfaces.append(path)
            elif what == "bare":
                mine.bare.append(path)
            else:
                out.solids += 1
                if what == "beside":
                    out.beside.append(path)
    walk(None, [], None)
    out.empty += [path for p in parts if not p.more for path in p.bare]
    return [(bodies, times[key]) for key, (_, bodies) in known.items()]


def _text(s):
    return s.ToCString() if s is not None else ""


# texts, comments, beginnings of records (with their number), the end mark
_TOKENS = re.compile(rb"'(?:[^']|'')*'|/\*.*?\*/|#([0-9]+)(?:\s|/\*.*?\*/)*=|(END-ISO-10303-21\s*;)", re.S)
_MORE = re.compile(rb"#\s*[0-9]|ISO-10303-21|\b(?:DATA|HEADER|ANCHOR|REFERENCE)\b")       # in whatever stands after that


def _written(path):
    """([the number of each record in the file, up to its end mark], does more of a file follow it?) What follows is text
    without rules (an apostrophe in it begins nothing), so any record number or section there counts, except in a comment."""
    with open(path, "rb") as fh:
        data = fh.read()
    numbers = []
    for m in _TOKENS.finditer(data):
        if m[1]:
            numbers.append(int(m[1]))
        elif m[2]:
            return numbers, bool(_MORE.search(re.sub(rb"/\*.*?\*/", b" ", data[m.end():], flags=re.S)))
    return numbers, False


def _types(e):
    """The STEP names of a record's types: several, when it is written as a list of them (the parser keeps one after the
    other, and calls the whole by the first)."""
    if e.DynamicType().Name() != STRUCTURE["unknown"]:
        return [_type(e)]
    out = []
    while e is not None:
        out.append(str(e.StepType()).upper())
        e = e.Next() if e.IsComplex() else None
    return out


def _says_body(t):
    """Does the name of a type nobody knows say that it is a body or a part? VOLUME_UNIT and SOLID_ANGLE_MEASURE do not, and
    neither does TESSELLATED_SHAPE_REPRESENTATION: a representation lists bodies, and each of them is looked at by itself
    (views with annotations are such records)."""
    words = set(t.split("_"))
    return not {"UNIT", "MEASURE"} & words and not t.endswith("REPRESENTATION") and (
        bool(BODY_WORDS & words) or {"SURFACE", "MODEL"} <= words or {"HALF", "SPACE"} <= words)


def _type(e):
    """The STEP name of a record's type; of several, the one that says most."""
    n = e.DynamicType().Name()
    if n == STRUCTURE["unknown"]:
        types = _types(e)
        return next((t for t in types if _says_body(t)), types[0])
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[a-z])(?=\dd$)", "_", n.split("_", 1)[1]).upper()


def _own_name(e):
    try:
        return _text(e.Name())
    except Exception:  # noqa: BLE001 - some have none
        return ""


def _named(e, number=""):
    """"solid 'wall' (CSG_SOLID)", "BLOCK 'wall'", "PLANE #17": its STEP type, with the record's own name when it has one."""
    n, t = _own_name(e), _type(e)
    if t.endswith(("_SOLID", "_BREP", "_VOIDS")):
        return f"solid {n!r} ({t})" if n else f"a solid ({t}{number})"
    return f"{t} {n!r}" if n else t + number
