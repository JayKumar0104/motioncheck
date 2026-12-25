"""AutoScan through the adapter: real module runs on the phase 13 field logger and on lane fixtures."""
from __future__ import annotations

import json
import math
import os
import shutil
import stat
import time
import unittest
from pathlib import Path

import support as S
from workbench.server.modules.base import ModuleError, contains_key


def rev_a():
    return S.scan(S.REV_A, key="revA")


def rev_b():
    return S.scan(S.REV_B, key="revB")


class FieldLoggerRevA(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.job = rev_a()
        cls.rv = cls.job["review"]

    def test_job_and_review_complete_advisory(self):
        self.assertEqual(self.job["status"], "complete", self.job["reason"])
        self.assertEqual(self.job["exit_code"], 0)
        rv = self.rv
        self.assertEqual(rv["schema"], "motioncheck.workbench-module-review/1")
        self.assertEqual(rv["authority"], "advisory")
        self.assertEqual(rv["status"], "complete")
        self.assertTrue(rv["findings_complete"])
        self.assertEqual(rv["provenance"]["origin"], "run")
        self.assertFalse(rv["stale"]["stale"])
        st = S.api.status()["modules"]["autoscan"]
        self.assertEqual(rv["module"]["source_sha256"], st["pinned_source_sha256"])
        self.assertEqual(rv["module"]["module_version"], "1.0.0")
        self.assertEqual(rv["runtime"]["packages"]["build123d"], "0.13.0")
        self.assertTrue(rv["inputs"] and rv["inputs"][0]["sha256"])

    def test_no_verdict_anywhere(self):
        self.assertFalse(contains_key(self.job, "verdict"))
        run_dir = Path(self.job["run_dir"])
        for name in ("job.json", "review.json"):
            self.assertFalse(contains_key(S.load(run_dir / name), "verdict"), name)
        rec = S.load(run_dir / "result.json.run.json")
        self.assertIsNone(rec["verdict"])                 # provenance.sign's mandatory field, null for modules
        self.assertIsNone(S.load(run_dir / "job.json.run.json")["verdict"])

    def test_groups_and_all_checks_with_profile_and_thresholds(self):
        rv = self.rv
        self.assertGreaterEqual(len(rv["groups"]), 10)
        ids = {f["id"] for f in rv["findings"]}
        for g in rv["groups"]:
            self.assertTrue(set(g["finding_ids"]) <= ids)
        checks = {c["check"]: c for c in rv["checks"]}
        self.assertEqual(sorted(checks), [f"C{i:02d}" for i in range(14)])
        for cid, c in checks.items():
            self.assertEqual(c["profile"], "screening", cid)
            self.assertTrue(c["evaluated"], cid)
        th = {t["name"]: t for t in checks["C05"]["thresholds"]}
        self.assertEqual(th["static_clearance_mm"]["value"], 0.3)
        self.assertIn("screening", th["static_clearance_mm"]["basis"])
        self.assertTrue(checks["C08"]["thresholds"] and checks["C09"]["thresholds"] and checks["C07"]["thresholds"])
        self.assertEqual(rv["profile"]["name"], "screening")
        self.assertTrue(all(t["basis"] for t in rv["profile"]["thresholds"]))

    def test_every_finding_has_confidence_witness_action(self):
        for f in self.rv["findings"]:
            self.assertIn(f["confidence"], ("high", "medium", "low"), f["id"])
            self.assertTrue(f["action"], f["id"])
            # review rc2 W-C: the rerun line is a shell command; parse it, so a path with spaces (quoted) still passes
            import shlex
            argv = shlex.split(f["rerun"])
            k = next((i for i, a in enumerate(argv) if a.endswith("bin/autoscan")), None)
            self.assertTrue(k is not None and k + 1 < len(argv) and argv[k + 1] == "scan", f["rerun"])
            self.assertIn("advisory", f["module_outcome"]["scope"])
            if f["witness"] and f["witness"]["replayable"]:
                self.assertEqual(f["witness"]["replay"],
                                 f"bin/autoscan replay {self.job['result']['path']} --finding {f['id']}")
            if f["priority"] <= 3 and f["check"] not in ("C11",):
                self.assertIsNotNone(f["witness"], f["id"])

    def test_rev_a_shows_the_five_documented_defects(self):
        rv = self.rv
        # D1: bosses 0.6 mm off the PCB holes: P2 hole offset, with the P1 screw interference
        d1 = S.find(rv, check="C08")
        self.assertTrue(d1 and all(f["priority"] == 2 for f in d1))
        self.assertTrue(any(abs(f["measured"][0]["value"] - 0.6) < 1e-6 for f in d1))
        self.assertTrue(S.find(rv, check="C04", priority=1,
                               where=lambda w: {"@1:housing", "@1:screw_2"} <= set(w["solids"])))
        # D2: the receptacle cannot be lifted out of its closed window (P3)
        d2 = S.find(rv, check="C10", where=lambda w: "@1:usb_c" in w["solids"] and "@1:housing" in w["solids"])
        self.assertTrue(d2 and d2[0]["priority"] == 3)
        # D3: cover rib 0.200 mm over C1 (P3)
        d3 = S.find(rv, check="C05", where=lambda w: {"@1:c1", "@1:cover"} <= set(w["solids"]))
        self.assertTrue(d3 and abs(d3[0]["measured"][0]["value"] - 0.2) < 1e-6 and d3[0]["priority"] == 3)
        # D4: overmold against the wall: P1 overlap 34.2 mm^3
        d4 = S.find(rv, check="C04", where=lambda w: {"@1:housing", "@1:plug_boot"} <= set(w["solids"]))
        self.assertTrue(d4 and d4[0]["priority"] == 1 and abs(d4[0]["measured"][0]["value"] - 34.2) < 1e-6)
        # D5: tool access blocked near screw 2's head (P2) with the P1 head clip 0.054 mm^3
        d5 = S.find(rv, check="C09", where=lambda w: "@1:screw_2" in w["solids"])
        self.assertTrue(d5 and d5[0]["priority"] == 2)
        clip = S.find(rv, check="C04", where=lambda w: {"@1:j2", "@1:screw_2"} <= set(w["solids"]))
        self.assertTrue(clip and clip[0]["priority"] == 1 and abs(clip[0]["measured"][0]["value"] - 0.05358) < 1e-4)
        # the plug in the solid receptacle: a modelling choice, P2 nested insertion needing input
        ni = S.find(rv, check="C04", where=lambda w: {"@1:plug_shell", "@1:usb_c"} <= set(w["solids"]))
        self.assertTrue(ni and ni[0]["module_outcome"]["classification"] == "nested_insertion")
        for f in d1 + d2 + d3 + d4 + d5:
            self.assertTrue(f["witness"] and f["witness"]["data"], f["id"])
            self.assertTrue(f["threshold"] and f["threshold"]["profile"] == "screening", f["id"])

    def test_review_route_reads_the_same(self):
        rv = S.api.review("autoscan", self.job["result"]["path"])
        self.assertEqual(rv["provenance"]["origin"], "run")
        self.assertEqual(rv["status"], "complete")
        self.assertEqual(rv["job_id"], self.job["job_id"])
        self.assertEqual(len(rv["findings"]), len(self.rv["findings"]))


class FieldLoggerRevB(unittest.TestCase):
    def test_rev_b_defects_gone_modelling_choice_kept(self):
        job = rev_b()
        self.assertEqual(job["status"], "complete", job["reason"])
        rv = job["review"]
        p123 = [f for f in rv["findings"] if f["priority"] <= 3]
        self.assertEqual(len(p123), 1, [(f["check"], f["title"]) for f in p123])
        self.assertEqual(p123[0]["module_outcome"]["classification"], "nested_insertion")
        self.assertFalse(S.find(rv, check="C08"))
        self.assertFalse(S.find(rv, check="C09", priority=2))
        self.assertFalse(S.find(rv, check="C05", where=lambda w: {"@1:c1", "@1:cover"} <= set(w["solids"])))


class BudgetPartial(unittest.TestCase):
    def test_budget_limited_scan_is_partial_everywhere(self):
        job = S.scan(S.REV_A, budget_s=0.3)
        self.assertEqual(job["exit_code"], 5)
        self.assertEqual(job["status"], "partial", job["reason"])
        rv = job["review"]
        self.assertEqual(rv["status"], "partial")
        self.assertFalse(rv["findings_complete"])
        self.assertFalse(rv["coverage"]["complete"])
        self.assertTrue(rv["coverage"]["unexamined_stages"])
        self.assertTrue(all(s["status"] != "done" for s in rv["coverage"]["unexamined_stages"]))
        self.assertTrue(any("PARTIAL" in n for n in rv["coverage"]["notes"]))
        self.assertIn("budget", rv["coverage"]["stopped_because"])
        self.assertTrue(any(not c["evaluated"] for c in rv["checks"]))
        run_dir = Path(job["run_dir"])
        self.assertEqual(S.load(run_dir / "job.json")["status"], "partial")
        self.assertEqual(S.load(run_dir / "review.json")["status"], "partial")
        self.assertEqual(S.api.get(job["job_id"])["review"]["status"], "partial")
        again = S.api.review("autoscan", job["result"]["path"])
        self.assertEqual(again["status"], "partial")
        for p in rv["proposals"]:
            self.assertFalse(p["confirmable"])
        with self.assertRaises(ModuleError) as cm:
            S.api.autoscan_confirm(job["result"]["path"], project=str(S.WORK / "never.toml"),
                                   ids=[rv["proposals"][0]["id"]] if rv["proposals"] else ["P-0000000000"],
                                   reason="test")
        self.assertIn(cm.exception.code, ("partial_scan", "unknown_ids"))




class _CancelMidScanBase:
    """Cancel an AutoScan run once it is inside a mid-scan stage (FILE is the assembly scanned)."""
    FILE = None

    def test_cancel_mid_scan_is_cancelled_and_incomplete(self):
        as1 = str(self.FILE)
        j = S.api.submit("autoscan", {"files": [as1]})
        log = Path(j["run_dir"]) / "stderr.log"
        t0 = time.time()
        stage = None
        while time.time() - t0 < 120:
            if log.exists():
                for line in log.read_text("utf-8", "replace").splitlines():
                    try:
                        ev = json.loads(line)
                    except ValueError:
                        continue
                    if ev.get("event") == "stage_begin" and ev.get("stage") in ("pairs", "interference", "clearance",
                                                                                 "directions", "sequence"):
                        stage = ev["stage"]
            if stage:
                break
            time.sleep(0.1)
        self.assertIsNotNone(stage, "the scan never reached a mid-scan stage")
        S.api.cancel(j["job_id"])
        job = S.api.wait(j["job_id"], 120)
        # Phase 14 lead: exit 5 (a partial result written on cancel) is PARTIAL everywhere; a kill before any result
        # is CANCELLED with no findings
        self.assertIn(job["status"], ("partial", "cancelled"), job["reason"])
        self.assertEqual(job["status"] == "partial", job["exit_code"] == 5, job["reason"])
        self.assertTrue(job["cancel_requested"])
        self.assertTrue(S.group_members(job["pid"]) == [], "process group still alive")
        rv = job["review"]
        if rv is not None:               # AutoScan wrote its partial result on the cancel file / SIGTERM
            self.assertEqual(job["exit_code"], 5)
            self.assertEqual(rv["status"], "partial")
            self.assertIn("cancelled by the user", job["reason"])
            self.assertFalse(rv["findings_complete"])
            self.assertFalse(rv["coverage"]["complete"])
            self.assertTrue(rv["coverage"]["unexamined_stages"])
            self.assertTrue(any("CANCELLED" in n for n in rv["coverage"]["notes"]))
        else:
            self.assertIsNone(job["result"])


class Confirm(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.job = rev_a()
        cls.scan = cls.job["result"]["path"]
        cls.rv = cls.job["review"]
        cls.req_ids = [p["id"] for p in cls.rv["proposals"] if p["kind"] == "clearance" and p["validated"]]
        cls.out = S.WORK / "confirm"
        shutil.rmtree(cls.out, ignore_errors=True)
        cls.out.mkdir(parents=True)

    def test_refused_without_ids(self):
        for ids in (None, [], [""]):
            with self.assertRaises(ModuleError) as cm:
                S.api.autoscan_confirm(self.scan, project=str(self.out / "a.toml"), ids=ids, reason="because")
            self.assertEqual(cm.exception.code, "ids_required")
        self.assertFalse((self.out / "a.toml").exists())

    def test_refused_without_reason(self):
        for reason in (None, "", "   "):
            with self.assertRaises(ModuleError) as cm:
                S.api.autoscan_confirm(self.scan, project=str(self.out / "b.toml"), ids=self.req_ids, reason=reason)
            self.assertEqual(cm.exception.code, "reason_required")
        self.assertFalse((self.out / "b.toml").exists())

    def test_refused_into_read_only_roots(self):
        targets = [S.FIELD_LOGGER / "autoscan_checks.toml",                  # a shipped example (READ_ONLY_ROOTS)
                   S.MODULES_ROOT / "autoscan" / "checks.toml"]              # the pinned module sources
        ro = self.out / "readonly_dir"
        ro.mkdir(exist_ok=True)
        os.chmod(ro, stat.S_IRUSR | stat.S_IXUSR)
        targets.append(ro / "checks.toml")
        try:
            for t in targets:
                for commit in (False, True):
                    with self.assertRaises(ModuleError) as cm:
                        S.api.autoscan_confirm(self.scan, project=str(t), ids=self.req_ids, reason="r",
                                               commit=commit)
                    self.assertEqual(cm.exception.code, "read_only", str(t))
                self.assertFalse(t.exists())
        finally:
            os.chmod(ro, stat.S_IRWXU)

    def test_your_read_only_folders_are_refused(self):
        # a folder named in <app home>/read_only_folders.txt: refused by the adapter and by the module's own guard, before anything runs
        from workbench.server.modules.autoscan import _module_guard, read_only_reason
        mine = self.out / "my hardware"
        mine.mkdir()
        listed = S.APP_HOME / "read_only_folders.txt"
        listed.write_text(f"# test\n{mine} | the bench project\n")
        try:
            target = str(mine / "sub" / "checks.toml")
            self.assertIn("the bench project", read_only_reason(S.reg().cfg, target))
            self.assertIn("the bench project", _module_guard(S.reg().cfg, target, "project"))
            with self.assertRaises(ModuleError) as cm:
                S.api.autoscan_confirm(self.scan, project=target, ids=self.req_ids, reason="r", commit=True)
            self.assertEqual(cm.exception.code, "read_only")
            self.assertEqual(os.listdir(mine), [])
        finally:
            listed.unlink()

    def test_refused_for_foreign_scan(self):
        copy = self.out / "copied_scan.json"
        shutil.copy2(self.scan, copy)                                         # imported: no run record
        with self.assertRaises(ModuleError) as cm:
            S.api.autoscan_confirm(str(copy), project=str(self.out / "c.toml"), ids=self.req_ids, reason="r")
        self.assertEqual(cm.exception.code, "foreign_scan")
        self.assertIn("imported", str(cm.exception))
        self.assertFalse((self.out / "c.toml").exists())

    def test_valid_confirm_draft_then_commit(self):
        self.assertTrue(self.req_ids, "rev A offers a validated clearance proposal")
        target = self.out / "checks.toml"
        before = sorted(os.listdir(self.out))
        d = S.api.autoscan_confirm(self.scan, project=str(target), ids=self.req_ids, reason="cover rib to C1 must "
                                   "keep 0.5 mm", edits={f"{self.req_ids[0]}.min_clearance_mm": 0.5}, commit=False)
        self.assertFalse(d["committed"])
        self.assertEqual(d["written"], [])
        self.assertFalse(target.exists())
        self.assertEqual(sorted(os.listdir(self.out)), before)               # nothing written anywhere here
        draft = d["draft"]["project"]["text"]
        self.assertIn("[[requirement]]", draft)
        self.assertIn("min_clearance_mm = 0.5", draft)
        self.assertIn("# generated by motioncheck-autoscan confirm", draft)
        self.assertEqual(d["validation"]["project"], {"validated": True, "by": "motioncheck.project.load_project",
                                                      "error": None})
        self.assertIn("+[[requirement]]", d["diff"]["project"])
        # Phase 14 lead: a commit must name the reviewed draft; without it, or with another draft, nothing is written
        for bad in (None, "0" * 64):
            with self.assertRaises(ModuleError) as cm:
                S.api.autoscan_confirm(self.scan, project=str(target), ids=self.req_ids, reason="cover rib to C1 must "
                                       "keep 0.5 mm", edits={f"{self.req_ids[0]}.min_clearance_mm": 0.5}, commit=True,
                                       expect_draft_sha256=bad)
            self.assertIn(cm.exception.code, ("draft_required", "draft_changed"))
            self.assertFalse(target.exists())
        c = S.api.autoscan_confirm(self.scan, project=str(target), ids=self.req_ids, reason="cover rib to C1 must "
                                   "keep 0.5 mm", edits={f"{self.req_ids[0]}.min_clearance_mm": 0.5}, commit=True,
                                   expect_draft_sha256=d["draft_sha256"])
        self.assertTrue(c["written_matches_reviewed_draft"])
        self.assertTrue(c["committed"])
        self.assertTrue(target.exists())
        self.assertEqual(c["validation"]["project"]["validated"], True)
        text = target.read_text()
        self.assertIn("min_clearance_mm = 0.5", text)
        self.assertEqual(text.count("[[requirement]]"), draft.count("[[requirement]]"))
        self.assertTrue(Path(str(target) + ".autoscan.json").exists())        # the module's audit record

    def test_unknown_id_refused(self):
        with self.assertRaises(ModuleError) as cm:
            S.api.autoscan_confirm(self.scan, project=str(self.out / "d.toml"), ids=["P-ffffffffff"], reason="r")
        self.assertEqual(cm.exception.code, "unknown_ids")


class PinEngagement(unittest.TestCase):
    def test_pin_in_bore_gets_its_axis_and_is_not_trapped(self):
        job = S.scan(S.PIN_STEP, key="pin")
        self.assertEqual(job["status"], "complete", job["reason"])
        rv = job["review"]
        # the bore axis: local +Z turned 37 degrees about (1, 1, 0)/sqrt(2) (Rodrigues; computed here independently)
        t = math.radians(37)
        axis = (math.sin(t) / math.sqrt(2), -math.sin(t) / math.sqrt(2), math.cos(t))
        units = {u["unit"]: u for u in rv["motion"]["units"]}
        pin = units["@1:pin"]
        along = [d for d in pin["directions"]
                 if abs(sum(a * b for a, b in zip(d["vector"], axis))) > 0.9999]
        self.assertEqual(len(along), 2, [d["label"] for d in pin["directions"]])
        self.assertTrue(all(any("cylinder fit" in r for r in d["reasons"]) for d in along))
        self.assertTrue(any(d["assembled_state"] == "free" for d in along))
        self.assertFalse(S.find(rv, check="C11", where=lambda w: "@1:pin" in w["solids"]))
        self.assertNotIn("@1:pin", [str(x) for x in rv["motion"]["not_removed"] or []])
        self.assertFalse(S.find(rv, check="C10", where=lambda w: "@1:pin" in w["solids"]))


class IntentionalVariants(unittest.TestCase):
    def test_acknowledged_variant_stays_visible_at_p4_labelled(self):
        job = S.scan(S.VARIANTS_STEP, key="variants")
        self.assertEqual(job["status"], "complete", job["reason"])
        rv = job["review"]
        c13 = S.find(rv, check="C13", where=lambda w: {"@1:bracket_std", "@1:bracket_hd"} <= set(w["solids"]))
        self.assertEqual(len(c13), 1)
        f = c13[0]
        self.assertEqual(f["module_outcome"]["classification"], "near_identical_parts")
        self.assertEqual(f["priority"], 3)
        props = [p for p in rv["proposals"] if p["kind"] == "intent" and f["id"] in p["from_findings"]]
        self.assertEqual(len(props), 1)
        intent = S.WORK / "variants" / "autoscan.intent.toml"
        shutil.rmtree(intent.parent, ignore_errors=True)
        intent.parent.mkdir(parents=True)
        d = S.api.autoscan_confirm(job["result"]["path"], intent=str(intent), ids=[props[0]["id"]],
                                   reason="heavy-duty variant is deliberate", by="backend-lane-test")
        self.assertFalse(intent.exists())
        self.assertIn("[[acknowledge]]", d["draft"]["intent"]["text"])
        S.api.autoscan_confirm(job["result"]["path"], intent=str(intent), ids=[props[0]["id"]],
                               reason="heavy-duty variant is deliberate", by="backend-lane-test", commit=True,
                               expect_draft_sha256=d["draft_sha256"])
        self.assertTrue(intent.exists())
        again = S.scan(S.VARIANTS_STEP, intent=str(intent))
        self.assertEqual(again["status"], "complete", again["reason"])
        rv2 = again["review"]
        g = [x for x in rv2["findings"] if x["id"] == f["id"]]
        self.assertEqual(len(g), 1, "an acknowledged finding stays listed")
        g = g[0]
        self.assertEqual(g["priority"], 4)
        self.assertEqual(g["priority_before_acknowledgment"], 3)
        self.assertIn("acknowledged as intended", g["acknowledged_label"])
        self.assertIn("heavy-duty variant is deliberate", g["acknowledged_label"])
        self.assertFalse(g["needs_user_input"])
        self.assertEqual(rv2["intent"]["applied_to"], [f["id"]])
        self.assertTrue(any(i["role"] == "intent" for i in again["inputs"]))


if __name__ == "__main__":
    unittest.main()


class CancelMidScanShipped(_CancelMidScanBase, unittest.TestCase):
    """Phase 15 : cancellation on a shipped synthetic assembly."""
    FILE = S.REPO / "examples" / "phase13" / "field_logger" / "field_logger_revB.step"
