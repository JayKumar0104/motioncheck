"""What this command line may call proven, and what it says of a fix (Phase 19).

The checker takes the distance of two parts, and the box around one, from the geometry kernel. Between flat faces and straight edges
the distance is a closed form, and what the search along a motion makes of it is a proof. For everything else the kernel looks for the
closest place and can miss it (by millimetres at cones, rings and free-form faces), and its box around a tilted ring can be too small.
A PASS of such a pair can be wrong, and the checker's own words for it are "proven". The Workbench repeats every check with a referee
(workbench/server/prove.py), and motioncheck-core searches such pairs itself. A run from this command line does neither.

So every solid that is loaded is looked at once (`watch`), and a PASS that rests on such a pair is no PASS here: `qualify` makes it INCONCLUSIVE in the result itself, before
anything is written, printed, archived or compared, so that every surface says the same (audit of rc3: a ring that cuts 1.376 mm into a plate was called PASS, with a footnote). The checker's
own word is kept beside it under a name that says so (`checker_verdict` and the like), what it calls a proof and a proven margin goes the same way, the check has the reason
`not_proven`, and the field `not_proven` of the result names the checks and the parts. A FAIL stays one: two real points are closer than allowed. The exit code is 3. In the sentences of the checker about
such a check nothing is called proven, proved or certified (`said`, `html`); a note says why, and what to use (`note`). A check of flat parts alone keeps its verdict and its words, also beside one
with curved parts. (A hole pattern is told from the axes and radii of its cylinders, not from a closest place.) A result that is read from a file (report, compare, pair, a baseline) is qualified
in the same way when it is read. What a user typed is never rewritten (`_typed`): the qualification stands apart from it.

This is so for the bare command line alone: __main__.py calls `watch` when the environment has no RUN_TWICE, which the Workbench sets for its own
checks and comparisons (server/channel.py, child_env). Its second run decides what is proven there, and nothing of its protocol changes:
result file, exit code and log are the checker's. Without `watch` every function here leaves things as they are.

Verified-fix claims are off in this version: a comparison holds none and says what is not established (transitions.py). `fixes` takes the words of
one out of the texts of earlier results."""
from __future__ import annotations

import os
import re

from . import bounds, enough, scope, transitions

RUN_TWICE = "MOTIONCHECK_RUN_TWICE"
_solids = {}                                    # SHA-256 of a STEP file -> {path of the solid: is it curved?}
_slots = {}                                     # the same by "@INPUT:path", as the lines of a run name a solid
_watching = False
_bare = False                                   # does this process print for the bare command line? (print_low; with or without `watch`)
_last = None                                    # the result of this run, for the exit code


def curved(shape):
    """Has it a face that is not flat, or an edge that is not straight?"""
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Line, GeomAbs_Plane
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    as_edge, as_face = (getattr(TopoDS, k + "_s", None) or getattr(TopoDS, k) for k in ("Edge", "Face"))
    e = TopExp_Explorer(shape, TopAbs_FACE)
    while e.More():
        if BRepAdaptor_Surface(as_face(e.Current()), False).GetType() != GeomAbs_Plane:
            return True
        e.Next()
    e = TopExp_Explorer(shape, TopAbs_EDGE)
    while e.More():
        if not BRep_Tool.Degenerated_s(as_edge(e.Current())) and BRepAdaptor_Curve(as_edge(e.Current())).GetType() != GeomAbs_Line:
            return True
        e.Next()
    return False


def watch():
    """From now on, remember of every solid that the loader hands over whether it is curved, and let every project result say what is not
    proven of it before it is written, archived or printed. For the bare command line: called before the checker is imported any further."""
    global _watching
    if _watching or os.environ.get(RUN_TWICE):
        return
    from . import project, step_loader
    load, run = step_loader.load_step, project.run_project

    def run_project(prj, *, baseline=None, **more):
        if more.get("progress"):
            more["progress"] = progress(more["progress"])
        return record(run(prj, baseline=baseline, **more), baseline, more.get("baseline_file"))
    project.run_project = run_project
    write = project._write
    project._write = lambda path, res: write(path, texts(res))              # (the terminal lowers the same texts when it prints them: each once)

    def load_step(path, slot=1):
        asm = load(path, slot)
        _solids[asm.sha256] = {lf.path: curved(lf.shape) for lf in asm.leaves}
        _slots.update({f"@{slot}:{p}": c for p, c in _solids[asm.sha256].items()})
        return asm
    step_loader.load_step, _watching = load_step, True


def look(result):
    """The same for the files that a result names (a page is made from the result alone): one that is still the same file is loaded."""
    if not _watching:
        return
    import hashlib

    from . import step_loader
    for _slot, path, sha in _files(result):
        try:
            with open(path, "rb") as fh:
                same = sha not in _solids and hashlib.sha256(fh.read()).hexdigest() == sha
            if same:
                step_loader.load_step(path)
        except (Exception, SystemExit):  # noqa: BLE001 - then it is not known, and nothing is called proven
            continue


def _files(result):
    """[(slot, path, SHA-256)] of the STEP files of a project result, of one rule's result, or of both sides of a comparison."""
    r = result if isinstance(result, dict) else {}
    if r.get("kind") == "motioncheck.comparison":
        return [x for side in ("before", "after") for x in _files({"inputs": (r.get(side) or {}).get("inputs")})]
    a = r.get("assembly") if isinstance(r.get("assembly"), dict) else {}
    named = r.get("inputs") or a.get("files") or [{"file": a.get("file"), "sha256": a.get("sha256")}]
    return [(x.get("slot") or k, x.get("file"), x.get("sha256")) for k, x in enumerate(named, 1) if isinstance(x, dict)]


def record(result, baseline=None, baseline_file=None):
    """The result as this command line states it (`qualify`); its comparison is made again from the two results as they are stated."""
    global _last
    qualify(result)
    if _watching and isinstance(baseline, dict) and result.get("comparison") is not None and "error" not in result["comparison"]:
        from .compare import compare
        before = of_file(baseline)
        if result.get("not_proven") or before.get("not_proven"):
            result["comparison"] = None                                   # (a comparison is no part of what is compared)
            result["comparison"] = compare(before, result, before_file=baseline_file)
        both(result["comparison"], before, result)
    _last = result
    return result


def both(comparison, before, after):
    """What is not proven of the two results that are compared, taken over from them; looked for where a file does not say it."""
    if not _watching:
        return
    sides = {name: r.get("not_proven") for name, r in (("before", before), ("after", after))}
    if any(sides.values()):
        comparison["not_proven"] = {k: v for k, v in sides.items() if v}
        transitions.say_curved(comparison)


def of_file(result):
    """A result that was read from a file, as this command line states it: its STEP files are looked at first, where they are still the same."""
    if not _watching or not isinstance(result, dict) or result.get("kind") == "motioncheck.comparison":
        return result
    if "not_proven" not in result:
        look(result)
    return qualify(result)


def of_comparison(c):
    """A comparison of an earlier version (or of files that nobody qualified) names a PASS that is not proven as one: on that side it is INCONCLUSIVE, and nothing is counted from it."""
    if not isinstance(c, dict) or not isinstance(c.get("not_proven"), dict):
        return c
    from .compare import classify
    keep(c)
    gone = set()
    for side, r in c["not_proven"].items():
        for x in r.get("checks") or [] if isinstance(r, dict) else ():
            if not isinstance(x, dict) or x.get("verdict") != "PASS":
                continue
            x["verdict"], x["checker_verdict"] = OPEN, "PASS"
            for row in (q for q in c.get("requirements") or [] if isinstance(q, dict) and q.get("id") == x.get("id")):
                gone.add(str(x.get("id")))
                for d in (row.get("overall"), row.get("nominal"), row.get("tolerance"), *(row.get("items") or [])):
                    if not isinstance(d, dict):
                        continue
                    at = d.get(side) if isinstance(d.get(side), dict) else d
                    key = "status" if at is not d else side
                    if at.get(key) == "PASS":
                        at[key], at["checker_" + key] = OPEN, "PASS"
                        sides = [d[k].get("status") if isinstance(d.get(k), dict) else d.get(k) for k in ("before", "after")]
                        if "change" in d:
                            d["change"] = classify(*sides)
                row.pop("fix", None)
                row.pop("transition", None)
    v = (c.get("verdict") or {}).get("overall") if isinstance(c.get("verdict"), dict) else None
    if gone and isinstance(v, dict):
        for side in c["not_proven"]:
            if v.get(side) == "PASS":
                v[side], v["checker_" + side] = OPEN, "PASS"
        v["change"] = classify(v.get("before"), v.get("after"))
    # the verdicts at the head of each side, the rows of the procedures, and what the summary counts, follow the rows (the headline had kept "1 FAIL before and PASS after; overall FAIL -> PASS")
    for side, r in c["not_proven"].items() if gone else ():
        low = [str(x.get("id")) for x in r.get("checks") or [] if isinstance(x, dict) and x.get("checker_verdict") == "PASS"] if isinstance(r, dict) else []
        head = (c.get(side) or {}).get("verdict") if isinstance(c.get(side), dict) else None
        if low and isinstance(head, dict):
            _demote(head, "overall", *(["procedures"] if any("/" in i for i in low) else []), *(["nominal"] if any("/" not in i for i in low) else []))
        for p in c.get("procedures") if isinstance(c.get("procedures"), list) else []:
            if isinstance(p, dict) and p.get(side) == "PASS" and any(i.startswith(f"{p.get('id')}/") for i in low):
                p[side], p["checker_" + side] = OPEN, "PASS"
                p["change"] = classify(p.get("before"), p.get("after"))
    sm = c.get("summary")
    if gone and isinstance(sm, dict):
        seen = [(str(q.get("id")), asp, {(q.get(asp) or {}).get("change") if isinstance(q.get(asp), dict) else None,
                                         *(i.get("change") for i in q.get("items") or [] if isinstance(i, dict) and i.get("aspect") == asp)})
                for q in c.get("requirements") or [] if isinstance(q, dict) for asp in ("nominal", "tolerance")]
        new, kept, other = ({(i, asp) for i, asp, ch in seen if what in ch} for what in ("new_failure", "fail_before_pass_after", transitions.OTHER))
        if "fail_before_pass_after_count" in sm:
            sm.update(new_failures=len(new), fail_before_pass_after_count=len(kept))
        for k in ("fail_to_pass", "unverified_resolutions"):
            if isinstance(sm.get(k), list):
                sm[k] = [x for x in sm[k] if str(x.get("id") if isinstance(x, dict) else x) not in gone]
        if isinstance(sm.get("counts"), dict):
            now = [q[asp].get("change") for q in c.get("requirements") or [] if isinstance(q, dict) for asp in ("nominal", "tolerance") if isinstance(q.get(asp), dict) and q[asp].get("change")]
            sm["counts"] = {k: now.count(k) for k in dict.fromkeys(now)}
        if isinstance(sm.get("headline"), str) and isinstance(v, dict):
            sm["headline"] = transitions.headline(len(new), len(kept), len(other), sm.get("reduced_margins") or 0, v.get("before"), v.get("after"))
    if gone and isinstance(sm, dict) and isinstance(sm.get("lines"), list):
        sm["lines"] = [x for x in sm["lines"] if not (isinstance(x, str) and re.search(r"\bPASS\b", x) and any(i in x for i in gone))] + [
            f"NOT PROVEN {i}: {OPEN} where {_WORD} was PASS" for i in sorted(gone)]
    return c


OPEN = "INCONCLUSIVE"
_CREDITED = ("granted", "assumed")                                       # procedure.CREDITED


def _demote(d, *keys, prefix="checker_"):
    """PASS -> INCONCLUSIVE in these fields, the checker's word beside it. True when there was one."""
    done = False
    for k in keys:
        if d.get(k) == "PASS":
            d[prefix + k], d[k], done = "PASS", OPEN, True
    return done


def _aside(d, k, now=None):
    """A field that claims a proof: the checker's value is kept under `checker_...`."""
    if d.get(k) is not None and d.get(k) != now:
        d["checker_" + k], d[k] = d[k], now


def _qualify_check(q, parts, curved_pair, told):
    """One check that rests on curved parts: no PASS and nothing proven is left in it. True when its verdict was a PASS."""
    tol, res = (x if isinstance(x, dict) else {} for x in (q.get("tolerance"), q.get("result")))
    was = _demote(q, "overall") | _demote(q, "verdict")
    was_tol = _demote(tol, "verdict")
    _demote(res, "verdict", "status")
    _promises(q)
    for m in (q.get("margin"), res.get("margin")):
        if isinstance(m, dict) and m.get("margin_kind") == "at_least":  # by the kernel's box, which can be too small
            _aside(m, "margin_kind", "not_proven")
    for k in ("items", "tolerance", "margin", "result", "witnesses", "sections", *(k for k in ("pairs", "closest_approach", "coverage", "first_violation", "motion") if not res)):
        _within(q.get(k), curved_pair)
    rec = q.get("record") if isinstance(q.get("record"), dict) else {}
    why = {"code": "not_proven", "status": OPEN, "message": f"the checker found no violation, but that is not proven: {_few(parts)} {'is' if len(parts) == 1 else 'are'} curved, or "
           "could not be looked at, and its geometry kernel can miss the closest place there"}
    if isinstance(rec.get("proof"), dict):
        _aside(rec["proof"], "obtained", "none")
        _aside(rec["proof"], "complete", False)
    if isinstance(rec.get("gate"), dict):
        g = rec["gate"]
        _aside(g, "pass_allowed", False)
        if was or was_tol:
            g["blocking"] = [*(g.get("blocking") or []), why]
    if was or was_tol:
        q["reasons"] = [*(q.get("reasons") or []), why]
    for d in (q, tol, res):                                              # (`result.summary` too: no surface prints its headline, but the file said "PASS: ..." there)
        _qualify_summary(d.get("summary"), told)
    return was or was_tol


#: fields of the checker that claim a bound for every position, or a proof
_CLAIM = re.compile(r"(?<!un)(?<!not_)prove[dn]|certified|lower_bound|pruned_bound")
_NAMED = ("a", "b", "moving", "obstacle", "part", "base")


def _within(x, curved_pair):
    """The record of such a check, all the way down: a stage, a pair, a certificate or a direction back that passed, and every bound that is claimed. What names flat parts alone stays."""
    if isinstance(x, list):
        for v in x:
            _within(v, curved_pair)
    if not isinstance(x, dict) or not curved_pair(x):
        return
    _demote(x, "status", "verdict", "overall")
    if x.get("complete") is True:
        _aside(x, "complete", False)
    if isinstance(x.get("method"), str):
        _aside(x, "method", "distances of the geometry kernel, which can miss the closest place between curved parts")
    for k in [k for k in x if isinstance(k, str) and not k.startswith("checker_")]:
        v = x[k]
        if isinstance(v, (int, float)) and _CLAIM.search(k):
            _aside(x, k, False if v is True else None)
        elif k not in _OWN and k not in ("definition", "semantic"):
            _within(v, curved_pair)


_WORD = "the checker's own word"
# A sentence that promises something of every place of a way, of any angle, of the whole stroke or of every combination needs no word of proof to be a claim of one (the frozen rc4: "Claim: ...
# no interpenetration at any angle" stood on the page of a check that is INCONCLUSIVE). The checker's `claims` are set aside with its PASS; what else says so is labelled as its own words
OWN_WORDS = "the checker's own words, not proven"
_PROMISE = re.compile(r"\b(?:any|every|all|never|always|whole|entire|everywhere|throughout|guaranteed)\b|\bno (?:penetration|interpenetration|interference|collision|surface|contact|overlap)\b", re.I)
_VERDICT_FIRST = re.compile(r"\s*(?:[^:\n]+: )?(?:PASS|FAIL|INCONCLUSIVE|ERROR)\b(?: \([^)\n]*\))?: ")
_BY_BOX = "is clear by the kernel's bounding box, which is not proven"
_PROMISING = {"claim", "holds_for", "value_kind", "detail", "note", "reason", "headline", "lines"}       # the fields in which the checker does it; others name faces, frames, advice, or what a user typed


def _claims(d):
    """The `claims` of a check or a step: they belong to a PASS."""
    if isinstance(d.get("claims"), list) and d["claims"]:
        _aside(d, "claims", [])


#: check.py writes the reason that the designer gave into a line of its own: "requirement 0.2 mm: REASON"
_WITH_A_REASON = re.compile(r"\s*requirement \S+ mm: ")


def _own_words(x):
    """A sentence of the checker that promises, with the label that it is one."""
    if not isinstance(x, str) or _WITH_A_REASON.match(x) or not _PROMISE.search(x) or OWN_WORDS in x or "not proven" in x or x.lstrip().startswith((*_THE_USERS, "change: ")) or x in _typed:
        return x
    if _BOX.search(x):                                                   # `said` names that in the sentence itself
        return _BOX.sub(_BY_BOX, x)
    if x.lstrip().startswith("limiting: "):                              # (a line is known by how it begins)
        return f"{x} ({OWN_WORDS})"
    m = _VERDICT_FIRST.match(x)                                          # the verdict leads, and `_its_line` lowers it: "PASS: all 4 holes ..." must never read "..., not proven: PASS: all 4 holes ..."
    return f"{x[:m.end()]}{OWN_WORDS}: {x[m.end():]}" if m else f"{OWN_WORDS}: {x}"


def _promises(x):
    """All the way down in one check. Its witnesses stay: a replay holds them against what it measures."""
    if isinstance(x, list):
        for v in x:
            _promises(v)
    if not isinstance(x, dict):
        return
    _claims(x)
    if isinstance(x.get("label"), str):
        x["label"] = x["label"].replace(", proved clear without evaluation", ", left out by the checker")
        if x["label"] == "every pair, by bounding box":                 # the kernel's box, which can be too small
            x["label"] += ", not proven"
    for k, v in x.items():
        if k in _PROMISING and isinstance(v, str):
            x[k] = _own_words(v)
        elif k in _PROMISING and isinstance(v, list) and v and all(isinstance(y, str) for y in v):
            x[k] = [_own_words(y) for y in v]
        elif isinstance(v, (dict, list)) and k not in ("witnesses", "witness", "definition", "semantic", "sections", "assumptions", "not_claimed") and not k.startswith("checker_"):
            _promises(v)
_ITS_PASS = re.compile(r"(?:(?<=: )|^)PASS\b(?: \((?=nominal))?")


def _its_line(x):
    """A line of the checker about such a check or project: its PASS is named as its word."""
    if not isinstance(x, str) or x.lstrip().startswith(_THE_USERS) or _WORD + ":" in x:            # (OWN_WORDS is another label, and does not lower a verdict)
        return x
    return said(_ITS_PASS.sub(lambda m: f"{OPEN} (not proven; {_WORD}: PASS" + ("; " if m[0].endswith("(") else ")"), x, count=1))


def _qualify_summary(sm, told, only=None):
    """The lines of one check or procedure. `told`: {line of the checker: the line now}, for the lines of the whole project, which repeat them. `only`: which of the lines."""
    if not isinstance(sm, dict):
        return
    for k in ("headline", "lines"):
        some = sm.get(k)
        for x in [some] if isinstance(some, str) else some if isinstance(some, list) else ():
            if isinstance(x, str) and (only is None or only(x)):
                told[x.strip()] = _its_line(x).strip()
        new = [(x[:len(x) - len(x.lstrip())] + told[x.strip()]) if isinstance(x, str) and x.strip() in told else x for x in ([some] if isinstance(some, str) else some or [])]
        if some:
            sm[k] = new[0] if isinstance(some, str) else new


def _halves_of(line, v):
    """The first line of a project names its halves too: "FAIL (nominal PASS, within tolerance FAIL)". Each as the verdict has it now."""
    return re.sub(r"\b(nominal|within tolerance) PASS\b", lambda m: f"{m[1]} {v.get('nominal' if m[1] == 'nominal' else 'tolerance') or 'PASS'}", line)


def qualify(result):
    """The result of a check as this command line may state it (see above). In place, once; nothing changes for a run that the Workbench started, or when every part is flat."""
    if not _watching or not isinstance(result, dict) or result.get("kind") == "motioncheck.comparison":
        return result
    keep(result)
    enough.tell(result)                                                      # parts that touch are not called an overlap
    scope.tell(result)                                                       # a claim names what the check was made against, whether its parts are curved or not
    said_so = result.get("not_proven")
    if isinstance(said_so, dict) and any("checker_verdict" in x for x in said_so.get("checks") or [] if isinstance(x, dict)):
        ids = {x.get("id") for x in said_so["checks"] if isinstance(x, dict) and "checker_verdict" in x}
        for i, q in _checks(result):                                     # it is one already; an earlier version (rc4) left the claims in it
            if i in ids:
                _promises(q)
        for p in result.get("procedures") if isinstance(result.get("procedures"), list) else []:
            for o in p.get("operations") or [] if isinstance(p, dict) else []:
                if isinstance(o, dict) and f"{p.get('id')}/{o.get('id')}" in ids:
                    _claims(o)
                    _promises(p.get("transitions"))
        # what its fields still promise (rc5 and rc6: "proven >= ..." in the lines of a check that collides). Its STEP files need not be there: which parts are curved, the file says itself
        curved = {str(n) for x in said_so["checks"] if isinstance(x, dict) for n in x.get("parts") or []}

        def rests(it):
            solids = [x for k in ("parts", "pair") if isinstance(it.get(k), list) for x in it[k]] or [it[k] for k in _NAMED if isinstance(it.get(k), str)]
            solids = [x.split("#")[0].split(":", 1)[-1] for x in solids if isinstance(x, str)]
            return not solids or any(x in curved for x in solids) or not any(x[:1] == "@" for k in ("parts", "pair") if isinstance(it.get(k), list) for x in it[k] if isinstance(x, str))
        every = {str(x.get("id")) for x in said_so["checks"] if isinstance(x, dict)}
        sm, v = result.get("summary"), result.get("verdict")
        if isinstance(sm, dict) and isinstance(v, dict) and isinstance(sm.get("headline"), str):
            _qualify_summary(sm, {sm["headline"].strip(): _halves_of(sm["headline"], v).strip()}, only=lambda x: False)
        _last_pass(result, every, {i: q for i, q in _checks(result) if str(i) in every}, rests)
        return result
    checks = [(i, q, doubtful(result, q)) for i, q in _checks(result)]
    checks = [x for x in checks if x[2]]
    if not checks:
        return result
    known, rows, told = _known(result), [], {}

    def pair(it):
        solids = [x for k in ("parts", "pair") if isinstance(it.get(k), list) for x in it[k]] or [it[k] for k in _NAMED if isinstance(it.get(k), str)]
        solids = [x.split("#")[0] for x in solids if isinstance(x, str) and (x[:1] == "@" or x in known)]               # ("@1:door#o": a piece of the door)
        return not solids or any(known.get(x, True) for x in solids)
    for i, q, parts in checks:
        before = q.get("overall") or q.get("verdict")
        before = before if isinstance(before, str) else None
        lowered = _qualify_check(q, parts, pair, told)
        now = q.get("overall") or q.get("verdict")
        if before in ("PASS", "FAIL") or lowered:                            # (one that had no answer as a whole, and of which a half had passed)
            rows.append({"id": i, "verdict": now, **({"checker_verdict": before} if now != before else {}), "parts": parts})
    procedures = [p for p in result.get("procedures") or [] if isinstance(p, dict)]
    for p in procedures:
        _qualify_procedure(p, told)
    v = result.get("verdict")
    if isinstance(v, dict):
        reqs = [q for q in result.get("requirements") or [] if isinstance(q, dict)]
        words = {"overall": [*(q.get("overall") or q.get("verdict") for q in reqs), *(p.get("verdict") for p in procedures)],
                 "nominal": [q.get("verdict") for q in reqs],               # (of the requirements alone, as project.py has it: the procedures have a word of their own)
                 "tolerance": [q["tolerance"].get("verdict") for q in reqs if isinstance(q.get("tolerance"), dict)],
                 "procedures": [p.get("verdict") for p in procedures]}
        for k, some in words.items():
            if v.get(k) == "PASS" and any(x not in ("PASS", None) for x in some):
                v["checker_verdict" if k == "overall" else f"checker_{k}"], v[k] = "PASS", OPEN
    sm = result.get("summary")
    if isinstance(sm, dict) and isinstance(v, dict):                      # (of a single rule: _qualify_check)
        first = sm.get("headline")
        if isinstance(first, str):
            told[first.strip()] = _halves_of(_its_line(first) if "checker_verdict" in v else first, v).strip()
        _qualify_summary(sm, told, only=lambda x: False)
    if rows:
        result["not_proven"] = {"why": WHY, "checks": rows}
    _last_pass(result, {i for i, _q, _p in checks}, {i: q for i, q, _p in checks}, pair)
    c = result.get("comparison")
    if isinstance(c, dict) and isinstance(c.get("not_proven"), dict):
        of_comparison(c)
    elif rows and isinstance(c, dict):
        # a result that was read holds a comparison, and not its baseline: the same checks of that one rest on the same parts
        passed = [{"id": x["id"], "verdict": "PASS", "parts": x["parts"]} for x in rows]
        c["not_proven"] = {side: {"why": WHY, "checks": [dict(x) for x in passed]} for side in ("before", "after")}
        of_comparison(c)
    return result


#: what still promises a PASS or a proof in a sentence, after the phrases that name it as the checker's word, as not proven, or as what is to be reached
_STILL = re.compile(r"\bPASS\b|(?i:(?<!not )(?<!not yet )(?<!un)\b(?:proven|proved|certified|guaranteed)\b)")          # (a part can "pass" another)
_NAMES_IT = re.compile(r"the checker's own word(?:: | was )PASS|cannot PASS|(?:obtain|for|than) a PASS|a PASS (?:takes|needs)|(?:can|could|to) be (?:proven|proved)|'PASS': \d+", re.I)
_ID_PASS = re.compile(r"^(\s*[\w./#-]+ )PASS(?=: )")
_LEFT = "not proven: what the checker says of it stands beside this, under the name checker_"


def promises(x):
    """Does this sentence still promise a PASS, or a proof?"""
    if not isinstance(x, str) or x.lstrip().startswith(_THE_USERS) or _WITH_A_REASON.match(x):
        return False
    for t in _typed:                                                         # (what a user typed promises nothing for the checker)
        x = x.replace(t, "")
    return bool(_STILL.search(_NAMES_IT.sub("", x)))


def _speak(x):
    """A sentence of the checker about a check that is not proven, without its promise."""
    return _around(x, lambda t: _said(_ID_PASS.sub(lambda m: f"{m[1]}{OPEN} (not proven; {_WORD}: PASS)", _its_line(t)))) if promises(x) else x


def _last_words(x, curved_pair, key=None):
    """Every sentence of one such check, all the way down (external review of rc6, A: eleven fields still said "proven >= +1.05 mm" of parts that collide, or "PASS", each in a place that no page
    prints, and nobody had listed them). What is about flat parts alone keeps its words; a witness is what a replay reads. Nothing that promises is left: what cannot be said otherwise goes to
    `checker_...`, and a sentence says that."""
    if isinstance(x, list):
        for k, v in enumerate(x):
            if isinstance(v, str):
                x[k] = _speak(v) if not promises(_speak(v)) or v in _typed else f"{_LEFT}{key or 'lines'}"
            else:
                _last_words(v, curved_pair, key)
    if not isinstance(x, dict) or not curved_pair(x):
        return
    for k in [k for k in x if isinstance(k, str) and not k.startswith("checker_") and k not in _OWN and k not in ("definition", "semantic", "witnesses", "witness", "next_step", "next_steps")]:
        v = x[k]
        if not isinstance(v, str):
            if isinstance(v, list) and any(promises(_speak(y)) and y not in _typed for y in v if isinstance(y, str)):
                x.setdefault("checker_" + k, list(v))
            _last_words(v, curved_pair, k)
        elif " " in v and v not in _typed and promises(v):
            now = _speak(v)
            x.setdefault("checker_" + k, v)
            x[k] = _LEFT + k if promises(now) else now


def _last_pass(result, low, checks, curved_pair):
    """`_last_words` for every check that is not proven, and for the lines of the project and of its procedures that belong to one."""
    for q in checks.values():
        _last_words(q, curved_pair)
    for p in (p for p in result.get("procedures") or [] if isinstance(p, dict)):
        for o in (o for o in p.get("operations") or [] if isinstance(o, dict) and f"{p.get('id')}/{o.get('id')}" in low):
            _last_words(o, curved_pair)
        _their_lines(p.get("summary"), low, str(p.get("id")))
    _their_lines(result.get("summary"), low)


_ITS_HEAD = re.compile(r"\s*(?:procedure ([^:]+)|([^\s:]+) \([^)]*\)): ")


def _their_lines(sm, low, procedure=None):
    """The lines of a project stand below one another, each under the head of its check: those of a check that is not proven promise nothing."""
    if not isinstance(sm, dict) or not isinstance(sm.get("lines"), list):
        return
    mine, depth = False, 0
    for k, x in enumerate(sm["lines"]):
        if not isinstance(x, str):
            continue
        m, at = _ITS_HEAD.match(x), len(x) - len(x.lstrip())
        if m and m[1]:
            procedure, mine = m[1], False
        elif m and (m[2] if procedure is None else f"{procedure}/{m[2]}") in low:
            mine, depth = True, at
        elif m and re.search(r"\): (?:PASS|FAIL|INCONCLUSIVE|ERROR)\b", x) or at <= depth:
            mine = False
        if mine and x not in _typed:
            now = _speak(x)
            if promises(now):
                sm.setdefault("checker_lines", list(sm["lines"]))
            sm["lines"][k] = " " * at + _LEFT + "lines" if promises(now) else now


def progress(say):
    """What is printed while a check runs, before anybody knows what is proven of it: a pair with a curved part has no PASS there, and neither has a whole check of a file with such a part (its verdict
    follows below, `qualify`). Files of flat parts alone keep their lines."""
    if not _watching or say is None:
        return say
    pair = re.compile(r"\s*(\S.*?) vs (.+?)(?: \[[^\]]*\])?: (?=\w)")
    stage = re.compile(r"^(?:[\w-]+: )?(?:clear segment |others )?")

    def told(m):
        known = dict(_slots)
        for some in _solids.values():
            for p, c in some.items():
                known[p] = known.get(p, False) or c                             # (two files can each have a "Body": a flat one hides no curved one)

        def round_(x):
            """Is it curved, or not known? By its input and path where the line has them, else by its path, with or without the stage before it."""
            names = {x, stage.sub("", x)}
            names |= {n.split(":", 1)[1] for n in names if n[:1] == "@" and ":" in n and n not in known}
            some = [known[n] for n in names if n in known]
            return any(some) or not some
        two = pair.match(m) if isinstance(m, str) else None
        if isinstance(m, str) and any(known.values()):
            if not two:                                                     # whose line it is nobody can tell here: neither a proof nor a doubt is said
                m = _PROVEN.sub("found", _BOUND.sub("its bound follows below", re.sub(r"\bPASS\b", "done, its verdict follows below", m)))
            elif any(map(round_, two.groups())):
                m = _said(re.sub(r"\bPASS\b", "no violation found, not proven", m))
        say(m)
    return told


def _qualify_procedure(p, told):
    """A step after one that is not proven rests on it (procedure.py, SPEC6 1.3): credits, prerequisites and the verdict follow again from what the operations say now."""
    ops = [o for o in p.get("operations") or [] if isinstance(o, dict)]
    now = {}
    for o in ops:
        q = o.get("requirement") if isinstance(o.get("requirement"), dict) else {}
        if q.get("checker_verdict") or q.get("checker_overall"):
            _demote(o, "verdict", "overall")
            _claims(o)
            _promises(p.get("transitions"))                              # (where a part was moved out of the way: "beyond every other solid present")
        now[o.get("key")] = o.get("overall")
    credit = {}
    for t in (x for x in p.get("transitions") or [] if isinstance(x, dict)):
        for g in ((t.get("checks") or {}).get("segments") or []) if isinstance(t.get("checks"), dict) else []:
            if isinstance(g, dict) and now.get(g.get("key")) == OPEN and g.get("overall") == "PASS":
                _demote(g, "overall")
                if t.get("credit") == "granted":
                    _aside(t, "credit", "unresolved")
                    _aside(t, "evidence", "a step of it is not proven")
                    t["codes"] = [*(t.get("codes") or []), "not_proven"]
        credit[t.get("key")] = t.get("credit")
    for o in ops:
        open_ = False
        for x in (x for x in o.get("prerequisites") or [] if isinstance(x, dict)):
            if x.get("overall") == "PASS" and now.get(x.get("key")) == OPEN:
                _demote(x, "overall")
            if "credit" in x and credit.get(x.get("key"), x["credit"]) != x["credit"]:
                _aside(x, "credit", credit[x["key"]])
            open_ |= x.get("overall") not in (None, "PASS") or "credit" in x and x["credit"] not in _CREDITED
        if any(now.get(k) not in (None, "PASS") for k in o.get("depends_on") or []) or open_:
            if o.get("prerequisite_status") == "met":
                _aside(o, "prerequisite_status", "unresolved")
                o["result_conditional"] = True
    needed = [o.get("overall") for o in ops if o.get("effective_required", True)]
    if p.get("verdict") == "PASS" and (any(x != "PASS" for x in needed) or any(c not in _CREDITED for c in credit.values() if c)):
        _demote(p, "verdict")
        if p.get("first_unresolved") is None:
            o = next((o for o in ops if o.get("effective_required", True) and o.get("overall") != "PASS"), None)
            if o:
                p["first_unresolved"] = {"operation": o.get("id"), "key": o.get("key"), "kind": o.get("kind"), "state": o.get("state"), "required": o.get("required"),
                                         "effective_required": True, "required_by": o.get("required_by") or [], "reasons": ["not_proven"], "dependents": []}
    mine = tuple(f"{o.get('id')} (" for o in ops if isinstance(o.get("requirement"), dict) and (o["requirement"].get("checker_verdict") or o["requirement"].get("checker_overall")))
    own = f"procedure {p.get('id')}: " if p.get("checker_verdict") else None
    _qualify_summary(p.get("summary"), told, only=lambda x: x.strip().startswith(mine) or bool(own) and x.strip().startswith(own))


def nothing_proven(result):
    """Does every check of this result rest on something that is not proven? Then the headings of its page ("proved, mm") claim nothing either."""
    checks = _checks(result) if _watching else []
    return bool(checks) and all((q.get("overall") or q.get("verdict")) not in ("PASS", "FAIL") or doubtful(result, q) for _i, q in checks)


def _few(parts):
    return ", ".join(parts[:4]) + (f" and {len(parts) - 4} more" if len(parts) > 4 else "")


def code(rc, result=None):
    """The exit code: 3 (something is unproven) in the place of 0 where a PASS of the checker is not proven."""
    r = _last if result is None else result
    rows = ((r or {}).get("not_proven") or {}).get("checks") or []
    return 3 if rc == 0 and _watching and any(x.get("checker_verdict") == "PASS" or x.get("verdict") == "PASS" for x in rows) else rc


def doubtful(result, check=None):
    """The curved solids that this check of the result rests on, or all of its checks (None): what is said of them is measured, not proven. A
    solid that nobody could look at counts. [] when all are flat, and when nobody watched (then the words stay the checker's)."""
    if not _watching:
        return []
    said_so = result.get("not_proven")
    if isinstance(said_so, dict):                               # the file says it itself
        rows = [r for x in ([said_so] if "checks" in said_so else said_so.values()) for r in x.get("checks") or []]
        ident = next((i for i, q in _checks(result) if q is check), None)
        if check is None or ident is not None:
            return sorted({p for r in rows if check is None or r.get("id") == ident for p in r.get("parts") or []})
    known = _known(result)
    checks = [q for _i, q in _checks(result)] if check is None else [check]
    if result.get("kind") == "motioncheck.comparison":
        return sorted(p for p, c in known.items() if c and p[:1] != "@") or ([] if known else ["a part"])
    return sorted({s.split(":", 1)[-1] if s[:1] == "@" else s for q in checks for s in _of(q) if known.get(s, True)})


def _known(result):
    """{solid, as "@SLOT:path" and as its path: is it curved?} of the files of a result."""
    known = {}
    for slot, _path, sha in _files(result):
        for p, c in _solids.get(sha, {}).items():
            known[f"@{slot}:{p}"] = c
            known[p] = known.get(p, False) or c
    return known


def _checks(result):
    """[(id, check)]: the requirements, the operations as PROCEDURE/OPERATION, or the one rule of a result."""
    ops = [(f"{p.get('id')}/{o.get('id')}", o.get("requirement")) for p in result.get("procedures") or [] if isinstance(p, dict)
           for o in p.get("operations") or [] if isinstance(o, dict)]
    some = [(i, q) for i, q in [*((q.get("id"), q) for q in result.get("requirements") or [] if isinstance(q, dict)), *ops] if isinstance(q, dict)]
    return some or ([((result.get("rule") or {}).get("name") or "check", result)] if result.get("pairs") else [])


def _whole(s):
    """"@1:ring#2" -> "ring": the solid that a record names, with or without its input, whole or a piece of it."""
    return str(s).split("#")[0].split(":", 1)[-1]


def _of(check):
    """The solids of one check, as its record names them; none of a hole pattern, which asks for no closest place."""
    if check.get("kind") == "pcb_mounting":
        return []
    rec = check.get("record") if isinstance(check.get("record"), dict) else {}
    res = check.get("result") if isinstance(check.get("result"), dict) else {}
    named = [p[k] for p in [*(check.get("pairs") or []), *(res.get("pairs") or [])] if isinstance(p, dict) for k in ("moving", "obstacle", "a", "b") if isinstance(p.get(k), str)]
    if rec.get("occurrences"):
        # a part that the check was told to leave out carries no part of its proof, whatever its shape (it stands under "not checked"); unless its record measured it all the same
        rows = [(o.get("role"), o.get("solids") or []) for o in rec["occurrences"] if isinstance(o, dict)]
        used = {_whole(x) for x in named} | {_whole(x) for it in check.get("items") or [] if isinstance(it, dict) for x in it.get("parts") or [] if isinstance(x, str)}
        return [s for role, solids in rows for s in solids if role not in scope.OUT or _whole(s) in used]
    named = named or [x for it in check.get("items") or [] if isinstance(it, dict) for x in it.get("parts") or [] if isinstance(x, str)]
    said = "FAIL" in (check.get("verdict"), check.get("overall")) or "PASS" in (check.get("verdict"), check.get("overall"))
    return named or (["a part that its record does not name"] if said else [])         # (an older record: what is not known is not proven)


_typed = {}                                     # what users typed into the results at hand and a rule for the checker's words would change


def keep(result):
    """Remember the user's own texts of a result (reasons, names, sources): they are shown letter by letter, wherever they stand ("proven by hand" had become "unproven by hand")."""
    def walk(x, key, theirs):
        if isinstance(x, dict):
            for k, v in x.items():
                walk(v, k, theirs or k in ("definition", "semantic"))
        elif isinstance(x, list):
            for v in x:
                walk(v, key, theirs)
        elif isinstance(x, str) and (theirs or key in _TYPED) and x.strip() and x not in _typed and (_said(x) != x or _low(x) != x or " " in x.strip() and _STILL.search(x)):
            _typed[x] = True
    walk(result, None, False)


def _around(text, rule):
    """The rule for all of a text but what a user typed."""
    if not any(x in text for x in _typed):
        return rule(text)
    parts = re.split("(" + "|".join(re.escape(x) for x in sorted(_typed, key=len, reverse=True)) + ")", text)
    return "".join(x if k % 2 else rule(x) if x else x for k, x in enumerate(parts))


def low(text):
    """What is printed: every number that is called proven no higher than what was (bounds.said), and no "-0.0000". What a user typed stays as it is."""
    return _around(str(text), _low)


def _low(text):
    return "".join(x if x.lstrip().startswith(_THE_USERS) else bounds.no_zero_below(bounds.said(x, bounds.Kernel())) for x in str(text).splitlines(True))


def low_html(page):
    """The same for a page: in its texts, not in its tags."""
    head, body, rest = page.partition("</head>")
    return head + body + html(rest, low) if body else html(page, low)


class _Out:
    """A stream on which a proven number is printed no higher than it is, whichever module prints it."""

    def __init__(self, stream):
        self._stream = stream

    def write(self, text):
        self._stream.write(low(text))
        return len(text)

    def __getattr__(self, name):
        return getattr(self._stream, name)


def print_low():
    """From now on: all that a run prints (__main__.py), on a terminal or into the log of a job. (The result file of a job stays the checker's record, byte for byte.)"""
    global _bare
    import sys
    _bare = not os.environ.get(RUN_TWICE)
    if not isinstance(sys.stdout, _Out):
        sys.stdout, sys.stderr = _Out(sys.stdout), _Out(sys.stderr)


def out(page, *holders, base=None):
    """A page as it is written: its bounds no higher than what was proven, and without the folders of this computer (private.py)."""
    from . import private
    return private.page(low_html(page), *holders, base=base)


def texts(x, key=None):
    """The texts of a result as the bare command line writes it, with the same rule. The user's own (`basis`, names) stay; so do all numbers that are no text."""
    if not (_watching or _bare):                                           # the record of a run that the Workbench started is the checker's
        return x
    if isinstance(x, str):
        return x if key in _OWN else low(x)
    if isinstance(x, list):
        return [texts(v, key) for v in x]
    return {k: texts(v, k) for k, v in x.items()} if isinstance(x, dict) else x


_TYPED = {"basis", "name", "design_revision", "confirmed_by", "source"}         # (a label or a key is made by the checker, from names)
_OWN = {"basis", "name", "file", "label", "id", "key", "design_revision", "confirmed_by", "source", "project", "selector", "path"}
_BOX = re.compile(r"\bis proven clear by its bounding box\b")
# a bound of a pair that was measured alone is none: the number goes, not only the word
_BOUND = re.compile(r"(?<!not )\b(?:prove[nd])(?P<over> over the whole (?:range|stroke))?:? (?:margin )?(?:>=|≥) (?:n/a|[+-]?(?:inf|\d+(?:\.\d+)?(?:[eE][+-]?\d+)?))(?: -> (?:n/a|[+-]?(?:inf|\d+(?:\.\d+)?)))?(?: mm)?", re.I)
_PROVEN = re.compile(r"(?<!not )(?<!not yet )(?<!can be )(?<!could be )(?<!to be )\b(proven|proved|certified)\b(?!-)", re.I)          # ("so that it can be proven" says what a PASS takes)
_DONE = re.compile(r"(?<!not )(?<!not yet )(?<!be )\b(?:proven|proved) (?=(?:clear|over|for|in|between|by|without)\b)", re.I)
_TOKEN = re.compile(r"\b(?:nominal|tolerance)_proved\b")
_THE_USERS = ("basis: ", "required: ", "assumed: ")


def said(text):
    """A text of the checker about a check with curved parts, without its claim to have proven something. What a user typed stays."""
    return _around(text, _said)


def _said(text):
    if text.lstrip().startswith(_THE_USERS):
        return text
    text = _TOKEN.sub("not proven", text)
    text = _BOX.sub(_BY_BOX, text)
    text = _BOUND.sub(lambda m: "not proven" + (m["over"] or ""), text)
    text = _DONE.sub("not proven ", text)
    return _PROVEN.sub(lambda m: ("Un" if m[0][0].isupper() else "un") + m[0].lower(), text)


def lines(some, names):
    return [said(x) for x in some] if names else list(some)


def verdict(word, names):
    """How the verdict of a check is printed: one that rests on something not proven is no PASS (`qualify` has seen to it in a result; a list that names one is told here)."""
    return OPEN if names and word == "PASS" else word


def headline(text, names):
    """The first line of a project: its verdict in all."""
    return _ITS_PASS.sub(f"{OPEN} (not proven; {_WORD}: PASS; ", text, count=1) if names and _WORD + ":" not in text else text


WHY = ("between curved parts the geometry kernel searches for the closest place and can miss it, and its box around a tilted ring can be too small. "
       "What these checks say was measured and is not proven: parts that collide can look clear. For a proof run them in the Workbench, which repeats them with a "
       "search of its own, or use motioncheck-core")


def note(names):
    few = ", ".join(names[:4]) + (f" and {len(names) - 4} more" if len(names) > 4 else "")
    return (f"NOT PROVEN: {few}: curved, or not looked at. {WHY[0].upper()}{WHY[1:]}. Where the checker alone would have said PASS, the verdict here is INCONCLUSIVE, and the exit code "
            "is 3. Checks of flat parts alone are not concerned.")


_FIELD = re.compile(r"<span data-mc-field=[^>]*>")


def html(page, change=None):
    """The text of a piece of a page through `change` (`said` when it is None), its tags as they are. A text that changes is no longer the
    field of the result that its span names: the span goes without the name, and without the raw sentence that stood beside it. `change` reads the text
    as a reader does: a page writes ">=" as "&gt;=" or "&ge;", and a rule that looks for the sign has to find it."""
    from html import escape, unescape
    parts = re.split(r"(<[^>]*>)", page)
    for k in range(0, len(parts), 2):
        was = unescape(parts[k])
        now = (change or said)(was) if was else was
        new = parts[k] if now == was else escape(now, quote=False)
        if new != parts[k] and k and _FIELD.fullmatch(parts[k - 1]):
            parts[k - 1] = "<span>"
        parts[k] = new
    return "".join(parts)


def of_files(args):
    """The note, for a result file among these arguments that says itself that something in it is not proven."""
    import json
    out = []
    for f in args if _watching else ():
        try:
            with open(f, encoding="utf-8") as fh:
                r = json.load(fh)
            names = doubtful(r) if isinstance(r.get("not_proven"), dict) else []
        except (OSError, ValueError, AttributeError, TypeError):
            continue
        out += [note(names)] if names else []
    return out


def page(text, names):
    """A whole page about checks with curved parts: the note first, and nothing called proven."""
    from html import escape
    head, start, body = text.partition('<div class="viz-root">')
    return head + start + f'<p class="card"><b>{escape(note(names))}</b></p>' + html(body) if names and start else text


def fixes(text):
    """A text of an earlier version, without the credit that it gives a fix (transitions.said)."""
    return transitions.said(text)
