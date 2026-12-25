"""motioncheck pair: tie a mechanical result and a Circuitique result to one design revision (phase5/SPEC.md 4.4).

    motioncheck pair --design-revision ID --mechanical RESULT.json --electrical CIRCUITIQUE.json
                     [--out PAIR.json] [--html PAIR.html]

Writes {"kind": "motioncheck.design_pair", "schema": 1, "design_revision", "mechanical": {"file", "sha256",
"design_revision", "verdict", "inputs": [{"role", "slot", "file", "sha256"}]}, "electrical": {"file", "sha256",
"tool", "tool_version", "result", "finding_count", "design_revision", "files": [Circuitique identity files:
{"path", "sha256", "bytes", "role"}], "scope"}, "consistent", "problems": [...], "notes": [...]}.

The two verdicts are shown side by side and never combined: there is no pair verdict. The pair is
consistent when the mechanical result's design_revision equals ID, the electrical result's design
revision (when it states one) equals ID, and both files are results of the expected kinds.
Exit 0 consistent, 3 not consistent, 2 usage error (a file cannot be read).
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import sys

from . import scope, words

KIND = "motioncheck.design_pair"
PROJECT_KIND = "motioncheck.project_result"


def _d(x):
    return x if isinstance(x, dict) else {}


def _load(path):
    with open(path, "rb") as fh:
        raw = fh.read()
    return json.loads(raw), hashlib.sha256(raw).hexdigest()


def pair(design_revision, mech_path, elec_path):
    mech, msha = _load(mech_path)
    mech = words.of_file(mech)
    elec, esha = _load(elec_path)
    problems, notes = [], []
    if not isinstance(mech, dict) or mech.get("kind") != PROJECT_KIND:
        problems.append(f"{mech_path} is not a motioncheck project result (kind {_d(mech).get('kind')!r})")
        mech = _d(mech)
    mdr = mech.get("design_revision")
    if mdr is None:
        problems.append("the mechanical result states no design_revision ([project] design_revision or --design-revision "
                        "when it was checked)")
    elif mdr != design_revision:
        problems.append(f"the mechanical result is for design revision {mdr!r}, not {design_revision!r}")
    elec = _d(elec)
    ident = _d(elec.get("identity"))
    if "result" not in elec or not ident:
        problems.append(f"{elec_path} is not a Circuitique check result (it needs `result` and an `identity` block)")
    edr = elec.get("design_revision", ident.get("design_revision"))
    if edr is not None and edr != design_revision:
        problems.append(f"the electrical result is for design revision {edr!r}, not {design_revision!r}")
    elif edr is None:
        notes.append("the Circuitique result states no design revision: the pairing rests on the identifier given here "
                     "and on the file hashes below")
    if not ident.get("files"):
        notes.append("the Circuitique identity block lists no files")
    v = _d(mech.get("verdict"))
    left = [f"{i}: {scope.left(s)}" for i, s in scope.of_result(mech) if scope.left(s)]       # a verdict that is silent about a part reads as if it covered it
    out = {
        "kind": KIND, "schema": 1, "design_revision": design_revision,
        "mechanical": {"file": os.path.abspath(mech_path), "sha256": msha, "design_revision": mdr,
                       "verdict": {k: v.get(k) for k in ("overall", "nominal", "tolerance", "procedures", "checker_verdict", "checker_nominal", "checker_tolerance") if k in v},
                       "project": {"file": _d(mech.get("project")).get("file"), "sha256": _d(mech.get("project")).get("sha256")},
                       "inputs": [{"role": _d(i).get("role"), "slot": _d(i).get("slot"), "file": _d(i).get("file"),
                                   "sha256": _d(i).get("sha256")} for i in mech.get("inputs") or []],
                       **({"not_checked": left} if left else {}),
                       **({"not_proven": mech["not_proven"]} if mech.get("not_proven") else {})},
        "electrical": {"file": os.path.abspath(elec_path), "sha256": esha,
                       "tool": ident.get("tool") or elec.get("tool"), "tool_version": ident.get("tool_version") or elec.get("tool_version"),
                       "command": elec.get("command"), "result": elec.get("result"), "finding_count": elec.get("finding_count"),
                       "design_revision": edr, "created_utc": ident.get("created_utc"),
                       "files": [{"path": _d(f).get("path"), "sha256": _d(f).get("sha256"), "bytes": _d(f).get("bytes"),
                                  "role": _d(f).get("role")} for f in ident.get("files") or []],
                       "scope": elec.get("scope")},
        "consistent": not problems, "problems": problems, "notes": notes,
        "verdicts_combined": False,
        "note": "the mechanical and electrical verdicts are reported side by side; they are never combined",
    }
    return out


def render(p):
    """One offline HTML page for a pair."""
    from .project_report import _page
    e = lambda s: html.escape("" if s is None else str(s), quote=True)   # noqa: E731
    m, el = p["mechanical"], p["electrical"]
    cls = lambda v: v if v in ("PASS", "FAIL", "INCONCLUSIVE") else "NA"   # noqa: E731
    mrows = "".join(f'<tr><td>{e(i["role"])} (@{e(i["slot"])})</td><td><code>{e(i["file"])}</code></td>'
                    f'<td><code>{e(i["sha256"])}</code></td></tr>' for i in m["inputs"])
    erows = "".join(f'<tr><td>{e(f["role"])}</td><td><code>{e(f["path"])}</code></td><td><code>{e(f["sha256"])}</code></td>'
                    f'<td>{e(f["bytes"])}</td></tr>' for f in el["files"])
    mv = m.get("verdict") or {}
    body = (f'<div class="card"><h1><span class="badge {"PASS" if p["consistent"] else "INCONCLUSIVE"}">'
            f'{"consistent" if p["consistent"] else "not consistent"}</span>design revision {e(p["design_revision"])}</h1>'
            f'<p class="muted">{e(p["note"])}.</p>'
            + ("<ul>" + "".join(f'<li class="neg">{e(x)}</li>' for x in p["problems"]) + "</ul>" if p["problems"] else "")
            + ("<ul class=\"muted\">" + "".join(f"<li>{e(x)}</li>" for x in p["notes"]) + "</ul>" if p["notes"] else "")
            + '</div><div class="card"><h2>Mechanical (motioncheck)</h2>'
            f'<p><span class="badge {cls(mv.get("overall"))}">{e(mv.get("overall"))}</span> {e("(" + words.note(words.doubtful(m)) + ") " if m.get("not_proven") else "")}design revision '
            f'<b>{e(m["design_revision"] or "not stated")}</b></p>'
            + ("<p><b>Not checked:</b></p><ul>" + "".join(f"<li>{e(x)}</li>" for x in m["not_checked"]) + "</ul>" if m.get("not_checked") else "") +
            f'<p class="muted">result <code>{e(m["file"])}</code> sha256 <code>{e(m["sha256"])}</code></p>'
            f'<table><tr><th>input</th><th>file</th><th>sha256</th></tr>{mrows}</table></div>'
            '<div class="card"><h2>Electrical (Circuitique)</h2>'
            f'<p><span class="badge {cls(el.get("result"))}">{e(el.get("result"))}</span> {e(el.get("tool"))} '
            f'{e(el.get("tool_version"))}, {e(el.get("finding_count"))} finding(s), created {e(el.get("created_utc"))}</p>'
            f'<p class="muted">result <code>{e(el["file"])}</code> sha256 <code>{e(el["sha256"])}</code></p>'
            f'<table><tr><th>role</th><th>file</th><th>sha256</th><th>bytes</th></tr>{erows}</table>'
            + (f'<p class="muted">{e(el.get("scope"))}</p>' if el.get("scope") else "") + '</div>')
    return _page(f"design pair {p['design_revision']}", body)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="motioncheck pair", description="Pair a mechanical project result with a "
                                 "Circuitique result for one design revision. The verdicts are never combined.")
    ap.add_argument("--design-revision", required=True, metavar="ID")
    ap.add_argument("--mechanical", required=True, metavar="RESULT.json")
    ap.add_argument("--electrical", required=True, metavar="CIRCUITIQUE.json")
    ap.add_argument("--out", metavar="PAIR.json")
    ap.add_argument("--html", metavar="PAIR.html")
    a = ap.parse_args(argv)
    try:
        p = pair(a.design_revision, a.mechanical, a.electrical)
    except (OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    m, el = p["mechanical"], p["electrical"]
    print(f"design revision {p['design_revision']}: {'consistent' if p['consistent'] else 'NOT consistent'}")
    names = words.doubtful(m)
    print(f"  mechanical: {words.verdict(_d(m['verdict']).get('overall'), names)} (design revision {m['design_revision']}) {m['file']}")
    for x in m.get("not_checked") or []:
        print(f"    not checked, {x}")
    print(f"  electrical: {el['result']} ({el['tool']} {el['tool_version']}) {el['file']}")
    for x in p["problems"]:
        print(f"  problem: {x}")
    for x in p["notes"]:
        print(f"  note: {x}")
    for x in [words.note(names)] if names else []:
        print(f"  {x}")
    print("  the two verdicts are never combined")
    for path, data in ((a.out, json.dumps(words.texts(p), indent=1)), (a.html, words.out(render(p), p, base=os.path.dirname(os.path.abspath(a.html))) if a.html else None)):
        if path:
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(data)
    return 0 if p["consistent"] else 3


if __name__ == "__main__":
    sys.exit(main())
