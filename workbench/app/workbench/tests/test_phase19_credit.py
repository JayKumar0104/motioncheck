"""Phase 19: nothing that MotionCheck writes for a reader credits a fix.

No repair is verified. Earlier versions kept a credit in the JSON of a comparison (`verified_fix`, `credited`; the recorded examples may still be theirs), and its raw sentence
("VERIFIED FIX x: overall FAIL -> PASS ...") came through: into the attributes of every page made from a result, archived ones too, into the
page's fix block, and into the output of the example scripts. So this reads everything that is written: the recorded examples, every page and
text that is made from their results on every way out, the Workbench's export, and the sentences of the example scripts. What a reader sees is
searched, and every attribute that is not an address. What this version writes itself, and all that a comparison may not affirm: test_phase19_review.py."""
import contextlib
import io
import json
import re
import shutil
import sys
import tempfile
import types
import unittest
from html.parser import HTMLParser
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = HERE.parents[1]
sys.path.insert(0, str(APP))
from motioncheck import archive, compare, pair, project_report  # noqa: E402
from motioncheck import report as raw_report  # noqa: E402
from workbench.server import evidence, jobs  # noqa: E402
from workbench.server import report as export  # noqa: E402

RECORDED = APP / "workbench" / "examples"
FIX = r"(?:fix(?:es|\(es\))?|repairs?|corrections?)"
SURE = r"(?:verified|confirmed|proven|proved|certified|validated)"
GRANTS = [re.compile(x, re.I) for x in (
    rf"\b{SURE}[\s_-]*{FIX}\b", rf"\b{FIX}(?:\s+(?:is|are|was|were|has been|status))?[\s:,_-]+{SURE}\b", rf"\bverif(?:y|ies)\s+(?:the\s+)?{FIX}\b",
    r"\b(?:problem|failure|collision|fault|defect|interference|overlap|violation|part|check)s?(?:\s+(?:is|are|was|were|has been|have been|now))*\s+(?:fixed|repaired)\b",
    r"\b(?:now|successfully)\s+(?:fixed|repaired)\b", r"\bcredited[\s:=]+(?:true|yes)\b", rf"\bcredit(?:ed|s)?\s+(?:as|for)\s+(?:a\s+|the\s+)?(?:\w+\s+)?{FIX}\b")]
# what denies it, taken out before the search
DENIED = [re.compile(x, re.I) for x in (
    rf"\b{FIX} as recorded,? (?:\(not verified\)|\(preview: not verified\)|not verified)", r"\bverified-fix claims are (?:off|disabled|switched off)",
    rf"\b(?:not|no|never)(?: a| an| any)? {SURE}[ -]{FIX}(?!\w)")]
ADDRESSES = {"data-mc-field", "data-mc-block", "id", "class", "href", "src", "for", "style", "d", "points"}


class _Read(HTMLParser):
    def __init__(self):
        super().__init__()
        self.said, self.hidden = [], 0

    def handle_starttag(self, tag, attrs):
        self.hidden += tag in ("style", "script")
        self.said += [f"\n[{k}] {v}\n" for k, v in attrs if v and k not in ADDRESSES]
        self.said += ["\n"] if tag not in ("span", "b", "code", "i", "em", "strong") else []

    def handle_endtag(self, tag):
        self.hidden -= tag in ("style", "script")

    def handle_data(self, data):
        self.said += [] if self.hidden else [data]


def grants(text):
    """Every place of a page or a text that credits a fix."""
    if re.match(r"\s*<!doctype html|\s*<html", text, re.I):
        p = _Read()
        p.feed(text)
        text = "".join(p.said)
    lines = [re.sub(r"[ \t\r\f\v]+", " ", x) for x in text.split("\n")]
    out = []
    for x in lines:
        for d in DENIED:
            x = d.sub("(denied)", x)
        out += [x[max(0, m.start() - 60):m.end() + 60].strip() for g in GRANTS for m in g.finditer(x)]
    return out


class Search(unittest.TestCase):
    def test_what_is_a_grant(self):
        for text in ("VERIFIED FIX a/b: overall FAIL -> PASS on a rerun of the same requirement", "1 verified fix(es) (a); 0 new failure(s)", "fix: VERIFIED by rerunning",
                     "The result says: fix verified by rerunning the same requirement on a = x.step", "fix status verified_fix, credited true",
                     "confirmed repair", "the collision is fixed", "a validated correction", "3 compare: verified fix for x", "verify the fix", "credited as a repair",
                     "not verified; one verified fix", '<!DOCTYPE html><p>ok <span data-mc-value="&quot;VERIFIED FIX a: x&quot;">as recorded</span></p>',
                     "<!DOCTYPE html><p>1 verified <b>fix</b></p>", '<!DOCTYPE html><img alt="verified fix">'):
            self.assertTrue(grants(text), text)
        for text in ("1 fix(es) as recorded (not verified) (a); 0 new failure(s)", "FIX AS RECORDED (not verified) a: overall FAIL -> PASS",
                     "Resolved, not a verified fix: nominal_only", "Fix as recorded, not verified (verified-fix claims are off): the same requirement was run again on a",
                     "0 fix(es) as recorded (not verified); not verified fixes: a (x): y", "fixed-step sampling only", "about one fixed axis", "the timestamp is fixed", "A checked change earns credit only when its chain runs from the installed pose", "enclosure_repaired.step",
                     '<!DOCTYPE html><p><span data-mc-field="comparison.summary.verified_fixes" data-mc-value="1">1</span> fix(es) as recorded (not verified)</p>'):
            self.assertEqual(grants(text), [], text)


class Written(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = Path(tempfile.mkdtemp(prefix="mc-credit-")).resolve()
        cls.addClassCleanup(shutil.rmtree, cls.d, True)
        cls.found = {}
        for p in sorted(RECORDED.rglob("*.json")):
            d = json.loads(p.read_text())
            if d.get("kind") in ("motioncheck.project_result", "motioncheck.comparison"):
                cls.found[str(p.relative_to(RECORDED))] = (p, d)
        def passes(d):
            s = (d.get("comparison") or d).get("summary") or {}
            return bool(s.get("verified_fixes") or s.get("fail_to_pass"))
        cls.credited = [k for k, (_p, d) in cls.found.items() if passes(d)]

    def clean(self, made):
        self.assertEqual({k: v for k, v in ((k, grants(t)) for k, t in made.items()) if v}, {})

    def test_the_results_hold_the_status(self):
        """(Else nothing is tested: the designer's and the enclosure's comparison, and the results that were made against a baseline.) When they were made by this version they
        hold what passes after, and no credit; made by an earlier one, their credit."""
        self.assertGreaterEqual(len(self.credited), 2, sorted(self.found))                            # the designer's: its comparison, and rev B against its baseline
        self.assertGreaterEqual(sum("designer" in k for k in self.credited), 2, self.credited)
        lowered = [k for k, (_p, d) in self.found.items() if "enclosure" in k and "failure_now_inconclusive" in json.dumps(d)]      # the enclosure's: a curved part, so nothing passes after
        self.assertGreaterEqual(len(lowered), 2, sorted(self.found))
        for k in lowered:
            d = self.found[k][1]
            sm = (d if d["kind"] == "motioncheck.comparison" else d["comparison"])["summary"]
            self.assertEqual((sm["verified_fixes"], sm["fail_to_pass"], sm["fail_before_pass_after_count"]), (0, [], 0), k)
        for k in self.credited:
            text = json.dumps(self.found[k][1])
            credit = grants(text.replace('"verified_fixes": 0', "").replace('"verified_fix_rows": []', ""))                 # (that none is counted is no credit)
            self.assertEqual("fail_to_pass" in text, not credit, k)

    def test_the_recorded_examples(self):
        made = {str(p.relative_to(RECORDED)): p.read_text(errors="replace") for p in sorted(RECORDED.rglob("*"))
                if p.suffix in (".html", ".txt", ".log", ".md", ".toml", ".svg", ".csv")}
        self.assertGreater(len(made), 40)
        self.clean(made)

    def test_every_page_and_text_of_the_command_line(self):
        made = {}
        for k, (p, d) in self.found.items():
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                self.assertEqual(raw_report.main([str(p), "--out", str(self.d / "p.html")]), 0)
            made[f"report {k}"], made[f"report {k}, printed"] = (self.d / "p.html").read_text(), out.getvalue()
            if d["kind"] == "motioncheck.comparison":
                made[f"compare {k}"] = compare.format_comparison_text(d)
                continue
            for brief in (True, False):
                made[f"check {k}, brief {brief}"] = project_report.format_project_text(d, brief)
            folder = Path(archive.write_archive(d, types.SimpleNamespace(path=None, lock_path=None), str(self.d / "archive")))
            made[f"archive {k}"] = (folder / "report.html").read_text()
            (self.d / "e.json").write_text(json.dumps({"result": "PASS", "identity": {"files": []}}))
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                pair.main(["--design-revision", "r", "--mechanical", str(p), "--electrical", str(self.d / "e.json"), "--html", str(self.d / "pair.html")])
            made[f"pair {k}"], made[f"pair {k}, printed"] = (self.d / "pair.html").read_text(), out.getvalue()
        self.assertTrue(any("FAIL BEFORE, PASS AFTER " in t for t in made.values()))
        self.clean(made)

    def test_the_workbench(self):
        """Its export, its line of a comparison job, and every text of the document that the window shows."""
        made = {}
        for k in self.credited:
            p, d = self.found[k]
            c = d.get("comparison") or d
            made[f"job {k}"] = jobs.comparison_outcome(c["summary"], c.get("overall"))
            doc = evidence.load_evidence(str(p))
            made[f"window {k}"] = "\n".join(self.texts(doc))
            if d["kind"] == "motioncheck.project_result":
                folder = self.d / re.sub(r"\W", "_", k)
                folder.mkdir()
                project = folder / "project.toml"
                project.write_text('[project]\nname = "x"\nunits = "mm"\n')
                shutil.copyfile(p, folder / "result.json")
                r = export.build(str(project), [str(folder / "result.json")], dfma_results=[], out=str(folder / "export.html"), historical=True)
                made[f"export {k}"] = Path(r["path"]).read_text()
                self.assertIn("This comparison verifies no repair.", made[f"export {k}"])
        self.clean(made)

    def texts(self, x, key=None):
        if isinstance(x, dict):
            return [t for k, v in x.items() for t in self.texts(v, k)]
        if isinstance(x, list):
            return [t for v in x for t in self.texts(v, key)]
        return [x] if isinstance(x, str) and key not in evidence._WORDS_OF_A_MACHINE else []


class Scripts(unittest.TestCase):
    def test_the_sentences_of_the_examples(self):
        """What the scripts of the examples print, and their comments. The names of the JSON fields (with an underscore) are no sentences."""
        made = {}
        for p in sorted((APP / "examples").rglob("*")):
            if p.suffix in (".py", ".sh", ".toml"):
                made[str(p.relative_to(APP))] = re.sub(r"\b\w*verified_fix\w*", "(field)", p.read_text())
        self.assertGreater(len(made), 15)
        self.assertEqual({k: v for k, v in ((k, grants(t)) for k, t in made.items()) if v}, {})


if __name__ == "__main__":
    unittest.main()
