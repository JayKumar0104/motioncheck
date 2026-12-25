"""Interchange documents and the command line's exit codes."""
import json
import os
import subprocess
import tempfile
import unittest

from mcecad.interop import interchange

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
NODE = os.path.join(ROOT, "examples", "original_node")
MCECAD = os.path.join(ROOT, "bin", "mcecad")


class Interchange(unittest.TestCase):
    def test_export_validate_roles(self):
        doc = interchange.export(os.path.join(NODE, "node.kicad_pcb"))
        self.assertEqual(interchange.validate(doc), [])
        roles = {c["ref"]: c["mechanical_role"] for c in doc["components"]}
        self.assertEqual(roles["J1"], "external_connector")
        self.assertEqual(roles["H1"], "mounting")
        self.assertEqual(roles["SW1"], "user_control")
        self.assertEqual(doc["frame"]["name"], "kicad_board_v1")

    def test_validate_rejects(self):
        doc = interchange.export(os.path.join(NODE, "node.kicad_pcb"))
        doc["requirements"] = [{"kind": "external_access"}]
        errs = interchange.validate(doc)
        self.assertTrue(any("ref" in e for e in errs) and any("source" in e for e in errs))

    def test_same_design_and_project_draft(self):
        doc = interchange.export(os.path.join(NODE, "node.kicad_pcb"))
        other = {"files": [{"role": "board", "sha256": doc["design"]["files"][0]["sha256"]}]}
        self.assertTrue(interchange.same_design(doc, other)["same_board_file"])
        doc["requirements"] = [{"kind": "external_access", "ref": "J1", "axis": "-x", "source": "test"},
                               {"kind": "not_populated", "ref": "R4", "source": "test"}]
        txt = interchange.to_project(doc, "node.kicad_pcb", "enclosure.step")
        self.assertIn('ref = "J1"', txt)
        self.assertIn("[components.R4]", txt)


class Findings(unittest.TestCase):
    def test_findings_keyed_to_kicad(self):
        res = {"project": {"design_revision": "A", "file": "p.toml"}, "verdict": "INCONCLUSIVE", "status": "ok",
               "board": {"identity": {"title": "t", "revision": "A", "kicad_series": "10", "mechanical_fingerprint": "f"}},
               "inputs": [{"role": "board", "path": "b.kicad_pcb", "sha256": "0" * 64, "bytes": 1}],
               "checks": [{"check": "components", "findings": [
                   {"id": "components/J1", "check": "components", "verdict": "INCONCLUSIVE", "title": "J1: no geometry",
                    "subjects": {"components": ["J1"]}, "reasons": [{"code": "missing_model", "message": "m"}],
                    "information": {"missing": ["J1: 3D geometry"]}, "location": {"board_xy_frame": [3.1, -23.0, 1.6]},
                    "evidence": {"class": "missing"}, "margin_mm": None}]}]}
        doc = interchange.findings_from_result(res)
        self.assertEqual(interchange.validate(doc), [])
        f = doc["findings"][0]
        self.assertEqual(f["refs"], ["J1"])
        self.assertEqual(f["kicad_xy"], [3.1, 23.0])          # back to KiCad's y-down coordinates
        self.assertEqual(f["missing"], ["J1: 3D geometry"])


class CommandLine(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([MCECAD, *args], capture_output=True, text=True, timeout=600)

    def test_inspect(self):
        r = self.run_cli("inspect", os.path.join(NODE, "node.kicad_pcb"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("MISSING BZ1", r.stdout)

    def test_bad_project_is_setup_error(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "bad.toml")
            with open(p, "w") as fh:
                fh.write('[inputs]\nboard = "x"\nenclosure = "y"\n[checkz]\n')
            r = self.run_cli("check", p, "--out", os.path.join(d, "r.json"))
            self.assertEqual(r.returncode, 3)
            res = json.load(open(os.path.join(d, "r.json")))
            self.assertEqual(res["status"], "setup_error")
            self.assertNotEqual(res["verdict"], "PASS")

    def test_negative_requirement_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "neg.toml")
            src = open(os.path.join(NODE, "node.toml")).read().replace('board = "node.kicad_pcb"',
                                                                       f'board = "{NODE}/node.kicad_pcb"')
            src = src.replace('enclosure = "enclosure.step"', f'enclosure = "{NODE}/enclosure.step"')
            src = src.replace("[checks.perimeter]\nmin_mm = 0.2", "[checks.perimeter]\nmin_mm = -0.2")
            with open(p, "w") as fh:
                fh.write(src)
            r = self.run_cli("check", p, "--out", os.path.join(d, "r.json"))
            self.assertEqual(r.returncode, 3)

    def test_compat(self):
        r = self.run_cli("compat", "--markdown")
        self.assertEqual(r.returncode, 0)
        self.assertIn("| 10 |", r.stdout)


if __name__ == "__main__":
    unittest.main()
