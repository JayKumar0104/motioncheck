"""Phase 17: what a STEP file holds and the checker's importer does not hand over (server/contents.py).

The checker lists the solids that come out of the importer. A body of a kind the importer does not read, a broken one, one
more use of a part without a place or a part kept in another file is missing from that list without a word, and a move
through it passes. The model view has to name it, and a check of such a file is never current: however the file begins, and
also when the component is meant to have no solid (review round rc1, W1: a CURRENT PASS beside such a warning).

`Scene` writes three boxes with OCCT's own writer (a, far, wall) and then writes the wall in ways that get lost."""
from __future__ import annotations

import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from workbench.tests import _custody17 as C
from workbench.tests.test_phase17_watch import Jobs, write_in_several_files


def words(message):
    """A message without the numbers that records without a name of their own get (#17)."""
    return re.sub(r"(?<=[A-Z0-9]) #\d+(?=[:),])", "", message)


class Scene:
    """STEP text of three boxes in one assembly; `lose(way)` is the same file with the wall written another way."""
    WAYS = ("a CSG solid", "an extruded solid", "a solid without a shell", "an entity nobody knows", "no plane under a face",
            "a second body nobody reads", "a surface beside the solid", "a block beside the solid",
            "a shell beside the solid", "a datum plane beside the solid", "no geometry at all", "only listed", "a wire",
            "once more without a place", "at a place that is not there", "of surfaces alone")

    def __init__(self, folder):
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
        for name, size, at in (("a", (10., 10., 10.), (0., 0., 0.)), ("far", (10., 10., 10.), (0., 30., 0.)),
                               ("wall", (5., 10., 10.), (40., 0., 0.))):
            part = shapes.AddShape(BRepPrimAPI_MakeBox(*size).Shape(), False)
            TDataStd_Name.Set_s(part, Text(name))
            t = gp_Trsf()
            t.SetTranslation(gp_Vec(*at))
            shapes.AddComponent(asm, part, TopLoc_Location(t))
        shapes.UpdateAssemblies()
        p = Path(folder) / "scene.step"
        w = STEPCAFControl_Writer()
        w.Transfer(doc, STEPControl_AsIs)
        w.Write(str(p))
        self.text = p.read_text()
        data = self.text[self.text.index("DATA;") + 5:self.text.rindex("ENDSEC;")]
        self.head = self.text[:self.text.index("DATA;") + 5]
        self.e = {int(m[1]): " ".join(m[2].split()) for m in
                  re.finditer(r"#(\d+)\s*=\s*(.*?);\s*(?=#\d+\s*=|\Z)", data, re.S)}
        self.solid = max(k for k, v in self.e.items() if v.startswith("MANIFOLD_SOLID_BREP("))       # the wall is last
        self.rep = next(k for k, v in self.e.items() if v.startswith("ADVANCED_BREP_SHAPE_REPRESENTATION(") and
                        self.solid in self.refs(k))
        self.axis, self.context = self.refs(self.rep)[0], self.refs(self.rep)[-1]
        self.definition = next(k for k, v in self.e.items() if v.startswith("SHAPE_DEFINITION_REPRESENTATION(") and
                               self.refs(k)[-1] == self.rep)
        # how the assembly uses the wall: use <- shape of the use <- placed <- relation -> pair of axes
        self.part = self.refs(self.refs(self.definition)[0])[0]
        self.use = self.one("NEXT_ASSEMBLY_USAGE_OCCURRENCE(", self.part)
        self.shape = self.one("PRODUCT_DEFINITION_SHAPE(", self.use)
        self.placed = self.one("CONTEXT_DEPENDENT_SHAPE_REPRESENTATION(", self.shape)
        self.relation = self.refs(self.placed)[0]
        self.pair = self.refs(self.relation)[-1]

    def one(self, kind, of):
        return next(k for k, v in self.e.items() if v.startswith(kind) and of in self.refs(k))

    def refs(self, k):
        return [int(x) for x in re.findall(r"#(\d+)", self.e[k])]

    def lose(self, way):
        e, n = dict(self.e), max(self.e) + 1
        shell = self.refs(self.solid)[0]
        block = {n: f"BLOCK('',#{self.axis},5.,10.,10.)"}
        if way == "a CSG solid":
            e.update({**block, self.solid: f"CSG_SOLID('hidden',#{n})"})
        elif way == "an extruded solid":
            e.update({n: f"RECTANGLE_PROFILE_DEF(.AREA.,'',#{self.axis},5.,10.)", n + 1: "DIRECTION('',(0.,0.,1.))",
                      self.solid: f"EXTRUDED_AREA_SOLID('hidden',#{n},#{self.axis},#{n + 1},10.)"})
        elif way == "a solid without a shell":
            e[self.solid] = "MANIFOLD_SOLID_BREP('hidden',$)"
        elif way == "an entity nobody knows":
            e[self.solid] = f"SOME_VENDOR_SOLID('hidden',#{shell})"
        elif way == "no plane under a face":
            e[self.refs(self.refs(shell)[0])[-1]] = "PLANE('',$)"
        elif way == "a second body nobody reads":
            e.update({**block, n + 1: f"CSG_SOLID('hidden',#{n})", self.rep: (
                f"ADVANCED_BREP_SHAPE_REPRESENTATION('',(#{self.axis},#{self.solid},#{n + 1}),#{self.context})")})
        elif way == "a surface beside the solid":
            far = min(k for k, v in e.items() if v.startswith("MANIFOLD_SOLID_BREP("))
            e.update({n: f"SHELL_BASED_SURFACE_MODEL('hidden',(#{self.refs(far)[0]}))", self.rep: (
                f"ADVANCED_BREP_SHAPE_REPRESENTATION('',(#{self.axis},#{self.solid},#{n}),#{self.context})")})
        elif way in ("a block beside the solid", "a shell beside the solid", "a datum plane beside the solid"):
            far = min(k for k, v in e.items() if v.startswith("MANIFOLD_SOLID_BREP("))
            faces = ",".join(f"#{k}" for k in self.refs(self.refs(far)[0]))
            e.update({n: {"a block": f"BLOCK('hidden',#{self.axis},5.,10.,10.)", "a shell": f"CLOSED_SHELL('',({faces}))",
                          "a datum plane": f"PLANE('',#{self.axis})"}[way.removesuffix(" beside the solid")],
                      self.rep: f"SHAPE_REPRESENTATION('',(#{self.axis},#{self.solid},#{n}),#{self.context})"})
        elif way == "no geometry at all":
            del e[self.solid]
            e[self.rep] = f"SHAPE_REPRESENTATION('',(#{self.axis}),#{self.context})"
        elif way == "a wire":                                  # the edges of the wall, each cut off at its ends
            own = sorted({k for f in self.refs(shell) for b in self.refs(f)[:-1] for o in self.refs(self.refs(b)[0])
                          for k in self.refs(o)})
            for i, k in enumerate(own, n + 1):
                a, b, c = self.refs(k)
                e[i] = f"TRIMMED_CURVE('',#{c},(#{self.refs(a)[0]}),(#{self.refs(b)[0]}),.T.,.CARTESIAN.)"
            del e[self.solid]
            e.update({n: f"GEOMETRIC_CURVE_SET('',({','.join(f'#{i}' for i in range(n + 1, n + 1 + len(own)))}))", self.rep: (
                f"GEOMETRICALLY_BOUNDED_WIREFRAME_SHAPE_REPRESENTATION('',(#{self.axis},#{n}),#{self.context})")})
        elif way == "only listed":                             # a part of the assembly that no shape defines
            for k in (self.solid, self.rep, self.definition, self.shape, self.placed, self.relation, self.pair):
                del e[k]
        elif way == "once more without a place":
            e[n] = f"NEXT_ASSEMBLY_USAGE_OCCURRENCE('9','again','',#{self.refs(self.use)[0]},#{self.part},$)"
        elif way == "at a place that is not there":
            e[self.pair] = f"ITEM_DEFINED_TRANSFORMATION('','',#{self.axis},#999999)"
        elif way == "a mesh":
            at = ",".join(f"({x}.,{y}.,{z}.)" for x in (0, 5) for y in (0, 10) for z in (0, 10))
            sides = ((1, 2, 4, 3), (5, 7, 8, 6), (1, 5, 6, 2), (3, 4, 8, 7), (1, 3, 7, 5), (2, 6, 8, 4))
            three = ",".join(f"({i},{j},{k}),({i},{k},{m})" for i, j, k, m in sides)
            e.update({n: f"COORDINATES_LIST('',8,({at}))",
                      n + 1: f"TRIANGULATED_FACE('',#{n},8,(),$,(1,2,3,4,5,6,7,8),({three}))",
                      n + 2: f"TESSELLATED_SOLID('wall',(#{n + 1}),$)",
                      self.rep: f"TESSELLATED_SHAPE_REPRESENTATION('',(#{self.axis},#{n + 2}),#{self.context})"})
        elif way == "a shape that contains itself":
            e.update({n: f"REPRESENTATION_MAP(#{self.axis},#{self.rep})", n + 1: f"MAPPED_ITEM('',#{n},#{self.axis})", self.rep: (
                f"ADVANCED_BREP_SHAPE_REPRESENTATION('',(#{self.axis},#{self.solid},#{n + 1}),#{self.context})")})
        elif way == "of surfaces alone":
            e.update({self.solid: f"SHELL_BASED_SURFACE_MODEL('',(#{shell}))", self.rep: (
                f"MANIFOLD_SURFACE_SHAPE_REPRESENTATION('',(#{self.axis},#{self.solid}),#{self.context})")})
        else:
            assert way == "as it is", way
        return self.head + "\n" + "\n".join(f"#{k} = {v};" for k, v in sorted(e.items())) + \
            "\nENDSEC;\nEND-ISO-10303-21;\n"


# way -> (solids the shipped loader lists, code, what is said); DAMAGED: files that are not even drawn
DAMAGED = ("a CSG solid", "an extruded solid", "a solid without a shell", "an entity nobody knows", "no plane under a face",
           "a second body nobody reads", "at a place that is not there")
EXPECTED = {
    "as it is": (3, None, None),
    "a CSG solid": (2, "unread_geometry", "holds records that cannot be read as they are written (solid 'hidden' (CSG_SOLID): "),
    "an extruded solid": (2, "unread_geometry", "EXTRUDED_AREA_SOLID"),
    "a solid without a shell": (2, "unread_geometry", "(solid 'hidden' (MANIFOLD_SOLID_BREP): outer not an Entity)"),
    "an entity nobody knows": (2, "unread_geometry", "(SOME_VENDOR_SOLID, which the importer does not know"),
    "no plane under a face": (2, "unread_geometry", "(PLANE: position not an Entity)"),
    "a second body nobody reads": (3, "unread_geometry", "(solid 'hidden' (CSG_SOLID): "),
    "once more without a place": (3, "unplaced_parts", "(wall (use '9'): not handed over)"),
    "at a place that is not there": (3, "unread_geometry", "refers to #999999, which is not there"),
    "of surfaces alone": (2, None, None),
    "a surface beside the solid": (3, "loose_surfaces", "has surface bodies beside the solids of wall, which are not checked"),
    "a block beside the solid": (3, "unread_geometry", "(BLOCK 'hidden')"),
    "a shell beside the solid": (3, "unread_geometry", "(CLOSED_SHELL)"),
    "a datum plane beside the solid": (3, None, None),
    "no geometry at all": (2, None, None),
    "only listed": (2, None, None),
    "a wire": (2, None, None),
}
NAMED = ("no geometry at all", "only listed", "a wire")        # components without a body: named, and no check covers them


class Files(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = Path(os.path.realpath(tempfile.mkdtemp(prefix="wb-p17s-")))
        cls.addClassCleanup(shutil.rmtree, cls.d, True)
        cls.scene = Scene(cls.d)

    def file(self, way):
        p = self.d / "part.step"
        p.write_text(self.scene.lose(way))
        return str(p)

    def test_every_way_is_named_and_the_loader_says_nothing(self):
        from motioncheck import step_loader
        from workbench.server import contents
        self.assertEqual(set(EXPECTED), {"as it is", *Scene.WAYS})
        for way, (listed, code, said) in EXPECTED.items():
            with self.subTest(way):
                p = self.file(way)
                asm = step_loader.load_step(p)
                self.assertEqual((len(asm.leaves), asm.load_check["ok"]), (listed, True), "what the checker sees")
                c = contents.look(p)
                self.assertEqual([k for k, _ in c.left_over()], [code] if code else [])
                self.assertEqual(bool(c.damaged), way in DAMAGED, c.damaged)
                if not c.damaged:                              # else it is not imported here
                    self.assertEqual(c.empty, ["wall"] if way in NAMED else [])
                    self.assertEqual((c.solids, c.surfaces), (len({lf.node for lf in asm.leaves}), asm.non_solid))
                if said:
                    self.assertIn(said, words(c.left_over()[0][1]))

    def test_the_model_view_says_it(self):
        from workbench.server import geometry
        for way, (_, _, said) in EXPECTED.items():
            with self.subTest(way):
                if way in DAMAGED:                             # drawn, its parts could stand where they do not
                    with self.assertRaisesRegex(ValueError, "cannot load .*part.step: it holds records that cannot be read") as e:
                        geometry.load_model([self.file(way)])
                    self.assertIn(said, words(str(e.exception)))
                    continue
                warnings = [words(w) for w in geometry.load_model([self.file(way)])["warnings"]]
                self.assertEqual(any(said in w for w in warnings) if said else True, True, warnings)
                empty = "1 component of part.step without any geometry that could be read, or of curves and points alone: not " \
                        "drawn, not measured and not checked: wall"
                self.assertEqual(empty in warnings, way in NAMED, warnings)
                self.assertEqual(len(warnings), 0 if way in ("as it is", "a datum plane beside the solid") else 1, warnings)

    def test_what_a_check_did_not_cover(self):
        """watch.unseen(): None only when every component is a solid that the checker saw; however the file begins."""
        from workbench.server import watch
        for way, (_, _, said) in EXPECTED.items():
            for first in ("", " " * 4100, "\n" * 9000):
                with self.subTest(way=way, first=len(first)):
                    p = Path(self.file(way))
                    p.write_text(first + p.read_text())
                    what = watch.unseen([str(p)])
                    what = what and words(what)
                    if way in ("as it is", "a datum plane beside the solid"):
                        self.assertIsNone(what)
                    else:
                        self.assertIn(said or {
                            "of surfaces alone": "part.step has components of surfaces alone, which no check covers (wall)"}.get(
                                way, "part.step has components without any geometry that could be read, or of curves and points "
                                     "alone, which no check covers (wall)"), what)
        p.write_text("no STEP file")
        self.assertEqual(watch.unseen([str(p)]), "whether the checker saw everything in part.step is not known (it could not "
                                                 "be read a second time)")

    def test_what_is_remembered_belongs_to_its_bytes(self):
        """A file that is another one while it is parsed: nothing about the other one is kept under this one's digest."""
        from unittest import mock
        from workbench.server import channel, geometry
        good, bad, real, calls = self.file("as it is"), self.scene.lose("a block beside the solid"), channel.survey, []
        Path(good).write_text(bad + "\n")                       # content nobody has looked at yet
        geometry._CONTENTS.clear()

        def swapped(path, python=None):
            calls.append(path)
            Path(good).write_text(self.scene.lose("as it is"))
            try:
                return real(path, python)
            finally:
                Path(good).write_text(bad + "\n")
        with mock.patch.object(channel, "survey", swapped):
            self.assertIn("(BLOCK 'hidden')", geometry.contents_of(good).left_over()[0][1])
            self.assertIn("(BLOCK 'hidden')", geometry.contents_of(good).left_over()[0][1])
            self.assertEqual(len(calls), 1)
            with self.assertRaisesRegex(ValueError, "changed while it was loaded"):
                geometry.contents_of(good, "0" * 64)

    def test_what_the_display_cannot_show_or_the_importer_does_not_survive(self):
        from workbench.server import geometry, watch
        for way, said in (("a mesh", "has bodies that are a mesh without exact surfaces (wall), which nothing can measure"),
                          ("a shape that contains itself", "written (a shape that contains itself)")):
            with self.subTest(way):
                p = self.file(way)
                with self.assertRaisesRegex(ValueError, "cannot load .*part.step: it ") as e:
                    geometry.load_model([p])
                self.assertIn(said, str(e.exception))
                self.assertIn(said, watch.unseen([p]))

    def test_the_importer_does_its_work_in_another_process(self):
        """Whatever happens to it there: this process goes on, and the file is not taken for one that is accounted for."""
        from unittest import mock
        from workbench.server import channel, contents, geometry, watch
        p = self.file("a block beside the solid")
        here, there = contents.look(p), channel.survey(p)
        self.assertEqual({k: getattr(there, k) for k in there.__slots__}, {k: getattr(here, k) for k in here.__slots__})
        self.assertIsInstance(there, contents.Contents)
        (self.d / "none.step").write_text("no STEP file")
        self.assertIsNone(channel.survey(self.d / "none.step"))
        # 14 stands for any signal of a crash; with a real one (11) macOS shows its user the message that Python quit unexpectedly.
        for start, said in (("import os; os.kill(os.getpid(), 14)", "(the importer crashes on it, signal 14)"),
                            ("import os, sys; os.write(int(sys.argv[sys.argv.index('--fd') + 1]), b'{')", None),
                            ("import os; os.kill(os.getpid(), 9)", "is not known (RuntimeError: the process that looked at it was "
                                                                   "ended by signal 9)"),
                            ("import sys; sys.exit(3)", "is not known (RuntimeError: the process that looked at it ended with 3)")):
            geometry._CONTENTS.clear()
            with mock.patch.object(channel, "_START", start):
                self.assertIn(said or "ended with 0)", watch.unseen([p]))
                with self.assertRaises(ValueError if "14" in start else RuntimeError):
                    geometry.load_model([p])
        geometry._CONTENTS.clear()
        with mock.patch("subprocess.Popen", side_effect=PermissionError("no processes here")):
            self.assertIn("(BLOCK 'hidden')", watch.unseen([p]))                                 # then this one looks itself

    def test_ordinary_files_leave_nothing_over(self):
        from workbench.server import contents, watch
        files = [*C.DESIGNER.glob("*.step"), C.QUICK]
        self.assertGreater(len(files), 2)
        for f in files:
            c = contents.look(f)
            self.assertEqual((c.left_over(), c.empty), ([], []), f)
        self.assertIsNone(watch.unseen(map(str, files)))

    def test_parts_in_other_files_are_not_opened(self):
        from workbench.server import contents, geometry
        d = self.d / "several"
        d.mkdir()
        write_in_several_files(d, 5.0)
        c = contents.look(d / "main.step")
        self.assertEqual((c.other_files, c.solids, c.empty), (["ext_base.stp", "ext_lid.stp"], 0, []))
        self.assertIn("main.step refers to other files (ext_base.stp, ext_lid.stp), which no result records, and a part may be "
                      "in one of them: export the assembly as one STEP file, without references to other files or documents",
                      geometry.load_model([str(d / "main.step")])["warnings"])


class Checks(Jobs):
    """A real job record and its claim: the verdict stays the checker's, and it is never current."""

    def test_a_body_nobody_saw_is_never_current(self):
        step = self.fx.w / "rev/designer_revB.step"
        text = step.read_text()
        at = text.rindex("ENDSEC;")
        shell = re.search(r"#(\d+)\s*=\s*CLOSED_SHELL\(", text)[1]
        context = re.search(r"ADVANCED_BREP_SHAPE_REPRESENTATION\([^;]*#(\d+)\s*\)\s*;", text)[1]
        use = re.search(r"NEXT_ASSEMBLY_USAGE_OCCURRENCE\([^;]*?#(\d+)\s*,\s*#(\d+)", text)
        frame = re.search(r"#(\d+)\s*=\s*PRODUCT_DEFINITION_CONTEXT\(", text)[1]
        orphan = f"#900001=MANIFOLD_SOLID_BREP('orphan',#{shell});\n", "importer does not read (solid 'orphan' (MANIFOLD_SOLID_BREP))"
        for first, extra, said in (
                ("", "#900001=CSG_SOLID('hidden',#900002);\n#900002=SPHERE('',5.,#900003);\n#900003=CARTESIAN_POINT('',(0.,0.,"
                     "0.));\n", "part.step holds records that cannot be read as they are written (solid 'hidden' (CSG_SOLID): "),
                ("", *orphan), (" " * 4100, *orphan),                                    # review rc1 W1
                ("", "#900001=PRODUCT('Invisible','Invisible','',());\n#900002=PRODUCT_DEFINITION_FORMATION('','',#900001);\n"
                     f"#900003=PRODUCT_DEFINITION('design','',#900002,#{frame});\n#900004=NEXT_ASSEMBLY_USAGE_OCCURRENCE('3','','',"
                     f"#{use[1]},#900003,$);\n", "Invisible"),
                ("", f"#900001=NEXT_ASSEMBLY_USAGE_OCCURRENCE('9','again','',#{use[1]},#{use[2]},$);\n", "(use '9'): not handed over)"),
                ("", f"#900001=OPEN_SHELL('',(#{re.findall('#([0-9]+)', text[text.index('CLOSED_SHELL('):])[0]}));\n#900002="
                     f"SHELL_BASED_SURFACE_MODEL('KEEP_OUT',(#900001));\n#900003=MANIFOLD_SURFACE_SHAPE_REPRESENTATION('',("
                     f"#900002),#{context});\n", "(SHELL_BASED_SURFACE_MODEL 'KEEP_OUT')"),
                ("", f"ENDSEC;\nEND-ISO-10303-21;\nDATA;\n#900001=MANIFOLD_SOLID_BREP('later',#{shell});\n",
                 "(more of it after its end mark)")):
            with self.subTest(said, first=len(first)):
                step.write_text(first + text[:at] + extra + text[at:])
                j, claim, _ = self.job()
                self.assertEqual((j["verdict"], claim["origin"], claim["current"], claim["status"]),
                                 ("PASS", "run", False, "stale"))
                self.assertEqual([r["code"] for r in claim["reasons"]], ["geometry_unseen"])
                for message in (j["outcome"], claim["reasons"][0]["message"]):
                    self.assertIn(said, words(message))
            self.fx.reset()
        j, claim, _ = self.job()
        self.assertEqual((j["verdict"], claim["current"], claim["reasons"]), ("PASS", True, []))

    def test_a_check_that_ends_in_its_file_says_why(self):
        """On some files the importer crashes, on others the checker gives up before it has read them. Neither says more than
        that, and the second looked like somebody else's result (no input is recorded in it)."""
        step = self.fx.w / "rev/designer_revB.step"
        text = step.read_text()
        broken = re.sub(r"(CARTESIAN_POINT\('[^']*',\()[^,]*", r"\g<1>$", text, count=1)
        for plan, says in (({"exit": "killed"}, "the process was killed by signal 9"),
                           ({"edit": {"inputs": []}}, "the checker gave up while it read its input files; there is no result")):
            with self.subTest(says):
                step.write_text(broken)
                j, claim, _ = self.job(**plan)
                self.assertEqual((j["verdict"], claim["current"]), ("ERROR", False), j)
                self.assertIn(says + " (part.step holds records that cannot be read as they are written (CARTESIAN_POINT",
                              j["error_reason"])
                self.fx.reset()
                j, _, _ = self.job(**plan)                                                   # nothing to say about a good file
                self.assertEqual((j["verdict"], j["error_reason"]), ("ERROR", says))
            self.fx.reset()

    def test_not_knowing_is_a_reason_too(self):
        from unittest import mock
        from workbench.server import geometry
        with mock.patch.object(geometry, "contents_of", side_effect=RuntimeError("no kernel")):
            j, claim, _ = self.job()
        self.assertEqual((j["verdict"], claim["current"]), ("PASS", False))
        self.assertIn("whether the checker saw everything in part.step is not known (RuntimeError: no kernel)",
                      claim["reasons"][0]["message"])

    def test_a_record_that_does_not_say_is_not_enough(self):
        from workbench.server import checker, contents, custody, ownership
        held = {"unchanged": True, "why": None, "unseen": None, "rules": contents.RULES, "checker": checker.identity(),
                "lock": {"file": str(self.fx.lock), "sha256": C.sha(self.fx.lock)}, "proof": {"searched": {}, "unproven": [], "again": {}}}
        self.assertEqual(ownership.held({"held": held}, "B.json", custody.Snapshot())[1], [])
        for edit, says in ((lambda h: h.pop("unseen"), "did not see everything"), (lambda h: h.pop("rules"), "an earlier Workbench"),
                           (lambda h: h.update(rules=contents.RULES - 1), "by rules that passed over more"),
                           (lambda h: h.update(unseen="a wall"), "a wall")):
            h = dict(held)
            edit(h)
            doubts = ownership.held({"held": h}, "B.json", custody.Snapshot())[1]
            self.assertEqual([c for c, _ in doubts], ["geometry_unseen"])
            self.assertIn(says, doubts[0][1])
        for proof, says in ((None, "was not measured again"), ({"error": "it crashed"}, "(it crashed)"), ({"searched": {}}, "was not measured"),
                            ({"searched": {}, "unproven": []}, "was not measured again"),                      # an earlier Workbench
                            ({"unproven": [["gap", "too close"]], "again": {}}, "the PASS of gap is not proven: too close"),
                            ({"unproven": [], "refuted": [["gap", "it is clear"]], "again": {}}, "the FAIL of gap is none: it is clear")):
            doubts = ownership.held({"held": dict(held, proof=proof)}, "B.json", custody.Snapshot())[1]
            self.assertEqual([c for c, _ in doubts], ["not_proven"])
            self.assertIn(says, doubts[0][1])


class OneThread(unittest.TestCase):
    """server/channel.py: the checker measures with one kernel thread (several crashed the kernel now and then)."""
    CODE = """import os, runpy, sys
from unittest import mock
from workbench.server import channel
from OCP.OSD import OSD_ThreadPool
print("before", OSD_ThreadPool.DefaultPool_s({0}).NbThreads())
def checker(*a, **k):
    print("in the checker", OSD_ThreadPool.DefaultPool_s().NbThreads())
with mock.patch.object(runpy, "run_module", checker):
    channel._child_in_process(os.open(os.devnull, os.O_WRONLY), ["motioncheck", *{1!r}, "--out", "x.json"])
"""

    def run_child(self, threads, command):
        import subprocess
        import sys
        from workbench.server import channel
        p = subprocess.run([sys.executable, "-B", "-P", "-c", self.CODE.format(threads, command)], capture_output=True,
                           text=True, env=channel.child_env(), timeout=300)
        self.assertEqual(p.returncode, 0, p.stderr)
        return [line for line in p.stdout.splitlines() if line.startswith(("before", "in the checker"))]

    def test_a_check_measures_on_one_thread(self):
        self.assertEqual(self.run_child(4, ["project", "check", "p.toml"]), ["before 4", "in the checker 1"])
        self.assertEqual(self.run_child(4, ["compare", "a.json", "b.json"]), ["before 4", "in the checker 4"])


if __name__ == "__main__":
    unittest.main()
