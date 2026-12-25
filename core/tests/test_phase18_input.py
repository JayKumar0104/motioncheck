"""Phase 18: an input that the vendored checker refuses is refused input (exit 2), with a message about the user's files. Its own way out is
an exit of the process with status 1, which here means FAIL, a violation demonstrated.

Run with the qualified interpreter (development mode, as tests/test_core.py)."""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("MCCORE_TEST_ROOT") or HERE.parent)
sys.path.insert(0, str(ROOT))
if not (ROOT / "MANIFEST.json").exists():
    os.environ.setdefault("MCCORE_CHECKER_ROOT", str(ROOT / "vendor"))


def scene(folder):
    """car and stop in one STEP file, arm in another; car and arm are one rigid group."""
    import build123d as b

    def box(name, x, y=0.0):
        s = b.Solid(b.Box(1, 1, 1, align=(b.Align.MIN,) * 3).moved(b.Location((x, y, 0))).wrapped)
        s.label = name
        return s
    text = 'schema = "motioncheck.core/1"\n[project]\nname = "two files"\nunits = "mm"\n'
    for role, solids in (("a", [box("car", 0), box("stop", -3)]), ("b", [box("arm", 0, 5)])):
        b.export_step(b.Compound(label=role.upper(), children=solids), folder / f"{role}.step")
        text += f'[inputs.{role}]\nfile = "{role}.step"\nsha256 = "{hashlib.sha256((folder / f"{role}.step").read_bytes()).hexdigest()}"\n'
    for part, role in (("car", "a"), ("stop", "a"), ("arm", "b")):
        text += f'[parts.{part}]\ninput = "{role}"\nselect = "{part}"\nconfirmed_by = "drawing"\n'
    text += ('[groups.sled]\nmembers = ["car", "arm"]\nconfirmed_by = "drawing"\n[[move]]\nid = "m"\nmoving = "sled"\ndirection = [-1, 0, 0]\n'
             'from_mm = 0\nto_mm = 1\nmin_clearance_mm = 0.2\nband_mm = 0.005\nobstacles = ["stop"]\nbasis = "b"\n')
    (folder / "p.toml").write_text(text)
    return folder / "p.toml"


class RefusedByTheChecker(unittest.TestCase):
    def test_a_group_over_two_files_is_refused_input(self):
        with tempfile.TemporaryDirectory() as td:
            p = scene(Path(td).resolve())
            r = subprocess.run([str(ROOT / "bin" / "mccore"), "check", str(p), "--quiet", "--json", td + "/r.json"], capture_output=True, text=True,
                               env={**os.environ, "MCCORE_PYTHON": sys.executable})
            self.assertEqual(r.returncode, 2, r.stderr)
            self.assertIn("checker_setup", r.stderr)
            self.assertIn("sled", r.stderr)
            self.assertNotIn("mccore-", r.stderr)               # not a word about the private copies
            self.assertFalse(Path(td, "r.json").exists())

    def test_what_is_no_python_3_13_is_refused_in_words(self):
        """Exit 5, and which one is needed: an older Python would end with a usage error of its own, another program with anything."""
        for program in ("/bin/echo", "/usr/bin/true"):
            r = subprocess.run([str(ROOT / "bin" / "mccore"), "version"], capture_output=True, text=True, env={**os.environ, "MCCORE_PYTHON": program})
            self.assertEqual((r.returncode, r.stdout), (5, ""))
            self.assertIn("CPython 3.13", r.stderr)

    def test_no_exit_from_below_is_a_verdict(self):
        from mccore import cli
        for status in (0, 1, "text", None):
            with patch.object(cli, "cmd_check", side_effect=SystemExit(status)), patch("sys.stderr"):
                self.assertEqual(cli.main(["check", "x.toml"]), 4)


if __name__ == "__main__":
    unittest.main()
