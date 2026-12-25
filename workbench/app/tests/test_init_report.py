"""`motioncheck init`: a guided setup never drafts a rule that passes a blocked or a short insertion. Temp dirs only.
    bin/py -m unittest discover -s tests"""
import io
import json
import os
import re
import shutil
import tempfile
import tomllib
import unittest
from contextlib import redirect_stderr, redirect_stdout

from motioncheck import cli

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = cli.main(list(argv))
        except SystemExit as e:          # argparse-style refusals exit 2
            code = e.code
    return code, out.getvalue() + err.getvalue()


def _box(name, x0, y0, z0, x1, y1, z1):
    import build123d as bd
    b = bd.Box(x1 - x0, y1 - y0, z1 - z0, align=(bd.Align.MIN,) * 3).moved(bd.Location((x0, y0, z0)))
    b.label = name
    return b


def _export(path, kids, label):
    import build123d as bd
    c = bd.Compound(children=kids)
    c.label = label
    assert bd.export_step(c, path)


class InitNeverDraftsAnUnsafeRule(unittest.TestCase):
    """Lane 3 stage 2b found init could draft a rule that PASSes a blocked or short insertion:
    a nearer unnamed part taken as the stop, and a seated back-off that skipped a lip beside the
    path. These use their own geometry (a 12 x 20 x 8 boot, an 8 x 7 x 3 receptacle)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mc-init-safe-")
        self.cwd = os.getcwd()
        os.chdir(self.tmp)
        panel = _box("p", -15, -3, -4.9, 15, 0, 8) - _box("o", -6.5, -3.5, -4.5, 6.5, 0.5, 4.5)  # port opening
        panel.label = "panel"
        self.panel = panel
        self.receptacle = _box("receptacle", -4, 5, -1.5, 4, 12, 1.5)

    def tearDown(self):
        os.chdir(self.cwd)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_light_pipe_in_front_is_not_taken_as_the_stop(self):
        _export("enc.step", [self.panel, self.receptacle, _box("light_pipe", -2, 2, -1, 2, 3, 1)], "enc")
        _export("boot.step", [_box("usb_boot", -6, -40, -4, 6, -20, 4)], "boot")        # parked
        code, text = run("init", "enc.step", "boot.step", "--floor", "0.25", "--out", "r.toml")
        self.assertEqual(code, 0, text)
        with open("r.toml", "rb") as fh:
            rule = tomllib.load(fh)
        self.assertEqual(rule["allowed_contact"][0]["parts"], ["receptacle"])
        self.assertAlmostEqual(rule["motion"]["travel"], 25.0)
        code, out = run("check", "r.toml", "--quiet", "--out", "r.json")
        self.assertEqual(code, 1)                                                         # blocked by the pipe
        self.assertIn("FAIL: usb_boot / light_pipe", out)

    def test_no_identifiable_receptacle_means_no_guess(self):
        _export("enc.step", [self.panel, _box("block", -4, 5, -1.5, 4, 12, 1.5)], "enc")  # unnamed seat
        _export("boot.step", [_box("usb_boot", -6, -40, -4, 6, -20, 4)], "boot")
        code, text = run("init", "enc.step", "boot.step", "--floor", "0.25", "--out", "r.toml")
        self.assertEqual(code, 2)
        self.assertIn("--stop", text)
        self.assertFalse(os.path.exists("r.toml"))

    def test_seated_backoff_clears_a_lip_beside_the_path(self):
        lip = _box("outer_lip", 6.1, -30, -4, 10, -28, 4)                                   # 0.1 mm beside the boot
        _export("enc.step", [self.panel, self.receptacle, lip], "enc")
        _export("boot.step", [_box("usb_boot", -6, -15, -4, 6, 5, 4)], "boot")            # seated
        code, text = run("init", "enc.step", "boot.step", "--floor", "0.25", "--out", "r.toml")
        self.assertEqual(code, 0, text)
        with open("r.toml", "rb") as fh:
            rule = tomllib.load(fh)
        self.assertGreaterEqual(rule["motion"]["travel"], 35.0)                            # lead 5 -> lip at -30
        code, out = run("check", "r.toml", "--quiet", "--out", "r.json")
        self.assertEqual(code, 1)
        self.assertIn("FAIL: usb_boot / outer_lip", out)
        self.assertIn("stroke checked:", out)

    def test_near_seated_boot_ends_on_contact_and_hint_never_shortens(self):
        """Lane 3 2c (F7c): a boot drawn 0.05 mm short of its seat. init must end the stroke on
        contact, and the stop_not_reached hint must lengthen the stroke, never shorten it."""
        lip = _box("outer_lip", 6.1, -30, -4, 10, -28, 4)
        _export("enc.step", [self.panel, self.receptacle, lip], "enc")
        _export("boot.step", [_box("usb_boot", -6, -15.05, -4, 6, 4.95, 4)], "boot")   # 0.05 mm short
        code, text = run("init", "enc.step", "boot.step", "--floor", "0.25", "--out", "r.toml")
        self.assertEqual(code, 0, text)
        with open("r.toml", "rb") as fh:
            rule = tomllib.load(fh)
        self.assertAlmostEqual(rule["motion"]["start"] + rule["motion"]["travel"], 0.05, places=6)
        code, out = run("check", "r.toml", "--quiet", "--out", "r.json")
        self.assertEqual(code, 1)                                                  # the lip, as for a true seat
        self.assertIn("FAIL: usb_boot / outer_lip", out)
        with open("r.toml") as fh:
            txt = fh.read()
        txt = re.sub(r"(?m)^travel = .*$", f"travel = {-rule['motion']['start']}", txt)   # ends at the drawn pose
        txt = txt.replace('"outer_lip"', '"x"')
        with open("h.toml", "w") as fh:
            fh.write(txt)
        _export("enc_clean.step", [self.panel, self.receptacle], "enc")
        with open("h.toml", "w") as fh:
            fh.write(txt.replace('"enc.step"', '"enc_clean.step"'))
        code, out = run("check", "h.toml", "--quiet", "--out", "h.json")
        self.assertEqual(code, 3)
        with open("h.json") as fh:
            hint = [x for x in json.load(fh)["reasons"] if x["code"] == "stop_not_reached"][0]["next_step"]
        self.assertIn("lengthen the stroke", hint)
        self.assertNotRegex(hint, r"travel = 0\.05\b")


if __name__ == "__main__":
    unittest.main()
