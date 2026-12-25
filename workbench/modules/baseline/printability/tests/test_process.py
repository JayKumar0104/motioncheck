"""Additional profile, evidence and part-boundary checks."""
import unittest
from pathlib import Path
from printability.profile import DEFAULT, PETG, BASE, validated
from printability.geometry import Part
from printability.analysis import Review
from tools.examples import box
from build123d import export_step
from tempfile import TemporaryDirectory


class ProcessTests(unittest.TestCase):
    def test_first_layer_width(self):
        with TemporaryDirectory() as d:
            f=Path(d)/"narrow.step"
            export_step(box(0,0,0,5,.48,.3),str(f))
            model=Review(Part(f.name,f.read_bytes()))
        def ids(p):
            row=next(v for v in model.run(p,display=False)["poses"] if v["key"]=="+Z")
            return {f["code"] for f in row["findings"]}
        self.assertNotIn("first",ids(DEFAULT))
        self.assertIn("first",ids(PETG))
        self.assertNotIn("detail",ids(PETG))

    def test_profile_has_no_calibration(self):
        for q in (DEFAULT,PETG):
            self.assertIsNone(q["spread"])
            self.assertEqual(validated(q),q)
            self.assertEqual(validated({**q,"spread":.2})["sources"]["edits"],["spread"])
        self.assertRaises(ValueError,validated,dict(preset="Other"))

    def test_process_effect(self):
        f=BASE/"samples/Hub-A.step"
        model=Review(Part(f.name,f.read_bytes()))
        a=model.run(display=False)
        b=model.run({"bridge":20},display=False)
        def finding(r):
            top=next(v for v in r["poses"] if v["key"]=="+Z")
            return next(g for g in top["findings"] if g["code"]=="bridge")
        self.assertEqual(finding(a)["level"],"warning")
        self.assertEqual(finding(b)["level"],"note")
        self.assertEqual(finding(a)["line"],finding(b)["line"])
        self.assertNotEqual(a["binding"],b["binding"])
        self.assertNotIn("display",a)
        self.assertRaises(ValueError,Review,model.part,0)

    def test_scenario_kept_separate(self):
        f=BASE/"samples/Hub-B.stl"
        model=Review(Part(f.name,f.read_bytes(),"mm"))
        def opening(p):
            r=model.run(p,display=False)
            z=next(v for v in r["poses"] if v["key"]=="+Z")
            return next(g for g in z["findings"] if g["code"]=="foot")
        self.assertIn("unknown",opening({})["detail"])
        self.assertIn("0.300",opening(dict(spread=.15))["detail"])
        self.assertEqual(opening({})["point"],opening(dict(spread=.15))["point"])
