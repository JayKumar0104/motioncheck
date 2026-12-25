"""Phase 19: an exported report that somebody who does not know the program can read (cold user, problems 1, 2 and 7).

The scene: a tray with a capacitor and a module is pulled 90 mm out along +X, below a bar. Expected, before any run:
the capacitor's top is at Z 15.7 and the bar's underside at 16.0: a gap of 0.300. The capacitor (X -30 .. -20) is below the bar (X 41 .. 44) from
s = 41 + 20 = 61 to 44 + 30 = 74. The gap is below the required 0.5 as long as the way sideways is below sqrt(0.5^2 - 0.3^2) = 0.4: from 60.60 to
74.40. The checker calls it too near below 0.5 - 0.005: from 61 - sqrt(0.495^2 - 0.3^2) = 60.606 to 74.394. In the second revision the
capacitor is 0.8 lower: 1.100 to the bar, and the smallest gap is the tray's, 1.000 above the housing all the way."""
import html
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from decimal import ROUND_FLOOR, Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from workbench.server import evidence, plainpage, report  # noqa: E402

TOO_MUCH = re.compile(r"[0-9a-f]{16}|\$\.|\[\d+\]|sha-?256|json|owned|digest|certified|custody", re.I)       # what the plain page leaves to the record

NOW = re.compile(r"\b(?:now|currently|at present|up to date)\b(?!\.step)", re.I)        # a saved page cannot know what is so later

# words of the program and its checker: a reader finds them in the complete record alone (second cold user)
INSIDE = re.compile(r"BRepExtrema|closest\.py|\bbands?\b|\binput a\b|\bat s =|\bkernel\b|\bstale\b|\bforeign\b|\blimiting\b|\brun record\b|_mm\b", re.I)


def lines(page):
    """(the plain page, the record) of an exported report, as lines of text."""
    def text(x):
        x = re.sub(r"</(h1|h2|p|tr|li|div)>|<br>|<div", lambda m: "\n" + ("<div" if m[0] == "<div" else ""), re.sub(r"</th>", " | ", x))
        return [" ".join(html.unescape(y).split()) for y in re.sub(r"<[^>]*>", "", x).split("\n") if y.strip()]
    body = re.sub(r"(?s)<style.*?</style>", "", page)
    first, record = body.split("<h2>Complete record</h2>")
    return text(first[first.index("<main>"):]), text(record)


def row(some, name):
    return next((x.split(" | ", 1)[1] for x in some if x.startswith(name + " | ")), None)


def C_sha(path):
    import hashlib
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Recorded(unittest.TestCase):
    """From recorded results, without a run: none of them is current here, so all is said as recorded."""

    def page(self, name, historical=True, now="now.step"):
        d = Path(tempfile.mkdtemp(prefix="mc-plain-")).resolve()
        self.addCleanup(shutil.rmtree, d, True)
        (d / "p.toml").write_text(f'[project]\nname = "X"\nunits = "mm"\n[inputs]\na = "{now}"\n')
        (d / now).write_text("x")
        r = json.loads((HERE.parent / name).read_text())
        r["project"].update(file=str(d / "p.toml"), name="X")                                 # a result of this project (one of another project: test_phase19_review.py)
        (d / "r.json").write_text(json.dumps(r))
        page = Path(report.build(str(d / "p.toml"), [str(d / "r.json")], dfma_results=[], out=str(d / "o.html"), historical=historical)["path"]).read_text()
        return (page, *lines(page))

    def test_a_failure(self):
        page, some, _record = self.page("examples/designer/revA.json")
        title = "designer_revA.step, with the requirements of project X"
        self.assertEqual(some[0], title)
        self.assertIn(f"<title>{title}</title>", page)
        self.assertTrue(some[1].startswith("As recorded, not current."), some[1])
        self.assertIn("Checked: designer_revA.step. The project then held: now.step.", some[2])
        self.assertEqual(some[3], "FAIL as recorded. 1 check was made. It failed.")
        self.assertEqual(some[4], "lower_module: FAIL as recorded")
        # expected.json: from s = -27 the module goes 27 mm down; 0.8 mm are missing; below 0.3 from s = -25.3 to -12.7, that is 1.7 to 14.3 mm after the start
        for name, want in (("What moves", "module"), ("How", "27.000 mm in a straight line along -Z, ending at the drawn position"), ("Against", "cable_clip and housing"),
                           ("Required", "0.300 mm"), ("Missing", "0.800 mm (the overlap and the required gap together)"),
                           ("Where", "module / cable_clip: less than required from about 1.70 to 14.30 mm after the start of the motion"),
                           ("What would help", "module / cable_clip: The face of cable_clip has to give way by at least 0.837 mm toward +Y for a PASS: 0.500 mm into the path, 0.300 mm "
                                               "required, 0.037 mm so that it can be proven between the measured positions. This is enough if the face is "
                                               "flat and at right angles to Y, and no other face of cable_clip is too close to module as well. Or module is made smaller there by the same 0.837 mm."),
                           ("Tolerances", "none: the dimensions of the drawing alone were checked")):
            self.assertEqual(row(some, name), want, name)
        self.assertTrue(row(some, "Reason given").startswith("“declared test values: start 27 mm"))
        self.assertTrue(row(some, "Smallest measured gap").startswith("none: module and cable_clip overlap by 0.500 mm, 4.000 mm after the start of the motion, "))       # (where that depth was measured)
        _page, some, _record = self.page("examples/designer/revB.json")                      # passed, and not current: no number for between, but the sentence
        self.assertTrue(row(some, "Smallest measured gap").startswith("0.500 mm between module and cable_clip, "))
        self.assertIn("Between the measured positions the gap can be smaller. How small it can be is said only for a current result.", " ".join(some))
        _page, some, _record = self.page("examples/designer/revA.json")
        self.assertTrue(row(some, "What this covers").endswith("differences in manufacture, room for a hand or a handle, force, deformation."))   # no tool here
        self.assertIn(plainpage.UNTRIED, some)
        self.assertIn("less room than required", row(some, "What this covers"))
        self.assertEqual(some[-1], plainpage.FOOT)
        self.assertRegex(some[-2], r"^Written 20\d\d-\d\d-\d\d \d\d:\d\d \(UTC[+-]\d{4}\)\. It speaks of the files as they were then")
        self.assertEqual([x for x in some if TOO_MUCH.search(x)], [])

    def test_every_kind_of_check(self):
        for name in ("examples/enclosure/enclosure/enclosure_repaired.json", "examples/enclosure/enclosure/enclosure_short_swing.json", "examples/quickstart/result.json",
                     "tests/fixtures/results/field_logger.json", "tests/fixtures/results/usb_board.json", "tests/fixtures/results/jam.json",
                     "tests/fixtures/results/tilted.json", "tests/fixtures/results/l_shape.json"):
            page, some, _record = self.page(name)
            self.assertEqual([x for x in some if TOO_MUCH.search(x) and not x.startswith(("Reason given", "Why not decided"))], [], name)
            self.assertNotRegex(re.sub("(?i)so that it can be proven|(?:is|are) not proven", "", page), "(?i)proven", name)      # not current: nothing is called proven
            if "not_proven" in json.loads((HERE.parent / name).read_text()):
                self.assertIn("INCONCLUSIVE", page, name)
            self.assertEqual([x for x in some if NOW.search(x) and not x.startswith("Reason given")], [], name)
            self.assertEqual([x for x in some if re.search(r"\bNone\b(?! of these)|\bnan\b", x)], [], name)
            self.assertEqual([x for x in some if INSIDE.search(x) and not x.startswith("Reason given")], [], name)
            checks = sum(1 for x in some if x.startswith("What this covers | "))
            doc = json.loads((HERE.parent / name).read_text())
            self.assertEqual(checks, len(doc["requirements"]) + sum(len(p["operations"]) for p in doc.get("procedures") or []), name)
        _page, some, _record = self.page("tests/fixtures/results/field_logger.json")
        self.assertIn("FAIL as recorded. 6 checks were made. All failed.", some)
        self.assertIn("What moves | pcb, usb_c, c1 and j2 (group pcb_assy)", some)
        self.assertIn("Missing | more than 0.300 mm: the required gap, and the depth of the overlap, which the check does not give", some)      # the plug: not 0.300
        _page, some, _record = self.page("examples/enclosure/enclosure/enclosure_repaired.json")
        covers = [x for x in some if x.startswith("What this covers")]
        self.assertEqual([("tip engagement" in x, "thread engagement" in x) for x in covers], [(False, False), (True, True)])                     # the door, the driver
        self.assertEqual(row(some, "How"), "turned from 0.0 to 105.0 degrees about the axis through X 125.00, Y -2.00, Z 0.00 mm along +Z; 0 degrees is the drawn position")
        _page, some, _record = self.page("examples/enclosure/enclosure/enclosure_short_swing.json")
        self.assertTrue(any(x.endswith("Not all could be decided.") for x in some), some[:6])
        self.assertTrue(row(some, "What this covers"))

    def test_without_the_word_historical_no_verdict(self):
        """The rule of audit A05 stays: a result that is not current is printed on request alone. Its file and the reason are said all the same."""
        page, some, record = self.page("examples/designer/revB.json", historical=False)
        self.assertEqual(some[0], "designer_revB.step, with the requirements of project X")
        self.assertIn("Its answer is not printed here.", some)
        self.assertNotIn("PASS", " ".join(some))
        self.assertIn("NOT THE CURRENT VERIFICATION", " ".join(record))

    def test_the_smallest_gap_and_its_place(self):
        """The module of the designer example passes the clip at 0.500 mm from the moment its lower side is at the clip's upper one (2 mm after the start) until its upper side has
        left the lower one (14 mm): that is no single place. And three numbers in one line, without a proven one: this result is not current."""
        _page, some, _record = self.page("examples/designer/revB.json")
        self.assertEqual(row(some, "Smallest measured gap"), "0.500 mm between module and cable_clip, the same at every measured position from 2.000 to 14.000 mm after the start of the motion, for example at X -3.00, "
                                                             "Y 4.50, Z 28.00 mm")
        self.assertIn("Measured: 0.500 mm at the closest position tried. Required: 0.300 mm. Between the measured positions the gap can be smaller. How small it can be is said only for "
                      "a current result.", some)

        def f(value, *rows):
            return plainpage._same_gap({"between": ["a", "b"], "value": value}, {"tracks": {"sampled": [{"pair": ["b", "a"], "value": v, "distance_mm": d} for v, d in rows]}})
        self.assertEqual(f(1.0, (0, 1.0), (1, 1.0), (2, 1.0), (3, 2.0)), (0, 2, True))
        self.assertEqual(f(1.0, (0, 1.0), (1, 3.0), (2, 1.0)), (0, 2, False))                  # there twice, and wider between
        self.assertIsNone(f(1.0, (0, 2.0)))

    def test_the_names_of_the_checks(self):
        """The user's own names stay. Two that the form has named by itself ("removal", "removal_2") are told apart by what moves."""
        def of(**checks):
            some = {k: {"main": {"motion_id": k, "parts": []}} for k in checks}
            return list(plainpage.names_of(some, {k: {"moving": v} for k, v in checks.items()}, str).values())
        self.assertEqual(of(**{"p/removal": ["tray", "C12"], "p/removal_2": ["module"]}), ["removal: tray and C12", "removal: module"])
        self.assertEqual(of(**{"p/removal": ["tray"], "p/insertion": ["tray"]}), ["removal", "insertion"])                      # different already
        self.assertEqual(of(**{"p/pull_out": ["tray"], "q/pull_out": ["lid"], "p/other": ["x"]}), ["p/pull_out", "q/pull_out", "other"])
        self.assertEqual(of(**{"p/removal": ["tray"], "p/removal_2": ["tray"]}), ["removal: tray (removal)", "removal: tray (removal_2)"])

    def test_a_time_of_a_run(self):
        import datetime
        at = "2026-12-24T14:53:55.224014+00:00"
        here = datetime.datetime.fromisoformat(at).astimezone()
        self.assertEqual(plainpage.when(at, zone=False), here.strftime("%Y-%m-%d %H:%M"))
        self.assertRegex(plainpage.when(at), r"^2026-12-2\d \d\d:\d\d \(UTC[+-]\d{4}\)$")
        for bad in (None, "", "yesterday", 1798124035.0, "2026-12-24T14:53:55", []):                      # without its zone a time says nothing
            self.assertIsNone(plainpage.when(bad), bad)

    def test_a_name_belongs_to_one_export(self):
        """The first free number, however many reports one minute has, and never the same for two exports that have not written yet. It is chosen from what lay there when the
        export began: nothing looks at the disk between the snapshot and the publication (test_phase17_custody, OneRead)."""
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            stem = os.path.join(tmp, "a FAIL 2026-12-24 0655")
            self.addCleanup(report._NAMES.clear)
            first, second = report._free_name(stem, set()), report._free_name(stem, set())
            self.assertEqual((first, second), (stem + ".html", stem + " (2).html"))
            self.assertEqual(report._names_in(os.path.join(tmp, "not there")), set())
            for n in range(3, 121):
                Path(f"{stem} ({n}).html").touch()
            os.symlink("nowhere", f"{stem} (121).html")                      # a link that leads nowhere is a name that is taken
            Path(f"{stem} (122).html.claim.json").touch()                    # a record without its page as well
            there = report._names_in(tmp)
            with mock.patch("os.lstat", side_effect=AssertionError("looked at the disk")), mock.patch("os.stat", side_effect=AssertionError("looked at the disk")):
                self.assertEqual(report._free_name(stem, there), f"{stem} (123).html")

    def test_the_name_of_the_file(self):
        import datetime
        at = datetime.datetime(2026, 12, 24, 6, 55)

        def of(*files, verdict="FAIL", printed=True):
            return report._file_name({"inputs": [{"file": f"/x/{f}"} for f in files], "verdict": {"overall": verdict}}, printed, at)
        self.assertEqual(of("GW-77_assy_2026-11.step"), "GW-77_assy_2026-11 FAIL 2026-12-24 0655")
        self.assertEqual(of("a.step", "b.stp", verdict="PASS"), "a and b PASS 2026-12-24 0655")
        self.assertEqual(of("a.step", verdict="INCONCLUSIVE"), "a not decided 2026-12-24 0655")
        self.assertEqual(of("a.step", printed=False), "a no verdict 2026-12-24 0655")
        self.assertEqual(report._file_name(None, False, at), "MotionCheck no result 2026-12-24 0655")
        self.assertEqual(of('.. a:b*c?.step'), "a_b_c_ FAIL 2026-12-24 0655")
        self.assertLessEqual(len(of("\u00e4" * 200 + ".step").encode()), 160)
        d = Path(tempfile.mkdtemp(prefix="mc-plain-")).resolve()
        self.addCleanup(shutil.rmtree, d, True)
        (d / "p.toml").write_text('[project]\nname = "X"\nunits = "mm"\n[inputs]\na = "a.step"\n')
        shutil.copyfile(HERE.parent / "examples/designer/revA.json", d / "r.json")
        made = [Path(report.build(str(d / "p.toml"), [str(d / "r.json")], dfma_results=[], historical=True)["path"]).name for _ in range(3)]          # twice in a minute: nothing is written over
        self.assertEqual(len(set(made)), 3, made)
        self.assertTrue(all(re.fullmatch(r"designer_revA FAIL 20\d\d-\d\d-\d\d \d{4}( \(\d\))?\.html", n) for n in made), made)

    def test_no_folder_of_this_computer(self):
        """A report is made to be mailed. Whatever holds a path (the files, the baseline, a message, a reason that somebody typed), the page names the file alone; also in its
        hidden parts. The signed record beside it, which stays here, keeps the full claim."""
        home = Path(tempfile.mkdtemp(prefix="mc-home-")).resolve() / "Users" / "erika.musterfrau"
        self.addCleanup(shutil.rmtree, home.parents[1], True)
        d = home / "Kunden" / "GW 77 & Co"
        (d / "cad").mkdir(parents=True)
        step, other = d / "cad" / "tray.step", home / "Downloads" / "tray_new.step"
        other.parent.mkdir()
        for f in (step, other):
            f.write_text("x")
        (d / "p.toml").write_text(f'[project]\nname = "X"\nunits = "mm"\n[inputs]\na = "{other}"\n')
        from unittest import mock
        for name in ("examples/designer/revA.json", "examples/designer/revB.json", "tests/fixtures/results/field_logger.json"):
            r = json.loads((HERE.parent / name).read_text())
            r["project"]["file"], r["inputs"][0]["file"] = str(d / "p.toml"), str(step)
            for k in ("before", "after"):
                if r.get("comparison"):
                    r["comparison"][k]["file"] = str(home / "Downloads" / f"{k}.json")
            for q in [*r["requirements"], *(o for p in r.get("procedures") or [] for o in p["operations"])]:
                q["basis"] = f"see {home}/Kunden/notes.txt, page 3"
            (d / "r.json").write_text(json.dumps(r))
            with mock.patch.dict("os.environ", {"HOME": str(home)}):
                for more in ({"historical": True}, {"historical": False}):
                    made = report.build(str(d / "p.toml"), [str(d / "r.json")], dfma_results=[], **more)
                    page, record = Path(made["path"]).read_text(), json.loads(Path(made["path"] + ".claim.json").read_text())
                    plain = html.unescape(page)
                    for secret in ("erika", "musterfrau", str(home), "Kunden", "GW 77", "Downloads", str(Path(sys.prefix)), "/Users", "/private", "/opt/", "/var/", "/tmp"):
                        self.assertNotIn(secret, plain, (name, more, plain[max(0, plain.find(secret) - 120):plain.find(secret) + 80]))
                    self.assertNotRegex(plain, r"(?<![\w<:/.])/(?:[\w.~ -]+/)+[\w.~-]+")                       # nor any other absolute path
                    self.assertIn("tray.step", plain)
                    self.assertEqual(report.stamp_of(page.encode())["project"], "p.toml")
                    self.assertEqual(record["extra"]["claim"]["project"], str(d / "p.toml"))
                    self.assertTrue(report.full_claim(made["path"], page.encode()))
                    self.assertIsNone(report.full_claim(made["path"], page.encode() + b" "))                     # of other bytes it says nothing

    def test_files_that_are_named_together(self):
        """A result of several files names its assembly "/a/b.step + /c/d.step" (step_loader). Each of the two is a path. Taken for one it left the second folder on the page, and
        the row of "cad/lid.step" named another file. What lies outside the project may end like a file inside it: that one keeps its name. Nothing looks at the disk."""
        from unittest import mock
        m, base = report._mail, "/srv/team/Kunden/GW 77"
        box, lid, old, rail = f"{base}/cad/box.step", f"{base}/cad/lid.step", "/Volumes/Erika & Co/cad/lid.step", "/data/Lieferant/rail.step"
        raw = {"a": {"file": box}, "assembly": {"source": f"{box} + {lid} + {rail}"}, "b": [{"file": old}], "note": "10 mm + /x is no path"}
        self.assertEqual(sorted(m.paths_in(raw)), sorted([box, box, lid, rail, old]))
        text = "".join(f"<td>{html.escape(x)}</td>" for x in (box, lid, old, rail, f"{box} + {lid} + {rail}", "cad/lid.step", "Lieferant/rail.step",
                                                              "see /Volumes/Erika & Co/Preise/liste.pdf; page 3", "gap 1/2 mm, and/or 3/4"))
        with mock.patch("os.lstat", side_effect=AssertionError("looked at the disk")), mock.patch("os.stat", side_effect=AssertionError("looked at the disk")):
            page = m.private(text, m.paths_in(raw), base, lambda p: p)
        self.assertEqual([html.unescape(x) for x in re.findall(r"<td>(.*?)</td>", page)],
                         ["cad/box.step", "cad/lid.step", "lid.step", "rail.step", "cad/box.step + cad/lid.step + rail.step", "cad/lid.step", "rail.step",
                          "see liste.pdf; page 3", "gap 1/2 mm, and/or 3/4"])

    def test_folders_with_every_sign_in_their_names(self):
        """"Meyer, Huber & Co" is no exotic customer (lead, blind try with several files). A folder may hold every sign that also ends a sentence; the text after a path stays."""
        import unicodedata
        m, base = report._mail, "/srv/team/Kunde ALPHA, 'Nord' & Co (geheim)/" + unicodedata.normalize("NFD", "Projekt \u00dcBERGABE")
        there = "/Volumes/Daten/Meyer, Huber & Co (alt); neu - x + y"
        known = [f"{base}/geh\u00e4use.step", f"{there}/clip, rev A.step"]
        for text, want in ((f"see {there}/notes ZETA.pdf, page 3", "see notes ZETA.pdf, page 3"),
                           (f"see {there}/liste.pdf; page 3, and/or 3/4", "see liste.pdf; page 3, and/or 3/4"),
                           (f"see {there}/liste.pdf and/or 3/4", "see liste.pdf and/or 3/4"),
                           (f"see {there}/Preise, alt/liste.pdf | 1/2", "see liste.pdf | 1/2"),
                           (f"all of {there}, not the clip alone", "all of the folder, not the clip alone"),
                           (f"fehlt.toml: input b: file not found: {there}/missing file.step", "fehlt.toml: input b: file not found: missing file.step"),
                           ("input b: file not found: /mnt/Unbekannt; alt, neu/teil.step", "input b: file not found: teil.step"),
                           ("no such file: /data/Unbekannt; alt/teil ohne Endung", "no such file: teil ohne Endung"),
                           ("cannot read STEP file /data/Schulz; Klein/a.step: No such file", "cannot read STEP file a.step: No such file"),
                           ("see /Volumes/Schulz, Klein & Co/a.pdf; page 3", "see a.pdf; page 3"),
                           ("../../Kunde X/notiz.txt says 1/2", "notiz.txt says 1/2"),
                           (f"{known[0]} + {known[1]}", "geh\u00e4use.step + clip, rev A.step"),
                           (f"{base}/notes.txt, page 3", "notes.txt, page 3"),
                           ("clip.step + lid.step, 1/2 mm, and/or 3/4; a.b/c", "clip.step + lid.step, 1/2 mm, and/or 3/4; a.b/c"),
                           ("file not found: teil.step; then 1/2", "file not found: teil.step; then 1/2")):
            with self.subTest(text):
                self.assertEqual(html.unescape(m.private(f"<td>{html.escape(text)}</td>", known, base, lambda p: p)), f"<td>{want}</td>")
        # the program of the run is a known path, too, and its command on the page has to run when somebody copies it (mcux, on the pages)
        said = 'bin/motioncheck project check "$FOLDER/lamp.toml"'
        self.assertEqual(m.private(said, [*known, "/Applications/MotionCheck/app/bin/motioncheck"], base, lambda p: p), said)
        self.assertEqual(m.private("see /Applications/MotionCheck/app/bin/motioncheck", ["/Applications/MotionCheck/app/bin/motioncheck"], base, lambda p: p), "see motioncheck")

    def test_no_folder_on_the_pages_of_the_command_line(self):
        """report, report of a comparison, compare --html, --archive and pair --html, of results that name files in a home folder. The JSON beside them stays as it is."""
        import contextlib
        import io
        import types
        from unittest import mock

        from motioncheck import archive, compare, pair
        from motioncheck import report as raw_report
        home = Path(tempfile.mkdtemp(prefix="mc-home-")).resolve() / "Users" / "erika.musterfrau"
        self.addCleanup(shutil.rmtree, home.parents[1], True)
        d = home / "Kunden" / "GW 77"
        d.mkdir(parents=True)
        made = {}

        def of(name):
            r = json.loads((HERE.parent / name).read_text())
            for x in [r, *(r[k] for k in ("before", "after") if isinstance(r.get(k), dict))]:
                for i in x.get("inputs") or []:
                    i["file"] = str(home / "Downloads" / "tray.step")
            if r["kind"] == "motioncheck.comparison":
                r["before"]["file"], r["after"]["file"] = str(d / "a.json"), str(home / "Downloads" / "b.json")
            else:
                r["project"]["file"] = str(d / "p.toml")
                if r.get("comparison"):
                    r["comparison"]["before"]["file"] = str(d / "results" / "a.json")
            p = d / f"{len(made)}.json"
            p.write_text(json.dumps(r))
            return p, r
        out = io.StringIO()
        with mock.patch.dict("os.environ", {"HOME": str(home)}), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            for name in ("examples/designer/revA.json", "examples/designer/revB.json", "examples/designer/A_to_B.json", "tests/fixtures/results/field_logger.json",
                         "tests/fixtures/results/holes_check.json"):
                p, r = of(name) if "holes" not in name else (HERE.parent / name, None)
                if r is not None:
                    self.assertEqual(raw_report.main([str(p), "--no-geometry", "--out", str(d / "x.html")]), 0)
                    made[f"report {name}"] = (d / "x.html").read_text()
                if r and r["kind"] == "motioncheck.project_result":
                    made[f"archive {name}"] = (Path(archive.write_archive(r, types.SimpleNamespace(path=None, lock_path=None), str(d / "archive"))) / "report.html").read_text()
            a, b = of("examples/designer/revA.json")[0].rename(d / "a.json"), of("examples/designer/revB.json")[0].rename(d / "b.json")
            self.assertEqual(compare.main([str(a), str(b), "--html", str(d / "c.html")]), 0)
            made["compare"] = (d / "c.html").read_text()
            (d / "e.json").write_text(json.dumps({"result": "PASS", "identity": {"files": [{"path": str(home / "board.kicad_pcb"), "sha256": "0", "bytes": 1, "role": "x"}]}}))
            pair.main(["--design-revision", "r", "--mechanical", str(b), "--electrical", str(d / "e.json"), "--html", str(d / "pair.html")])
            made["pair"] = (d / "pair.html").read_text()
        self.assertGreaterEqual(len(made), 9)
        for name, page in made.items():
            plain = html.unescape(page)
            for secret in ("erika", "musterfrau", "Kunden", "GW 77", "Downloads", "/Users", "/opt/", str(home)):
                self.assertNotIn(secret, plain, (name, plain[max(0, plain.find(secret) - 160):plain.find(secret) + 80]))
            self.assertIn("a.json" if name == "compare" or "A_to_B" in name else "tray.step", plain, name)

    def test_no_result(self):
        d = Path(tempfile.mkdtemp(prefix="mc-plain-")).resolve()
        self.addCleanup(shutil.rmtree, d, True)
        (d / "p.toml").write_text('[project]\nname = "X"\nunits = "mm"\n[inputs]\na = "a.step"\n')
        (d / "a.step").write_text("x")
        some, _record = lines(Path(report.build(str(d / "p.toml"), out=str(d / "o.html"))["path"]).read_text())
        self.assertEqual(some[0], "X")
        self.assertTrue(some[1].startswith("There was no result to show."), some)

    def test_reasons_in_plain_words(self):
        """The words are the claim's (ownership.THEN, `then`): test_phase19_review.py, OneSource. The page repeats them, each once."""
        from workbench.server import ownership
        for code, status, want in (("input_redeclared", "stale", "the project had another STEP file by then"), ("revision_input", "revision", "this was a trial with another STEP file"),
                                   ("something new", "altered", "did not fit the record of its run"), ("something new", "stale", "something it rested on had changed")):
            got, = plainpage.reasons({"reasons": [{"code": code, "status": status, "message": "sha256 0123", "then": ownership._then(code, status)}]})
            self.assertIn(want, got)
        # "Use this revision" puts another file into the project: its file has other bytes, and its checks may be the same ones (seen by the interface lane)
        both = {"reasons": [{"code": c, "status": "stale", "then": ownership._then(c, "stale")} for c in ("project_changed", "input_redeclared")]}
        self.assertEqual(plainpage.reasons(both), ["the project had another STEP file by then"])
        self.assertEqual(plainpage.reasons({"reasons": both["reasons"][:1]}), ["the project file was changed after this run"])
        many = [{"code": c, "status": "stale", "then": ownership._then(c, "stale")} for c in ("project_changed", "input_changed", "runtime_changed", "interpreter_changed")]
        self.assertEqual(len(plainpage.reasons({"reasons": many})), 3)                                  # all of them; two say the same

    def test_a_proven_number_is_never_rounded_up(self):
        """1.978599 is proven: "at least 1.979 mm" would say more than that. (Found by test_phase18_bounds.) An upper bound goes the other way."""
        def f(**g):
            return {"verdict": "PASS", "kind": "move", "margin": {"requirement_mm": 0.1668505, "margin_mm": 1.9785998, "value_mm": 2.1454503, **g}}
        said = plainpage._proven(f(proved_mm=1.978599), None, True)
        self.assertIn("Proven for the whole way: at least 2.145 mm.", plainpage._between(f(proved_mm=1.978599), {"kind": "translation"}, {"current": True}))
        self.assertNotIn("roven", plainpage._between(f(proved_mm=1.978599), {"kind": "translation"}, {"current": False}))
        self.assertEqual(said, "at least 1.978 mm more than required, which is a gap of 2.145 mm")
        self.assertIsNone(plainpage._proven(f(proved_mm=1.978599), None, False))
        self.assertEqual(plainpage.left_over(plainpage.deciding(f(kind="at_least"))), ("To spare", "at least 1.978 mm"))
        self.assertEqual(plainpage.left_over(plainpage.deciding(f(margin_mm=1.9781)), True), ("To spare", "at most 1.979 mm"))
        self.assertEqual(plainpage.found(plainpage.deciding(f(upper_bound=True, value_mm=2.1451, pair=["a", "b"])), None, str, None), "at most 2.146 mm between a and b")
        near = {"verdict": "FAIL", "kind": "move", "margin": {"requirement_mm": 0.5, "value_mm": 0.49962, "margin_mm": -0.00038, "pair": ["a", "b"]}}       # not "0.500, 0.000 missing"
        near = plainpage.deciding(near)
        self.assertEqual((plainpage.found(near, None, str, None), plainpage.left_over(near)), ("0.4996 mm between a and b", ("Missing", "0.0004 mm")))
        fail = {"verdict": "FAIL", "kind": "move", "margin": {"value_mm": 0.0, "margin_mm": -0.3009, "overlap": True}}
        self.assertTrue(plainpage.left_over(plainpage.deciding(fail))[1].startswith("more than 0.300 mm: "))

    def test_the_range_of_too_little_room(self):
        from workbench.server.evidence import _about
        ramp = [(x / 10, abs(x / 10 - 5.0)) for x in range(101)]                             # the distance falls to 0 at 5 and rises again: below 1.03 from 3.97 to 6.03
        got = _about(ramp, 4.0, 6.0, 1.03)
        self.assertEqual((round(got["from"], 6), round(got["to"], 6), got["within"]), (3.97, 6.03, 0.1))
        self.assertEqual(_about([r for r in ramp if r[0] >= 4.5], 4.5, 6.0, 1.03)["from"], 4.5)      # already so at the start of the way
        self.assertIsNone(_about([(0.0, 2.0), (4.0, 0.9), (9.0, 2.0)], 4.0, 4.0, 1.0))                 # measured too far apart to say where
        self.assertIsNone(_about([], 4.0, 6.0, 1.0))


class Tray(unittest.TestCase):
    """The scene above, checked by the Workbench: exported while it was current, after the next revision came, and without naming a result."""
    CHECKS = '''
[groups.service]
members = ["tray", "cap", "module"]
basis = "one unit"

[[state]]
id = "all"
present = "*"

[[procedure]]
id = "checks"
basis = "service"

[[procedure.operation]]
id = "take_out"
state = "all"
kind = "move"
moving = "service"
direction = [1.0, 0.0, 0.0]
from_mm = 0.0
to_mm = 90.0
min_clearance_mm = 0.5
band_mm = 0.005
obstacles = ["housing", "bar"]
basis = "service sheet 4: the tray must come out without scraping"
'''

    @classmethod
    def setUpClass(cls):
        from workbench.tests import test_phase17_prove as P
        cls.P = P
        P.Runs.setUpClass.__func__(cls)

    def scene(self, height):
        b = self.P.box
        return {"housing": b(-50, -30, 0, 110, 60, 2), "tray": b(-45, -20, 3, 90, 40, 1), "cap": b(-30, 5, 4, 10, 10, height), "module": b(10, -15, 4, 20, 15, 4),
                "bar": b(41, -25, 16, 3, 50, 4)}

    def export(self, p, rt, *results, **more):
        type(self).n += 1
        out = p.parent / f"o{self.n}.html"
        page = Path(report.build(str(p), [str(r) for r in results], dfma_results=[], out=str(out), runtime=rt, **more)["path"]).read_text()
        some, record = lines(page)
        self.assertEqual([x for x in some if TOO_MUCH.search(x) or NOW.search(x)], [])
        return page, some, record

    def test_the_whole_story(self):
        R = self.P.Runs
        p = R.project(self, self.scene(11.7), self.CHECKS, name="GW")
        j, c, doc = R.run_it(self, p)
        self.assertEqual((j.verdict, c["status"]), ("FAIL", "current"), c["reasons"])
        rt, first = {k: c["runtime"]["now"][k] for k in ("version", "kernel", "python")}, j.outputs["result"]
        change, = next(f for f in doc["findings"] if "take_out" in f["id"])["changes"]
        way, = change["stretches"]
        for got, want in ((way["from"], 60.606268), (way["to"], 74.393732), (way["about"]["from"], 60.6), (way["about"]["to"], 74.4), (way["below_mm"], 0.495)):
            self.assertAlmostEqual(got, want, delta=0.003)

        # ---- current
        _page, some, record = self.export(p, rt, first)
        self.assertEqual(some[0], "a.step, with the requirements of project GW")
        self.assertEqual(some[1], "FAIL 1 check was made. It failed.")
        self.assertEqual(some[2], "take_out: FAIL")
        self.assertEqual(sorted(re.split(r", | and ", row(some, "What moves").removesuffix(" (group service)"))), ["cap", "module", "tray"])
        self.assertTrue(row(some, "What moves").endswith(" (group service)"))
        self.assertEqual(row(some, "How"), "90.000 mm in a straight line along +X, starting at the drawn position")
        self.assertEqual(sorted(row(some, "Against").split(" and ")), ["bar", "housing"])
        self.assertEqual(row(some, "Required"), "0.500 mm")
        self.assertTrue(row(some, "Missing").startswith("0.200 mm where it was measured; "))          # (of a way: never offered as all that is missing)
        self.assertEqual(row(some, "Reason given"), "“service sheet 4: the tray must come out without scraping”")
        m = re.fullmatch(r"0\.300 mm between cap and bar, the same at every measured position from (6\d\.\d+) to 7\d\.\d+ mm after the start of the motion, for example at X (\S+), Y (\S+), Z (\S+) mm", row(some, "Smallest measured gap"))
        self.assertTrue(m, row(some, "Smallest measured gap"))
        self.assertTrue(61 - 1e-3 <= float(m[1]) <= 74 + 1e-3 and 41 <= float(m[2]) <= 44 and float(m[4]) in (15.7, 16.0), m.groups())
        self.assertEqual(row(some, "Where"), "cap / bar: less than required from about 60.60 to 74.40 mm after the start of the motion")
        # 13 mm at the same gap: the amount is worked out for this way (test_phase19_enough.py applies such amounts), and the same everywhere
        self.assertTrue(0.205 < change["amount_mm"] < 0.35, change["amount_mm"])
        self.assertIn(f"The face of bar has to give way by at least {change['amount_mm']:.3f} mm toward +Z for a PASS: 0.200 mm missing, ", row(some, "What would help"))
        self.assertIn("Measured: 0.300 mm at the closest position tried. Required: 0.500 mm. Between the measured positions the gap can be smaller.", some)
        self.assertIn(f"at least {change['amount_mm']:.3f} mm toward +Z", " ".join(record))
        self.assertIsNone(row(some, "Proven"))

        # ---- the next revision: another file, compared with the first result
        self.P.write_step(p.parent / "b.step", self.scene(10.9))
        p.write_text(p.read_text().replace('a = "a.step"', 'a = "b.step"'))
        j, c, doc = R.run_it(self, p, baseline=first)
        self.assertEqual((j.verdict, c["status"]), ("PASS", "current"), c["reasons"])
        f = next(f for f in doc["findings"] if "take_out" in f["id"])
        r, = doc["comparison"]["rows"]
        self.assertTrue(r["limiting_changed"])
        self.assertEqual(r["pairs_note"], "cap / bar: 0.300 mm before, 1.100 mm after (0.500 mm required). The smallest measured gap was at another pair before; after, it is at tray / housing: 1.000 mm.")
        got = {x["label"]: (x["before"]["value_mm"], x["after"]["value_mm"], sorted(x["roles"])) for x in r["pairs"]}
        self.assertEqual(got, {"cap / bar": (0.3, 1.1, ["failed_before", "limiting_before"]), "tray / housing": (1.0, 1.0, ["limiting_after"])})
        part, = [x for x in doc["comparison"]["parts"] if x["change"] != "unchanged"]
        self.assertEqual((part["alias"], part["what"], part["box_delta_mm"]), ("cap", "0.800 mm less in Z (the lower Z side of its box has not moved)", [0, 0, 0, 0, 0, -0.8]))

        _page, some, record = self.export(p, rt, j.outputs["result"])
        self.assertEqual(some[0], "b.step, with the requirements of project GW")
        self.assertEqual(row(some, "To spare"), "0.500 mm")
        low = f["margin"]["proved_mm"]
        self.assertTrue(0 < low < 0.5, low)
        down = [Decimal(repr(x)).quantize(Decimal("0.001"), ROUND_FLOOR) for x in (low, round(0.5 + low, 6))]              # proven: never rounded up
        self.assertIn(f"Measured: 1.000 mm at the closest position tried. Proven for the whole way: at least {down[1]} mm. Required: 0.500 mm.", some)
        self.assertIsNone(row(some, "Proven"))
        self.assertRegex(row(some, "Smallest measured gap"), r"^1\.000 mm between tray and housing, the same at every measured position from 0\.000 to \d+\.\d+ mm after the start of the motion, ")   # all along
        self.assertIn(f"take_out: FAIL before, PASS after. {r['pairs_note']}", some)
        self.assertIn("between two measured positions the gap could be smaller than at both", " ".join(record))
        self.assertNotIn("lowered by what its rounding can hide", " ".join(record))

        # ---- what the next run is to be compared with: the first delivery, also after a trial with the second one was taken over (the same bytes at another place)
        from workbench.server import deliveries
        some_ = deliveries.deliveries(str(p))
        self.assertEqual([(x["verdict"], x["files"][0]["name"], x["as_now"], x["trial"]) for x in some_], [("PASS", "b.step", True, False), ("FAIL", "a.step", False, True)])
        base = deliveries.baseline(str(p))
        self.assertEqual((base["delivery"]["result"], base["delivery"]["result_sha256"]), (first, C_sha(first)))
        self.assertRegex(base["say"], r"^Compared with a\.step, FAIL, 20\d\d-\d\d-\d\d \d\d:\d\d: the last result of another file\.$")

        # ---- a trial: another file with the project's checks, while the project keeps its own. No old result, and no verdict about the project
        shutil.copyfile(p.parent / "b.step", p.parent / "c.step")                              # (written afresh it would be another file: a STEP file holds its time)
        t, c, _doc = R.run_it(self, p, inputs={"a": str(p.parent / "c.step")})
        self.assertEqual((t.verdict, c["status"]), ("PASS", "revision"), c["reasons"])
        self.assertEqual(deliveries.baseline(str(p))["delivery"]["result"], first)                  # c.step has the bytes of b.step: the same delivery
        page, some, record = self.export(p, rt, t.outputs["result"], historical=True)
        self.assertEqual(some[0], "c.step, with the requirements of project GW")
        self.assertRegex(some[1], r"^Trial with c\.step, calculated 20\d\d-\d\d-\d\d \d\d:\d\d \(UTC[+-]\d{4}\); the project then held b\.step\. All checks of the project were calculated for "
                                  r"this file, completely and afresh\. The answers are about this file\.$")
        self.assertEqual(some[2:4], ["PASS for this file. 1 check was made. It passed.", "take_out: PASS"])
        for old in ("earlier calculation", "STALE", "As recorded, not current"):
            self.assertNotIn(old, " ".join(some))
        self.assertIsNone(row(some, "Proven"))
        self.assertNotRegex(" ".join(some), "(?i)proven")                                        # no number is certified for a trial
        self.assertIn("TRIAL WITH ANOTHER FILE (at the time of writing). This is a complete, fresh run of the project's requirements on c.step, made while the project held b.step", " ".join(record))
        self.assertNotIn("STALE", " ".join(record))

        # ---- the first result, now that it is not current: that one, and never the other
        page, some, record = self.export(p, rt, first, historical=True)
        self.assertEqual(some[0], "a.step, with the requirements of project GW")
        self.assertTrue(some[1].startswith("As recorded, not current."))
        self.assertTrue(some[1].endswith("When this page was written it did not speak for the project: the project had another STEP file by then."), some[1])
        self.assertEqual(some[2], "Checked: a.step. The project then held: b.step.")
        self.assertEqual(some[3], "FAIL as recorded. 1 check was made. It failed.")
        self.assertTrue(row(some, "Missing").startswith("0.200 mm where it was measured; "))
        self.assertNotIn("1.000 mm", " ".join(some))
        self.assertNotRegex(" ".join(record), r"certified margin ≥")

        # ---- nobody named a result
        _page, some, _record = self.export(p, rt)
        self.assertEqual(some[0], "b.step, with the requirements of project GW")
        self.assertEqual(some[1], "No result was chosen for this report. It shows what was the newest run of this project when it was written: b.step, PASS.")


if __name__ == "__main__":
    unittest.main()
