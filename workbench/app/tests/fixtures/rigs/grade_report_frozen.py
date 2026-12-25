#!/usr/bin/env python3
"""Grade a motioncheck engineering-report page against its result JSON.

Written from the specification of the page only (no renderer source was read). Standard library only.

usage: python3 grade_report.py RESULT.json PAGE.html [--key expected_report.json] [--page NAME] [--json OUT.json]

Checks (each line: ok / MISMATCH):
  (a) every <span data-mc-field=PATH data-mc-value=RAW>text</span>: PATH resolves in RESULT; json(RAW) equals that
      value; text is the value formatted: mm values with 3 decimals (margins with a sign, "+0.275"), verdicts and other
      strings verbatim. A trailing unit ("mm", "°", "deg") after the number is tolerated. Numbers that are not
      lengths (angles, counts) may use any plain rendering of the same value.
  (b) per requirement, each block (data-mc-block) present exactly when SPEC 3.2 says (from RESULT).
  (c) one <figure data-mc-section=ID> per sections[] entry; polygons per part = loop counts; circle points equal
      (u, -v) of points.*_uv within 1e-6; an svg viewBox; the plane label shown as a data-mc-field span.
  (d) worst-checked and proved-bound are distinct (neither contains the other) and labelled "worst checked scenario"
      / "proved full-range bound"; worst-checked says it is a realized combination and an upper bound.
  (e) every requirement's basis and every applied tolerance's basis text appears on the page.
  (f) no <script> element, no external URL (http:, https:, ftp:, protocol-relative //, file:) in any attribute,
      style or text reference (href/src/xlink:href/url()/@import).
  key facts (--key): per page name (default: PAGE file stem), required/forbidden blocks, section roles with their
      plane axis and coordinate range, extra texts.
A block belongs to the requirement whose id is named by the nearest enclosing data-mc-requirement attribute, or else
by the data-mc-field paths inside it (requirements[<id>]...).
Exit 1 on any MISMATCH, 0 otherwise, 2 on usage errors.
"""
import argparse
import html
import json
import math
import os
import re
import sys
from html.parser import HTMLParser

VERDICTS = {"PASS", "FAIL", "INCONCLUSIVE"}
BLOCKS = ["verdicts", "limiting", "worst-checked", "proved-bound", "suggested-change", "fix-verified", "section"]
DELTA = 0.005
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}


class Node:
    def __init__(self, tag, attrs, parent):
        self.tag, self.attrs, self.parent = tag, dict(attrs), parent
        self.children, self.text = [], []

    def all_text(self):
        out = list(self.text)
        for c in self.children:
            out.append(c.all_text())
        return " ".join(out)

    def walk(self):
        yield self
        for c in self.children:
            yield from c.walk()

    def ancestors(self):
        p = self.parent
        while p is not None:
            yield p
            p = p.parent

    def contains(self, other):
        return any(a is self for a in other.ancestors())


class Tree(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#root", [], None)
        self.cur = self.root
        self.raw_text = []

    def handle_starttag(self, tag, attrs):
        n = Node(tag, attrs, self.cur)
        self.cur.children.append(n)
        if tag not in VOID:
            self.cur = n

    def handle_startendtag(self, tag, attrs):
        self.cur.children.append(Node(tag, attrs, self.cur))

    def handle_endtag(self, tag):
        n = self.cur
        while n is not None and n.tag != tag:
            n = n.parent
        if n is not None and n.parent is not None:
            self.cur = n.parent

    def handle_data(self, data):
        self.cur.text.append(data)
        self.raw_text.append(data)


MISSING = object()


def parse_path(p):
    segs = []
    for part in p.split("."):
        m = re.match(r"^([^\[\]]*)((?:\[[^\]]*\])*)$", part)
        if not m:
            return None
        if m.group(1):
            segs.append(("key", m.group(1)))
        for sel in re.findall(r"\[([^\]]*)\]", m.group(2)):
            segs.append(("idx", sel))
    return segs


def resolve(data, path):
    segs = parse_path(path)
    if segs is None:
        return MISSING
    cur = data
    for kind, s in segs:
        if kind == "key":
            if not isinstance(cur, dict) or s not in cur:
                return MISSING
            cur = cur[s]
        else:
            if not isinstance(cur, list):
                return MISSING
            if re.fullmatch(r"-?\d+", s):
                i = int(s)
                if not -len(cur) <= i < len(cur):
                    return MISSING
                cur = cur[i]
            else:
                hits = [e for e in cur if isinstance(e, dict) and any(e.get(k) == s for k in ("id", "alias", "key", "role"))]
                if len(hits) != 1:
                    return MISSING
                cur = hits[0]
    return cur


def last_key(path):
    keys = [s for k, s in (parse_path(path) or []) if k == "key"]
    return keys[-1] if keys else ""


def is_mm(path):
    k = last_key(path)
    return k.endswith("_mm") or k.endswith("_mm_") or k in ("gap_mm", "profile_mm", "requirement_mm")


def is_margin(path):
    return "margin" in last_key(path)


def num_texts(v):
    out = {str(v), repr(v), "%g" % v, "%.3f" % v, "%+.3f" % v, "%.2f" % v, "%.1f" % v, "%.4f" % v, "%+g" % v}
    if float(v).is_integer():
        out.add(str(int(v)))
    return out


UNIT = r"\s*(mm|°|deg|degrees)?"


def text_ok(path, v, text):
    t = " ".join(text.split())
    if isinstance(v, bool):
        return t.lower() in ("true", "false", "yes", "no", "complete", "incomplete", "not complete") or t == str(v)
    if isinstance(v, (int, float)):
        m = re.fullmatch(r"([+\-−]?\d[\d.]*(?:e[+\-]?\d+)?)" + UNIT, t)
        if not m:
            return False
        body = m.group(1).replace("−", "-")
        if is_mm(path):
            want = "%+.3f" % v if is_margin(path) else None
            if want:
                return body == want
            return body in ("%.3f" % v, "%+.3f" % v)
        return body in num_texts(v)
    if v is None:
        return t.lower() in ("null", "none", "n/a", "—", "-", "")
    if isinstance(v, str):
        return t == v or html.unescape(t) == v
    return t == json.dumps(v)


def eq_json(a, b):
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b or a == b and type(a) is type(b)
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b or abs(a - b) <= 1e-12 * max(1.0, abs(a), abs(b))
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(eq_json(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(eq_json(a[k], b[k]) for k in a)
    return a == b


class Report:
    def __init__(self):
        self.rows = []

    def add(self, check, ok, detail):
        self.rows.append((check, "ok" if ok else "MISMATCH", detail))

    def bad(self):
        return [r for r in self.rows if r[1] != "ok"]


def req_of(node):
    for a in [node] + list(node.ancestors()):
        r = a.attrs.get("data-mc-requirement")
        if r:
            return r
    ids = set()
    for n in node.walk():
        f = n.attrs.get("data-mc-field")
        if f:
            m = re.match(r"^requirements\[([^\]]+)\]", f)
            if m:
                ids.add(m.group(1))
    return ids.pop() if len(ids) == 1 else (None if not ids else "AMBIGUOUS:" + ",".join(sorted(ids)))


def norm(s):
    return " ".join(html.unescape(s).split()).lower()


def has_value(x):
    return x is not None and x is not MISSING


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("result")
    ap.add_argument("page")
    ap.add_argument("--key")
    ap.add_argument("--page", dest="page_name")
    ap.add_argument("--json", dest="json_out")
    a = ap.parse_args()
    try:
        res = json.load(open(a.result))
        src = open(a.page, encoding="utf-8").read()
    except (OSError, ValueError) as e:
        print("cannot read inputs: %s" % e)
        return 2
    tree = Tree()
    tree.feed(src)
    tree.close()
    nodes = list(tree.root.walk())
    R = Report()
    reqs = res.get("requirements") or []
    page_text = norm(" ".join(tree.raw_text))

    # (a) fields
    fields = [n for n in nodes if "data-mc-field" in n.attrs]
    nbad = 0
    for n in fields:
        p, raw, txt = n.attrs.get("data-mc-field"), n.attrs.get("data-mc-value"), n.all_text()
        v = resolve(res, p)
        problems = []
        if v is MISSING:
            problems.append("path not in result")
        if raw is None:
            problems.append("no data-mc-value")
        else:
            try:
                rv = json.loads(raw)
                if v is not MISSING and not eq_json(rv, v):
                    problems.append("data-mc-value %s != result %s" % (raw[:60], json.dumps(v)[:60]))
            except ValueError:
                problems.append("data-mc-value is not JSON: %r" % raw[:60])
        if v is not MISSING and not text_ok(p, v, txt):
            problems.append("text %r is not %s formatted" % (" ".join(txt.split())[:40], json.dumps(v)[:40]))
        if problems:
            nbad += 1
            R.add("(a) field", False, "%s: %s" % (p, "; ".join(problems)))
    R.add("(a) fields", nbad == 0 and len(fields) > 0, "%d spans, %d bad" % (len(fields), nbad))

    # blocks by requirement
    blocks = [n for n in nodes if "data-mc-block" in n.attrs]
    by_req = {}
    for b in blocks:
        r = req_of(b)
        if r is None or str(r).startswith("AMBIGUOUS"):
            R.add("(b) block owner", False, "block %s belongs to no single requirement (%s)" % (b.attrs["data-mc-block"], r))
            continue
        by_req.setdefault(r, {}).setdefault(b.attrs["data-mc-block"], []).append(b)
        if b.attrs["data-mc-block"] not in BLOCKS:
            R.add("(b) block name", False, "unknown block %r" % b.attrs["data-mc-block"])
    comparison = res.get("comparison")
    cmp_rows = {}
    if isinstance(comparison, dict):
        for cr in comparison.get("requirements") or []:
            cmp_rows[cr.get("id")] = cr
    for q in reqs:
        rid = q.get("id")
        have = by_req.get(rid, {})
        tol = q.get("tolerance") or {}
        items = q.get("items") or []
        want = {
            "verdicts": True,
            "limiting": any(has_value(i.get("margin_mm")) for i in items),
            "worst-checked": has_value(tol.get("worst_evaluated")),
            "proved-bound": has_value(tol.get("proved")),
            "suggested-change": any(i.get("status") == "FAIL" for i in items) or tol.get("verdict") == "FAIL",
        }
        row = cmp_rows.get(rid) or {}
        resolved = any((row.get(k) or {}).get("change") == "resolved_failure" for k in ("nominal", "tolerance"))
        for blk, w in want.items():
            n = len(have.get(blk, []))
            R.add("(b) %s %s" % (rid, blk), (n == 1) if w else (n == 0), "%d present, %s" % (n, "required" if w else "must be absent"))
        nfv = len(have.get("fix-verified", []))
        if comparison and resolved:
            ok = nfv == 1 and "fix verified by rerunning the same requirement on" in norm(have["fix-verified"][0].all_text())
            R.add("(b) %s fix-verified" % rid, ok, "%d present; resolved_failure: must say 'fix verified by rerunning the same requirement on'" % nfv)
        elif comparison:
            ok = nfv <= 1 and all("not verified" in norm(b.all_text()) and "fix verified by" not in norm(b.all_text())
                                   for b in have.get("fix-verified", []))
            R.add("(b) %s fix-verified" % rid, ok, "%d present; comparison without resolved_failure: absent, or 'not verified'" % nfv)
        else:
            R.add("(b) %s fix-verified" % rid, nfv == 0, "%d present; no comparison: must be absent" % nfv)
        secs = q.get("sections") or []
        R.add("(b) %s section blocks" % rid, len(have.get("section", [])) == len(secs),
              "%d section blocks for %d sections" % (len(have.get("section", [])), len(secs)))
        # block contents
        if want["verdicts"] and have.get("verdicts"):
            paths = {n.attrs.get("data-mc-field") for n in have["verdicts"][0].walk()}
            need = ["requirements[%s].verdict" % rid] + (["requirements[%s].tolerance.verdict" % rid] if tol else [])
            R.add("(b) %s verdicts shows verdicts" % rid, all(p in paths for p in need), "needs spans %s" % need)
        if want["suggested-change"] and have.get("suggested-change"):
            corr = [i.get("correction") for i in items if i.get("correction")] + \
                   [i.get("correction") for i in (tol.get("items") or []) if i.get("correction")]
            bt = norm(have["suggested-change"][0].all_text())
            R.add("(b) %s suggested-change shows a correction text" % rid, any(norm(c) in bt for c in corr),
                  "%d correction texts in the result" % len(corr))
        # (d)
        wc, pb = have.get("worst-checked", []), have.get("proved-bound", [])
        if wc:
            t = norm(wc[0].all_text())
            R.add("(d) %s worst-checked labelled" % rid, "worst checked scenario" in t and "upper bound" in t
                  and ("realized" in t or "realised" in t), "needs 'worst checked scenario', 'realized', 'upper bound'")
            paths = {n.attrs.get("data-mc-field") for n in wc[0].walk()}
            base = "requirements[%s].tolerance.worst_evaluated" % rid
            scen = (tol.get("worst_evaluated") or {}).get("scenario") or {}
            need = [base + ".margin_mm", base + ".item"] + ["%s.scenario.%s.%s" % (base, t_id, k) for t_id, d in scen.items()
                                                             if isinstance(d, dict) for k in d]
            miss = [p for p in need if p not in paths]
            R.add("(d) %s worst-checked shows margin, item, every scenario value" % rid, not miss, "missing %s" % miss[:4])
        if pb:
            t = norm(pb[0].all_text())
            R.add("(d) %s proved-bound labelled" % rid, "proved full-range bound" in t, "needs 'proved full-range bound'")
            paths = {n.attrs.get("data-mc-field") for n in pb[0].walk()}
            base = "requirements[%s].tolerance.proved" % rid
            need = [base + ".margin_lower_bound_mm", base + ".complete"] + ([base + ".method"] if (tol.get("proved") or {}).get("method") else [])
            miss = [p for p in need if p not in paths and not (p.endswith("margin_lower_bound_mm") and (tol.get("proved") or {}).get("margin_lower_bound_mm") is None)]
            R.add("(d) %s proved-bound shows bound, complete, method" % rid, not miss, "missing %s" % miss)
        if wc and pb:
            R.add("(d) %s worst-checked and proved-bound distinct" % rid,
                  wc[0] is not pb[0] and not wc[0].contains(pb[0]) and not pb[0].contains(wc[0]), "separate elements")
        # (c) figures
        figs = {n.attrs.get("data-mc-section"): n for n in nodes if n.tag == "figure" and "data-mc-section" in n.attrs}
        for si, s in enumerate(secs):
            sid = s.get("id")
            f = figs.get(sid)
            if f is None:
                R.add("(c) %s figure %s" % (rid, sid), False, "no <figure data-mc-section=%r>" % sid)
                continue
            probs = []
            svgs = [n for n in f.walk() if n.tag == "svg"]
            if len(svgs) != 1 or not svgs[0].attrs.get("viewbox") and not svgs[0].attrs.get("viewBox"):
                probs.append("needs one <svg> with a viewBox")
            for part in ("mover", "obstacle"):
                loops = ((s.get(part) or {}).get("loops")) or []
                polys = [n for n in f.walk() if n.tag == "polygon" and n.attrs.get("data-mc-part") == part]
                if len(polys) != len(loops):
                    probs.append("%s: %d polygons for %d loops" % (part, len(polys), len(loops)))
                pts = (s.get("points") or {}).get(part + "_uv")
                circ = [n for n in f.walk() if n.tag == "circle" and n.attrs.get("data-mc-point") == part]
                if pts is not None:
                    try:
                        okc = len(circ) == 1 and abs(float(circ[0].attrs["cx"]) - pts[0]) <= 1e-6 and \
                            abs(float(circ[0].attrs["cy"]) + pts[1]) <= 1e-6
                    except (KeyError, ValueError):
                        okc = False
                    if not okc:
                        probs.append("%s point circle != (u, -v) %s" % (part, pts))
            labs = [n for n in f.walk() if n.attrs.get("data-mc-field", "").endswith("sections[%d].plane.label" % si)
                    or n.attrs.get("data-mc-field") == "requirements[%s].sections[%s].plane.label" % (rid, sid)]
            if not labs:
                probs.append("plane label span requirements[%s].sections[%d].plane.label missing" % (rid, si))
            R.add("(c) %s figure %s" % (rid, sid), not probs, "; ".join(probs) or "polygons, points, label ok")
        # (e)
        texts = ([q.get("basis")] if q.get("basis") else []) + [t.get("basis") for t in (tol.get("applied") or []) if t.get("basis")]
        miss = [t for t in texts if norm(t) not in page_text]
        R.add("(e) %s basis texts" % rid, not miss, "%d basis texts, missing %s" % (len(texts), miss[:3]))
    nfig = sum(len(q.get("sections") or []) for q in reqs)
    allfigs = [n for n in nodes if n.tag == "figure" and "data-mc-section" in n.attrs]
    R.add("(c) figure count", len(allfigs) == nfig, "%d figures for %d sections" % (len(allfigs), nfig))

    # (f)
    scripts = [n for n in nodes if n.tag == "script"]
    ext = []
    pat = re.compile(r"^\s*(https?:|ftp:|file:|//)", re.I)
    for n in nodes:
        for k, v in n.attrs.items():
            if v is None:
                continue
            if k.startswith("on"):
                ext.append("event handler %s" % k)
            if k in ("href", "src", "xlink:href", "action", "srcset", "poster", "data", "background") and pat.search(v):
                ext.append("%s=%s" % (k, v[:60]))
            if k == "style" and re.search(r"url\(\s*['\"]?\s*(https?:|ftp:|file:|//)", v, re.I):
                ext.append("style url")
            if k in ("href", "src", "xlink:href") and v.strip().lower().startswith("javascript:"):
                ext.append("javascript: URL")
    for n in nodes:
        if n.tag == "style" and re.search(r"(url\(\s*['\"]?\s*(https?:|ftp:|file:|//)|@import)", n.all_text(), re.I):
            ext.append("<style> external reference")
    R.add("(f) no <script>", not scripts, "%d script elements" % len(scripts))
    R.add("(f) no external URL", not ext, "; ".join(ext[:5]) or "none")

    # key facts
    if a.key:
        key = json.load(open(a.key))
        name = a.page_name or os.path.splitext(os.path.basename(a.page))[0]
        facts = (key.get("pages") or {}).get(name)
        if facts is None:
            R.add("key page", False, "no facts for page %r in %s" % (name, a.key))
        else:
            for rid, blks in (facts.get("blocks_required") or {}).items():
                for b in blks:
                    R.add("key %s %s required" % (rid, b), len(by_req.get(rid, {}).get(b, [])) >= 1, "")
            for rid, blks in (facts.get("blocks_forbidden") or {}).items():
                for b in blks:
                    R.add("key %s %s absent" % (rid, b), len(by_req.get(rid, {}).get(b, [])) == 0, "")
            for rid, specs in (facts.get("sections") or {}).items():
                q = next((x for x in reqs if x.get("id") == rid), {})
                for sp in specs:
                    hits = [s for s in (q.get("sections") or []) if s.get("role") == sp["role"]]
                    ok, det = False, "no section with role %s" % sp["role"]
                    for s in hits:
                        lab = ((s.get("plane") or {}).get("label")) or ""
                        m = re.fullmatch(r"\s*([XYZ])\s*=\s*([+\-−]?\d+(?:\.\d+)?)\s*", lab)
                        nv = (s.get("plane") or {}).get("normal") or []
                        if m:
                            val = float(m.group(2).replace("−", "-"))
                            axis_ok = m.group(1) == sp["axis"]
                            idx = "XYZ".index(sp["axis"])
                            nrm_ok = len(nv) == 3 and abs(abs(nv[idx]) - 1) < 1e-9
                            ok = axis_ok and nrm_ok and sp["lo"] <= val <= sp["hi"]
                            det = "label %r normal %s (key %s in [%g, %g])" % (lab, nv, sp["axis"], sp["lo"], sp["hi"])
                            if ok:
                                break
                        else:
                            det = "label %r is not 'A = v'" % lab
                    if sp.get("optional") and not hits:
                        continue
                    R.add("key %s section %s" % (rid, sp["role"]), ok, det)
            for t in facts.get("texts") or []:
                R.add("key text", norm(t) in page_text, repr(t))
            for rid, flds in (facts.get("fields_in_block") or {}).items():
                for blk, prefixes in flds.items():
                    paths = [n.attrs.get("data-mc-field", "") for b in by_req.get(rid, {}).get(blk, []) for n in b.walk()]
                    for pre in prefixes:
                        R.add("key %s %s shows %s" % (rid, blk, pre), any(p.startswith(pre) for p in paths), "")

    for c, st, d in R.rows:
        if st != "ok" or c.startswith(("(a) fields", "(c) figure count", "(f)")) or not c.startswith("(a) field"):
            print("%-9s %-62s %s" % (st, c, d))
    bad = R.bad()
    print("\nchecks: %d   mismatches: %d" % (len(R.rows), len(bad)))
    if a.json_out:
        json.dump([{"check": c, "status": s, "detail": d} for c, s, d in R.rows], open(a.json_out, "w"), indent=1)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
