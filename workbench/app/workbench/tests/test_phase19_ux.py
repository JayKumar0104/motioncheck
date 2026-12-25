"""Phase 19, interface: what the page is told by the server and shows as its own words. No geometry is loaded and no check is run here."""
import errno
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workbench.server import app, jobs

SRC = Path(app.REPO) / "workbench" / "web" / "src"


def sources():
    return {p.relative_to(SRC).as_posix(): p.read_text("utf-8") for p in SRC.rglob("*.ts*") if ".test." not in p.name and p.parent != SRC / "test" and "dev/" not in p.as_posix()}


class Claims(unittest.TestCase):
    def test_the_sample_promises_only_what_is_checked_here(self):
        """claims P5: the start screen said three defects; the third (screws too long for their holes) is not checked by this package"""
        pod = next(e for e in app.examples() if e["id"] == "sensor_pod")
        self.assertNotIn("three", (pod["title"] + pod["description"]).lower())
        self.assertIn("not checked here", pod["description"])

    def test_the_page_names_no_folder_of_its_own_for_runs(self):
        """claims P7: it named ~/.motioncheck-app/runs, which is not where this Workbench keeps them; now the server says it"""
        for name, text in sources().items():
            self.assertNotIn(".motioncheck-app", text, name)
        self.assertIn('"runs_folder": str(jobs_mod.RUNS_ROOT)', Path(app.__file__).read_text("utf-8"))
        json.dumps(str(jobs.RUNS_ROOT))

    #: a sentence with a verified fix in it that nothing denies
    CLAIM = re.compile(r"verified fix", re.I)
    DENIED = re.compile(r"\b(no|not|never)\b[^.;]*verified fix", re.I)

    def test_the_page_suggests_no_verified_fix(self):
        """claims P3: verified-fix credit is off. The page may speak of one only to say that there is none"""
        self.assertFalse(self.DENIED.search("verified fixes come only from that comparison"))      # the sentence that stood there
        seen = 0
        for name, text in sources().items():
            for line in text.splitlines():
                if self.CLAIM.search(line) and not line.lstrip().startswith(("*", "/*", "//")) and "/verified" not in line:
                    seen += 1
                    self.assertRegex(line, self.DENIED, name)
        self.assertGreater(seen, 3)

    def test_nothing_of_the_page_uses_the_data_of_the_tests(self):
        """src/test holds what only tests read, an old comparison with its old words among it: the check above leaves that folder out, so no file of the page may use it"""
        self.assertTrue((SRC / "test" / "oldComparison.ts").is_file())
        for name, text in sources().items():
            self.assertNotRegex(text, r"""(from|import)\s*\(?\s*["'][./]*/test/""", name)

    def test_the_sources_have_four_sizes_of_type(self):
        css = "".join(p.read_text("utf-8") for p in (SRC / "styles").glob("*.css"))
        self.assertEqual(re.findall(r"font-size:\s*[\d.]+(?:px|em|rem)", css), [])
        px = {float(x) for x in re.findall(r"--fs-[a-z]+:\s*([\d.]+)px", (SRC / "styles/tokens.ts").read_text("utf-8"))}
        self.assertLessEqual(len(px), 5)
        self.assertGreaterEqual(min(px), 12)


class Requests(unittest.TestCase):
    def dispatch(self, error):
        """What a request answers when its handler raises `error`: (status, code, message)."""
        said = []
        h = app.Handler.__new__(app.Handler)
        h.path = "/api/health"
        h._host_ok = lambda: True
        h._token_ok = lambda query: True
        h._api = mock.Mock(side_effect=error)
        h._error = lambda *a: said.append(a)
        with mock.patch.object(app.traceback, "print_exc") as logged:
            h._dispatch("GET")
        self.in_the_log = logged.called
        return said[0] if said else None

    def test_a_name_that_is_too_long_is_the_users_to_shorten_not_an_internal_error(self):
        status, code, message = self.dispatch(OSError(errno.ENAMETOOLONG, "File name too long", "/x/" + "a" * 300))
        self.assertEqual((status, code), (400, "name_too_long"))
        self.assertIn("shorter name", message)
        self.assertNotIn("Errno", message)
        self.assertEqual(self.dispatch(OSError(errno.EIO, "Input/output error"))[0], 500)            # what is ours stays ours

    def test_a_path_that_is_no_file_is_answered_without_the_path(self):
        """odd values sent to every route (after the review of rc2): "IsADirectoryError: [Errno 21] Is a directory: '/...'"""
        for number, want in ((errno.EISDIR, (400, "not_a_file")), (errno.ENOTDIR, (400, "not_found")), (errno.ENOENT, (404, "not_found")),
                             (errno.EACCES, (403, "not_readable")), (errno.EPERM, (403, "not_readable")), (errno.EIO, (500, "internal_error"))):
            status, code, message = self.dispatch(OSError(number, "x", "/private/folder/of/a/person"))
            self.assertEqual((status, code), want)
            self.assertNotRegex(message, r"person|Errno|Error\b")
            self.assertTrue(self.in_the_log)
        for gone in (BrokenPipeError(errno.EPIPE, "x"), ConnectionResetError(errno.ECONNRESET, "x")):
            self.assertIsNone(self.dispatch(gone))                                                   # nobody is there to be answered

    def test_an_odd_value_is_answered_in_words_and_python_speaks_in_the_log(self):
        """review of rc2, E: a report of a standalone comparison answered with Python's words (unhashable type)"""
        for error in (TypeError("unhashable type: 'dict'"), KeyError("files"), IndexError("list index out of range"), AttributeError("'list' object has no attribute 'get'")):
            self.assertEqual(self.dispatch(error), (400, "bad_request", app.ODD_VALUE), repr(error))
            self.assertTrue(self.in_the_log, repr(error))                                            # nothing is swallowed
        for own in (ValueError("the project has no such check"), LookupError("no model with this id is open")):
            self.assertEqual(self.dispatch(own), (400, "bad_request", str(own)))                     # a sentence that was written for the reader stays
            self.assertFalse(self.in_the_log)
        self.assertEqual(self.dispatch(RuntimeError("x"))[0], 500)

    def test_the_suggestions_are_asked_against_the_open_project(self):
        """critic's second look, D: the page asks which suggestions meet a check of the project; the paths go through the server's own policy"""
        from workbench.server.modules import api as M
        said = []
        h = app.Handler.__new__(app.Handler)
        h._json = lambda obj, status=200: said.append((status, obj))
        with tempfile.TemporaryDirectory() as d:
            scan, project = Path(d).resolve() / "scan.json", Path(d).resolve() / "p.toml"
            scan.write_text("{}"), project.write_text("")
            with mock.patch.object(M, "autoscan_against", create=True, return_value={"proposals": {}, "findings": {}}) as asked:
                h._modules("GET", ["autoscan", "against"], {"scan": str(scan), "project": str(project)})
                asked.assert_called_once_with(str(scan), str(project))
                self.assertEqual(said, [(200, {"proposals": {}, "findings": {}})])
                for bad in ({}, {"scan": str(scan)}, {"scan": str(project), "project": str(project)}, {"scan": "scan.json", "project": str(project)}):
                    with self.assertRaises(app.ApiError, msg=str(bad)):
                        h._modules("GET", ["autoscan", "against"], bad)
                asked.assert_called_once()

    def test_the_page_locks_exactly_what_a_server_that_only_shows_refuses(self):
        """audit of rc2: the scan, ECAD and Printability looked usable in viewer-only mode. The page names the requests in one place (workflow/viewerOnly.ts, `starts`);
        here every request that the page can send is asked of both rules."""
        import re
        from workbench.server import channel
        src = Path(app.__file__).resolve().parent.parent / "web" / "src"
        if not src.is_dir():
            self.skipTest("the page's sources are not part of this package")
        rule = (src / "workflow" / "viewerOnly.ts").read_text().split("export function starts(", 1)[1].split("\n}", 1)[0]
        listed = [set(re.findall(r'"([a-z_/]+)"', x)) for x in re.findall(r"\[([^\]]*)\]\.includes", rule)]
        self.assertEqual(listed, [{"ecad/scene", "printability/review_bundle"}, {"jobs", "report/bundle"}], "the rule is written in another way: compare it anew")
        self.assertIn('parts.length === 3 && parts[2] === "jobs"', rule)

        def page(path):
            p = path.split("/")
            return (len(p) == 3 and p[2] == "jobs" or "/".join(p[1:]) in listed[0]) if p[0] == "modules" else path in listed[1]
        posts = set(re.findall(r'"POST", "/api/([a-z_/]+)"', (src / "api.ts").read_text()))
        posts |= {m.replace("X", "autoscan") for m in re.findall(r'request<[^(]*>\(\s*"([a-z_/]+)",', (src / "workflow" / "api.ts").read_text())}
        posts |= {"modules/autoscan/jobs", "modules/ecad/jobs", "modules/printability/jobs", "modules/jobs/7/cancel", "jobs/7/cancel"}
        self.assertGreater(len(posts), 20)
        self.assertLessEqual({"jobs", "report/bundle", "modules/ecad/scene", "modules/printability/review_bundle"}, posts)
        for path in sorted(posts):
            parts = path.split("/")
            # what the page asks by itself about a result (claim, stale) is refused as well, but starts nothing: no button stands for it
            server = channel.is_job_route("POST", parts) or (channel.is_status_route("POST", parts) and path not in ("claim", "stale"))
            self.assertEqual(page(path), server, path)

    def test_the_system_does_refuse_such_a_name(self):
        with self.assertRaises(OSError) as got:
            Path("/tmp/" + "a" * 300).stat()
        self.assertEqual(got.exception.errno, errno.ENAMETOOLONG)

    def test_sample_texts_fit_two_lines(self):
        for e in app.examples():
            self.assertLessEqual(len(e["description"]), 130, e["id"])
            self.assertLessEqual(len(e["title"]), 40, e["id"])


if __name__ == "__main__":
    unittest.main()
