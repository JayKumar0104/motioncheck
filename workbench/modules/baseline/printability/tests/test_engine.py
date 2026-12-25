"""Independent expectations use primitive construction dimensions in tools/examples.py."""
import base64
import copy
import io
import json
import math
from pathlib import Path
import tempfile
import unittest
import zipfile
import numpy as np
from build123d import export_step, export_stl, Rot, Pos, Compound
from tools.examples import fixtures, box
from printability.geometry import Part
from printability.analysis import Review,encode
from printability.adapter import review_bundle,focus
from printability.profile import BASE,validated,rank


def serial(obj, ext="step"):
    with tempfile.TemporaryDirectory() as d:
        path=Path(d)/("fixture."+ext)
        (export_step if ext=="step" else export_stl)(obj,str(path))
        return path.read_bytes()


def part(obj,ext="step"):
    return Part("fixture."+ext,serial(obj,ext),"mm")


def get(r,key="+Z"):
    return next(p for p in r["poses"] if p["key"]==key)


def codes(r,key="+Z"):
    return {f["code"]:f for f in get(r,key)["findings"]}


def project():
    xml=b"""<model unit="inch"><resources><object id="1"><mesh><vertices>
    <vertex x="0" y="0" z="0"/><vertex x="1" y="0" z="0"/><vertex x="0" y="2" z="0"/><vertex x="0" y="0" z="1"/>
    </vertices><triangles><triangle v1="0" v2="2" v3="1"/><triangle v1="1" v2="2" v3="3"/>
    <triangle v1="0" v2="1" v3="3"/><triangle v1="0" v2="3" v3="2"/></triangles></mesh></object>
    <object id="2"><components><component objectid="1" transform="1 0 0 0 1 0 0 0 1 2 0 0"/></components></object>
    </resources><build><item objectid="1"/><item objectid="2" transform="0 1 0 -1 0 0 0 0 1 3 0 0"/></build></model>"""
    file=io.BytesIO()
    with zipfile.ZipFile(file,"w") as z:z.writestr("3D/3dmodel.model",xml)
    return file.getvalue()


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases=fixtures()
        cls.parts={k:part(o) for k,o in cls.cases.items()}
        cls.reviews={k:Review(p).run() for k,p in cls.parts.items()}

    def test_wall(self):
        report=self.reviews["wall"]
        probe=codes(report)["wall"]["probe"]
        self.assertAlmostEqual(probe["mm"],.6,6)
        self.assertGreater(probe["edge"],0)
        self.assertIn("bound",probe["uncertainty"])
        np.testing.assert_allclose(np.linalg.norm(np.subtract(probe["origin"],probe["end"])),.6)
        self.assertAlmostEqual(get(report)["contact"],14.4)
        self.assertAlmostEqual(get(report)["height"],10)
        self.assertNotIn("wall",codes(report,"+Y"))

    def test_bridge_and_ledge(self):
        report=self.reviews["bridge"]
        self.assertAlmostEqual(get(report)["bridge"],12)
        self.assertAlmostEqual(get(report)["exposure"],96)
        self.assertAlmostEqual(get(report)["contact"],48)
        self.assertEqual(codes(report)["bridge"]["level"],"warning")
        self.assertNotIn("bridge",codes(report,"−Z"))
        self.assertIn("overhang",codes(self.reviews["ledge"]))
        self.assertEqual(get(self.reviews["ledge"])["bridge"],0)

    def test_cavity(self):
        p=self.parts["cavity"]
        self.assertAlmostEqual(p.vol.min(),-1680)
        self.assertIn("cavity",codes(self.reviews["cavity"]))
        self.assertIn("access",codes(self.reviews["cavity"]))
        self.assertNotIn("cavity",codes(self.reviews["fillet"]))

    def test_fillet(self):
        p=self.parts["fillet"]
        self.assertAlmostEqual(get(self.reviews["fillet"])["contact"],192-(4-math.pi)*4,delta=.03)
        self.assertTrue(p.info["validSolid"])
        self.assertEqual(p.info["faceCoverage"],p.info["sourceFaces"])
        self.assertNotIn("hole",codes(self.reviews["fillet"]))
        self.assertFalse(any(x["inner"] for x in Review(p).cylinders))

    def test_boss_and_foot(self):
        r=self.reviews["boss"]
        self.assertAlmostEqual(codes(r)["boss"]["radial"],.6,5)
        self.assertEqual(codes(r)["boss"]["method"],"CAD cylinder")
        self.assertIn("foot",codes(r))
        self.assertIn("hole",codes(r,"+Y"))
        self.assertNotIn("hole",codes(r))

    def test_corner_bisector(self):
        cut=Pos(0,2,0)*Rot(0,0,45)*box(0,0,-1,math.sqrt(2)*2,math.sqrt(2)*2,8)
        shape=box(0,0,0,14,9,6)-cut
        p=part(shape)
        probe=codes(Review(p).run())["corner"]["probe"]
        self.assertAlmostEqual(probe["mm"],.5)
        self.assertAlmostEqual(probe["edge"],6)
        self.assertIn("bisector",probe["uncertainty"])
        self.assertNotIn("corner",codes(self.reviews["boss"]))

    def test_mesh_bore(self):
        r=Review(part(self.cases["boss"],"stl")).run()
        self.assertAlmostEqual(codes(r)["boss"]["radial"],.6,4)
        self.assertEqual(codes(r)["boss"]["method"],"mesh circle fit")
        self.assertIn("error",codes(r)["boss"]["radialBasis"])

    def test_orientation_and_bore(self):
        r=self.reviews["hole"]
        self.assertAlmostEqual(get(r)["holes"],1)
        self.assertAlmostEqual(get(r,"+Y")["holes"],0)
        self.assertNotIn("hole",codes(r,"+Y"))
        self.assertEqual(codes(r)["hole"]["title"],"Horizontal bore")

    def test_slope(self):
        r=self.reviews["slope"]
        self.assertIn("overhang",codes(r))
        self.assertIn("contact",codes(r))
        self.assertGreater(len(r["poses"]),6)
        self.assertTrue(any(abs(v["contact"]-192)<.01 for v in r["poses"]))
        for v in r["poses"]:
            self.assertAlmostEqual(np.linalg.det(v["frame"]),1)

    def test_tower(self):
        self.assertIn("slender",codes(self.reviews["tower"]))
        self.assertNotIn("slender",codes(self.reviews["tower"],"+X"))

    def test_details(self):
        r=codes(self.reviews["relief"])
        self.assertAlmostEqual(r["detail"]["probe"]["mm"],.3)
        self.assertIn("0.130",r["relief"]["detail"])
        dot=box(0,0,0,6,6,2)+box(0,0,2,.35,.35,1)
        self.assertIn("island",codes(Review(part(dot)).run()))

    def test_layers_and_profile(self):
        r=Review(part(box(0,0,0,2,3,.2))).run(dict(layer=.35,width=.22,spread=.1))
        self.assertIn("layers",codes(r))
        self.assertIn("process",codes(r))
        self.assertEqual(r["profile"]["sources"]["edits"],["width","layer","spread"])
        self.assertIsNone(validated()["spread"])
        for q in [dict(nozzle=0),dict(width=True),dict(layer=float("nan")),dict(contact=-1),dict(accuracy=0)]:
            self.assertRaises(ValueError,validated,q)

    def test_nominal_box(self):
        r=Review(self.parts["bridge"]).run(dict(bedX=15))
        self.assertEqual(codes(r)["volume"]["level"],"violation")
        self.assertTrue(r["poses"][0]["fits"])
        self.assertFalse(get(r)["fits"])
        self.assertNotIn("volume",codes(Review(self.parts["bridge"]).run(dict(bedX=18))))

    def test_preferences(self):
        p=self.parts["bridge"]
        base=Review(p)
        w={"exposure":0,"contact":0,"height":0,"bridge":0,"holes":0,"cosmetic":1}
        top=int(p.face[p.normal[:,2]>.99][0])
        r=base.run(weights=w,cosmetic=[top])
        self.assertIn("cosmetic",codes(r,"−Z"))
        self.assertEqual(r["poses"][0]["cosmetic"],0.)
        self.assertGreater(get(r,"−Z")["cost"],get(r)["cost"])
        self.assertRaises(ValueError,base.run,weights={"contact":-1})
        self.assertRaises(ValueError,base.run,cosmetic=[9999])
        self.assertNotEqual(base.run()["binding"],r["binding"])

    def test_correspondence(self):
        for r in self.reviews.values():
            json.dumps(r,allow_nan=False)
            dec=lambda name,dtype:np.frombuffer(base64.b64decode(r["display"][name]),dtype=dtype)
            origin=dec("source","<u4")
            face=dec("face","<u4")
            self.assertEqual(len(origin),r["coverage"]["cells"])
            self.assertEqual(set(origin),set(range(len(face))))
            for pose in r["poses"]:
                self.assertEqual(len(base64.b64decode(pose["support"])),len(origin))
                for f in pose["findings"]:
                    if f["triangle"] is None:continue
                    self.assertEqual(face[f["triangle"]],f["face"])
                    self.assertIn(f["triangle"],np.frombuffer(base64.b64decode(f["ids"]),"<u4"))
                    if "cell" in f.get("probe",{}):self.assertEqual(origin[f["probe"]["cell"]],f["triangle"])

    def test_stl(self):
        data=serial(self.cases["wall"],"stl")
        self.assertRaises(ValueError,Part,"x.stl",data)
        p=Part("x.stl",data,"in")
        self.assertAlmostEqual(p.info["size"][0],609.6)
        self.assertRaises(ValueError,Part,"x.stl",data[:-1],"mm")
        self.assertRaises(ValueError,Part,"x.stl",data[:84]+np.nan.__float__().hex().encode(),"mm")

    def test_open_and_nonfinite(self):
        stl=b"solid x\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex 2 0 0\nvertex 0 3 0\nendloop\nendfacet\nendsolid x"
        p=Part("sheet.stl",stl,"mm")
        self.assertFalse(p.usable)
        r=Review(p).run()
        self.assertIsNone(r["minimum"])
        self.assertIn("integrity",codes(r))
        self.assertEqual(r["coverage"]["valid"],0)
        self.assertRaises(ValueError,Part,"bad.stl",stl.replace(b"vertex 2",b"vertex nan"),"mm")

    def test_components(self):
        p=Part("a.3mf",project(),index=1)
        np.testing.assert_allclose(p.lo,[25.4,50.8,0])
        np.testing.assert_allclose(p.hi,[76.2,76.2,25.4])
        self.assertTrue(p.usable)
        self.assertRaises(ValueError,Part,"a.3mf",project(),index=2)
        d=serial(Compound(children=[self.cases["wall"],Pos(30,0,0)*self.cases["fillet"]]))
        self.assertEqual(len(Part("pair.step",d).info["parts"]),2)
        self.assertAlmostEqual(Part("pair.step",d,index=1).lo[0],22)

    def test_workbench_adapter(self):
        p=self.parts["wall"]
        b=dict(model_id="test",solids=[dict(key="@1:case",positions=encode(p.vertices,"<f4"),
            indices=encode(p.ind,"<u4"),faces=[dict(face_index=i+1,start=6*i,count=6) for i in range(6)])])
        before=copy.deepcopy(b)
        event=review_bundle(b,"@1:case")
        self.assertEqual(b,before)
        self.assertNotIn("verdict",event["report"])
        self.assertGreater(focus(event,"test","+Z",0)["face_index"],0)
        self.assertRaises(ValueError,focus,event,"other","+Z",0)
        b["solids"][0]["faces"][0]["start"]=1
        self.assertRaises(ValueError,review_bundle,b,"@1:case")

    def test_revisions(self):
        reports=[]
        for v in "AB":
            name="Hub-"+v+".step"
            reports.append(Review(Part(name,(BASE/"samples"/name).read_bytes())).run(display=False))
        a,b=reports
        self.assertAlmostEqual(get(a)["bridge"],18)
        self.assertAlmostEqual(codes(a)["wall"]["probe"]["mm"],.56,5)
        self.assertEqual(get(b)["bridge"],0)
        self.assertEqual(set(codes(b)),{"foot"})
        self.assertNotEqual(a["binding"],b["binding"])


if __name__=="__main__":
    unittest.main()
