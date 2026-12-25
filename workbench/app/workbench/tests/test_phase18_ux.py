"""Phase 18, first run: what the start panel promises about the samples, and what the page needs from the server.

No verdict is checked here (test_phase17_*, tests of the checker); only that the first steps of a new user hold."""
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workbench.server import app, projects, workspace
from workbench.server.report import CSS

REPO = Path(app.REPO)


class SocketPath(unittest.TestCase):
    def test_a_socket_that_cannot_be_made_is_said_in_words(self):
        """macOS takes 103 bytes for the path of a Unix socket; the message says so, and nothing is served."""
        with tempfile.TemporaryDirectory() as td:
            for path in (Path(td) / ("x" * 120), Path(td) / "no" / "such" / "s"):
                with self.assertRaises(app.TransportDenied) as got:
                    app.make_server(unix_socket=str(path))
                self.assertIn("Nothing is served", str(got.exception))
                self.assertIn("103", str(got.exception))


class Samples(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.object(workspace, "APP_HOME", Path(self.tmp.name).resolve())
        p.start()
        self.addCleanup(p.stop)
        self.catalogue = app.examples()

    def sample(self, eid):
        return next(e for e in self.catalogue if e["id"] == eid)

    def test_titles_say_what_the_sample_is(self):
        self.assertGreaterEqual(len(self.catalogue), 5)
        for e in self.catalogue:
            self.assertNotRegex(e["title"], r"(?i)\bphase \d+", e["id"])          # our own history means nothing to a user
            self.assertTrue(e["description"].strip(), e["id"])

    def test_every_sample_with_a_project_opens_as_a_copy_that_can_be_run(self):
        """Opened, each copy is whole (its project names no missing file) and lies in the app home; the original stays as it is."""
        for e in self.catalogue:
            if not e["files"].get("project"):
                continue
            with self.subTest(e["id"]):
                src = Path(e["files"]["project"]).parent
                before = {p: p.read_bytes() for p in src.rglob("*") if p.is_file()}
                cp = workspace.copy_example(e["id"], self.catalogue)
                project = Path(cp["files"]["project"])
                self.assertTrue(project.is_relative_to(workspace.APP_HOME))
                s = projects.summarize(str(project))
                self.assertEqual(s["raw_errors"], [])
                self.assertTrue(s["inputs"])
                for i in s["inputs"]:
                    self.assertTrue(i["exists"], i)
                    self.assertTrue(Path(i["file"]).is_relative_to(workspace.APP_HOME), i)
                self.assertIsNone(workspace.read_only_reason(str(project)))
                self.assertEqual(before, {p: p.read_bytes() for p in src.rglob("*") if p.is_file()})

    def test_the_start_sample_has_two_checks_and_its_revision_beside_it(self):
        """The start panel says "two checks"; "Check a revised STEP" looks beside the file that is replaced."""
        cp = workspace.copy_example("cartridge", self.catalogue)
        s = projects.summarize(cp["files"]["project"])
        self.assertEqual(len(s["requirements"]) + sum(len(p["operations"]) for p in s["procedures"]), 2)
        self.assertTrue((Path(s["inputs"][0]["file"]).parent / "cartridge_revB.step").is_file())


class Page(unittest.TestCase):
    def test_a_path_with_the_home_folder_as_shown_on_screen_is_accepted(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict("os.environ", {"HOME": str(Path(d).resolve())}):
            (Path(d) / "Exports").mkdir()
            self.assertEqual(app._safe_path("~/Exports"), Path(d).resolve() / "Exports")

    def test_the_built_page_is_the_one_of_these_sources(self):
        """The strings a first-time user needs are in the shipped bundle, not only in the sources."""
        js = "".join(p.read_text("utf-8") for p in (REPO / "workbench" / "web" / "dist" / "assets").glob("*.js"))
        for text in ("Start with the sample", "Keyboard and mouse", "Confirm as a requirement", "Check a revised STEP",
                     "Unzip the whole Workbench again"):
            self.assertIn(text, js)

    def test_evidence_hashes_wrap_inside_the_report_page(self):
        self.assertRegex(CSS, re.compile(r"td\.mono\{[^}]*overflow-wrap:anywhere"))


if __name__ == "__main__":
    unittest.main()
