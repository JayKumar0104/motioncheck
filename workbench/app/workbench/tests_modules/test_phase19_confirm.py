"""Phase 19 (owner item D10): which STEP file a confirmed requirement is about.

"Create project from STEP" copies the STEP file into the project. A scan that was made before names the original, and a requirement that was
confirmed from it named the original too: the project's copy could change, and the confirmed check went on with the other file (or the other
way round). Now the confirmed project names the project's own copy, proven by its SHA-256 to be what was scanned, or nothing is written and
the sentence says what to do. Real scans; every expected value is a path or a hash that follows from the files made here."""
import hashlib
import json
import shutil
import tomllib
import unittest
from pathlib import Path

import support as S
from workbench.server import authoring
from workbench.server.modules.base import ModuleError


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


class Copies(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = S.WORK / "phase19"
        shutil.rmtree(cls.d, ignore_errors=True)
        (cls.d / "downloads").mkdir(parents=True)
        cls.original = cls.d / "downloads" / "logger.step"
        shutil.copyfile(S.REV_A, cls.original)
        cls.before = S.scan(str(cls.original), key="p19 before")                                     # scan first ...
        assert cls.before["status"] == "complete", cls.before["reason"]
        cls.ids = [p["id"] for p in cls.before["review"]["proposals"] if p["kind"] == "clearance" and p["validated"]][:1]

    def new(self, folder, *steps):
        return Path(authoring.new_project(str(self.d / folder), "Logger", [str(s) for s in steps or (self.original,)]))      # ... then create

    def confirm(self, job, project, commit=False, ids=None, **kw):
        return S.api.autoscan_confirm(job["result"]["path"], project=str(project.with_suffix(".confirmed.toml")), ids=ids or self.ids, reason="keep it",
                                      by="test", commit=commit, **kw)

    def save(self, job, project, ids=None):
        draft = self.confirm(job, project, ids=ids)
        self.assertFalse(project.with_suffix(".confirmed.toml").exists() and "SHA-256" not in draft["draft"]["project"]["text"])
        done = self.confirm(job, project, commit=True, ids=ids, expect_draft_sha256=draft["draft_sha256"])
        self.assertTrue(done["written_matches_reviewed_draft"])
        return project.with_suffix(".confirmed.toml")

    def named(self, project):
        """The files that a project names, as the checker's loader finds them."""
        from motioncheck.project import load_project
        return [Path(p) for _role, p in load_project(str(project)).inputs]

    def refused(self, job, project, *words, code="scan_of_other_files", **kw):
        target = project.with_suffix(".confirmed.toml")
        had = target.read_bytes() if target.exists() else None
        with self.assertRaises(ModuleError) as cm:
            self.confirm(job, project, **kw)
        self.assertEqual(cm.exception.code, code, cm.exception)
        for w in words:
            self.assertIn(w, str(cm.exception))
        self.assertEqual(target.read_bytes() if target.exists() else None, had)

    def test_scan_then_create(self):
        p = self.new("one")
        copy = p.parent / "inputs" / "logger.step"
        c = self.save(self.before, p)
        self.assertEqual(self.named(c), [copy])
        text = c.read_text()
        self.assertEqual(tomllib.loads(text)["inputs"], {"a": "inputs/logger.step"})
        self.assertNotIn(str(self.original.parent), text)
        self.assertIn(f"# input a: the bytes that were scanned, SHA-256 {sha(copy)}", text)
        audit = json.loads(Path(str(c) + ".autoscan.json").read_text())["confirmed"][0]["confirmation"]
        self.assertEqual(audit["inputs"], [{"slot": 1, "path": str(copy), "sha256": sha(copy)}])
        moved = self.d / "moved"                                         # the folder is copied: its project is about its own file
        shutil.copytree(p.parent, moved)
        self.assertEqual(self.named(moved / c.name), [moved / "inputs" / "logger.step"])

    def test_create_then_scan(self):
        p = self.new("two")
        copy = p.parent / "inputs" / "logger.step"
        after = S.scan(str(copy))
        self.assertEqual(after["status"], "complete", after["reason"])
        c = self.save(after, p)
        self.assertEqual(self.named(c), [copy])
        self.assertEqual(self.named(self.save(self.before, p)), [copy])                   # the earlier scan is of the same bytes

    def test_the_copy_changed(self):
        p = self.new("three")
        copy = p.parent / "inputs" / "logger.step"
        reviewed = self.confirm(self.before, p)["draft_sha256"]
        copy.write_bytes(copy.read_bytes() + b"\n")
        said = ("logger.step", sha(self.original)[:12], "Logger.toml".lower(), "scan its STEP file", "confirm from that scan")
        self.refused(self.before, p, *said)
        self.refused(self.before, p, *said, commit=True, expect_draft_sha256=reviewed)    # it changed between the preview and the save
        copy.unlink()
        self.refused(self.before, p, "logger.step (missing)")

    def test_a_second_project(self):
        first, second = self.new("four"), self.new("five")
        c = self.save(self.before, second)                                                # the same bytes: its own copy, not the first one's
        self.assertEqual(self.named(c), [second.parent / "inputs" / "logger.step"])
        self.assertFalse(first.with_suffix(".confirmed.toml").exists())
        other = self.new("six", S.REV_B)
        self.refused(self.before, other, "it has " + Path(S.REV_B).name, "another project")

    def test_what_was_confirmed_before_stays_about_its_file(self):
        p = self.new("seven")
        c = self.save(self.before, p)
        self.assertEqual(len(tomllib.loads(c.read_text())["requirement"]), 1)
        shutil.copyfile(S.REV_B, p.parent / "inputs" / "b.step")                           # the open project goes on with a new file ...
        p.write_text(p.read_text().replace("inputs/logger.step", "inputs/b.step"))
        newer = S.scan(str(p.parent / "inputs" / "b.step"))
        self.assertEqual(newer["status"], "complete", newer["reason"])
        # (revision B is the repaired design: the rib that came near C1 is raised, so no clearance is proposed. Any requirement that lacks no value will do)
        offers = [(x["kind"], x["validated"], [k for k, f in (x["fields"] or {}).items() if f.get("value") is None], x["id"]) for x in newer["review"]["proposals"]]
        theirs = [i for kind, validated, missing, i in offers if kind != "acknowledge" and validated and not missing][:1]
        self.assertTrue(theirs, offers)
        self.assertNotIn(self.ids[0], [x["id"] for x in newer["review"]["proposals"]])
        for ids in (theirs, self.ids):                                                     # ... the confirmed one still names the old one. This is the
            self.refused(newer, p, "b.step", c.name, "it has logger.step", "first rename", ids=ids)  # reason also for a selection left from the older scan
        self.assertEqual(self.named(self.save(self.before, p)), [p.parent / "inputs" / "logger.step"])
        for f in (c, Path(str(c) + ".autoscan.json")):                                     # what the sentence says to do works, for both of them
            f.rename(p.parent / ("old-" + f.name))
        self.refused(newer, p, "b.step", self.ids[0], "select there", code="unknown_ids")
        self.assertEqual(self.named(self.save(newer, p, ids=theirs)), [p.parent / "inputs" / "b.step"])
        self.assertEqual(self.named(p.parent / ("old-" + c.name)), [p.parent / "inputs" / "logger.step"])

    def test_the_original_changed(self):
        original = self.d / "downloads" / "again.step"
        shutil.copyfile(self.original, original)
        job = S.scan(str(original))
        p = self.new("eight", original)
        original.write_bytes(original.read_bytes() + b"\n")
        self.refused(job, p, "changed since the run", "scan the project's STEP file again", code="stale_scan")


class Reasons(unittest.TestCase):
    """Which reason is given first: that the project is about another file comes before that an id is unknown. No scan: a review made by hand."""

    def setUp(self):
        self.d = S.WORK / "phase19r"
        shutil.rmtree(self.d, ignore_errors=True)
        self.d.mkdir(parents=True)
        for n in ("a.step", "b.step"):
            (self.d / n).write_bytes(n.encode())
        (self.d / "scan.json").write_text("{}")

    def project(self, name, step):
        (self.d / name).write_text(f'# created by `autoscan confirm`\n[inputs]\na = "{step}"\n')

    def reason(self, step, ids):
        from unittest import mock

        from workbench.server.modules import autoscan
        rv = {"provenance": {"origin": "run", "why": ""}, "status": "complete", "findings_complete": True, "stale": {"stale": False},
              "proposals": [{"id": "P-0000000001"}], "inputs": [{"role": "input 1", "path": str(self.d / step), "sha256": sha(self.d / step)}]}
        adapter = mock.Mock(verify=lambda cfg: {"available": True})
        with mock.patch.object(autoscan, "_module_guard", return_value=None), mock.patch.object(autoscan, "read_only_reason", return_value=None), \
                self.assertRaises(ModuleError) as cm:
            autoscan.confirm(adapter, None, lambda module, path: rv, scan=str(self.d / "scan.json"), project=str(self.d / "p.confirmed.toml"),
                             ids=ids, reason="r")
        return cm.exception.code, str(cm.exception)

    def test_the_files_come_first(self):
        old, new = ["P-00000000ff"], ["P-0000000001"]
        self.project("p.toml", "a.step")
        for ids in (old, new):                                            # the project has a.step, the scan is of b.step
            code, said = self.reason("b.step", ids)
            self.assertEqual(code, "scan_of_other_files")
            for w in ("b.step", "p.toml", "it has a.step", "confirm from that scan"):
                self.assertIn(w, said)
        self.project("p.confirmed.toml", "a.step")                        # confirmed for a.step; then the project went on with b.step
        self.project("p.toml", "b.step")
        for ids in (old, new):
            code, said = self.reason("b.step", ids)
            self.assertEqual(code, "scan_of_other_files")
            for w in ("this scan is of b.step, which p.toml has now", "p.confirmed.toml was confirmed for another file (it has a.step)",
                      "first rename p.confirmed.toml and p.confirmed.toml.autoscan.json"):
                self.assertIn(w, said)

    def test_an_unknown_id(self):
        self.project("p.toml", "a.step")
        code, said = self.reason("a.step", ["P-00000000ff", "P-0000000001"])
        self.assertEqual(code, "unknown_ids")
        self.assertIn("this scan of a.step has no proposal P-00000000ff (", said)
        self.assertIn("open the proposals of this scan", said)


class Points(unittest.TestCase):
    def test_the_two_points_of_a_measured_gap(self):
        """Two walls at x = 10 and x = 10.2: the finding gives both points, 0.200 mm apart. Anything that is not two points of a measured distance gives none."""
        from workbench.server.modules import autoscan
        two = [[10.0, 1.0, 2.0], [10.2, 1.0, 2.0]]

        def where(witness):
            return autoscan.AutoScanAdapter._finding(None, {"id": "F1", "witness": witness, "location_mm": two[0]}, {}, "r.json", "again")["where"]
        got = where({"query": "exact_distance", "distance_mm": 0.2, "points_mm": two})
        self.assertEqual((got["points_mm"], got["point_mm"]), (two, two[0]))
        for w in (None, {"query": "common_volume", "points_mm": two}, {"query": "exact_distance"}, {"query": "exact_distance", "points_mm": two[:1]},
                  {"query": "exact_distance", "points_mm": [[1.0, 2.0], two[1]]}, {"query": "exact_distance", "points_mm": [two[0], [1.0, None, 2.0]]},
                  {"query": "exact_distance", "points_mm": [two[0], [1.0, float("nan"), 2.0]]}):
            self.assertNotIn("points_mm", where(w), w)


class Against(unittest.TestCase):
    """A suggestion of a scan beside the checks that the project has. The project asks for 0.500 mm between connector and lid; the scan measured 0.200 and suggests 0.300
    from its table: weaker, and 0.300 mm are missing. No scan: a review made by hand, of the sensor pod's parts."""
    PROJECT = '''
[inputs]
a = "a.step"
[parts]
connector = { input = "a", select = "connector" }
lid = { input = "a", select = "@1:lid" }
battery = { input = "a", select = "pod/battery" }
housing = { input = "a", select = "housing" }
[groups.top]
members = ["lid"]
[[requirement]]
id = "connector_to_lid"
kind = "clearance"
parts = ["connector"]
against = ["lid"]
min_clearance_mm = 0.5
[[requirement]]
id = "loose"
kind = "clearance"
parts = ["lid"]
against = ["housing"]
min_clearance_mm = 0.1
[[procedure]]
id = "checks"
[[procedure.operation]]
id = "remove_battery"
kind = "move"
moving = "battery"
obstacles = "*"
min_clearance_mm = 0.4
'''

    def against(self, project=None):
        from workbench.server.modules import autoscan
        d = S.WORK / "phase19a"
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
        (d / "a.step").write_bytes(b"one")
        (d / "p.toml").write_text(project or self.PROJECT)

        def gap(i, a, b, mm):
            return {"id": i, "witness": {"data": {"query": "exact_distance", "a": a, "b": b, "distance_mm": mm}}}

        def rest(i, a, b, mm, *found):
            return {"id": i, "construct": {"kind": "clearance", "parts": [a], "against": [b]}, "fields": {"min_clearance_mm": {"value": mm}}, "from_findings": list(found)}

        def move(i, a, b, mm):
            return {"id": i, "construct": {"kind": "move", "moving": [a], "obstacles": b}, "fields": {"min_clearance_mm": {"value": mm}}, "from_findings": []}
        rv = {"inputs": [{"role": "input 1", "path": str(d / "a.step"), "sha256": sha(d / "a.step")}],
              "findings": [gap("F1", "@1:lid", "@1:pod/connector", 0.2), gap("F2", "@1:lid", "@1:housing", 0.25), gap("F3", "@1:pod/battery", "@1:pod/connector", 0.1),
                           {"id": "F4", "witness": None}, gap("F5", "@1:screw", "@1:nut", 0.1)],
              "proposals": [rest("P-1", "@1:pod/connector", "@1:lid", 0.3, "F1"), rest("P-2", "@1:lid", "@1:housing", 0.3, "F2"), rest("P-3", "@1:screw", "@1:nut", 0.3, "F5"),
                            move("P-4", "@1:pod/battery", ["@1:housing"], 0.3), move("P-5", "@1:pod/battery", "*", 0.4), {"id": "P-6", "construct": {"kind": "acknowledge"}}]}
        return autoscan.against(rv, str(d / "p.toml")), d

    def test_weaker_than_your_own(self):
        got, d = self.against()
        self.assertTrue(got["same_file"])
        one, = got["proposals"]["P-1"]
        self.assertEqual(one, {"id": "connector_to_lid", "kind": "clearance", "at_rest": True, "asks_mm": 0.5, "suggests_mm": 0.3, "measured_mm": 0.2, "missing_mm": 0.3,
                               "weaker": True, "preselect": False, "say": "Your check connector_to_lid asks for 0.500 mm: 0.300 mm are missing.",
                               "say_form": "weaker than your check connector_to_lid, 0.500 mm"})
        two, = got["proposals"]["P-2"]                                                       # the project asks for less: nothing is weaker, and its own is kept
        self.assertEqual((two["id"], two["weaker"], two["preselect"], two["missing_mm"], two["say_form"]), ("loose", False, True, 0.0, None))
        self.assertEqual(two["say"], "Your check loose asks for 0.100 mm: that is kept where they are drawn.")
        four, = got["proposals"]["P-4"]
        self.assertEqual((four["id"], four["at_rest"], four["asks_mm"], four["weaker"], four["say_form"]), ("remove_battery", False, 0.4, True, "weaker than your check remove_battery, 0.400 mm"))
        self.assertEqual(got["proposals"]["P-5"][0]["weaker"], False)                          # as much as the check asks for
        self.assertEqual(sorted(got["proposals"]), ["P-1", "P-2", "P-4", "P-5"])
        self.assertEqual({k: [c["id"] for c in v] for k, v in got["findings"].items()}, {"F1": ["connector_to_lid"], "F2": ["loose"], "F3": ["remove_battery"]})
        three, = got["findings"]["F3"]                                                       # a motion's requirement says nothing certain about the drawn position
        self.assertEqual((three["say"], three["missing_mm"], three["weaker"]),
                         ("Your check remove_battery asks for 0.400 mm between these parts during a motion.", None, False))
        (d / "a.step").write_bytes(b"two")
        from workbench.server.modules import autoscan
        self.assertFalse(autoscan.against({"inputs": [{"role": "input 1", "path": str(d / "a.step"), "sha256": "0" * 64}], "findings": [], "proposals": []}, str(d / "p.toml"))["same_file"])

    def test_a_part_that_the_check_does_not_look_at(self):
        """Independent review of the rc4 packages, W1, the class: a check that leaves a part out, or that is made in a state in which it is not there, asks for nothing on a pair with it."""
        step = 'obstacles = "*"\nmin_clearance_mm = 0.4\n'
        out = self.PROJECT.replace(step, 'exclude = ["housing"]\n' + step)
        states = '[[state]]\nid = "assembled"\npresent = "*"\n[[state]]\nid = "open"\nfrom = "assembled"\nremove = ["housing"]\n'
        removed = self.PROJECT.replace(step, 'state = "open"\n' + step) + states
        listed = self.PROJECT.replace(step, 'state = "some"\n' + step) + '[[state]]\nid = "some"\npresent = ["battery", "connector"]\n'
        for name, project, what in (("excluded", out, "housing"), ("removed", removed, "housing"), ("not in the list of its state", listed, "the parts that are not there in its state")):
            with self.subTest(name):
                got, _d = self.against(project)
                self.assertNotIn("P-4", got["proposals"])                                        # battery and housing: nobody asks for anything
                self.assertEqual([c["id"] for c in got["findings"]["F3"]], ["remove_battery"])     # battery and connector: as before
                five, = got["proposals"]["P-5"]                                                   # battery and every other part: the check covers less
                self.assertEqual((five["weaker"], five["preselect"], five["say_form"]), (False, True, None))
                self.assertTrue(five["say"].endswith(f" It does not look at {what}."), five["say"])
        more = [x.replace("min_clearance_mm = 0.4", "min_clearance_mm = 0.9") for x in (out, removed, listed)]   # it asks for more, of fewer parts: still not "weaker than your check"
        self.assertEqual([self.against(x)[0]["proposals"]["P-5"][0]["weaker"] for x in more], [False] * 3)
        self.assertTrue(self.against(self.PROJECT.replace("min_clearance_mm = 0.4", "min_clearance_mm = 0.9"))[0]["proposals"]["P-5"][0]["weaker"])
        back = removed.replace('state = "open"', 'state = "closed"') + '[[state]]\nid = "closed"\nfrom = "open"\nadd = ["housing"]\n'
        self.assertEqual([c["id"] for c in self.against(back)[0]["proposals"]["P-4"]], ["remove_battery"])     # removed and put back: it is there

    def test_groups_patterns_and_bad_files(self):
        got, _d = self.against(self.PROJECT.replace('parts = ["connector"]\nagainst = ["lid"]', 'parts = ["conn"]\nagainst = ["top"]').replace(
            "housing = {", 'conn = { input = "a", select = ["pod/con*"] }\nhousing = {'))
        self.assertEqual([c["id"] for c in got["proposals"]["P-1"]], ["connector_to_lid"])
        with self.assertRaises(ModuleError) as cm:
            self.against("[inputs\n")
        self.assertEqual(cm.exception.code, "invalid_project")
        got, _d = self.against("[parts]\nx = 3\n[[requirement]]\nid = 1\nmin_clearance_mm = true\n")
        self.assertEqual((got["proposals"], got["findings"]), ({}, {}))


class Module(unittest.TestCase):
    """The module's own guard, without the Workbench: `--input` is taken for the same bytes only."""

    def test_input(self):
        import sys
        sys.path.insert(0, str(S.AUTOSCAN))
        self.addCleanup(sys.path.remove, str(S.AUTOSCAN))
        from autoscan import proposals as P
        d = S.WORK / "phase19m"
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
        for n, data in (("a.step", b"one"), ("same.step", b"one"), ("b.step", b"two")):
            (d / n).write_bytes(data)
        scan = {"inputs": [{"slot": 1, "path": str(d / "a.step"), "sha256": sha(d / "a.step")}]}
        self.assertEqual([f["path"] for f in P._input_files(scan)], [str(d / "a.step")])
        self.assertEqual([f["path"] for f in P._input_files(scan, {1: str(d / "same.step")})], [str(d / "same.step")])
        for given, said in (({1: str(d / "b.step")}, "is not the file that was scanned"), ({2: str(d / "a.step")}, "has no input 2"),
                            ({1: str(d / "none.step")}, "cannot be read")):
            with self.assertRaisesRegex(P.ConfirmError, said):
                P._input_files(scan, given)
        (d / "a.step").write_bytes(b"three")
        with self.assertRaisesRegex(P.ConfirmError, "is not the file that was scanned"):
            P._input_files(scan)


if __name__ == "__main__":
    unittest.main()
