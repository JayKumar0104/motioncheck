"""Phase 17 (review rc1, W3): a certified margin is shown only when the record supports it.

The checker states the least proven margin of all pairs beside the pairs it comes from. Up to review round rc1 the Workbench
repeated that number whatever had become of the pairs: a copy of a result with a pair, a bound or most of a profile missing
kept its certified margin, on the screen and in an exported page. Now everything the number rests on is worked out again
from the same record (evidence.py _Certificate); a gap withholds the number and says why, in every view. The verdict stays what
the checker wrote, as recorded.

A copy can also be edited in all the places that belong together (found by the lead's second review of the pair for round
rc2: half a stroke, one pair less, another floor, one pose). No gap is left in it, so of a file that is not, byte for byte, what a
run of this Workbench wrote nothing is certified at all.

The result is a real one: a move past two obstacles and two static checks (tests/_custody17.py), edited in every such way."""
from __future__ import annotations

import copy
import json
import re
import shutil
import unittest
from decimal import Decimal
from pathlib import Path

from workbench.tests import _custody17 as C

ENCLOSURE = C.ROOT / "workbench" / "examples" / "enclosure" / "enclosure" / "enclosure_door_closed.json"


def low(x):
    """A recorded bound with 6 decimals as it is certified since Phase 18 (bounds.py): it may have been rounded up."""
    return float(Decimal(repr(x)) - Decimal("0.000001"))


def stated(x, path="", proven=False):
    """[(path, value)] of every number below a key that says proven, and every text that does, anywhere in a document (but not
    what is known to be unproved or violated, nor why a comparison calls something fixed: that is shown as recorded)."""
    if isinstance(x, dict):
        if ".tracks.certified" in path and x.get("kind") not in (None, "proved_clear"):
            return []
        return [y for k, v in x.items() for y in stated(v, f"{path}.{k}", proven or bool(re.search("prove|certif|bound_mm", str(k))))]
    if isinstance(x, list):
        return [y for i, v in enumerate(x) for y in stated(v, f"{path}[{i}]", proven)]
    if isinstance(x, str):
        return [(path, x)] if re.search(r"proven|proved|clear by|≥|>=", x) and not path.endswith(("json_path", "note", "_withheld")) and \
            ".fix." not in path else []
    return [(path, x)] if proven and isinstance(x, (int, float)) and not isinstance(x, bool) else []


class Certificates(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fx = C.Fixture.get()
        cls.good = json.loads(cls.fx.B.read_text())

    def setUp(self):
        self.addCleanup(self.fx.reset)

    @staticmethod
    def move(doc):
        return doc["procedures"][0]["operations"][0]["requirement"]

    @staticmethod
    def at(rows, name="housing"):
        """Index of the pair with that obstacle: the housing is the wider gap (0.875 mm certified), the clip limits (0.375)."""
        return next(i for i, p in enumerate(rows) if name in (p.get("obstacle") or p.get("label")))

    def row(self, r, name="housing"):
        return r["pairs"][self.at(r["pairs"], name)]

    def view(self, doc, origin="run"):
        from workbench.server import evidence
        d = evidence.build_evidence(doc, "/r.json", origin=origin)
        f = {x["requirement_id"]: x for x in d["findings"]}
        return d, f["fit_module/lower_module"], d["motions"][0], f

    def nothing_certified(self, doc, says, origin="run"):
        d, f, m, _ = self.view(doc, origin)
        self.assertNotIn("proved_mm", f["margin"], says)
        self.assertIn(says, f["margin"]["proved_withheld"])
        self.assertTrue(any(says in w for w in d["warnings"]), d["warnings"])
        self.assertEqual((f["verdict"], f["margin"]["value_mm"]), ("PASS", 0.5))            # as recorded
        return f, m

    # ---- the record as it is
    def test_a_run_s_own_record_keeps_its_certificate(self):
        d, f, m, all_ = self.view(copy.deepcopy(self.good))
        self.assertEqual(f["margin"]["proved_mm"], low(self.move(self.good)["margin"]["margin_proved_mm"]))
        self.assertEqual({k: v["margin"]["proved_mm"] for k, v in all_.items() if k in ("lid_card", "card_lid")},
                         {r["id"]: low(r["margin"]["margin_proved_mm"]) for r in self.good["requirements"]})
        self.assertEqual(m["certificate"], {"complete": True, "why": []})
        self.assertEqual([r["bound_mm"] for r in m["pairs"]],
                         [low(p["certified_lower_bound_mm"]) for p in self.move(self.good)["result"]["pairs"]])
        self.assertEqual(m["limiting"]["proved_bound_mm"], low(0.375))
        self.assertEqual([i["margin_proved_mm"] for i in f["items"]],
                         [low(i["margin_proved_mm"]) for i in self.move(self.good)["items"]])
        self.assertIn("proved_clear", [iv["kind"] for iv in m["tracks"]["certified"]])
        self.assertTrue(m["curve"]["available"] and m["tracks"]["envelope"] and m["tracks"]["envelopes"])
        self.assertTrue(any("proven" in x for x in f["lines"]))
        self.assertTrue(f["claims"])
        self.assertEqual(d["warnings"], [])
        self.assertGreater(len(stated(d)), 15)                                     # so the scan below finds such values

    # ---- any other file
    def copies(self):
        """name -> an edit of the raw operation that leaves no contradiction where the record can be worked out again."""
        def alone(op):                                                       # the wider pair is gone from every list
            r = op["requirement"]["result"]
            i = self.at(r["pairs"])
            r["pairs"].pop(i)
            op["requirement"]["items"].pop(i)
            r["coverage"]["pairs_evaluated"] = 1
            r["selection"]["obstacles"] = 1

        def half(op):                                                        # poses and stroke end at the same station
            r = op["requirement"]["result"]
            for p in r["pairs"]:
                p["profile"] = [x for x in p["profile"] if x[0] <= -13.5]
            r["stroke"]["end_travel_mm"] = min(p["profile"][-1][0] for p in r["pairs"])

        def one_pose(op):
            r = op["requirement"]["result"]
            for p in r["pairs"]:
                p["profile"] = p["profile"][:1] * 2
                p["closest"]["travel_mm"], d = p["profile"][0]
                p["certified_lower_bound_mm"] = p["closest"]["distance_mm"] = d
            r["stroke"]["end_travel_mm"] = r["stroke"]["start_travel_mm"]
            near = min(r["pairs"], key=lambda p: p["closest"]["distance_mm"])["closest"]
            r["closest_approach"].update({k: near[k] for k in ("travel_mm", "distance_mm", "point_on_moving", "point_on_obstacle")
                                          if k in near}, certified_lower_bound_mm=near["distance_mm"])

        def lower_floor(op):
            for p in op["requirement"]["result"]["pairs"]:
                p["requirement_mm"] = 0.01
        return {"unchanged": lambda op: None, "one pair less": alone, "half the stroke": half, "one pose": one_pose,
                "another floor": lower_floor}

    def test_of_any_other_file_nothing_is_certified(self):
        """An exact copy included: whoever has it can have it checked."""
        from workbench.server.evidence import FOREIGN
        for name, edit in self.copies().items():
            for origin in ("imported", "altered", None):
                with self.subTest(name, origin=origin):
                    doc = copy.deepcopy(self.good)
                    edit(doc["procedures"][0]["operations"][0])
                    d, f, m, all_ = self.view(doc, origin)
                    for x in (f, all_["lid_card"], all_["card_lid"]):
                        self.assertEqual((x["margin"].get("proved_mm"), x["margin"]["proved_withheld"]), (None, FOREIGN))
                        self.assertNotIn("lines", x)
                        self.assertNotIn("claims", x)
                        self.assertTrue(all(i.get("margin_proved_mm") is None for i in x.get("items") or []))
                    self.assertEqual(m["certificate"], {"complete": False, "why": [FOREIGN], "foreign": True})
                    self.assertEqual((m["curve"]["available"], m["curve"]["reason"]["message"]), (False, FOREIGN))
                    self.assertFalse([k for k in m["tracks"] if k.startswith("envelope")])
                    self.assertNotIn("proved_clear", [iv["kind"] for iv in m["tracks"]["certified"]])
                    self.assertFalse(any(x.get("bound_mm") is not None for x in (*m["pairs"], m["curve"])))
                    self.assertFalse(any(x.get("proved_bound_mm") is not None for x in (m["limiting"], *m["events"])))
                    self.assertEqual(len([w for w in d["warnings"] if FOREIGN in w]), 1)
                    self.assertEqual(stated({**d, "warnings": [], "precision": None}), [])
                    # what was measured stays, as recorded
                    self.assertEqual((f["verdict"], f["margin"]["value_mm"]), ("PASS", 0.5))
                    self.assertEqual(m["worst"]["distance_mm"],
                                     self.move(doc)["result"]["closest_approach"]["distance_mm"])
                    self.assertTrue(m["tracks"]["sampled"])

    # ---- a move
    def edits(self):
        """name -> (edit of the raw result of the move, what is said, does the limiting pair keep its own bound)."""
        def shorter(a, b):
            def edit(r):
                self.row(r)["profile"] = self.row(r)["profile"][a:b]
            return edit

        def thinned(r):
            self.row(r)["profile"] = self.row(r)["profile"][::40] + [self.row(r)["profile"][-1]]
        return {
            "a pair is missing": (lambda r: r["pairs"].pop(self.at(r["pairs"])), "the result lists 1 of the 2 pairs it checked", True),
            "a pair is there twice": (lambda r: r["pairs"].__setitem__(self.at(r["pairs"]), copy.deepcopy(self.row(r, "clip"))),
                                      "the result lists a pair twice", None),
            "a pair is no record": (lambda r: r["pairs"].__setitem__(self.at(r["pairs"]), "housing"), "lists 1 of the 2 pairs", True),
            "a pair states no bound": (lambda r: self.row(r).pop("certified_lower_bound_mm"),
                                       "module / housing states no certified bound", True),
            "a profile ends early": (shorter(0, 3), "module / housing was evaluated from -27 to ", True),
            "a profile starts late": (shorter(3, None), " mm only, not over the whole stroke (-27 to 0 mm)", True),
            "a profile is empty": (shorter(0, 0), "module / housing has no readable list of evaluated poses", True),
            "a profile was thinned out": (thinned, "module / housing states a certified bound of 0.875 mm, but its poses prove", True),
            "a bound is higher than its poses": (lambda r: self.row(r).update(certified_lower_bound_mm=0.95),
                                                 "states a certified bound of 0.95 mm, but its poses prove 0.874998 mm", True),
            "another closest distance": (lambda r: self.row(r)["closest"].update(distance_mm=1.5),
                                         "states a closest approach that is not the closest of its poses", True),
            "a pair left out by its box": (lambda r: self.row(r).update(pruned={"bounding_box_lower_bound_mm": 0.9}),
                                           "was left out although its bounding boxes are only 0.9 mm apart", True),
            "the closest record certifies more": (
                lambda r: r["closest_approach"].update(certified_lower_bound_mm=12.0),
                "the closest approach states a certified bound of 12.0 mm, which is not its pair's own", None),
            "the closest record is another": (lambda r: r["closest_approach"].update(distance_mm=0.6),
                                              "is not the closest of its pairs", None),
            "no count of pairs": (lambda r: r.pop("selection"), "the result does not say how many pairs it checked", True),
            "no coverage": (lambda r: r.pop("coverage"), "the result does not say how many pairs it checked", True),
            "another count": (lambda r: r["coverage"].update(pairs_evaluated=1, pairs_pruned=1),
                              "lists 2 evaluated pairs and 0 left out, but counts 1 and 1", True),
            "no reach": (lambda r: r["settings"].pop("margin"), "does not say over which stroke, and how far", False),
            "a pair failed": (lambda r: self.row(r).update(status="FAIL"), "not all of which are PASS", True),
        }

    def test_a_gap_in_the_record_of_a_move_withholds_its_margin(self):
        """Also when a run of this Workbench wrote it: a signature says who wrote it, not that it holds together."""
        for name, (edit, says, own) in self.edits().items():
            with self.subTest(name):
                doc = copy.deepcopy(self.good)
                edit(self.move(doc)["result"])
                f, m = self.nothing_certified(doc, says)
                self.assertNotIn("lines", f)
                if name != "a pair failed":
                    self.assertFalse(m["certificate"]["complete"])
                    self.assertNotIn("proved_clear", [iv["kind"] for iv in m["tracks"]["certified"]])
                if own is not None:                                         # what the limiting pair proves for itself stays
                    lim = next(x for x in m["pairs"] if "limiting" in x["roles"])
                    self.assertEqual(lim.get("bound_mm"), low(0.375) if own else None)
                    self.assertEqual(m["limiting"].get("proved_bound_mm"), low(0.375) if own else None)

    def test_the_closest_record_repeats_its_pairs_bound_or_none(self):
        doc = copy.deepcopy(self.good)
        self.move(doc)["result"]["closest_approach"]["certified_lower_bound_mm"] = 12.0
        _, _, m, _ = self.view(doc)
        self.assertNotIn("proved_bound_mm", m["limiting"])
        self.assertEqual(m["limiting"]["proved_withheld"], "the closest approach states 12 mm, its pair's own record 0.374999 mm")
        e = next(e for e in m["events"] if e["kind"] == "limiting")
        self.assertEqual((e.get("proved_bound_mm"), e["distance_mm"]), (None, 0.5))
        self.assertEqual(m["curve"]["bound_mm"], low(0.375))

    def test_a_margin_that_is_not_the_least_of_its_pairs(self):
        for value in (0.2, 0.076, 12.0, "0.075", True):
            doc = copy.deepcopy(self.good)
            self.move(doc)["margin"]["margin_proved_mm"] = value
            self.nothing_certified(doc, "it is not the least certified margin of the result's pairs (0.074999 mm)")

    def test_items_follow_their_own_pair(self):
        doc, items = copy.deepcopy(self.good), self.move(copy.deepcopy(self.good))["items"]
        self.move(doc)["result"]["pairs"].pop(self.at(self.move(doc)["result"]["pairs"]))
        self.move(doc)["items"][self.at(items, "clip")]["margin_proved_mm"] = 0.2
        _, f, _, _ = self.view(doc)
        self.assertEqual({i["label"]: (i.get("margin_proved_mm"), i.get("margin_proved_withheld")) for i in f["items"]},
                         {"module / cable_clip": (None, "it is not what its pair's certified bound gives"),
                          "module / housing": (None, "the result does not list its pair")})

    # ---- a static check
    def static(self):
        """A document whose first static check has one measured pair and one left out by its bounding box."""
        doc = copy.deepcopy(self.good)
        q = doc["requirements"][0]
        q["result"].update({
            "closest": {"a": "@2:lid", "b": "@2:card", "distance_mm": 1.5, "point_a": None, "point_b": None},
            "pairs": [{"a": "@2:lid", "b": b, "status": "PASS", "distance_mm": d, "requirement_mm": 1.0, "pruned_bound_mm": g}
                      for b, d, g in (("@2:card", 1.5, None), ("@1:housing", None, 4.0))],
            "coverage": {"pairs": 2, "evaluated": 1, "pruned": 1}})
        q["margin"] = {"margin_mm": 0.5, "margin_proved_mm": 0.5, "item": "@2:lid | @2:card", "requirement_mm": 1.0, "value_mm": 1.5}
        q["items"] = [{"key": "@2:lid | @2:card", "kind": "pair", "label": "lid / card", "parts": ["@2:lid", "@2:card"],
                       "status": "PASS", "value_mm": 1.5, "requirement_mm": 1.0, "margin_mm": 0.5, "margin_proved_mm": 0.5}]
        return doc

    def test_a_gap_in_the_record_of_a_static_check(self):
        f = self.view(self.static())[3]["lid_card"]
        self.assertEqual((f["margin"]["proved_mm"], f["items"][0]["margin_proved_mm"]), (low(0.5), low(0.5)))
        for name, edit, says in (
                ("a pair is missing", lambda r: r["pairs"].pop(), "the result lists 1 evaluated pairs and 0 left out, but counts"),
                ("the measured pair is missing", lambda r: r["pairs"].pop(0), "but counts 1 and 1"),
                ("no distance", lambda r: r["pairs"][0].update(distance_mm=None), "lid / card states no distance"),
                ("another distance", lambda r: r["pairs"][0].update(distance_mm=1.4), "is not the closest of its pairs"),
                ("a small box gap", lambda r: r["pairs"][1].update(pruned_bound_mm=0.9), "are only 0.9 mm apart"),
                ("no coverage", lambda r: r.pop("coverage"), "does not say how many pairs it checked"),
                ("more pairs counted", lambda r: r["coverage"].update(pairs=3), "lists 2 of the 3 pairs"),
                ("a pair twice", lambda r: r["pairs"].__setitem__(1, copy.deepcopy(r["pairs"][0])), "lists 2 pairs, but checked 1"),
                ("another closest", lambda r: r["closest"].update(distance_mm=0.1), "is not the closest of its pairs")):
            with self.subTest(name):
                doc = self.static()
                edit(doc["requirements"][0]["result"])
                f = self.view(doc)[3]
                self.assertNotIn("proved_mm", f["lid_card"]["margin"])
                self.assertIn(says, f["lid_card"]["margin"]["proved_withheld"])
                self.assertIn("proved_mm", f["card_lid"]["margin"])                       # the other check has its own record

    # ---- kinds whose certificate cannot be worked out again
    def test_a_swing_stands_on_its_run_alone(self):
        from workbench.server import evidence
        from workbench.tests.test_evidence import checkers
        recorded = json.loads(ENCLOSURE.read_text())                    # by the bare command line, which proves nothing of curved parts: it certifies nothing, wherever the file is from
        for origin in ("run", "imported", "altered"):
            with self.subTest(origin, file="as recorded"):
                d = evidence.build_evidence(copy.deepcopy(recorded), "/r.json", origin=origin)
                f = next(x for x in d["findings"] if x["kind"] == "swing")
                m = next(x for x in d["motions"] if x["id"] == f["motion_id"])
                self.assertEqual((f["verdict"], f["margin"].get("proved_mm"), any("margin_proved_mm" in i for i in f["items"])), ("INCONCLUSIVE", None, False))
                self.assertNotIn("proved_clear", [iv["kind"] for iv in m["tracks"]["certified"]])
                left = [x for x in stated({**d, "warnings": [], "precision": None}) if x[1] != "not_proven" and not re.search("not proven", str(x[1]))]
                self.assertEqual([x for x in left if x[0].startswith(".findings[0]")], [])
        doc = checkers(recorded)                                        # and the checker's own result, which a run of the Workbench proves
        for origin, shown in (("run", True), ("imported", False), ("altered", False)):
            with self.subTest(origin):
                d = evidence.build_evidence(copy.deepcopy(doc), "/r.json", origin=origin)
                f = next(x for x in d["findings"] if x["kind"] == "swing" and x["verdict"] == "PASS")
                m = next(x for x in d["motions"] if x["id"] == f["motion_id"])
                self.assertEqual("proved_mm" in f["margin"], shown)
                self.assertEqual("proved_clear" in [iv["kind"] for iv in m["tracks"]["certified"]], shown)
                self.assertEqual(any("margin_proved_mm" in i for i in f["items"]), shown)
                if not shown:
                    self.assertEqual(stated({**d, "warnings": [], "precision": None}), [])
                    self.assertIn("is not an unchanged run of this Workbench", f["margin"]["proved_withheld"])
                    self.assertFalse(m["certificate"]["complete"])

    # ---- what the numbers themselves can say
    def test_a_stroke_with_more_decimals_than_the_record(self):
        """The last piece of such a stroke is beyond the last recorded station: the bound is said not to cover it."""
        doc = copy.deepcopy(self.good)
        op, r = doc["procedures"][0]["operations"][0], self.move(doc)["result"]
        end = 0.00000049
        op["path"]["to_mm"] = r["stroke"]["end_travel_mm"] = r["motion"]["travel_mm"][1] = end
        d, f, m, _ = self.view(doc)
        self.assertEqual((m["param"]["max"], m["curve"]["covers"]), (end, [-27.0, 0.0]))
        self.assertTrue(m["curve"]["partial"])
        self.assertIn("4.9e-07 mm longer", m["curve"]["partial_note"])
        self.assertIn("6 decimals", d["precision"]["note"])
        self.assertNotIn("partial", self.view(copy.deepcopy(self.good))[2]["curve"])

    # ---- the exported page
    def test_an_exported_page_says_why(self):
        from workbench.server.evidence import FOREIGN
        edits = {k: v[0] for k, v in self.edits().items() if k in ("a pair is missing", "a pair states no bound",
                                                                   "a profile ends early")}            # the reviewer's three copies
        edits.update({k: lambda r, v=v: v({"requirement": {"result": r, "items": self.move(self.good)["items"][:]}})
                      for k, v in self.copies().items()})
        for name, edit in edits.items():
            with self.subTest(name):
                doc = copy.deepcopy(self.good)
                edit(self.move(doc)["result"])
                p = self.fx.w / "copy.json"
                p.write_text(json.dumps(doc))
                st, rep = self.fx.export(self.fx.request(result=p, historical=True))
                self.assertEqual(st, 200, rep)
                page = Path(rep["path"]).read_text()
                row = next(x for x in page.split("<tr>") if "fit_module/lower_module" in x)
                self.assertIn("<td class='n'>withheld</td>", row)
                self.assertNotRegex(row, r"0\.07[45]")
                self.assertIn("as recorded", row)
                self.assertIn("Certified margins withheld.", page)
                self.assertIn(FOREIGN.replace("'", "&#x27;"), page)
                self.assertNotIn("proven", page)
                self.fx.reset()
        st, rep = self.fx.export(self.fx.request())
        page = Path(rep["path"]).read_text()
        self.assertNotIn("withheld", page)
        self.assertIn("0.074999", next(x for x in page.split("<tr>") if "fit_module/lower_module" in x))
        self.assertIn("with 6 decimals", page)

    def test_the_document_a_tab_loads(self):
        p = self.fx.w / "copy.json"
        shutil.copyfile(self.fx.B, p)
        body = {"path": str(p), "project": str(self.fx.toml)}
        st, _, data = self.fx.wire("POST", "/api/evidence/load", body)
        d = json.loads(data)
        self.assertEqual((st, d["claim"]["status"]), (200, "imported"))
        self.assertFalse(d["document"]["motions"][0]["certificate"]["complete"])
        d = json.loads(self.fx.wire("POST", "/api/evidence/load", {**body, "path": str(self.fx.B)})[2])
        self.assertEqual(d["claim"]["status"], "current")
        self.assertTrue(d["document"]["motions"][0]["certificate"]["complete"])


if __name__ == "__main__":
    unittest.main()
