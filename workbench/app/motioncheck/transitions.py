"""What a comparison of two results may say (independent review of rc2, W1).

It sets two recorded verdicts side by side. That a check failed before and passes after is recorded; nothing in it shows why. Verified-fix claims are off in this version, so the
file of a comparison holds no credit, and no sentence made from it affirms a repair, a confirmed binding or a proof. Instead every check that passes after says what is NOT
established: that both results are of one project, that the requirement is the same, that the parts are the same in both files (they are when they were pinned), that the PASS has
a proof, and that a change of the design is the reason. FAIL and PASS of different projects, or of different requirements, count nothing as resolved.

A comparison that an earlier version wrote is read the same way (`plain`): its credit is not shown, and what it says of itself is not repeated.
Standard library only: the Workbench's server reads this file by its text, as it does enough.py and private.py."""
from __future__ import annotations

import copy
import os
import re

NOTE = "Recorded verdicts side by side. This comparison verifies no repair."
ONE = "One project is one project file: the same path, or the same bytes elsewhere. Names do not count."
PASSING = ("fail_before_pass_after", "now_passing")                 # the changes that end in a PASS; of different checks they are:
OTHER = "other_check"


def _d(x):
    return x if isinstance(x, dict) else {}


def _name(p):
    return os.path.basename(str(p)) if p else "no file named"


def same_project(before, after):
    """True, False, or None when a side does not say it. `before`, `after`: the two headers of a comparison. One project is one project file: the same path, or the same bytes in
    another place. Two files of one name, or two projects of one name, are two."""
    b, a = _d(before), _d(after)
    files = [os.path.normpath(x["project_file"]) if isinstance(x.get("project_file"), str) and x["project_file"] else None for x in (b, a)]
    shas = [x.get("project_sha256") if isinstance(x.get("project_sha256"), str) and x["project_sha256"] else None for x in (b, a)]
    if None not in files and files[0] == files[1] or None not in shas and shas[0] == shas[1]:
        return True
    return False if None not in files or None not in shas else None


def same_requirement(breq, areq):
    """Is it the same requirement on both sides? By its semantic definition, or by its definition where a result has no other; None when that is not recorded."""
    for k in ("semantic_sha256", "definition_sha256"):
        b, a = _d(breq).get(k), _d(areq).get(k)
        if b and a:
            return b == a
    return None


def label(text):
    """The name of an item, as the checker made it, without what it claims: "2 other solid pair(s), proved clear without evaluation"."""
    return re.sub(r", (?:proved|proven) clear without evaluation", ", left out by the checker", text) if isinstance(text, str) else text


def of_all(values):
    """The same for all rows together: False when one differs, None when one is not known (or there is none), else True."""
    v = list(values)
    return False if False in v else None if None in v or not v else True


def unpinned(req):
    """The parts of a requirement that nothing holds to one identity, or None when its record does not say."""
    rows = [d for d in _d(_d(req).get("record")).get("dependencies") or [] if isinstance(d, dict) and d.get("alias")] if isinstance(_d(req).get("record"), dict) else []
    return sorted({str(d["alias"]) for d in rows if d.get("identity") in (None, "not_pinned", "unresolved")}) if rows else None


def _few(names, most=6):
    return ", ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "")


def transition(before, after, headers, *, status, why=None, requirement=True, parts=None, not_proven=()):
    """{"before", "after", "status", "counted", "not_established": [{"code", "text"}], "text"} of one check that passes after. `status`: the first thing that keeps it from being the
    same check run again on a changed design ("fail_to_pass" when there is none), with `why`; `parts`: the unpinned ones, [] when all are pinned, None when not recorded."""
    b, a = headers
    one = same_project(b, a)
    out = []
    if one is not True:
        out.append(("project", "that both results are of one project (" + ("not recorded" if one is None else
                    f"before {b.get('project') or 'no name'}, {_name(b.get('project_file'))}; after {a.get('project') or 'no name'}, {_name(a.get('project_file'))}") + ")"))
    if requirement is not True:
        out.append(("requirement", "that the requirement is the same (" + ("not recorded" if requirement is None else why if status == "requirement_changed" and why else
                    "its definition is another one") + ")"))
    if parts is None or parts:
        out.append(("identity", "that the parts are the same in both files (" + ("not recorded" if parts is None else f"not pinned: {_few(parts)}") + ")"))
    if status not in ("fail_to_pass", "requirement_changed", "other_project") and why:
        out.append((status, why))
    out.append(("proof", _proof(not_proven)))
    out.append(("cause", "that a change of the design is the reason"))
    if status == "fail_to_pass" and one is not True:
        status = "other_project"
    return {"before": before, "after": after, "status": status, "counted": one is True and requirement is True,
            "not_established": [{"code": c, "text": t} for c, t in out], "text": text(before, after, [t for _c, t in out])}


def text(before, after, open_points):
    return f"recorded as {before or 'absent'} before and as {after or 'absent'} after. Not established: " + "; ".join(open_points)


def curved(cmp, rid):
    """The curved parts of this check, when the comparison says that its later PASS was measured and is not proven."""
    rows = _d(_d(cmp.get("not_proven")).get("after")).get("checks") or []
    return next((list(r.get("parts") or []) for r in rows if isinstance(r, dict) and r.get("id") == rid), [])


def say_curved(cmp):
    """After a comparison was told what is not proven of its two results (words.both): the open point of each PASS names the parts."""
    s = _d(cmp.get("summary"))
    for r in cmp.get("requirements") or []:
        t, parts = _d(_d(r).get("transition")), curved(cmp, _d(r).get("id"))
        if not t or not parts:
            continue
        was = open_line(r["id"], t)
        for x in t["not_established"]:
            if x["code"] == "proof":
                x["text"] = _proof(parts)
        t["text"] = text(t["before"], t["after"], [x["text"] for x in t["not_established"]])
        s["lines"] = [open_line(r["id"], t) if x == was else x for x in s.get("lines") or []]
        for u in s.get("unverified_resolutions") or []:
            if u.get("id") == r["id"]:
                u["why"] = t["text"]


def _proof(parts=()):
    # (not "is proven": what is said of curved parts passes words.said, which would turn that round)
    return "that the PASS has a proof (" + (f"measured between curved parts: {_few(list(parts))}" if parts else "a comparison does not look at that") + ")"


def not_counted(row):
    """The changes of a row whose two sides are not the same check, in all its places: none of them is a failure that was resolved."""
    for x in (row.get("nominal"), row.get("tolerance"), row.get("overall"), *(row.get("items") or [])):
        if isinstance(x, dict):
            for k in ("change", "status_change"):
                if x.get(k) in PASSING:
                    x[k] = OTHER


def headline(new, resolved, other, reduced, before, after):
    return (f"{new} new failure(s), {resolved} FAIL before and PASS after, {reduced} reduced margin(s); overall {before or 'n/a'} -> {after or 'n/a'}" +
            (f"; {other} not counted: not the same check on both sides" if other else ""))


def open_line(rid, t):
    return f"NOT ESTABLISHED {rid}: " + "; ".join(x["text"] for x in t.get("not_established") or [])


# ---------------------------------------------------------------- comparisons of earlier versions

_OLD = re.compile(r"^(?:VERIFIED FIX|RESOLVED, NOT A VERIFIED FIX) ")
_WHY = {"reviewed_remap": "that the parts are the ones that were checked before (a selection was changed between the two runs)",
        "binding_changed": "that the later run looked at the parts that were meant (its selection is not settled)",
        "nominal_only": "that it holds with the tolerances (they were not all applied)",
        "proof_incomplete": "that the later run looked at everything it had to",
        "same_geometry": "that the design changed (every input file is the same, byte for byte)"}


def _worst(row, side):
    """The verdict of one side where the comparison has no overall one: the worst of its aspects."""
    said = {_d(row.get(k)).get(side) for k in ("nominal", "tolerance")}
    return next((v for v in ("FAIL", "INCONCLUSIVE", "PASS") if v in said), None)


def why(status, detail=None):
    """What a status leaves open, as a clause; `detail` in brackets in the place of the general one."""
    s = _WHY.get(status)
    return re.sub(r" \([^()]*\)$", f" ({detail})", s) if s and detail else s


_SAID = ((re.compile(r"(?<!NOT A )\bVERIFIED FIX (?=\S+: )"), "FAIL BEFORE, PASS AFTER "),
         (re.compile(r" ?- the same requirement \(unchanged semantic definition\)[^\n]*?required proof \([^()\n]*\)"), ""),
         (re.compile(r"\bfix(?:\(es\)|es)?(?: *: *| )verified\b(?: by rerunning the same requirement)?", re.I), "recorded before and after"),
         (re.compile(r"(\b(?:no|not a|never a|never credits a)\s+)?verified[ _-]?fix(?:\(es\)|es)?(?![\w:(])", re.I),
          lambda m: m[0] if m[1] else "FAIL before, PASS after (not verified)"))


def said(text):
    """A text of an earlier version (a job log, the headline of a comparison), without its credit and without the premises of one. What denies a credit stays as it is."""
    for was, now in _SAID:
        text = was.sub(now, text)
    return text


def old(cmp):
    """Does this comparison hold a credit, or the words of one?"""
    s = _d(_d(cmp).get("summary"))
    return bool(s.get("verified_fixes") or s.get("verified_fix_rows")) or any("fix" in r for r in _d(cmp).get("requirements") or [] if isinstance(r, dict)) or \
        "same_project" not in _d(cmp) or "resolved_failures" in s


_NAMES = {"resolved_failure": "fail_before_pass_after", "resolved_failures": "fail_before_pass_after_count"}


def renamed(x):
    """A comparison of an earlier version with the names of this one: "resolved_failure" reads as credit for a repair to a program (audit of rc3), and it says only what the two results recorded."""
    if isinstance(x, dict):
        return {_NAMES.get(k, k): renamed(v) for k, v in x.items()}
    if isinstance(x, list):
        return [renamed(v) for v in x]
    return _NAMES.get(x, x) if isinstance(x, str) else x


def plain(cmp):
    """A comparison as this version writes it. One of this version comes back as it is; of an earlier one a copy without its credit, with what is not established instead."""
    if not isinstance(cmp, dict) or not old(cmp):
        return cmp
    c = renamed(copy.deepcopy(cmp))
    heads = (_d(c.get("before")), _d(c.get("after")))
    rows = [r for r in c.get("requirements") or [] if isinstance(r, dict)] if isinstance(c.get("requirements"), list) else []
    one, same, resolved, other, lines = same_project(*heads), [], set(), set(), []
    for r in rows:
        fx, o = _d(r.pop("fix", None)), _d(r.get("overall"))
        changed = r.get("semantic_changed")
        req = (not changed) if isinstance(changed, bool) else (not r["definition_changed"]) if isinstance(r.get("definition_changed"), bool) else None
        if r.get("presence") == "both":
            same.append(req)
        b, a = o.get("before") or fx.get("before_overall") or _worst(r, "before"), o.get("after") or fx.get("after_overall") or _worst(r, "after")
        if b != a and a == "PASS" and r.get("presence") == "both":
            st = fx.get("status") if fx.get("status") in (*_WHY, "requirement_changed") else "fail_to_pass" if req is True else "requirement_changed"
            r["transition"] = transition(b, a, heads, status=st, why=why(st), requirement=req, not_proven=curved(c, r.get("id")))
            lines.append(open_line(r.get("id"), r["transition"]))
        if r.get("presence") == "both" and not (one is True and req is True):
            not_counted(r)
        for x in (r.get("nominal"), r.get("tolerance"), *(i for i in r.get("items") or [] if isinstance(i, dict))):
            if isinstance(x, dict) and "label" in x:
                x["label"] = label(x["label"])
        for asp in ("nominal", "tolerance"):
            seen = {_d(r.get(asp)).get("change"), *(i.get("change") for i in r.get("items") or [] if isinstance(i, dict) and i.get("aspect") == asp)}
            resolved |= {(r.get("id"), asp)} if "fail_before_pass_after" in seen else set()
            other |= {(r.get("id"), asp)} if OTHER in seen else set()
    v = _d(_d(c.get("verdict")).get("overall"))
    if one is not True:
        for p in [v, *(x for x in c.get("procedures") or [] if isinstance(x, dict))]:
            if p.get("change") in PASSING:
                p["change"] = OTHER
    s = c["summary"] = dict(_d(c.get("summary")))
    away = {str(rid) for rid, _asp in other}
    kept = [label(x) for x in s.get("lines") or [] if isinstance(x, str) and not _OLD.match(x)]
    s["lines"] = [*(re.sub(r"^(RESOLVED FAILURE|NOW PASSING)\b", lambda m: "NOT COUNTED" if any(x.split(m[0], 1)[1].startswith(f" {i} ") for i in away) else
                           {"RESOLVED FAILURE": "FAIL BEFORE, PASS AFTER"}.get(m[0], "PASS AFTER, UNDECIDED BEFORE"), x) for x in kept), *lines]
    s.update(headline=headline(s.get("new_failures") or 0, len(resolved), len(other), s.get("reduced_margins") or 0, v.get("before"), v.get("after")), fail_before_pass_after_count=len(resolved),
             verified_fixes=0, verified_fix_rows=[], fail_to_pass=[r.get("id") for r in rows if _d(r.get("transition")).get("counted") and r["transition"]["before"] == "FAIL"],
             unverified_resolutions=[{"id": r.get("id"), "status": r["transition"]["status"], "why": r["transition"]["text"]}
                                                                             for r in rows if "transition" in r])
    c["same_project"], c["same_requirements"] = one, of_all(same)
    return c
