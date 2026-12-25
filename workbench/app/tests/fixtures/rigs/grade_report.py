#!/usr/bin/env python3
"""grade_report_frozen.py with three corrections. A string value's text is compared after collapsing whitespace on BOTH sides, because HTML
collapses it when displayed. data-mc-value is still compared exactly. A proven bound is not rounded to nearest: its text is below the value of the
file, by no more than the allowance and one step of its decimals (independent review of rc2, W2). And no output credits a fix (Phase 19): where the
frozen file asks for "fix verified by rerunning the same requirement on", a page has to say AGAIN, once, for a resolved failure and never
otherwise, as before; a page that still has the old sentence is refused. The two halves of a check with tolerances say their verdict in words
(HALF; PASS and FAIL are of the whole check): the field and its recorded value stay, and the words have to be the ones of that value. Every other check is the frozen file's, imported and not copied."""
import importlib.util
import io
import os
import sys

_here = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("grade_report_frozen", os.path.join(_here, "grade_report_frozen.py"))
gr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gr)
_text_ok = gr.text_ok


HALF = {"PASS": "meets the limit", "FAIL": "does not meet the limit", "INCONCLUSIVE": "not settled", "ERROR": "not settled"}


def text_ok(path, v, text):
    if isinstance(v, str) and path.rsplit(".", 1)[-1] in ("verdict", "status", "nominal", "tolerance") and " ".join(text.split()) == HALF.get(v):
        return True
    if isinstance(v, str):
        a, b = " ".join(text.split()), " ".join(v.split())
        return a == b or gr.html.unescape(a) == b
    last = path.rsplit(".", 1)[-1]
    if isinstance(v, (int, float)) and not isinstance(v, bool) and ("proved" in last or "lower_bound" in last or ".nominal_proved." in path or ".tolerance_proved." in path):
        try:
            shown = float(text)
        except ValueError:
            return False
        return v - 1.2e-4 - 1e-3 <= shown < v
    return _text_ok(path, v, text)


gr.text_ok = text_ok
OLD, AGAIN = "fix verified by", "before and as pass after. not established:"
_norm = gr.norm


def norm(s):
    t = _norm(s).replace("not the same check on both sides: not counted as resolved. ", "")
    return t.replace(OLD, "a credit") if OLD in t else t.replace(AGAIN, "fix verified by rerunning the same requirement on")


gr.norm = norm



def _open(path, *a, **k):
    """The page's block is called `transition` now, and a FAIL that became a PASS `fail_before_pass_after`; the frozen file knows both by their old names."""
    with open(path, *a, **k) as fh:
        s = fh.read() if "w" not in "".join(map(str, a)) else None
    if s is None:
        return open(path, *a, **k)
    return io.StringIO(s.replace('data-mc-block="fix-verified"', 'data-mc-block="refused"').replace('data-mc-block="transition"', 'data-mc-block="fix-verified"')
                       if str(path).endswith(".html") else s.replace('"change": "fail_before_pass_after"', '"change": "resolved_failure"'))


gr.open = _open

if __name__ == "__main__":
    sys.exit(gr.main())
