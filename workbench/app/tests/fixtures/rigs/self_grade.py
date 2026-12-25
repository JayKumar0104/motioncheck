"""Self-check of an engineering page against its result.

    bin/py tests/fixtures/rigs/self_grade.py RESULT.json PAGE.html      # exit 0 clean, 1 problems
"""
from __future__ import annotations

import json
import re
import sys
from html.parser import HTMLParser

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
BLOCKS = ("verdicts", "limiting", "worst-checked", "proved-bound", "suggested-change", "transition", "section")


class _Node:
    __slots__ = ("tag", "attrs", "parent", "children", "text")

    def __init__(self, tag, attrs, parent):
        self.tag, self.attrs, self.parent, self.children, self.text = tag, dict(attrs), parent, [], []

    def all_text(self):
        out = []
        for c in self.children:
            out.append(c if isinstance(c, str) else c.all_text())
        return "".join(out)

    def walk(self):
        for c in self.children:
            if isinstance(c, _Node):
                yield c
                yield from c.walk()

    def ancestor_attr(self, key):
        n = self.parent
        while n is not None:
            if key in n.attrs:
                return n.attrs[key]
            n = n.parent
        return None


class _Tree(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _Node("#root", {}, None)
        self.cur = self.root

    def handle_starttag(self, tag, attrs):
        n = _Node(tag, attrs, self.cur)
        self.cur.children.append(n)
        if tag not in VOID:
            self.cur = n

    def handle_startendtag(self, tag, attrs):
        self.cur.children.append(_Node(tag, attrs, self.cur))

    def handle_endtag(self, tag):
        n = self.cur
        while n is not None and n.tag != tag:
            n = n.parent
        if n is not None and n.parent is not None:
            self.cur = n.parent

    def handle_data(self, data):
        self.cur.children.append(data)


def parse(page):
    t = _Tree()
    t.feed(page)
    t.close()
    return t.root


# ---- (a) paths -----------------------------------------------------------------------------------

_SEG = re.compile(r"([^.\[\]]+)((?:\[[^\]]*\])*)")


def resolve(result, path):
    """Value at PATH; KeyError if it does not resolve. `requirements[<id>]` at the top selects by id;
    other brackets index lists (a non-numeric bracket selects the dict whose id equals it)."""
    cur = result
    pos = 0
    first = True
    while pos < len(path):
        if path[pos] == ".":
            pos += 1
        m = _SEG.match(path, pos)
        if not m:
            raise KeyError(f"bad path at {path[pos:]!r}")
        key, brackets = m.group(1), m.group(2)
        pos = m.end()
        if not isinstance(cur, dict) or key not in cur:
            raise KeyError(f"no key {key!r}")
        cur = cur[key]
        for b in re.findall(r"\[([^\]]*)\]", brackets):
            if not isinstance(cur, list):
                raise KeyError(f"[{b}] on a non-list")
            if (first and key == "requirements") or not re.fullmatch(r"\d+", b):
                hits = [x for x in cur if isinstance(x, dict) and x.get("id") == b]
                if len(hits) != 1:
                    raise KeyError(f"id {b!r}: {len(hits)} matches")
                cur = hits[0]
            else:
                i = int(b)
                if i >= len(cur):
                    raise KeyError(f"index {i} out of range")
                cur = cur[i]
        first = False
    return cur


def _last_key(path):
    return path.rsplit(".", 1)[-1].split("[", 1)[0]


def text_ok(path, value, text):
    """SPEC 3.2: mm 3 decimals, with a sign for margins; verdicts (strings) verbatim."""
    if isinstance(value, bool):
        return text in ("true", "false") and (text == "true") == value
    if isinstance(value, str):
        return text == value
    if isinstance(value, (int, float)):
        try:
            x = float(text)
        except ValueError:
            return False
        last = _last_key(path)
        margin = "margin" in last or "lower_bound" in last or (".margin." in path and last in ("before", "after", "delta"))
        if margin and not text[:1] in "+-":
            return False
        if margin or last.endswith(("_mm", "_uv", "_deg")):
            if not re.fullmatch(r"[+-]?\d+\.\d{3}", text):
                return False
            if "proved" in last or "lower_bound" in last or re.search(r"\.(?:nominal|tolerance)_proved\.", path):       # never above the file's value (review of rc2, W2)
                return value - 1.2e-4 - 1e-3 <= x < value
            return abs(x - value) <= 0.0005 + 1e-9
        return abs(x - value) <= 1e-9 * max(1.0, abs(value))
    return False


# ---- the grade -------------------------------------------------------------------------------------

def grade(result, page):
    problems = []
    root = parse(page)
    nodes = list(root.walk())
    # (a)
    nfields = 0
    for n in nodes:
        if "data-mc-field" not in n.attrs:
            continue
        nfields += 1
        path, raw, text = n.attrs["data-mc-field"], n.attrs.get("data-mc-value"), n.all_text()
        try:
            want = resolve(result, path)
        except KeyError as e:
            problems.append(f"(a) {path}: does not resolve ({e})")
            continue
        try:
            got = json.loads(raw)
        except (TypeError, ValueError):
            problems.append(f"(a) {path}: data-mc-value is not JSON: {raw!r}")
            continue
        if got != want or type(got) is bool and type(want) is not bool:
            problems.append(f"(a) {path}: value {got!r} != JSON {want!r}")
        elif not text_ok(path, want, text):
            problems.append(f"(a) {path}: text {text!r} is not {want!r} formatted")
    if nfields == 0:
        problems.append("(a) no data-mc-field spans")
    # (b), (c), (d)
    cards = {n.attrs["data-mc-requirement"]: n for n in nodes if "data-mc-requirement" in n.attrs}
    cmp = result.get("comparison") if isinstance(result.get("comparison"), dict) else None
    for req in result.get("requirements") or []:
        rid = req.get("id")
        card = cards.get(rid)
        if card is None:
            problems.append(f"(b) {rid}: no element with data-mc-requirement")
            continue
        blocks = {}
        for n in card.walk():
            if "data-mc-block" in n.attrs:
                blocks.setdefault(n.attrs["data-mc-block"], []).append(n)
        tol = req.get("tolerance") if isinstance(req.get("tolerance"), dict) else None
        items = [i for i in req.get("items") or [] if isinstance(i, dict)]
        row = next((r for r in (cmp or {}).get("requirements") or [] if isinstance(r, dict) and r.get("id") == rid), None)
        want = {
            "verdicts": 1,
            "limiting": int(any(i.get("margin_mm") is not None for i in items)),
            "worst-checked": int(tol is not None and tol.get("worst_evaluated") is not None),
            "proved-bound": int(tol is not None and tol.get("proved") is not None),
            "suggested-change": int(any(i.get("status") == "FAIL" for i in items) or (tol is not None and tol.get("verdict") == "FAIL")),
            "transition": int(cmp is not None and row is not None and any(
                (row.get(a) or {}).get("change") == "resolved_failure" for a in ("nominal", "tolerance"))),
            "section": len(req.get("sections") or []),
        }
        for b in BLOCKS:
            if len(blocks.get(b, [])) != want[b]:
                problems.append(f"(b) {rid}: block {b} x{len(blocks.get(b, []))}, expected x{want[b]}")
        for b in set(blocks) - set(BLOCKS):
            problems.append(f"(b) {rid}: unknown block {b}")
        # (c)
        figs = {n.attrs.get("data-mc-section"): n for n in blocks.get("section", [])}
        for k, sec in enumerate(req.get("sections") or []):
            fig = figs.get(sec.get("id"))
            if fig is None or fig.tag != "figure":
                problems.append(f"(c) {rid}: no <figure data-mc-section={sec.get('id')!r}>")
                continue
            svgs = [n for n in fig.walk() if n.tag == "svg"]
            polys = [n for n in fig.walk() if n.tag == "polygon"]
            for part in ("mover", "obstacle"):
                nl = len((sec.get(part) or {}).get("loops") or [])
                np_ = sum(1 for p in polys if p.attrs.get("data-mc-part") == part)
                if nl != np_:
                    problems.append(f"(c) {sec.get('id')}: {np_} {part} polygon(s), {nl} loop(s)")
            pts = sec.get("points") or {}
            for part in ("mover", "obstacle"):
                uv = pts.get(f"{part}_uv")
                cs = [n for n in fig.walk() if n.tag == "circle" and n.attrs.get("data-mc-point") == part]
                if uv is None:
                    if cs:
                        problems.append(f"(c) {sec.get('id')}: {part} circle without a JSON point")
                    continue
                if len(cs) != 1:
                    problems.append(f"(c) {sec.get('id')}: {len(cs)} {part} circle(s)")
                    continue
                cx, cy = float(cs[0].attrs.get("cx", "nan")), float(cs[0].attrs.get("cy", "nan"))
                if not (abs(cx - uv[0]) <= 1e-6 and abs(cy + uv[1]) <= 1e-6):
                    problems.append(f"(c) {sec.get('id')}: {part} circle ({cx}, {cy}) != ({uv[0]}, {-uv[1]})")
            if sec.get("window_mm") and not sec.get("error"):
                if len(svgs) != 1:
                    problems.append(f"(c) {sec.get('id')}: {len(svgs)} svg")
                else:
                    vb = [float(x) for x in svgs[0].attrs.get("viewbox", svgs[0].attrs.get("viewBox", "")).split()]
                    w = sec["window_mm"]
                    exp = [w[0], -w[3], w[2] - w[0], w[3] - w[1]]
                    if len(vb) != 4 or any(abs(a - b) > 1e-6 for a, b in zip(vb, exp)):
                        problems.append(f"(c) {sec.get('id')}: viewBox {vb} != {exp} (SVG y = -v)")
            if sec.get("plane"):
                lab = [n for n in fig.walk() if n.attrs.get("data-mc-field") == f"requirements[{rid}].sections[{k}].plane.label"]
                if not lab:
                    problems.append(f"(c) {sec.get('id')}: plane label is not a field span")
        # (d)
        wc, pb = blocks.get("worst-checked", []), blocks.get("proved-bound", [])
        if wc and pb:
            w, p = wc[0], pb[0]
            if w is p or any(x is p for x in w.walk()) or any(x is w for x in p.walk()):
                problems.append(f"(d) {rid}: worst-checked and proved-bound are not distinct elements")
        for b, label in ((wc, "worst checked scenario"), (pb, "proved full-range bound")):
            if b and label not in b[0].all_text().lower():
                problems.append(f"(d) {rid}: block not labelled {label!r}")
    # (e)
    text = " ".join(root.all_text().split())
    for req in result.get("requirements") or []:
        bases = [req.get("basis")] + [a.get("basis") for a in ((req.get("tolerance") or {}).get("applied") or [])
                                      if isinstance(a, dict)]
        for b in bases:
            if isinstance(b, str) and b.strip() and " ".join(b.split()) not in text:
                problems.append(f"(e) {req.get('id')}: basis not shown: {b!r}")
    # (f)
    low = page.lower()
    if "<script" in low:
        problems.append("(f) <script> present")
    for pat in (r"https?://", r"""(src|href)\s*=\s*["']?//""", r"url\(", r"@import"):
        if re.search(pat, low):
            problems.append(f"(f) external reference: {pat}")
    return problems


def main(argv):
    if len(argv) != 2:
        print(__doc__)
        return 2
    with open(argv[0]) as fh:
        result = json.load(fh)
    with open(argv[1]) as fh:
        page = fh.read()
    problems = grade(result, page)
    for p in problems:
        print(p)
    print("clean" if not problems else f"{len(problems)} problem(s)")
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
