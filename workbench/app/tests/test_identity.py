"""Part identity and re-export matching (phase3/SPEC.md section 2): motioncheck/identity.py.

Fixtures: tests/fixtures/identity and tests/fixtures/export (synthetic; the exporters' naming is imitated).
Run:  bin/py -m unittest tests.test_identity
"""
import functools
import hashlib
import json
import os
import re
import sys
import tempfile
import unittest
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from motioncheck.errors import SetupError  # noqa: E402
from motioncheck.identity import (fingerprint, make_lock, read_lock, resolve_parts, same_place,  # noqa: E402
                                  same_shape, write_lock)
from motioncheck.project_types import PartDef  # noqa: E402
from motioncheck.step_loader import load_step, load_steps  # noqa: E402

FIX = os.path.join(ROOT, "tests", "fixtures", "identity")
EXPORT = os.path.join(ROOT, "tests", "fixtures", "export")
NOW = datetime(2026, 12, 8, 12, 0, 0, tzinfo=timezone.utc)


@functools.lru_cache(maxsize=None)
def asm(name, where=FIX):
    a = load_step(os.path.join(where, name))
    assert a.load_check["ok"], a.load_check
    return a


def P(alias, select, many=False, input="enc"):
    return PartDef(alias, input, [select] if isinstance(select, str) else list(select), many)


BOX = {
    "liner": P("liner", "Liner"),
    "lid": P("lid", "Lid"),
    "housing": P("housing", "Housing"),
    "pcb": P("pcb", "PCB"),
    "pcb_path": P("pcb_path", "Sub/PCB"),
    "standoff1": P("standoff1", "Sub/Standoff[1]"),
    "standoffs": P("standoffs", "Sub/Standoff*", many=True),
    "posts": P("posts", "H*_post", many=True),
    "sub": P("sub", "Sub"),
    "liner_lid": P("liner_lid", ["Liner", "Lid"], many=True),
}


@functools.lru_cache(maxsize=None)
def box_lock():
    base = asm("box_base.step")
    m = resolve_parts(base, BOX, {"enc": 1}, None, project="box.toml")
    return make_lock(base, m, {"enc": os.path.join(FIX, "box_base.step")}, now=NOW)


def run_box(variant, lock=True, defs=BOX):
    return resolve_parts(asm(variant), defs, {"enc": 1}, box_lock() if lock else None, project="box.toml")


class Fingerprints(unittest.TestCase):
    def test_box_values(self):
        lid = [lf for lf in asm("box_base.step").leaves if lf.path == "Lid"]
        f = fingerprint(lid)
        self.assertEqual(f["solids"], 1)
        self.assertAlmostEqual(f["volume_mm3"], 60 * 40 * 2, places=3)
        self.assertEqual(f["bbox_mm"], [0.0, 0.0, 20.0, 60.0, 40.0, 22.0])
        self.assertEqual(f["extents_mm"], [60.0, 40.0, 2.0])
        self.assertEqual(f["centroid_mm"], [30.0, 20.0, 21.0])

    def test_tight_box_on_curved_solid_and_volume_centroid(self):
        so = [lf for lf in asm("box_base.step").leaves if lf.path == "Sub/Standoff[1]"]
        f = fingerprint(so)
        for got, want in zip(f["bbox_mm"], [6, 6, 2, 10, 10, 4.4]):
            self.assertAlmostEqual(got, want, places=3)          # tight (AddOptimal), not tolerance-grown
        self.assertAlmostEqual(f["volume_mm3"], 3.14159265 * 4 * 2.4, places=3)
        for got, want in zip(f["centroid_mm"], [8, 8, 3.2]):
            self.assertAlmostEqual(got, want, places=4)

    def test_multi_solid_aggregate(self):
        h = [lf for lf in asm("box_body_split.step").leaves if lf.node_path == "Housing"]
        f = fingerprint(h)
        self.assertEqual(f["solids"], 2)
        whole = fingerprint([lf for lf in asm("box_base.step").leaves if lf.path == "Housing"])
        self.assertAlmostEqual(f["volume_mm3"], whole["volume_mm3"], places=3)
        self.assertEqual(f["extents_mm"], whole["extents_mm"])
        self.assertFalse(same_shape(whole, f))                  # solid count differs

    def test_equality_thresholds(self):
        a = {"solids": 1, "volume_mm3": 1000.0, "extents_mm": [10, 10, 10], "centroid_mm": [0, 0, 0]}

        def b(**kw):
            return {**a, **kw}
        self.assertTrue(same_shape(a, b(volume_mm3=1000.0 + 1.0 + 1e-3)))      # 0.1% + 1e-3 inclusive
        self.assertFalse(same_shape(a, b(volume_mm3=1000.0 + 1.0 + 2e-3)))
        self.assertTrue(same_shape(a, b(extents_mm=[10.01, 10, 9.99])))
        self.assertFalse(same_shape(a, b(extents_mm=[10.011, 10, 10])))
        self.assertFalse(same_shape(a, b(solids=2)))
        self.assertTrue(same_place(a, b(centroid_mm=[0.01, 0, 0])))
        self.assertFalse(same_place(a, b(centroid_mm=[0.008, 0.008, 0])))      # Euclidean 0.0113 mm
        self.assertFalse(same_place(a, b(centroid_mm=[0.011, 0, 0])))
        tiny = {**a, "volume_mm3": 0.0005}
        self.assertTrue(same_shape(tiny, b(volume_mm3=0.0014)))                 # absolute 1e-3 term


class Resolution(unittest.TestCase):
    def test_matched_not_pinned_without_lock(self):
        r = run_box("box_base.step", lock=False)
        for alias, m in r.items():
            self.assertEqual((m.status, m.identity), ("matched", "not_pinned"), alias)
            self.assertIn("motioncheck project pin box.toml", m.next_step)
            self.assertTrue(m.usable)
        self.assertEqual([n["path"] for n in r["standoffs"].nodes], ["Sub/Standoff[1]", "Sub/Standoff[2]"])
        self.assertEqual(r["sub"].nodes[0]["solids"], 4)          # an assembly node selects its subtree
        self.assertEqual(len(r["sub"].leaves), 4)
        self.assertEqual(r["liner"].nodes[0], {"slot": 1, "node_path": "Liner", "selector": "Liner",
                                               "path": "Liner", "label": "Liner", "solids": 1})
        self.assertEqual(len(r["posts"].fingerprint["nodes"]), 4)  # per-node list for many aliases
        self.assertNotIn("nodes", r["liner"].fingerprint)
        json.dumps({k: m.to_json() for k, m in r.items()})

    def test_same_leaves_as_loader_select(self):
        a = asm("box_base.step")
        r = run_box("box_base.step", lock=False)
        for alias, m in r.items():
            want = {id(lf) for s in BOX[alias].select for lf in a.select(f"@1:{s}")}
            self.assertEqual({id(lf) for lf in m.leaves}, want, alias)

    def test_missing_without_lock_lists_similar_names(self):
        r = run_box("box_renamed.step", lock=False)
        m = r["liner"]
        self.assertEqual((m.status, m.identity), ("missing", "not_pinned"))
        self.assertEqual([c["path"] for c in m.candidates], ["Liner_clip"])
        self.assertEqual(m.candidates[0]["reason"], "similar name")
        self.assertFalse(m.usable)
        self.assertEqual(m.leaves, [])

    def test_ambiguous_lists_every_match_with_selector_and_box(self):
        m = run_box("box_duplicate_name.step")["pcb"]
        self.assertEqual(m.status, "ambiguous")
        self.assertEqual(m.identity, "unresolved")
        self.assertFalse(m.usable)
        self.assertEqual(m.leaves, [])
        self.assertEqual([c["path"] for c in m.candidates], ["Sub/PCB", "Daughter/PCB"])   # pinned one first
        self.assertTrue(m.candidates[0]["pinned_match"])
        self.assertFalse(m.candidates[1]["pinned_match"])
        for c in m.candidates:
            self.assertEqual(c["selector"], c["path"])
            self.assertEqual(len(c["bbox_mm"]), 6)
            self.assertIn("by label", c["reason"])
        self.assertEqual(m.candidates[1]["bbox_mm"], [10.0, 10.0, 12.0, 30.0, 20.0, 13.6])
        self.assertIn("matches 2 occurrences", m.message)
        self.assertIn("'Sub/PCB' has the pinned shape and place", m.message)
        self.assertIn('select = "Sub/PCB"', m.next_step)
        self.assertIn("many = true", m.next_step)
        self.assertIn("does not choose", m.next_step)

    def test_ambiguous_onshape_default_names_without_lock(self):
        m = resolve_parts(asm("onshape_assembly.step", EXPORT), {"p1": P("p1", "Part 1")}, {"enc": 1}, None)["p1"]
        self.assertEqual((m.status, m.identity), ("ambiguous", "not_pinned"))
        self.assertEqual(sorted(c["path"] for c in m.candidates), ["Part_1", "Part_Studio_1/Part_1"])
        self.assertIn("default names", m.message)

    def test_resolution_is_scoped_to_the_alias_input(self):
        both = load_steps([os.path.join(FIX, "box_base.step"), os.path.join(FIX, "box_moved.step")])
        defs = {"l1": P("l1", "Liner", input="a"), "l2": P("l2", "Liner", input="b"),
                "wrong": P("wrong", "@1:Liner", input="b"), "ok": P("ok", "@2:Liner", input="b")}
        r = resolve_parts(both, defs, {"a": 1, "b": 2}, None)
        self.assertEqual(r["l1"].status, "matched")              # not ambiguous across files
        self.assertEqual({lf.slot for lf in r["l1"].leaves}, {1})
        self.assertEqual({lf.slot for lf in r["l2"].leaves}, {2})
        self.assertAlmostEqual(r["l2"].fingerprint["centroid_mm"][2] - r["l1"].fingerprint["centroid_mm"][2], 0.5, 4)
        self.assertEqual(r["wrong"].status, "missing")
        self.assertIn("drop the @1: prefix", r["wrong"].message)
        self.assertEqual(r["ok"].status, "matched")

    def test_unknown_input_role_is_a_setup_error(self):
        with self.assertRaises(SetupError):
            resolve_parts(asm("box_base.step"), {"x": P("x", "Lid", input="nope")}, {"enc": 1}, None)


class Identities(unittest.TestCase):
    def test_unchanged_against_own_pin(self):
        r = run_box("box_base.step")
        for alias, m in r.items():
            self.assertEqual((m.status, m.identity), ("matched", "unchanged"), alias)
            self.assertIsNone(m.changes)
            self.assertIsNone(m.message)
            self.assertEqual(m.pinned["input_sha256"], box_lock()["inputs"]["enc"]["sha256"])

    def test_not_pinned_when_alias_absent_from_lock(self):
        defs = {**BOX, "new": P("new", "Receptacle")}
        r = resolve_parts(asm("box_base.step"), defs, {"enc": 1}, box_lock())
        self.assertEqual(r["new"].identity, "not_pinned")
        self.assertEqual(r["lid"].identity, "unchanged")

    def test_renamed_part_is_missing_with_fingerprint_candidate_first(self):
        m = run_box("box_renamed.step")["liner"]
        self.assertEqual(m.status, "missing")
        self.assertEqual(m.identity, "unresolved")
        self.assertEqual([c["path"] for c in m.candidates], ["Port_insert", "Liner_clip"])
        self.assertTrue(m.candidates[0]["pinned_match"])
        self.assertIn("same shape and place as the pinned 'Liner'", m.candidates[0]["reason"])
        self.assertEqual(m.candidates[1]["reason"], "similar name")
        self.assertIn("'Port_insert' has the same shape and place as the pin", m.message)
        self.assertIn("renamed", m.message)
        self.assertIn('select = "Port_insert"', m.next_step)
        self.assertIn("rename", m.next_step)
        self.assertIn("does not substitute", m.next_step)
        self.assertFalse(m.usable)
        self.assertEqual(m.leaves, [])

    def test_moved(self):
        m = run_box("box_moved.step")["liner"]
        self.assertEqual((m.status, m.identity), ("matched", "moved"))
        self.assertTrue(m.usable)
        self.assertEqual(m.changes["centroid_delta_mm"], [0.0, 0.0, 0.5])
        self.assertEqual(m.changes["distance_mm"], 0.5)
        self.assertIn("moved by (+0.000, +0.000, +0.500) mm", m.message)
        self.assertIn("motioncheck project pin box.toml", m.next_step)
        self.assertEqual(run_box("box_moved.step")["lid"].identity, "unchanged")

    def test_changed(self):
        m = run_box("box_resized.step")["lid"]
        self.assertEqual((m.status, m.identity), ("matched", "changed"))
        self.assertTrue(m.usable)
        self.assertEqual(m.changes["extents_delta_mm"], [0.0, 0.0, 1.0])
        self.assertEqual(m.changes["volume_before_mm3"], 4800.0)
        self.assertEqual(m.changes["volume_after_mm3"], 7200.0)
        self.assertEqual(m.changes["volume_delta_pct"], 50.0)
        self.assertEqual(m.changes["centroid_delta_mm"], [0.0, 0.0, 0.5])
        self.assertIn("+50.00%", m.message)
        self.assertIn("motioncheck project pin", m.next_step)

    def test_body_split_into_two_solids_is_changed(self):
        m = run_box("box_body_split.step")["housing"]
        self.assertEqual(m.identity, "changed")
        self.assertEqual((m.changes["solids_before"], m.changes["solids_after"]), (1, 2))
        self.assertEqual(m.changes["volume_delta_mm3"], 0.0)
        self.assertIn("solids 1 -> 2", m.message)
        self.assertEqual(len(m.leaves), 2)

    def test_order_swap_is_match_changed(self):
        m = run_box("box_standoff_order.step")["standoff1"]
        self.assertEqual((m.status, m.identity), ("matched", "match_changed"))
        self.assertFalse(m.usable)
        self.assertEqual([c["path"] for c in m.candidates], ["Sub/Standoff[2]"])
        self.assertTrue(m.candidates[0]["pinned_match"])
        self.assertEqual(m.changes["pinned_now_at"], ["Sub/Standoff[2]"])
        self.assertEqual(m.changes["centroid_delta_mm"], [44.0, 24.0, 0.0])
        self.assertIn("'Sub/Standoff[1]' now names a different occurrence", m.message)
        self.assertIn("not evaluated", m.message)
        self.assertIn("distinct names in CAD", m.next_step)
        self.assertIn("motioncheck project pin box.toml", m.next_step)

    def test_many_alias_order_swap_is_match_changed_node_by_node(self):
        m = run_box("box_standoff_order.step")["standoffs"]
        self.assertEqual(m.identity, "match_changed")
        self.assertEqual([r["identity"] for r in m.changes["nodes"]], ["match_changed", "match_changed"])
        self.assertIn("same set of occurrences", m.message)

    def test_exact_path_shadowing_a_label_is_match_changed(self):
        m = run_box("box_shadowing_path.step")["pcb"]
        self.assertEqual(m.identity, "match_changed")
        self.assertEqual(m.nodes[0]["path"], "PCB")
        self.assertEqual(m.candidates[0]["path"], "Sub/PCB")
        self.assertIn("matches it by path", m.message)
        self.assertIn("exact path wins over a label", m.message)

    def test_many_alias_losing_or_gaining_a_node_is_count_changed(self):
        lost = run_box("box_post_lost.step")["posts"]
        self.assertEqual((lost.status, lost.identity), ("matched", "count_changed"))
        self.assertTrue(lost.usable)
        self.assertEqual((lost.changes["count_before"], lost.changes["count_after"]), (4, 3))
        self.assertEqual(lost.changes["removed"], ["H4_post"])
        self.assertIn("no longer selected: 'H4_post'", lost.message)
        self.assertIn("at least INCONCLUSIVE", lost.message)
        gained = run_box("box_post_gained.step")["posts"]
        self.assertEqual(gained.identity, "count_changed")
        self.assertEqual(gained.changes["added"], ["H5_post"])

    def test_many_alias_part_renamed_out_of_selection_is_match_changed(self):
        m = run_box("box_renamed.step")["liner_lid"]
        self.assertEqual(m.status, "matched")
        self.assertEqual(m.identity, "match_changed")
        self.assertEqual([c["path"] for c in m.candidates], ["Port_insert"])
        self.assertIn("no longer selects it", m.message)
        self.assertIn("'Liner' matched nothing", m.message)

    def test_renamed_enclosing_assembly(self):
        r = run_box("box_assembly_renamed.step")
        self.assertEqual(r["pcb"].identity, "unchanged")                   # label selector still finds it
        self.assertEqual(r["pcb"].nodes[0]["path"], "Electronics/PCB")
        self.assertIn("'Sub/PCB' -> 'Electronics/PCB'", r["pcb"].message)
        self.assertEqual(r["sub"].status, "missing")
        self.assertEqual(r["pcb_path"].status, "missing")
        self.assertEqual(r["pcb_path"].candidates[0]["path"], "Electronics/PCB")
        self.assertTrue(r["pcb_path"].candidates[0]["pinned_match"])
        many = r["standoffs"]
        self.assertEqual([c["path"] for c in many.candidates if c["pinned_match"]],
                         ["Electronics/Standoff[1]", "Electronics/Standoff[2]"])
        self.assertIn('["Electronics/Standoff[1]", "Electronics/Standoff[2]"]', many.next_step)

    def test_missing_candidates_order_same_place_then_same_shape_then_name(self):
        # standoff1 pinned at (8, 8); after the enclosing rename, Electronics/Standoff[1] has the pinned place,
        # Electronics/Standoff[2] only the pinned shape; both also have similar names.
        m = run_box("box_assembly_renamed.step")["standoff1"]
        self.assertEqual([c["path"] for c in m.candidates], ["Electronics/Standoff[1]", "Electronics/Standoff[2]"])
        self.assertEqual([c["pinned_match"] for c in m.candidates], [True, False])
        self.assertRegex(m.candidates[1]["reason"], r"same shape as the pinned .*moved by \(\+44\.000, \+24\.000")


class FusionOnshapeLike(unittest.TestCase):
    DEFS = {"pcb": P("pcb", "PCB"), "rec": P("rec", "Component3/USB_Receptacle"),
            "so1": P("so1", "Component3/Standoff[1]"), "clips": P("clips", "Clips")}

    @classmethod
    def setUpClass(cls):
        base = asm("fusion_enclosure.step", EXPORT)
        m = resolve_parts(base, cls.DEFS, {"enc": 1}, None)
        cls.lock = make_lock(base, m, {"enc": os.path.join(EXPORT, "fusion_enclosure.step")}, now=NOW)

    def run_(self, name):
        return resolve_parts(asm(name), self.DEFS, {"enc": 1}, self.lock)

    def test_resave_with_new_design_version_changes_nothing(self):
        r = self.run_("fusion_v8_resave.step")
        self.assertEqual({k: m.identity for k, m in r.items()}, {k: "unchanged" for k in self.DEFS})
        self.assertEqual(r["clips"].nodes[0]["solids"], 2)                   # two bodies, one component

    def test_occurrence_order_swap(self):
        r = self.run_("fusion_standoff_order.step")
        self.assertEqual(r["so1"].identity, "match_changed")
        self.assertEqual(r["so1"].candidates[0]["path"], "Component3/Standoff[2]")

    def test_component_renamed(self):
        r = self.run_("fusion_component_renamed.step")
        self.assertEqual(r["pcb"].identity, "unchanged")
        self.assertEqual(r["rec"].status, "missing")
        self.assertEqual(r["rec"].candidates[0]["path"], "Electronics/USB_Receptacle")

    def test_plug_design_version_suffix(self):
        base = asm("fusion_plug_at_origin.step", EXPORT)
        defs = {"plug": P("plug", "usb_plug_v2", input="plug")}
        lock = make_lock(base, resolve_parts(base, defs, {"plug": 1}, None),
                         {"plug": os.path.join(EXPORT, "fusion_plug_at_origin.step")}, now=NOW)
        m = resolve_parts(asm("fusion_plug_v3.step"), defs, {"plug": 1}, lock)["plug"]
        self.assertEqual(m.status, "missing")
        self.assertEqual(m.candidates[0]["path"], "usb_plug_v3")
        self.assertIn("same shape and place", m.candidates[0]["reason"])
        self.assertIn("similar name", m.candidates[0]["reason"])            # version suffix ignored
        unpinned = resolve_parts(asm("fusion_plug_v3.step"), defs, {"plug": 1}, None)["plug"]
        self.assertEqual([c["path"] for c in unpinned.candidates], ["usb_plug_v3"])

    def test_onshape_part_renamed(self):
        base = asm("onshape_assembly.step", EXPORT)
        defs = {"wall": P("wall", "Part 2"), "cover": P("cover", "Cover: top")}
        lock = make_lock(base, resolve_parts(base, defs, {"enc": 1}, None),
                         {"enc": os.path.join(EXPORT, "onshape_assembly.step")}, now=NOW)
        r = resolve_parts(asm("onshape_part_renamed.step"), defs, {"enc": 1}, lock)
        self.assertEqual(r["wall"].status, "missing")
        self.assertEqual(r["wall"].candidates[0]["path"], "Part_Studio_1/Back_wall")
        self.assertTrue(r["wall"].candidates[0]["pinned_match"])
        self.assertEqual(r["cover"].identity, "unchanged")


class LockFile(unittest.TestCase):
    def test_schema_and_round_trip(self):
        lock = box_lock()
        self.assertEqual(lock["schema"], 1)
        self.assertEqual(lock["pinned_at"], "2026-12-08T12:00:00Z")
        with open(os.path.join(FIX, "box_base.step"), "rb") as fh:
            self.assertEqual(lock["inputs"]["enc"]["sha256"], hashlib.sha256(fh.read()).hexdigest())
        e = lock["parts"]["liner"]
        self.assertEqual((e["input"], e["select"], e["many"]), ("enc", ["Liner"], False))
        self.assertEqual(set(e["nodes"][0]), {"selector", "path", "label", "solids", "volume_mm3", "bbox_mm",
                                              "extents_mm", "centroid_mm"})
        self.assertEqual(len(lock["parts"]["posts"]["nodes"]), 4)
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "box.lock.json")
            write_lock(p, lock)
            self.assertEqual(read_lock(p), json.loads(json.dumps(lock)))
            self.assertEqual(os.listdir(td), ["box.lock.json"])            # no temp file left behind
            r = resolve_parts(asm("box_base.step"), BOX, {"enc": 1}, read_lock(p))
            self.assertTrue(all(m.identity == "unchanged" for m in r.values()))

    def test_default_pinned_at_is_utc(self):
        base = asm("box_base.step")
        lock = make_lock(base, resolve_parts(base, {"lid": BOX["lid"]}, {"enc": 1}, None),
                         [{"role": "enc", "file": "box_base.step", "sha256": "x" * 64}])
        self.assertRegex(lock["pinned_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertEqual(lock["inputs"], {"enc": {"file": "box_base.step", "sha256": "x" * 64}})
        # the form project.py passes: [(role, file, sha256)]
        lock2 = make_lock(base, resolve_parts(base, {"lid": BOX["lid"]}, {"enc": 1}, None),
                          [("enc", os.path.join(FIX, "box_base.step"), "y" * 64)])
        self.assertEqual(lock2["inputs"]["enc"]["sha256"], "y" * 64)

    def test_only_matched_aliases_are_pinned(self):
        a = asm("box_duplicate_name.step")
        defs = {"pcb": BOX["pcb"], "liner": P("liner", "Nope"), "lid": BOX["lid"]}
        lock = make_lock(a, resolve_parts(a, defs, {"enc": 1}, None), {"enc": os.path.join(FIX, "box_base.step")})
        self.assertEqual(sorted(lock["parts"]), ["lid"])

    def test_missing_lock_is_none_and_bad_lock_is_a_setup_error(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertIsNone(read_lock(os.path.join(td, "absent.lock.json")))
            p = os.path.join(td, "bad.lock.json")
            for text in ("{not json", json.dumps({"schema": 2, "parts": {}}),
                         json.dumps({"schema": 1, "parts": {"a": {"nodes": [{"path": "x"}]}}})):
                with open(p, "w") as fh:
                    fh.write(text)
                with self.assertRaises(SetupError) as cm:
                    read_lock(p)
                self.assertEqual(cm.exception.reason_code, "lock_invalid")
                self.assertIn("pin", cm.exception.next_step)


class Fixtures(unittest.TestCase):
    def test_every_variant_was_verified_against_its_source(self):
        names = sorted(f for f in os.listdir(FIX) if f.endswith(".step") and f != "box_base.step")
        self.assertEqual(len(names), 15)
        for n in names:
            with open(os.path.join(FIX, n[:-5] + ".verify.json")) as fh:
                v = json.load(fh)
            self.assertTrue(v["verified"], n)
            with open(os.path.join(FIX, n), "rb") as fh:
                self.assertEqual(v["variant_sha256"], hashlib.sha256(fh.read()).hexdigest(), n)
            self.assertTrue(re.search(r"\S", v["intended_change"]))


if __name__ == "__main__":
    unittest.main()
