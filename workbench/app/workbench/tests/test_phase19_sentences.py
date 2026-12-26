"""Phase 19: every sentence that calls a number proven is known to the rules that take such numbers back (server/bounds.py).

A proven number is taken out of the job log, and out of the texts of a result that is not current, by the words before it. The review
found two sentences that no pattern knew. So this reads the sources: every text that the checker or the server can make, with a value after a word of
proof (prove, certify, bound, bounding box, guarantee, closer than, lies between). Of each the rules have to take the number, or it stands in
NO_PROOF with the reason why it proves none. A new sentence fails here until one of the two is done; so does an entry that nothing needs any more."""
import ast
import re
import sys
import unittest
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = HERE.parents[1]
sys.path.insert(0, str(APP))
from workbench.server import bounds  # noqa: E402

VALUE = "\x01"
PROOF = re.compile(r"\b(?:prove[nds]?|certif\w*|(?:lower )?bound|bounding[- ]box(?:es)?|guarante\w*|closer than|allows at most|lies? (?:between|in))\b[^\x01.;]*\x01", re.I)
SOURCES = [*(APP / "motioncheck").rglob("*.py"), *(APP / "workbench" / "server").rglob("*.py")]
# (words before the value, why it is not a proven number)
NO_PROOF = [
    ("not proven >= ", "says what is not proven: the requirement and the band"),
    ("could not be proven free of interference over stroke ", "a stretch"),
    ("Not proven over stroke ", "a stretch"),
    ("(not proven) against ", "the requirement"),
    ("lies inside the bounding box of ", "a name"), ("overlaps the box of ", "a name"),
    ("allows no overlap with ", "a name"),
    ("seated contact certified (", "a kind of proof"),
    ("the mating pair is not certified at nominal (", "a reason"),
    ("not certified: the reverse traversal", "a verdict"), ("not certified: the proofs are ", "a verdict"),
    ("could not be bound to the declared pair: ", "a reason"), ("each bound must lie in [-", "a limit of the input"),
    ("phase-6 certificate, ", "a verdict and the lines of the nominal check"), ("certificate FAILs: ", "a failure"),
    ("was left out although its bounding boxes are only ", "a gap that is too small: a reason against the bound"),
    ("every ordinary pair was proven clear by its bounding box", "text of the server, given only while it is certified"),
    ("no certified value is shown: ", "a reason"), ("certified margin withheld (", "a reason"),
    ("evaluated profile proves (1 mm/mm bound between consecutive poses", "how a bound is made, and up to which distance the checker measures"),
    ("not proved over its interval (floor ", "the requirement"), ("no two are closer than ", "a measurement of now, by /api/measure: proven here and in no result"),
    ("is not proven: ", "a reason"), ("which proves what the checker's kernel says", "a reason"), ("measured again and proven, it is ", "a verdict"),
    ("the boundary lies in travel [", "a bracket"),
    ("certificate, engagement ", "a measured length"), ("certificate), engagement ", "a measured length"),
    ("so it is no bound for the whole range (", "a method"),
    ("Proven for the whole way: at least ", "text of the exported page (plainpage._between), given only of a current result; rounded down, test_phase19_report.py"),
    ("Proven: at least ", "the same text for what lifts, slides or turns, under the same condition, with where it holds; test_known_issues.py"),
    ("Proven for the whole way, the end stop apart: at least ", "the same text for a check with a declared end stop, under the same condition; test_known_issues.py"),
    ("measured, and not proven, says the command line that wrote this result: ", "names of checks, and that they are not proven"),
]
# pages that only the bare command line writes (motioncheck/words.py decides there): the Workbench writes its own (server/report.py)
PAGES = re.compile(r"</?(?:div|p|td|th|tr|table|span|li|h\d)\b")


def said_by(n):
    """Every text that an expression can give, a formatted value as VALUE; [] when it is none."""
    if isinstance(n, ast.Constant) and isinstance(n.value, str):
        return [n.value]
    if isinstance(n, ast.JoinedStr):
        out = [""]
        for v in n.values:
            more = [v.value] if isinstance(v, ast.Constant) else said_by(v.value) or [VALUE]
            out = [a + b for a in out for b in more][:256]
        return out
    if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
        a, b = said_by(n.left), said_by(n.right)
        return [x + y for x in a or [VALUE] for y in b or [VALUE]][:256] if a or b else []
    return said_by(n.body) + said_by(n.orelse) if isinstance(n, ast.IfExp) else []


def sentences(tree):
    def visit(n):
        texts = said_by(n)
        if texts:
            yield from ((n.lineno, t) for t in texts if VALUE in t)
            return
        for c in ast.iter_child_nodes(n):
            yield from visit(c)
    return list(visit(tree))


def open_ones(text):
    """The words before each proven value of a text that `unsaid` leaves in it."""
    out = []
    for m in PROOF.finditer(text):
        before = text[:m.end() - 1]
        filled = before.replace(VALUE, "x") + "0.1234" + text[m.end():].replace(VALUE, "x")
        if "0.1234" in bounds.unsaid(filled):
            out.append(before.rpartition(VALUE)[2])
    return out


class Register(unittest.TestCase):
    def test_every_sentence_is_known(self):
        unknown, used, known = [], set(), 0
        for p in SOURCES:
            if p.name in ("bounds.py", "words.py"):
                continue
            for line, text in sentences(ast.parse(p.read_text())):
                if PAGES.search(text):
                    continue
                left = open_ones(text)
                known += len(PROOF.findall(text)) - len(left)
                for words in left:
                    k = next((i for i, (w, _why) in enumerate(NO_PROOF) if w in words), None)
                    used.add(k)
                    if k is None:
                        unknown.append(f"{p.relative_to(APP)}:{line}: ...{words[-90:]}<value>")
        self.assertEqual(sorted(set(unknown)), [], "a proven number that no rule of bounds.py takes back (see the top of this file)")
        self.assertGreater(known, 25)
        idle = [w for i, (w, _why) in enumerate(NO_PROOF) if i not in used]
        self.assertEqual(idle, [], "nothing says this any more")

    def test_a_new_sentence_is_seen(self):
        for code, n in (('x = f"the parts are proven to be {d:.4f} mm apart"', 1), ('x = "certified: " + f"{d} mm"', 1), ('x = f"not proven: {why}"', 1),
                        ('x = f"proven >= {d:.4f} mm"', 0), ('x = f"{n} poses"', 0), ('log(f"a {b}: " + (f"guaranteed {c}" if c else ""))', 1)):
            got = [w for _l, t in sentences(ast.parse(code)) for w in open_ones(t)]
            self.assertEqual(len(got), n, (code, got))

    def test_what_the_rules_do(self):
        """0.1234 with 4 decimals stands for up to 0.00005 more, and the rounding of the record before it: what is said again is lower."""
        flat = bounds.Kernel({"again": {"measured_again": 0, "another_answer": 0, "free_form": 0}})
        for text in ("proven >= {} mm over the stroke", "Proven over the whole stroke: >= {} mm, so", "minimum lies in [{}, 0.2] mm", "(lower bound {}); limit",
                     "states a certified bound of {} mm, but", "but its poses prove {} mm", "the least certified margin of the result's pairs ({} mm)",
                     "pruned by bounding box >= {} mm", "certified lower bound {} mm", "(bounding-box bound {} mm)"):
            full = text.format("0.1234")
            self.assertNotIn("0.1234", bounds.unsaid(full), text)
            self.assertIn("(withheld)", bounds.unsaid(full, "(withheld)"))
            low = re.search(re.escape(text.split("{}")[0]) + r"([\d.]+\d)", bounds.said(full, flat))
            self.assertTrue(Decimal("0.1232") < Decimal(low[1]) <= Decimal("0.12335"), (text, low[1]))
        at_most = "the section certificate allows at most 0.1234 mm^3 with shell"                       # an upper bound is rounded up
        self.assertEqual(bounds.said(at_most, flat), at_most.replace("0.1234", "0.12345"))
        self.assertNotIn("0.1234", bounds.unsaid(at_most))
        for text in ("proven >= inf mm", "proven >= n/a mm"):
            self.assertEqual(bounds.said(text, flat), text)
            self.assertNotIn("inf", bounds.unsaid(text))


if __name__ == "__main__":
    unittest.main()
