"""Phase 17 C14: nothing in a STEP file is passed over without a word (mccore/contents.py).

The checker's loader lists the solids that the kernel's importer hands over. A body of a kind the importer does not read, a
broken one, or a part kept in another file is missing from that list, and up to 0.1.1 a move straight through it was a
PASS, also when the obstacle was declared and only one of its bodies was lost. A first version of the check (review
round rc1 of 0.1.2) knew solids and unknown entities only: a bare block or shell, faces in a set, and one more use of a part
without a place (review rc1 C1) were still lost, and a part whose place is a reference to nothing came out at the origin.

The scene, by hand: a (x 0..10) moves 60 mm in +x; far stands 20 mm beside the path; wall (x 40..45) stands in it. A check
that sees the wall fails at s = 30. PASS is right only where the file holds no wall in the path.

Run with the qualified interpreter: <python> -B -m unittest discover -s tests"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
MCCORE = ROOT / "bin" / "mccore"


def write_step(folder, name, parts, external=None):
    """An assembly of boxes, written with the kernel's own writer; with `external` each part goes to a file of its own."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Trsf, gp_Vec
    from OCP.STEPCAFControl import STEPCAFControl_Writer
    from OCP.STEPControl import STEPControl_AsIs
    from OCP.TCollection import TCollection_ExtendedString as Text
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopLoc import TopLoc_Location
    from OCP.XCAFDoc import XCAFDoc_DocumentTool
    doc = TDocStd_Document(Text("x"))
    shapes = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    asm = shapes.NewShape()
    TDataStd_Name.Set_s(asm, Text("asm"))
    for label, size, at in parts:
        part = shapes.AddShape(BRepPrimAPI_MakeBox(*size).Shape(), False)
        TDataStd_Name.Set_s(part, Text(label))
        t = gp_Trsf()
        t.SetTranslation(gp_Vec(*at))
        shapes.AddComponent(asm, part, TopLoc_Location(t))
    shapes.UpdateAssemblies()
    w, here = STEPCAFControl_Writer(), os.getcwd()
    try:
        os.chdir(folder)                                       # the writer puts the other files where it runs
        assert w.Transfer(doc, STEPControl_AsIs, external) if external else w.Transfer(doc, STEPControl_AsIs)
        w.Write(name)
    finally:
        os.chdir(here)


def write_tree(folder, name, tree):
    """An assembly with assemblies in it: {name: a shape, where it stands, or another such tree}."""
    from OCP.STEPCAFControl import STEPCAFControl_Writer
    from OCP.STEPControl import STEPControl_AsIs
    from OCP.TCollection import TCollection_ExtendedString as Text
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopLoc import TopLoc_Location
    from OCP.XCAFDoc import XCAFDoc_DocumentTool
    doc = TDocStd_Document(Text("x"))
    shapes = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())

    def build(kids, label):
        asm = shapes.NewShape()
        TDataStd_Name.Set_s(asm, Text(label))
        for k, what in kids.items():
            part = build(what, k) if isinstance(what, dict) else shapes.AddShape(what, False)
            TDataStd_Name.Set_s(part, Text(k))
            shapes.AddComponent(asm, part, TopLoc_Location())
        return asm
    build(tree, "asm")
    shapes.UpdateAssemblies()
    w = STEPCAFControl_Writer()
    assert w.Transfer(doc, STEPControl_AsIs)
    w.Write(str(Path(folder) / name))


class Scene:
    """The STEP text of the scene; `lose(way)` is the same file with the wall written another way."""
    PARTS = (("a", (10., 10., 10.), (0., 0., 0.)), ("far", (10., 10., 10.), (0., 30., 0.)),
             ("wall", (5., 10., 10.), (40., 0., 0.)))

    def __init__(self, folder):
        write_step(folder, "scene.step", self.PARTS)
        self.text = (Path(folder) / "scene.step").read_text()
        start = self.text.index("DATA;") + 5
        self.head = self.text[:start]
        self.e = {int(m[1]): " ".join(m[2].split()) for m in
                  re.finditer(r"#(\d+)\s*=\s*(.*?);\s*(?=#\d+\s*=|\Z)", self.text[start:self.text.rindex("ENDSEC;")], re.S)}
        bodies = sorted(k for k, v in self.e.items() if v.startswith("MANIFOLD_SOLID_BREP("))
        self.other, self.solid = bodies[0], bodies[-1]                       # a's body; the wall is written last
        self.rep = next(k for k, v in self.e.items() if v.startswith("ADVANCED_BREP_SHAPE_REPRESENTATION(") and
                        self.solid in self.refs(k))
        self.axis, self.context = self.refs(self.rep)[0], self.refs(self.rep)[-1]
        self.definition = next(k for k, v in self.e.items() if v.startswith("SHAPE_DEFINITION_REPRESENTATION(") and
                               self.refs(k)[-1] == self.rep)
        # how the assembly uses the wall: use <- shape of the use <- placed <- relation -> pair of axes
        self.part = self.refs(self.refs(self.definition)[0])[0]
        self.use = self.one("NEXT_ASSEMBLY_USAGE_OCCURRENCE(", self.part)
        self.whole = self.refs(self.use)[0]
        self.shape = self.one("PRODUCT_DEFINITION_SHAPE(", self.use)
        self.placed = self.one("CONTEXT_DEPENDENT_SHAPE_REPRESENTATION(", self.shape)
        self.relation = self.refs(self.placed)[0]
        self.pair = self.refs(self.relation)[-1]
        self.place = self.refs(self.pair)[1]
        self.point, self.up = self.refs(self.place)[:2]

    def one(self, kind, of):
        return next(k for k, v in self.e.items() if v.startswith(kind) and of in self.refs(k))

    def refs(self, k):
        return [int(x) for x in re.findall(r"#(\d+)", self.e[k])]

    def swap(self, k, a, b):
        """Record k with every reference to a pointing to b instead."""
        return re.sub(rf"#{a}(?!\d)", f"#{b}", self.e[k])

    def lose(self, way):
        e, n, shell = dict(self.e), max(self.e) + 1, self.refs(self.solid)[0]
        items = "ADVANCED_BREP_SHAPE_REPRESENTATION('',(#%d,#%d,#%d),#%d)" % (self.axis, self.solid, n + 1, self.context)
        block = {n: f"BLOCK('',#{self.axis},5.,10.,10.)"}
        beside = "SHAPE_REPRESENTATION('',(#%d,#%d,#%d),#%d)" % (self.axis, self.solid, n + 1, self.context)
        faces = ",".join(f"#{k}" for k in self.refs(self.refs(self.other)[0]))
        own = {k for f in self.refs(shell) for b in self.refs(f)[:-1] for o in self.refs(self.refs(b)[0]) for k in self.refs(o)}
        curves, line = ",".join(f"#{k}" for k in sorted(own)), {}
        for i, k in enumerate(sorted(own), n + 10):                             # each edge of the wall, cut off at its ends
            a, b, c = self.refs(k)
            line[i] = "TRIMMED_CURVE('',#%d,(#%d),(#%d),.T.,.CARTESIAN.)" % (c, self.refs(a)[0], self.refs(b)[0])
        edges = ",".join(f"#{i}" for i in line)
        e.update(line if way == "a wire" else {})
        e.update({
            "as it is": {},
            "a CSG solid": {**block, self.solid: f"CSG_SOLID('hidden',#{n})"},
            "a solid without a shell": {self.solid: "MANIFOLD_SOLID_BREP('hidden',$)"},
            "a shell that is not there": {self.solid: "MANIFOLD_SOLID_BREP('hidden',#999999)"},
            "an entity nobody knows": {self.solid: f"SOME_VENDOR_SOLID('hidden',#{shell})"},
            "no plane under a face": {self.refs(self.refs(shell)[0])[-1]: "PLANE('',$)"},
            "a second body nobody reads": {**block, n + 1: f"CSG_SOLID('hidden',#{n})", self.rep: items},
            "a second body nobody knows": {n + 1: f"SOME_VENDOR_SOLID('hidden',#{shell})", self.rep: items},
            "a block beside the solid": {n + 1: f"BLOCK('hidden',#{self.axis},5.,10.,10.)", self.rep: beside},
            "a ball beside the solid": {n: "CARTESIAN_POINT('',(0.,0.,0.))", n + 1: f"SPHERE('',4.,#{n})", self.rep: beside},
            "a union beside the solid": {**block, n + 1: f"BOOLEAN_RESULT('',.UNION.,#{n},#{n})", self.rep: beside},
            "a shell beside the solid": {n + 1: f"CLOSED_SHELL('',({faces}))", self.rep: beside},
            "faces beside the solid": {n + 1: f"GEOMETRIC_SET('',({faces}))", self.rep: beside},
            "a block in a second shape": {**block, n + 1: f"SHAPE_REPRESENTATION('',(#{self.axis},#{n}),#{self.context})",
                                          n + 2: f"SHAPE_REPRESENTATION_RELATIONSHIP('','',#{self.rep},#{n + 1})"},
            "points and curves beside the solid": {
                n: "CARTESIAN_POINT('',(1.,2.,3.))", n + 1: f"GEOMETRIC_SET('',(#{n},#{n + 2}))",
                n + 2: f"CIRCLE('',#{self.axis},3.)", self.rep: beside},
            "a datum plane beside the solid": {n + 1: f"PLANE('',#{self.axis})", self.rep: beside},
            "only listed": {},
            "a second readable body": {self.rep: "ADVANCED_BREP_SHAPE_REPRESENTATION('',(#%d,#%d,#%d),#%d)" % (
                self.axis, self.solid, self.other, self.context)},
            "a surface beside the solid": {n + 1: f"SHELL_BASED_SURFACE_MODEL('',(#{self.refs(self.other)[0]}))",
                                           self.rep: items},
            "no geometry at all": {self.rep: f"SHAPE_REPRESENTATION('',(#{self.axis}),#{self.context})"},
            "a wire": {n: f"GEOMETRIC_CURVE_SET('',({edges}))",
                       self.rep: f"GEOMETRICALLY_BOUNDED_WIREFRAME_SHAPE_REPRESENTATION('',(#{self.axis},#{n}),#{self.context})"},
            "a wire model": {n: f"CONNECTED_EDGE_SET('',({curves}))", n + 1: f"EDGE_BASED_WIREFRAME_MODEL('',(#{n}))",
                             self.rep: f"EDGE_BASED_WIREFRAME_SHAPE_REPRESENTATION('',(#{self.axis},#{n + 1}),#{self.context})"},
            "a mesh": {**self.mesh(n), self.rep: f"TESSELLATED_SHAPE_REPRESENTATION('',(#{self.axis},#{n + 2}),#{self.context})"},
            "a mesh beside the solid": {**self.mesh(n), n + 3: f"TESSELLATED_SHAPE_REPRESENTATION('',(#{self.axis},#{n + 2}),"
                                                              f"#{self.context})",
                                        n + 4: f"SHAPE_REPRESENTATION_RELATIONSHIP('','',#{self.rep},#{n + 3})"},
        }[way])
        if way in ("no geometry at all", "only listed", "a wire", "a wire model"):
            del e[self.solid]
        if way == "only listed":                               # a part of the assembly that no shape defines
            for k in (self.definition, self.rep, self.shape, self.placed, self.relation, self.pair):
                del e[k]
        return self.write(e)

    def mesh(self, n):
        """Records n to n + 2: the wall as triangles, in its own frame."""
        at = ",".join(f"({x}.,{y}.,{z}.)" for x in (0, 5) for y in (0, 10) for z in (0, 10))
        sides = ((1, 2, 4, 3), (5, 7, 8, 6), (1, 5, 6, 2), (3, 4, 8, 7), (1, 3, 7, 5), (2, 6, 8, 4))
        three = ",".join(f"({a},{b},{c}),({a},{c},{d})" for a, b, c, d in sides)
        return {n: f"COORDINATES_LIST('',8,({at}))", n + 1: f"TRIANGULATED_FACE('',#{n},8,(),$,(1,2,3,4,5,6,7,8),({three}))",
                n + 2: f"TESSELLATED_SOLID('wall',(#{n + 1}),$)"}

    def write(self, e, first=""):
        return self.head + first + "\n" + "\n".join(f"#{k} = {v};" for k, v in sorted(e.items())) + \
            "\nENDSEC;\nEND-ISO-10303-21;\n"

    def rack(self, n, e):
        """Records n to n + 4, 30: a part with a shape and nothing in it."""
        return {n: "PRODUCT('rack','rack','',(#%d))" % self.refs(next(k for k, v in e.items() if v.startswith("PRODUCT(")))[0],
                n + 1: f"PRODUCT_DEFINITION_FORMATION('','',#{n})",
                n + 2: "PRODUCT_DEFINITION('design','',#%d,#%d)" % (n + 1, self.refs(self.whole)[-1]),
                n + 3: f"PRODUCT_DEFINITION_SHAPE('','',#{n + 2})",
                n + 30: f"SHAPE_DEFINITION_REPRESENTATION(#{n + 3},#{n + 4})",
                n + 4: f"SHAPE_REPRESENTATION('',(#{self.axis}),#{self.context})"}

    def put(self, n, whole, part, rep, into):
        """Records n to n + 4: one use of a part in another, at the origin; `rep`, `into`: their shapes."""
        return {n: f"NEXT_ASSEMBLY_USAGE_OCCURRENCE('{n}','put','',#{whole},#{part},$)",
                n + 1: f"PRODUCT_DEFINITION_SHAPE('','',#{n})",
                n + 2: f"ITEM_DEFINED_TRANSFORMATION('','',#{self.axis},#{self.axis})",
                n + 3: f"(REPRESENTATION_RELATIONSHIP('','',#{rep},#{into})"
                       f"REPRESENTATION_RELATIONSHIP_WITH_TRANSFORMATION(#{n + 2})SHAPE_REPRESENTATION_RELATIONSHIP())",
                n + 4: f"CONTEXT_DEPENDENT_SHAPE_REPRESENTATION(#{n + 3},#{n + 1})"}

    def misuse(self, way):
        """The scene with a readable wall that the assembly uses in another way."""
        e, n, first = dict(self.e), max(self.e) + 1, ""
        again = {n: f"NEXT_ASSEMBLY_USAGE_OCCURRENCE('9','again','',#{self.whole},#{self.part},$)",
                 n + 1: self.swap(self.shape, self.use, n), n + 2: self.swap(self.placed, self.shape, n + 1).replace(
                     f"#{self.relation}", f"#{n + 3}"), n + 3: self.swap(self.relation, self.pair, n + 4)}
        far = self.swap(self.pair, self.place, self.axis)                                # a place at the origin
        mapped = {n: f"REPRESENTATION_MAP(#{self.axis},#{self.rep})", n + 1: f"MAPPED_ITEM('',#{n},#{self.axis})"}
        shape = f"SHAPE_REPRESENTATION('',(#{self.axis},#{n + 1}),#{self.context})"
        shell = self.refs(self.other)[0]
        keep_out = {n: f"SHELL_BASED_SURFACE_MODEL('keep out',(#{shell}))"}
        with_itself = self.e[self.rep].replace(f",#{self.solid})", f",#{self.solid},#{n + 1})")
        lists = f"REPRESENTATION('',(#{n + 1}),#{self.context})"
        if way == "a number used twice":
            first = f"\n#{self.point} = CARTESIAN_POINT('',(0.,0.,0.));"
        e.update({
            "once more, with a place": {**again, n + 4: far},
            "once more at the same place": {**again, n + 4: self.e[self.pair]},
            "a relation written the other way round": {
                self.relation: re.sub(r"#(\d+),#(\d+)", r"#\2,#\1", self.e[self.relation], count=1),
                self.pair: re.sub(r"#(\d+),#(\d+)", r"#\2,#\1", self.e[self.pair], count=1)},
            "once more without a place": {n: again[n]},
            "a part inside itself": {n: again[n].replace(f"#{self.whole},", f"#{self.part},")},
            "an assembly inside its own part": {
                **again, n: again[n].replace(f"#{self.whole},#{self.part},", f"#{self.part},#{self.whole},"), n + 4: far},
            "a sub-assembly inside itself": {                                              # a rack: the wall, and a rack beside it
                **self.rack(n, e), **self.put(n + 5, n + 2, self.part, self.rep, n + 4),
                **self.put(n + 10, n + 2, n + 2, n + 4, n + 4),
                **self.put(n + 15, self.whole, n + 2, n + 4, self.refs(self.relation)[1])},
            "six times without places": {
                n: f"QUANTIFIED_ASSEMBLY_COMPONENT_USAGE('9','six','',#{self.whole},#{self.part},$,#{n + 1})",
                n + 1: "MEASURE_WITH_UNIT(COUNT_MEASURE(6.),#%d)" % next(k for k, v in e.items() if ".MILLI.,.METRE." in v)},
            "six times, by a count": {
                n: f"QUANTIFIED_ASSEMBLY_COMPONENT_USAGE('9','six','',#{self.whole},#{self.part},$,#{n + 1})",
                n + 1: f"MEASURE_WITH_UNIT(COUNT_MEASURE(6.),#{n + 2})", n + 2: f"CONTEXT_DEPENDENT_UNIT(#{n + 3},'pieces')",
                n + 3: "DIMENSIONAL_EXPONENTS(0.,0.,0.,0.,0.,0.,0.)"},
            "at two places": {
                n: f"CONTEXT_DEPENDENT_SHAPE_REPRESENTATION(#{n + 1},#{self.shape})",
                n + 1: self.swap(self.relation, self.pair, n + 2), n + 2: far},
            "at a place that is not there": {self.pair: self.swap(self.pair, self.place, 999999)},
            "at no place": {self.relation: self.e[self.relation].replace(f"#{self.pair}", "$")},
            "at half a point": {self.point: "CARTESIAN_POINT('',($,0.,0.))"},
            "at a point of a plane": {self.point: "CARTESIAN_POINT('',(40.,0.))"},
            "at infinity": {self.point: "CARTESIAN_POINT('',(1.E400,0.,0.))"},
            "a direction without a length": {self.up: "DIRECTION('',(0.,0.,0.))"},
            "a number used twice": {},
            "the shape of another part": {self.relation: self.swap(self.relation, self.rep, next(
                k for k, v in e.items() if self.other in self.refs(k) and "SHAPE_REPRESENTATION(" in v))},
            "a copy that belongs to no part": {**mapped, n + 2: shape},
            "a shape beside another one": {n: self.swap(self.relation, self.pair, n + 1), n + 1: far},
            "a body nobody knows and nobody lists": {n: f"SOME_VENDOR_SOLID('keep out',#{self.axis})"},
            "a block nobody lists": {n: f"BLOCK('keep out',#{self.axis},5.,10.,10.)"},
            "a block inside something else": {n: f"BLOCK('keep out',#{self.axis},5.,10.,10.)",
                                              n + 1: f"PROPERTY_DEFINITION('a block','',#{n})"},
            "a shell nobody lists": {n: f"OPEN_SHELL('keep out',(#{self.refs(self.refs(self.other)[0])[0]}))"},
            "a surface model nobody lists": {n: f"SHELL_BASED_SURFACE_MODEL('keep out',(#{self.refs(self.other)[0]}))"},
            "a wall nobody lists": {n: f"MANIFOLD_SOLID_BREP('keep out',#{self.refs(self.other)[0]})"},
            "axes nobody lists": {n: f"AXIS2_PLACEMENT_3D('',#{self.point},$,$)"},
            "a surface model in a list of values": {
                n: f"SHELL_BASED_SURFACE_MODEL('keep out',(#{self.refs(self.other)[0]}))",
                n + 1: f"REPRESENTATION('',(#{n}),#{self.context})", n + 2: f"PROPERTY_DEFINITION('a property','',#{self.part})",
                n + 3: f"PROPERTY_DEFINITION_REPRESENTATION(#{n + 2},#{n + 1})"},
            "a list of values": {
                n: "DESCRIPTIVE_REPRESENTATION_ITEM('note','a text')", n + 1: f"REPRESENTATION('',(#{n},#{self.point}),#{self.context})",
                n + 2: f"PROPERTY_DEFINITION('a property','',#{self.part})",
                n + 3: f"PROPERTY_DEFINITION_REPRESENTATION(#{n + 2},#{n + 1})"},
            "a wall written as a list of types": {
                n: f"(GEOMETRIC_REPRESENTATION_ITEM()MANIFOLD_SOLID_BREP(#{shell})REPRESENTATION_ITEM('keep out')SOLID_MODEL())"},
            "a body among harmless words": {n: "(CHARACTERIZED_OBJECT('x','')SOME_NOTE()SWEPT_DISK_SOLID())"},
            "a surface model with a colour": {**keep_out, n + 1: "PRESENTATION_STYLE_ASSIGNMENT((NULL_STYLE(.NULL.)))",
                                              n + 2: f"STYLED_ITEM('',(#{n + 1}),#{n})"},
            "a surface model on a layer": {**keep_out, n + 1: f"PRESENTATION_LAYER_ASSIGNMENT('0','',(#{n}))"},
            "a copy that nobody lists": mapped,
            "a copy with a colour": {**mapped, n + 2: "PRESENTATION_STYLE_ASSIGNMENT((NULL_STYLE(.NULL.)))",
                                     n + 3: f"STYLED_ITEM('',(#{n + 2}),#{n + 1})"},
            "a copy in a shape of a type nobody knows": {**mapped, n + 2: f"({lists}SHAPE_REPRESENTATION()SOME_VENDOR_SHAPE())"},
            "a copy in a view": {**mapped, n + 2: f"DRAUGHTING_MODEL('',(#{n + 1}),#{self.context})"},
            "a copy in a view of several types": {
                **mapped, n + 2: f"(DRAUGHTING_MODEL(){lists}SHAPE_REPRESENTATION()TESSELLATED_SHAPE_REPRESENTATION())"},
            "a shape that contains itself": {**mapped, self.rep: with_itself},
            "shapes that contain each other": {
                **mapped, self.rep: with_itself.replace(f"#{n + 1})", f"#{n + 3})"), n + 2: shape,
                n + 3: f"MAPPED_ITEM('',#{n + 4},#{self.axis})", n + 4: f"REPRESENTATION_MAP(#{self.axis},#{n + 2})"},
            "notes drawn as curves": {
                n: "COORDINATES_LIST('',3,((0.,0.,20.),(5.,0.,20.),(5.,5.,20.)))", n + 1: f"TESSELLATED_CURVE_SET('',#{n},((1,2,3)))",
                n + 2: f"TESSELLATED_GEOMETRIC_SET('note',(#{n + 1}))",
                n + 3: f"TESSELLATED_SHAPE_REPRESENTATION('',(#{n + 2}),#{self.context})"},
            "a unit of volume": {n: f"DERIVED_UNIT_ELEMENT(#{next(k for k, v in e.items() if '.MILLI.,.METRE.' in v)},3.)",
                                 n + 1: f"(DERIVED_UNIT((#{n}))VOLUME_UNIT())"},
            "surfaces that nobody lists": {
                n: f"SHELL_BASED_SURFACE_MODEL('',(#{self.refs(self.other)[0]}))",
                n + 1: f"MANIFOLD_SURFACE_SHAPE_REPRESENTATION('',(#{n}),#{self.context})"},
        }[way])
        return self.write(e, first)


# way of use -> (code of the refusal or None, what the message says)
MISUSES = {
    "once more, with a place": (None, None),
    "once more at the same place": (None, None),
    "a relation written the other way round": (None, None),
    "once more without a place": ("unplaced_parts", "(wall (use '9'): not handed over)"),
    "a part inside itself": ("unread_geometry", "(wall, which is used in itself)"),
    "an assembly inside its own part": ("unread_geometry", "which is used in itself)"),
    "a sub-assembly inside itself": ("unread_geometry", "(rack, which is used in itself)"),          # lane QA (X9): the importer crashes
    "six times without places": ("unplaced_parts", "(wall (use '9'): not handed over)"),
    "six times, by a count": ("unplaced_parts", "(MEASURE_WITH_UNIT: unit_component Entity has illegal type)"),
    "at two places": ("unplaced_parts", "placed 2 times)"),
    "at a place that is not there": ("unread_geometry", "refers to #999999, which is not there"),
    "at no place": ("unread_geometry", "transformation_operator not an Entity"),
    "at half a point": ("unread_geometry", "(CARTESIAN_POINT: coordinates not a Real)"),
    "at a point of a plane": ("unread_geometry", "(AXIS2_PLACEMENT_3D: its place is not a point in space)"),
    "at infinity": ("unread_geometry", "(AXIS2_PLACEMENT_3D: its place is not a point in space)"),
    "a direction without a length": ("unplaced_parts", "a direction of its place is none)"),
    "a number used twice": ("unread_geometry", "is there more than once)"),
    "the shape of another part": ("unread_geometry", "(a solid (MANIFOLD_SOLID_BREP))"),
    "a copy that belongs to no part": ("unplaced_parts", "(a shape with solids that belongs to no part)"),
    "a copy that nobody lists": ("unplaced_parts", "(a mapped copy of a shape with solids that no shape lists)"),
    "a copy with a colour": ("unplaced_parts", "(a mapped copy of a shape with solids that no shape lists)"),
    "a copy in a shape of a type nobody knows": ("unplaced_parts", "(a mapped copy of a shape with solids that no shape lists)"),
    "a copy in a view": (None, None),                          # how real files with annotations are written: a view
    "a copy in a view of several types": (None, None),         # shows the part; it is no second one
    "a shape that contains itself": ("unread_geometry", "(a shape that contains itself)"),        # the importer crashes on both
    "shapes that contain each other": ("unread_geometry", "(a shape that contains itself)"),
    "a wall written as a list of types": ("unread_geometry", "(MANIFOLD_SOLID_BREP, which the importer does not know)"),
    "a body among harmless words": ("unread_geometry", "(SWEPT_DISK_SOLID, which the importer does not know)"),
    "a surface model with a colour": ("unread_geometry", "(SHELL_BASED_SURFACE_MODEL 'keep out')"),
    "a surface model on a layer": ("unread_geometry", "(SHELL_BASED_SURFACE_MODEL 'keep out')"),
    "notes drawn as curves": (None, None),
    "a unit of volume": (None, None),
    "a shape beside another one": ("unplaced_parts", "without being a part)"),
    "a body nobody knows and nobody lists": ("unread_geometry", "(SOME_VENDOR_SOLID, which the importer does not know)"),
    "a block nobody lists": ("unread_geometry", "(BLOCK 'keep out')"),
    "a block inside something else": ("unread_geometry", "BLOCK 'keep out'"),
    "a shell nobody lists": (None, None),                      # a building block: no solid, no surface model
    "a surface model nobody lists": ("unread_geometry", "(SHELL_BASED_SURFACE_MODEL 'keep out')"),
    "a wall nobody lists": ("unread_geometry", "(solid 'keep out' (MANIFOLD_SOLID_BREP))"),
    "axes nobody lists": (None, None),
    "a surface model in a list of values": ("unread_geometry", "(SHELL_BASED_SURFACE_MODEL 'keep out')"),
    "a list of values": (None, None),
    "surfaces that nobody lists": ("unread_geometry", "(SHELL_BASED_SURFACE_MODEL)"),
}


# way -> (solids the loader lists, code of the refusal or None, what the message says)
WAYS = {
    "as it is": (3, None, None),
    "a CSG solid": (2, "unread_geometry", "(solid 'hidden' (CSG_SOLID): "),
    "a solid without a shell": (2, "unread_geometry", "(solid 'hidden' (MANIFOLD_SOLID_BREP): outer not an Entity)"),
    "a shell that is not there": (2, "unread_geometry", "refers to #999999, which is not there"),
    "an entity nobody knows": (2, "unread_geometry", "(SOME_VENDOR_SOLID, which the importer does not know"),
    "no plane under a face": (2, "unread_geometry", "(PLANE: position not an Entity)"),
    "a second body nobody reads": (3, "unread_geometry", "(solid 'hidden' (CSG_SOLID): "),
    "a second body nobody knows": (3, "unread_geometry", "(SOME_VENDOR_SOLID, which the importer does not know"),
    "a surface beside the solid": (3, "loose_surfaces", "has surface bodies beside the solids of wall, which are not "
                                                        "checked"),
    "a block beside the solid": (3, "unread_geometry", "(BLOCK 'hidden')"),
    "a ball beside the solid": (3, "unread_geometry", "(SPHERE)"),
    "a union beside the solid": (3, "unread_geometry", "(BOOLEAN_RESULT: "),
    "a shell beside the solid": (3, "unread_geometry", "(CLOSED_SHELL)"),
    "faces beside the solid": (3, "unread_geometry", "(GEOMETRIC_SET: elements Entity has illegal type)"),
    "a block in a second shape": (3, "unread_geometry", "(BLOCK)"),
    "points and curves beside the solid": (3, None, None),
    "a datum plane beside the solid": (3, None, None),
    "a mesh": (3, "unread_geometry", "has bodies that are a mesh without exact surfaces (wall), which nothing can measure"),
    "a mesh beside the solid": (4, "unread_geometry", "has bodies that are a mesh without exact surfaces (wall/SOLID[2])"),
    "only listed": (2, "no_geometry", "with a reason: wall"),
    "no geometry at all": (2, "no_geometry", "components without any geometry that could be read, or of curves and points "
                                             "alone, must be listed in [ignore] with a reason: wall"),
    "a wire": (2, "no_geometry", "or of curves and points alone, must be listed in [ignore] with a reason: wall"),
    "a wire model": (2, "no_geometry", "or of curves and points alone, must be listed in [ignore] with a reason: wall"),
}


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("MCCORE_CHECKER_ROOT", str(ROOT / "vendor"))
        from mccore import bootstrap
        bootstrap.install()
        cls.d = Path(tempfile.mkdtemp(prefix="mccore-c14-"))
        cls.addClassCleanup(shutil.rmtree, cls.d, True)
        cls.scene = Scene(cls.d)

    def project(self, step, declared=("a", "far", "wall"), ignore=()):
        """`declared`: the parts by their names, or {name in the project: name in the file}."""
        lines = ['schema = "motioncheck.core/1"', "[project]", 'name = "c14"', 'units = "mm"', "[inputs.x]",
                 f'file = "{step.name}"', f'sha256 = "{hashlib.sha256(step.read_bytes()).hexdigest()}"']
        for k in declared:
            select = declared[k] if isinstance(declared, dict) else k
            lines += [f"[parts.{k}]", 'input = "x"', f'select = "{select}"', 'confirmed_by = "scene, by hand"']
        lines += ["[[move]]", 'id = "go"', 'moving = "a"',
                  f"obstacles = {json.dumps([k for k in declared if k != 'a'])}",
                  "direction = [1.0, 0.0, 0.0]", "from_mm = 0.0", "to_mm = 60.0", "min_clearance_mm = 0.5",
                  "band_mm = 0.005", 'basis = "scene, by hand"']
        if ignore:
            lines += ["[ignore]"] + [f'"{k}" = "scene: says why"' for k in ignore]
        p = step.with_suffix(".toml")
        p.write_text("\n".join(lines) + "\n")
        return p

    def file(self, way, name="scene2.step"):
        p = self.d / name
        p.write_text(self.scene.misuse(way) if way in MISUSES else self.scene.lose(way))
        return p

    def evaluate(self, project):
        """(decision of the move, refusal)"""
        from mccore import engine, schema
        from mccore.errors import InputRefused
        try:
            return engine.evaluate(schema.parse(str(project)))["checks"][0]["decision"], None
        except InputRefused as e:
            return None, e

    def refused(self, project, code, said=""):
        """`said`: without the numbers of the records (#17), which a record gets that has no name of its own."""
        decision, e = self.evaluate(project)
        self.assertIsNone(decision, f"decided {decision}")
        codes = {e.code} | {r.get("code") for r in e.reasons if isinstance(r, dict)}
        self.assertIn(code, codes, e.message)
        self.assertIn(said, re.sub(r"(?<=[A-Z0-9]) #\d+(?=[:),])", "", e.message))
        return e


class Lost(Base):
    def test_every_way_is_refused_and_the_loader_says_nothing(self):
        from motioncheck.step_loader import load_step
        for way, (listed, code, said) in WAYS.items():
            with self.subTest(way):
                step = self.file(way)
                asm = load_step(str(step))
                self.assertEqual((len(asm.leaves), asm.load_check["ok"]), (listed, True), "what the loader lists")
                if code is None:
                    self.assertEqual(self.evaluate(self.project(step))[0], "FAIL")
                    self.refused(self.project(step, ("a", "far")), "unaccounted_solid")
                elif listed >= 3:                              # declared: its readable body is the obstacle
                    self.refused(self.project(step), code, said)
                else:                                          # not listed, so nobody is told that it exists
                    e = self.refused(self.project(step, ("a", "far")), code, said)
                    self.assertEqual("scene2.step" in e.message, code != "no_geometry", e.message)

    def test_every_use_of_a_part_is_accounted_for(self):
        """review rc1 C1, and what the lead found beside it: every use that the assembly states comes out, once, where it
        says, or the file is refused; also when the wall is declared and there."""
        from mccore import contents
        for way, (code, said) in MISUSES.items():
            with self.subTest(way):
                step = self.file(way)
                if code is None:
                    c = contents.look(step)
                    self.assertEqual((c.left_over(), c.empty, c.solids), ([], [], 4 if "once more" in way else 3))
                    if "once more" not in way:
                        self.assertEqual(self.evaluate(self.project(step))[0], "FAIL")
                else:
                    self.refused(self.project(step), code, said)

    def test_a_message_says_where_to_look(self):
        """A record without a name by its number in the file, a part that is only counted by its name."""
        s, n = self.scene, max(self.scene.e) + 1
        e = self.refused(self.project(self.file("no plane under a face")), "unread_geometry")
        plane = s.refs(s.refs(s.refs(s.solid)[0])[0])[-1]
        self.assertIn(f"(PLANE #{plane}: position not an Entity)", e.message)
        e = self.refused(self.project(self.file("a body among harmless words")), "unread_geometry")
        self.assertNotIn("#", e.message)
        for way in ("six times, by a count",):
            e = self.refused(self.project(self.file(way)), "unread_geometry")
            self.assertIn(f"(MEASURE_WITH_UNIT #{n + 1}: ", e.message)
            self.assertIn("(wall: counted, without a place for each)", " ".join(r["message"] for r in e.reasons))

    def test_a_lost_place_is_the_origin(self):
        """Why a reference to nothing is refused: the importer goes on without it, and nobody hears of it."""
        from motioncheck.step_loader import load_step
        from OCP.Bnd import Bnd_Box
        from OCP.BRepBndLib import BRepBndLib

        def ends(shape):
            b = Bnd_Box()
            BRepBndLib.AddOptimal_s(shape, b, False, False)
            return round(b.CornerMin().X()), round(b.CornerMax().X())
        for way, wall in (("as it is", (40, 45)), ("at a place that is not there", (0, 5)), ("at half a point", (0, 5)),
                          ("at no place", (0, 5))):
            with self.subTest(way):
                asm = load_step(str(self.file(way)))
                self.assertTrue(asm.load_check["ok"])
                self.assertEqual(sorted(ends(lf.shape) for lf in asm.leaves), sorted([(0, 10), (0, 10), wall]))

    def test_a_copy_placed_by_an_operator(self):
        """A mapped copy may be placed by a transformation operator. One that turns and shifts is where it says; a scaled one
        is not (the importer halves its place and leaves its size alone), and neither is one from axes of its own. The copy is
        in the wall's shape, and the wall stands at x = 40."""
        from mccore import contents
        from motioncheck.step_loader import load_step
        from OCP.Bnd import Bnd_Box
        from OCP.BRepBndLib import BRepBndLib
        s, n = self.scene, max(self.scene.e) + 1
        inside = next(k for k, v in s.e.items() if s.other in s.refs(k) and "SHAPE_REPRESENTATION(" in v)     # a's shape
        base = {n: f"REPRESENTATION_MAP(#{s.axis},#{inside})", n + 1: f"MAPPED_ITEM('',#{n},#{n + 2})",
                n + 3: "CARTESIAN_POINT('',(100.,50.,7.))", n + 4: "DIRECTION('',(0.,1.,0.))", n + 5: "DIRECTION('',(-1.,0.,0.))",
                n + 6: "DIRECTION('',(0.,0.,1.))", n + 7: "DIRECTION('',(1.,0.,0.))",
                n + 8: f"AXIS2_PLACEMENT_3D('',#{n + 3},$,$)",
                s.rep: s.e[s.rep].replace(f",#{s.solid})", f",#{s.solid},#{n + 1})")}

        def operator(x, y, z, scale="$"):
            return {n + 2: f"CARTESIAN_TRANSFORMATION_OPERATOR_3D('','','',{x},{y},#{n + 3},{scale},{z})"}
        turned = (130, 50, 7, 140, 60, 17)                                             # a (0..10) a quarter turn about z
        for name, more, box, why in (
                ("turned and shifted", operator(f"#{n + 4}", f"#{n + 5}", f"#{n + 6}"), turned, None),
                ("shifted", operator("$", "$", "$"), (140, 50, 7, 150, 60, 17), None),
                ("the same scale", operator(f"#{n + 4}", f"#{n + 5}", f"#{n + 6}", "1."), turned, None),
                ("scaled", operator("$", "$", "$", "2."), (90, 25, 4, 100, 35, 14), "it is scaled, mirrored or skewed"),
                ("mirrored", operator(f"#{n + 5}", f"#{n + 4}", f"#{n + 6}"), None, "it is scaled, mirrored or skewed"),
                ("skewed", operator(f"#{n + 7}", f"#{n + 7}", f"#{n + 6}"), None, "it is scaled, mirrored or skewed"),
                ("from other axes", {**operator("$", "$", "$"), n: f"REPRESENTATION_MAP(#{n + 8},#{inside})"}, None,
                 "its place is a transformation from axes of its own")):
            with self.subTest(name):
                step = self.d / "operator.step"
                step.write_text(s.write({**s.e, **base, **more}))
                c = contents.look(step)
                self.assertEqual(c.unplaced, [f"a mapped copy of a shape: {why}"] if why else [])
                self.assertEqual(c.damaged, [])
                if box:
                    self.assertEqual(bool(c.left_over()), why is not None)
                    found = []
                    for lf in load_step(str(step)).leaves:
                        b = Bnd_Box()
                        BRepBndLib.AddOptimal_s(lf.shape, b, False, False)
                        p, q = b.CornerMin(), b.CornerMax()
                        found.append(tuple(round(v) for v in (p.X(), p.Y(), p.Z(), q.X(), q.Y(), q.Z())))
                    self.assertIn(box, found)

    def repeated(self):
        """a at the origin, and one post used three times: beside the path, in it (40..45) and far away."""
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
        from OCP.gp import gp_Trsf, gp_Vec
        from OCP.STEPCAFControl import STEPCAFControl_Writer
        from OCP.STEPControl import STEPControl_AsIs
        from OCP.TCollection import TCollection_ExtendedString as Text
        from OCP.TDataStd import TDataStd_Name
        from OCP.TDocStd import TDocStd_Document
        from OCP.TopLoc import TopLoc_Location
        from OCP.XCAFDoc import XCAFDoc_DocumentTool
        doc = TDocStd_Document(Text("x"))
        shapes = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
        asm = shapes.NewShape()
        TDataStd_Name.Set_s(asm, Text("asm"))
        for name, size, places in (("a", (10., 10., 10.), [(0., 0., 0.)]),
                                   ("post", (5., 10., 10.), [(20., 30., 0.), (40., 0., 0.), (0., -90., 0.)])):
            part = shapes.AddShape(BRepPrimAPI_MakeBox(*size).Shape(), False)
            TDataStd_Name.Set_s(part, Text(name))
            for at in places:
                t = gp_Trsf()
                t.SetTranslation(gp_Vec(*at))
                shapes.AddComponent(asm, part, TopLoc_Location(t))
        shapes.UpdateAssemblies()
        p = self.d / "posts.step"
        w = STEPCAFControl_Writer()
        w.Transfer(doc, STEPControl_AsIs)
        w.Write(str(p))
        return p

    def posts(self, step, obstacles, ignore=()):
        """The project of a move past the posts named by index; `ignore`: posts by index."""
        lines = ['schema = "motioncheck.core/1"', "[project]", 'name = "posts"', 'units = "mm"', "[inputs.x]",
                 f'file = "{step.name}"', f'sha256 = "{hashlib.sha256(step.read_bytes()).hexdigest()}"',
                 "[parts.a]", 'input = "x"', 'select = "a"', 'confirmed_by = "by hand"']
        for k in obstacles:
            lines += [f"[parts.post{k}]", 'input = "x"', f'select = "post[{k}]"', 'confirmed_by = "by hand"']
        lines += ["[[move]]", 'id = "go"', 'moving = "a"', f"obstacles = {json.dumps([f'post{k}' for k in obstacles])}",
                  "direction = [1.0, 0.0, 0.0]", "from_mm = 0.0", "to_mm = 60.0", "min_clearance_mm = 0.5", "band_mm = 0.005",
                  'basis = "by hand"', "[ignore]", *(f'"post[{k}]" = "says why {k}"' for k in ignore)]
        p = step.with_suffix(".toml")
        p.write_text("\n".join(lines) + "\n")
        return p

    def test_a_part_that_is_used_several_times(self):
        """Its uses are told apart by the paths that `inventory` prints. Until rc1 "post[2]" was refused as a wildcard in
        `select`, but not in `[ignore]`: the only way on led to a PASS straight through the post (QA)."""
        from mccore import engine, schema
        from mccore.cli import text_report
        step = self.repeated()
        r = engine.evaluate(schema.parse(str(self.posts(step, (1, 2, 3)))))
        c = r["checks"][0]
        self.assertEqual((c["decision"], c["first_event"]["member_b"]), ("FAIL", "post2"))
        self.assertAlmostEqual(c["first_event"]["pose"]["s_mm"], 29.5, delta=0.01)
        self.assertEqual([p["solid"] for p in r["parts"]], ["a", "post[1]", "post[2]", "post[3]"])
        r = engine.evaluate(schema.parse(str(self.posts(step, (1, 3), (2,)))))
        self.assertEqual((r["overall"], r["ignored"]), ("PASS", [{"solid": "post[2]", "reason": "says why 2"}]))
        self.assertIn("\nignored, in no check: post[2] (says why 2)\n", text_report(r))        # what a PASS does not see
        p = self.posts(step, (1, 2, 3))
        for name, says in (("post", "matches 3 solids (post[1], post[2], post[3]); name one exact path"),
                           ("post[4]", "no solid named 'post[4]' in input x (exact names only, no wildcards)"),
                           ("post*", "no solid named 'post*' in input x (exact names only, no wildcards)"),
                           ("pillar", "no solid named 'pillar' in input x")):
            with self.subTest(name):
                q = self.d / "posts2.toml"
                q.write_text(p.read_text().replace('select = "post[2]"', f'select = "{name}"'))
                _, e = self.evaluate(q)
                self.assertTrue(any(x["message"].endswith(says) for x in e.reasons), e.reasons)

    def test_a_listed_part_is_not_hidden_by_its_name(self):
        """A part without a shape that has the name of a readable one: naming that one does not speak for it."""
        s = self.scene
        n = max(s.e) + 1
        e = {**s.e, n: "PRODUCT('far','far','',())", n + 1: f"PRODUCT_DEFINITION_FORMATION('','',#{n})",
             n + 2: f"PRODUCT_DEFINITION('design','',#{n + 1},#{s.refs(s.part)[-1]})",
             n + 3: f"NEXT_ASSEMBLY_USAGE_OCCURRENCE('9','','',#{s.whole},#{n + 2},$)"}
        step = self.d / "names2.step"
        step.write_text(s.write(e))
        self.refused(self.project(step), "no_geometry", "with a reason: far")
        decision, refusal = self.evaluate(self.project(step, ignore=["far"]))
        self.assertIsNone(decision)
        self.assertIsNotNone(refusal)

    def test_a_part_in_another_file(self):
        """Refused whether the other files are there or not: no digest of the result would cover them."""
        write_step(self.d, "several.step", self.scene.PARTS, "ext_")
        step = self.d / "several.step"
        self.assertTrue((self.d / "ext_wall.stp").is_file())
        self.refused(self.project(step), "external_files", "several.step refers to other files (ext_a.stp, ext_far.stp, "
                     "ext_wall.stp), which no result records, and a part may be in one of them: export the assembly as one STEP "
                     "file, without references to other files or documents")

    def test_nothing_after_the_end_is_passed_over(self):
        """The parser stops at the first end mark. What is written after it is in the file, and so is a wall there; whatever
        stands around it (an apostrophe in a note begins no text, and must not hide what follows)."""
        from mccore import contents
        s = self.scene
        more = f"#900001=MANIFOLD_SOLID_BREP('keep out',#{s.refs(s.solid)[0]});\n"
        whole = s.write(s.e)
        for name, text, lost in (
                ("a data section", whole + "DATA;\n" + more + "ENDSEC;\nEND-ISO-10303-21;\n", 1),
                ("a record alone", whole + more, 1),
                ("a second file", whole + whole, 1),
                ("a second file between two notes", whole + "-- it's the second one\n" + whole + "-- that's all\n", 1),
                ("on the same line", whole.rstrip() + more, 1),
                ("half a comment", whole + "/* " + more, 1),
                ("a reference", whole + "REFERENCE;\nENDSEC;\n", 1),
                ("a signature", whole + "SIGNATURE;\nMIAGCSqGSIb3DQEHAqCAMIACAQExDzANBglg==\nENDSEC;\n", 0),
                ("a note", whole + "-- exported by the vault's tool, 3 parts\n", 0),
                ("blanks", whole + " \n\r\n\t\n", 0),
                ("a comment", whole + "/* #900001=MANIFOLD_SOLID_BREP('keep out',#1); */\n/* it's all */", 0),
                ("a comment before the end", whole.replace("ENDSEC;\nEND-ISO", "/* #900001=BLOCK('it''s',#1); */\nENDSEC;\nEND-ISO"), 0),
                ("the end mark in a text", s.write({**s.e, 900001: "DESCRIPTIVE_REPRESENTATION_ITEM('END-ISO-10303-21;','')"}), 0),
                ("a text", s.write({**s.e, 900001: "DESCRIPTIVE_REPRESENTATION_ITEM('it''s #7=BLOCK()','#8 = /* #9=X();')"}), 0),
                ("a record over lines", whole.replace("=", "=\n\n"), 0)):
            with self.subTest(name):
                step = self.d / "after.step"
                step.write_text(text)
                c = contents.look(step)
                self.assertEqual(c.damaged, ["more of it after its end mark"] if lost else [])
                if lost:
                    self.refused(self.project(step), "unread_geometry", "(more of it after its end mark)")
                else:
                    self.assertEqual((c.left_over(), c.solids), ([], 3))
        step.write_text(re.sub(r"\n#(\d+) =", r"\n#\1 /* it's */ =", whole))     # allowed, and the parser cannot read it
        self.assertEqual(contents._written(step)[0], sorted(s.e))
        self.refused(self.project(step), "unread_geometry", " is no record")

    def test_every_record_is_the_one_that_is_written(self):
        """Not only as many: the parser ends a text at the next apostrophe that a comma or a bracket follows, which is not
        what the standard says. So one record can be hidden from it (the wall), and another one made up."""
        from mccore import contents
        s, shell = self.scene, self.scene.refs(self.scene.solid)[0]
        hidden = (f"#900001=SOME_NOTE('x'/* */);\n#900002=MANIFOLD_SOLID_BREP('keep out',#{shell});\n"
                  "#900003=SOME_NOTE('y'');\n#900004=SOME_NOTE(''z');\n")
        step = self.d / "hidden.step"
        step.write_text(s.write(s.e).replace("ENDSEC;\nEND-ISO", hidden + "ENDSEC;\nEND-ISO"))
        reader, model = contents.parse(step)                                      # the model lives as long as its reader
        self.assertEqual((model.NbEntities(), len(contents._written(step)[0])), (len(s.e) + 3, len(s.e) + 3))
        self.refused(self.project(step), "unread_geometry", "(record #900002, which the importer does not read as it is written)")

    def test_curves_beside_a_solid_need_nothing(self):
        """An axis drawn as a line makes a component of its own without a body: nothing of it was lost (an endless line comes
        out as nothing at all)."""
        from mccore import contents
        s, n = self.scene, max(self.scene.e) + 1
        line = {n: "CARTESIAN_POINT('',(0.,0.,0.))", n + 1: "DIRECTION('',(0.,0.,1.))", n + 2: f"VECTOR('',#{n + 1},1.)",
                n + 3: f"LINE('',#{n},#{n + 2})"}
        for name, items, last in (("a piece of a line", {n + 4: f"TRIMMED_CURVE('',#{n + 3},(PARAMETER_VALUE(0.)),("
                                                               "PARAMETER_VALUE(9.)),.T.,.PARAMETER.)"}, n + 4),
                                  ("an endless line", {}, n + 3)):
            with self.subTest(name):
                step = self.d / "axis.step"
                step.write_text(s.write({
                    **s.e, **line, **items, n + 5: f"GEOMETRIC_CURVE_SET('axis',(#{last}))",
                    n + 6: f"GEOMETRICALLY_BOUNDED_WIREFRAME_SHAPE_REPRESENTATION('',(#{s.axis},#{n + 5}),#{s.context})",
                    n + 7: f"SHAPE_REPRESENTATION_RELATIONSHIP('','',#{s.rep},#{n + 6})"}))
                c = contents.look(step)
                self.assertEqual((c.left_over(), c.empty, c.solids), ([], [], 3))
                self.assertEqual(self.evaluate(self.project(step, ("a", "far"), ["wall/SOLID"]))[0], "PASS")
                e = self.refused(self.project(step, ("a", "far")), "unaccounted_solid")
                self.assertIn("wall/SOLID", str(e.reasons))

    def test_a_sketch_that_two_parts_share(self):
        """The curves beside a's body are also all there is of the wall: beside a they need nothing, the wall is named. In
        whatever order the file lists the parts, and whoever else lists the curves beside a body: a in one shape, or the
        assembly itself (a file that crashed a first version, which asked such a component for a name that it does not have)."""
        from mccore import contents
        s = self.scene
        n = max(s.e) + 1
        inside = next(k for k, v in s.e.items() if s.other in s.refs(k) and "SHAPE_REPRESENTATION(" in v)     # a's shape
        curve = s.refs(s.refs(s.refs(s.refs(s.refs(s.refs(s.other)[0])[0])[0])[0])[0])[-1]
        a, b, c = s.refs(curve)
        sketch = {n: "TRIMMED_CURVE('',#%d,(#%d),(#%d),.T.,.CARTESIAN.)" % (c, s.refs(a)[0], s.refs(b)[0]),
                  n + 1: f"GEOMETRIC_CURVE_SET('sketch',(#{n}))",
                  n + 2: f"GEOMETRICALLY_BOUNDED_WIREFRAME_SHAPE_REPRESENTATION('',(#{s.axis},#{n + 1}),#{s.context})",
                  n + 3: f"SHAPE_REPRESENTATION_RELATIONSHIP('','',#{inside},#{n + 2})",
                  s.rep: f"GEOMETRICALLY_BOUNDED_WIREFRAME_SHAPE_REPRESENTATION('',(#{s.axis},#{n + 1}),#{s.context})"}
        two = {k: v for k, v in {**s.e, **sketch}.items() if k != s.solid}
        one = {k: v for k, v in two.items() if k not in (n + 2, n + 3)}                          # a lists both itself
        one[inside] = one[inside].replace(f"#{s.other}", f"#{s.other},#{n + 1}")
        top = s.refs(s.one("SHAPE_DEFINITION_REPRESENTATION(", s.one("PRODUCT_DEFINITION_SHAPE(", s.whole)))[-1]
        its = {k: v for k, v in {**s.e, **sketch}.items() if k not in (n + 2, n + 3)}            # the assembly does
        its[top] = re.sub(r"\),(#\d+)\)$", rf",#{s.solid},#{n + 1}),\1)", its[top])
        for name, e, solids, up in (("a first", two, 2, False), ("the wall first", two, 2, True), ("in one shape", one, 2, False),
                                    ("in one shape, backwards", one, 2, True), ("in the assembly", its, 3, False)):
            with self.subTest(name):
                records, step = sorted(e, reverse=up), self.d / "shared.step"
                step.write_text(s.head + "\n" + "\n".join(f"#{k} = {e[k]};" for k in records) + "\nENDSEC;\nEND-ISO-10303-21;\n")
                c = contents.look(step)
                self.assertEqual((c.left_over(), c.empty, c.solids), ([], ["wall"], solids))

    def test_a_reason_is_given_for_one_solid(self):
        """A name that fits several solids is no reason for any of them, as in `select`: one of them may be in the way."""
        step = self.repeated()
        p = self.posts(step, (1,), (3,))
        self.refused(p, "unaccounted_solid")
        p.write_text(p.read_text() + '"post" = "all of them are far away"\n')
        self.refused(p, "ignored_part")                                            # post[1] is declared
        write_step(self.d, "pins.step", (("a", (10., 10., 10.), (0., 0., 0.)), ("far", (10., 10., 10.), (0., 30., 0.)),
                                         ("pin", (2., 10., 10.), (40., 0., 0.)), ("pin", (2., 10., 10.), (0., 90., 0.))))
        step = self.d / "pins.step"
        e = self.refused(self.project(step, ("a", "far"), ["pin"]), "ambiguous_ignore")
        self.assertIn("ignore.pin: fits 2 solids (pin[1], pin[2]); ignore each by its exact path, with its reason", str(e.reasons))
        e = self.refused(self.project(step, ("a", "far"), ["pin[2]"]), "unaccounted_solid")
        self.assertIn("in [ignore] with a reason: pin[1]", str(e.reasons))
        self.assertEqual(self.evaluate(self.project(step, ("a", "far"), ["pin[1]", "pin[2]"]))[0], "PASS")

    def test_what_may_be_ignored(self):
        """A component without geometry, or one with everything in it, by name and with a reason; never a lost solid."""
        two = ("a", "far")
        self.assertEqual(self.evaluate(self.project(self.file("no geometry at all"), two, ["wall"]))[0], "PASS")
        self.assertEqual(self.evaluate(self.project(self.file("only listed"), two, ["wall"]))[0], "PASS")
        self.assertEqual(self.evaluate(self.project(self.file("a wire"), two, ["wall"]))[0], "PASS")
        self.assertEqual(self.evaluate(self.project(self.file("a surface beside the solid"), two, ["wall"]))[0], "PASS")
        self.assertEqual(self.evaluate(self.project(self.file("as it is"), two, ["wall"]))[0], "PASS")
        for way in ("a CSG solid", "a second body nobody reads", "an entity nobody knows", "a block beside the solid"):
            with self.subTest(way):
                self.refused(self.project(self.file(way), two, ["wall"]), "unread_geometry")
        self.refused(self.project(self.file("no geometry at all"), two, ["wall", "door"]), "dangling_ignore", "")

    def test_every_ignored_name_means_one_thing(self):
        """A wall that is far away is ignored, and there is a second thing of that name, in the path: a solid, a skin, a wire,
        or a skin beside the solid of a declared part. What a line is about is looked up once, over everything there is."""
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
        from OCP.gp import gp_Pnt
        from OCP.TopAbs import TopAbs_SHELL, TopAbs_WIRE
        from OCP.TopExp import TopExp_Explorer
        from OCP.TopoDS import TopoDS_Builder, TopoDS_Compound

        def box(x, y):
            return BRepPrimAPI_MakeBox(gp_Pnt(x, y, 0.), 5., 10., 10.).Shape()

        def of(shape, kind):
            return TopExp_Explorer(shape, kind).Current()

        def together(*shapes):
            out, b = TopoDS_Compound(), TopoDS_Builder()
            b.MakeCompound(out)
            for x in shapes:
                b.Add(out, x)
            return out
        away, near = box(0., 60.), box(40., 0.)
        skin, wire = of(near, TopAbs_SHELL), of(near, TopAbs_WIRE)
        two, wall = ("a", "far"), {**{k: k for k in ("a", "far")}, "wall": "door/wall"}
        for name, tree, tries in (
            ("two solids", {"wall": away, "door": {"wall": near}},
             ((two, ["wall"], "unaccounted_solid", "door/wall"), (two, ["door/wall"], "unaccounted_solid", "wall"))),
            ("a skin and a solid", {"wall": skin, "door": {"wall": away}},
             ((two, ["wall"], "unaccounted_solid", "door/wall"), (two, ["door/wall"], "non_solid", ": wall"),
              (two, ["wall", "door/wall"], None, ""), ({"a": "a", "far": "far", "x": "wall"}, ["wall"], "missing_part", "has no solid"))),
            ("a wire and a solid", {"wall": wire, "door": {"wall": away}},
             ((two, ["wall"], "unaccounted_solid", "door/wall"), (two, ["door/wall"], "no_geometry", ": wall"),
              (two, ["wall", "door/wall"], None, ""))),
            ("two in assemblies", {"frame": {"wall": skin}, "door": {"wall": away}},
             ((two, ["wall"], "non_solid", ": frame/wall"),
              (two, ["wall", "frame/wall"], "ambiguous_ignore", "fits 2 components (door/wall, frame/wall)"),
              (two, ["door/wall", "frame/wall"], None, ""))),
            ("a skin beside a solid", {"wall": away, "door": {"wall": together(box(20., 30.), skin)}},
             ((wall, ["wall"], "loose_surfaces", "door/wall"), (wall, ["wall", "door/wall"], "ignored_part", "door/wall"),
              (two, ["wall", "door/wall"], None, ""))),
        ):
            step = self.d / "names.step"
            write_tree(self.d, step.name, {"a": BRepPrimAPI_MakeBox(10., 10., 10.).Shape(), "far": box(20., -30.), **tree})
            for declared, ignore, code, said in tries:
                with self.subTest(name, ignored=ignore, parts=list(declared)):
                    project = self.project(step, declared, ignore)
                    if code is None:
                        self.assertEqual(self.evaluate(project)[0], "PASS")
                    else:
                        e = self.refused(project, code)
                        self.assertIn(said, " ".join([e.message, *(r.get("message", "") for r in e.reasons)]))

    def test_a_reason_names_the_file_too(self):
        """Two inputs with the same names: the second one's wall may stand somewhere else."""
        one, two = self.file("as it is", "one.step"), self.file("as it is", "two.step")
        p = self.project(one)
        text = p.read_text().replace("[parts.a]", f"""[inputs.y]
file = "two.step"
sha256 = "{hashlib.sha256(two.read_bytes()).hexdigest()}"
[parts.a2]
input = "y"
select = "a"
confirmed_by = "scene, by hand"
[parts.a]""", 1).replace("direction =", 'excluded = {a2 = "the other file"}\ndirection =')
        p.write_text(text)
        e = self.refused(p, "unaccounted_solid")
        self.assertIn("@2:far, @2:wall", str(e.reasons))
        p.write_text(text.replace('obstacles = ["far", "wall"]', 'obstacles = ["far"]').replace(
            '[parts.wall]\ninput = "x"\nselect = "wall"\nconfirmed_by = "scene, by hand"\n', "") +
            '[ignore]\n"@2:far" = "a second time"\nwall = "far away"\n')
        e = self.refused(p, "ambiguous_ignore")
        self.assertIn("ignore.wall: fits 2 solids (@1:wall, @2:wall)", str(e.reasons))
        p.write_text(text + '[ignore]\n"@2:far" = "a second time"\n"@2:wall" = "a second time"\n')
        self.assertEqual(self.evaluate(p)[0], "FAIL")

    def test_two_files(self):
        """The name tells the file: only the second one holds a component without geometry."""
        one, two = self.file("as it is", "one.step"), self.file("no geometry at all", "two.step")
        p = self.project(one)
        text = p.read_text().replace("[parts.a]", f'''[inputs.y]
file = "two.step"
sha256 = "{hashlib.sha256(two.read_bytes()).hexdigest()}"
[parts.a2]
input = "y"
select = "a"
confirmed_by = "scene, by hand"
[parts.far2]
input = "y"
select = "far"
confirmed_by = "scene, by hand"
[parts.a]''', 1).replace("direction =", 'excluded = {a2 = "the other file", far2 = "the other file"}\ndirection =')
        p.write_text(text)
        self.refused(p, "no_geometry", "must be listed in [ignore] with a reason: @2:wall")
        p.write_text(text + '[ignore]\n"wall" = "of which file?"\n')
        self.refused(p, "no_geometry", "@2:wall")
        p.write_text(text + '[ignore]\n"@2:wall" = "scene: says why"\n')
        self.assertEqual(self.evaluate(p)[0], "FAIL")
        two.write_text(self.scene.lose("a CSG solid"))
        p.write_text(re.sub(r'(file = "two.step"\nsha256 = )"[0-9a-f]*"',
                            rf'\1"{hashlib.sha256(two.read_bytes()).hexdigest()}"', p.read_text()))
        self.refused(p, "unread_geometry", "input y: two.step holds records that cannot be read as they are written")

    def test_a_shell_in_several_pieces(self):
        """Lane pre, fourth pass: a cube inside of a cube, all their faces in one CLOSED_SHELL. The importer makes two shells of it and
        turns one round as it sees fit: a part inside the inner cube was a PASS. As a body with a void the same is an ordinary part."""
        import build123d as bd
        from mccore import contents
        hollow = bd.Box(20, 20, 20) - bd.Box(7, 7, 7)
        write_tree(self.d, "hollow.step", {"a": bd.Box(1, 1, 1).moved(bd.Location((60, 0, 0))).solids()[0].wrapped,
                                           "wall": hollow.solids()[0].wrapped})
        step = self.d / "hollow.step"
        self.assertEqual(contents.look(step).left_over(), [])
        self.assertEqual(self.evaluate(self.project(step, ("a", "wall")))[1], None)
        text = " ".join(step.read_text().split())
        name, outer, oriented = re.search(r"BREP_WITH_VOIDS\s*\(\s*('[^']*')\s*,\s*#(\d+)\s*,\s*\(\s*#(\d+)\s*\)\s*\)", text).groups()
        inner = re.search(rf"#{oriented}\s*=\s*ORIENTED_CLOSED_SHELL\s*\(\s*'[^']*'\s*,\s*\*\s*,\s*#(\d+)", text)[1]
        faces = {k: re.search(rf"#{k}\s*=\s*CLOSED_SHELL\s*\(\s*'[^']*'\s*,\s*\(([^)]*)\)", text)[1] for k in (outer, inner)}
        text = re.sub(r"BREP_WITH_VOIDS\s*\([^)]*\)\s*\)", f"MANIFOLD_SOLID_BREP({name},#{outer})", text)
        text = text.replace(faces[outer], f"{faces[outer]},{faces[inner]}", 1)
        text = re.sub(rf"#({oriented}|{inner})\s*=\s*[^;]*;", "", text)
        step.write_text(text.replace("DATA;", "DATA;\n").replace("; ", ";\n"))
        (code, said), = contents.look(step).left_over()
        self.assertEqual(code, "unread_geometry")
        self.assertRegex(said, r"written as one shell and is in several pieces \(.*MANIFOLD_SOLID_BREP")
        self.refused(self.project(step, ("a", "wall")), "unread_geometry", "is in several pieces")

    def test_a_ring_that_crosses_itself(self):
        """Lane pre, fourth pass: a crowned roller, 8 mm high, its side a part of a ring 45/50 between two circles and no seam. The
        importer takes both parts of the ring."""
        from mccore import contents
        f = ROOT / "tests" / "fixtures" / "roller_without_seam.step"
        self.assertRegex(contents.look(f).left_over()[0][1], r"a ring that crosses itself, of which the importer took both parts \(.*BREP")
        step = self.d / f.name
        step.write_bytes(f.read_bytes())
        self.refused(self.project(step, {"a": "probe", "roller": "part"}), "unread_geometry", "a ring that crosses itself")

    def test_ordinary_files_are_accounted_for(self):
        """The shipped examples, several inputs, nested assemblies, repeated names, one single part, surface bodies."""
        import build123d as bd
        from mccore import contents
        from motioncheck.step_loader import load_step

        def solid(name, x, y=0.0):
            s = bd.Solid(bd.Box(2, 2, 2).moved(bd.Location((x, y, 0))).wrapped)
            s.label = name
            return s
        sheet = bd.Face.make_rect(4, 4).moved(bd.Location((0, 0, 30)))
        sheet.label = "sheet"
        inner = bd.Compound(label="sub", children=[solid("bolt", 20), solid("bolt", 24), solid("a/b (1.5)", 28)])
        twice = bd.Compound(label="sub", children=[solid("bolt", 40)])
        made = {"nested": bd.Compound(label="top", children=[solid("a", 0), inner, twice, sheet]),
                "single": solid("alone", 0)}
        files = sorted((ROOT / "examples").rglob("*.st*p"))
        self.assertGreater(len(files), 2)
        for name, shape in made.items():
            p = self.d / f"{name}.step"
            self.assertTrue(bd.export_step(shape, str(p)))
            files.append(p)
        files.append(self.file("a second readable body"))
        for f in files:
            with self.subTest(f.name):
                c, asm = contents.look(f), load_step(str(f))
                self.assertEqual((c.left_over(), c.empty), ([], []))
                self.assertEqual((c.solids, c.surfaces), (len({lf.node for lf in asm.leaves}), asm.non_solid))

    def test_paths_are_the_loaders(self):
        """A component without geometry is named the way the loader names the others, so [ignore] can name it."""
        from mccore import contents
        from motioncheck.step_loader import load_step
        names = ["bolt", "bolt", "a/b (1.5)", "x.y"]
        parts = [(n, (2., 2., 2.), (5. * i, 0., 0.)) for i, n in enumerate(names)]
        write_step(self.d, "names.step", parts)
        full = self.d / "names.step"
        want = [lf.node for lf in load_step(str(full)).leaves]
        self.assertEqual(len(set(want)), 4, want)
        text = full.read_text()
        start = text.index("DATA;") + 5
        e = {int(m[1]): " ".join(m[2].split()) for m in
             re.finditer(r"#(\d+)\s*=\s*(.*?);\s*(?=#\d+\s*=|\Z)", text[start:text.rindex("ENDSEC;")], re.S)}
        for k, v in list(e.items()):
            if v.startswith("MANIFOLD_SOLID_BREP("):
                del e[k]
            elif v.startswith("ADVANCED_BREP_SHAPE_REPRESENTATION("):
                r = re.findall(r"#(\d+)", v)
                e[k] = f"SHAPE_REPRESENTATION('',(#{r[0]}),#{r[-1]})"
        bare = self.d / "bare.step"
        bare.write_text(text[:start] + "\n" + "\n".join(f"#{k} = {v};" for k, v in sorted(e.items())) +
                        "\nENDSEC;\nEND-ISO-10303-21;\n")
        self.assertEqual(contents.look(bare).empty, want)


class CommandLine(Base):
    def run_cli(self, *args):
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        env["MCCORE_PYTHON"] = sys.executable
        return subprocess.run([str(MCCORE), *map(str, args)], capture_output=True, text=True, env=env, cwd=self.d,
                              timeout=600)

    def test_inventory_names_what_is_missing(self):
        for way, said in (("a block beside the solid", "REFUSED FOR CHECKING: lost.step holds geometry that the "
                           "importer does not read (BLOCK 'hidden')"),
                          ("at a place that is not there", "REFUSED FOR CHECKING: lost.step holds records that cannot be "
                           "read as they are written (#"),
                          ("no geometry at all", "(component without a body: list it in [ignore] with a reason)")):
            with self.subTest(way):
                step = self.file(way, "lost.step")
                r = self.run_cli("inventory", step, "--json", self.d / "inv.json")
                self.assertEqual(r.returncode, 2 if way != "no geometry at all" else 0, r.stderr)
                self.assertIn(said, r.stdout)
                doc = json.loads((self.d / "inv.json").read_text())
                (self.d / "inv.json").unlink()
                self.assertEqual(len(doc["solids"]), {"at a place that is not there": 0, "no geometry at all": 2}.get(way, 3))
                self.assertEqual((bool(doc["not_accounted_for"]), doc["without_geometry"]),
                                 (way != "no geometry at all", [] if way != "no geometry at all" else ["wall"]))

    def test_check_and_replay_refuse(self):
        """A result of the whole scene; then its STEP file loses the wall, and file and result are made to agree."""
        step = self.file("as it is", "s.step")
        p = self.project(step)
        out = self.d / "s.json"
        self.assertEqual(self.run_cli("check", p, "--json", out).returncode, 1)
        self.assertEqual(self.run_cli("replay", out).returncode, 0)
        step.write_text(self.scene.lose("a block beside the solid"))
        old = p.read_text()
        new = re.sub(r'sha256 = "[0-9a-f]*"', f'sha256 = "{hashlib.sha256(step.read_bytes()).hexdigest()}"', old)
        p.write_text(new)
        r = self.run_cli("check", p, "--json", self.d / "s2.json")
        self.assertEqual((r.returncode, (self.d / "s2.json").exists()), (2, False), r.stdout + r.stderr)
        self.assertRegex(r.stderr, r"(?m)^unread_geometry: input x: s\.step holds geometry")
        self.assertNotEqual(self.run_cli("replay", out).returncode, 0)


if __name__ == "__main__":
    unittest.main()
