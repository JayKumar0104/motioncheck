"""Revision comparison of two project results (phase3/SPEC.md sections 5 and 7).

    motioncheck compare BEFORE.json AFTER.json [--out CMP.json] [--html CMP.html] [--reduced-margin-mm MM]

Exit codes: 1 if AFTER has any new failure, else 0; 2 on misuse or when an input is not a project
result. Pure JSON in, JSON / text / HTML out: no geometry is read.

Reading rules (lanes/compare/NOTES.md has the reasons):
  * a requirement or tolerance that was not evaluated on one side (setup error, missing, ambiguous or
    re-matched part) counts as INCONCLUSIVE for the change category and is shown as "not evaluated":
    a FAIL that can no longer be evaluated is `failure_now_inconclusive`, never resolved;
  * a FAIL that appears (new requirement, new item) is a `new_failure`; a FAIL item that disappears is
    `disappeared`, never resolved;
  * margins that are null on either side are not compared, and the comparison says so.

Phase 5 (phase5/SPEC.md 1.7): requirements are matched by id, else by semantic_sha256 (`matched_by:
"equivalence"`); procedure operations are rows keyed PROC/OP (from each operation's `requirement` block) and each
procedure verdict is a row in `procedures`. Each matched row gains `semantic_changed`, `definition_changes`,
`binding_changes`, `overall` and, when it passes after and did not before, `transition` (transitions.py): what was recorded,
whether it is counted, and what is not established. The conditions 1-6 of phase 5 give its `status`. No comparison of this
version credits a fix: `verified_fixes` is 0. `fail_before_pass_after_count` counts checks of one project and one requirement alone.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import os
import sys

from . import enough, scope, statements, transitions, words
from .project_report import (CHANGE_LABEL, COMPARISON_KIND, PROJECT_KIND, fmt_mm, fmt_xyz, num, plain_key,
                             scenario_text, value_text, where_text)
from .project_types import VERDICT_ORDER

DEFAULT_REDUCED_MARGIN_MM = 0.01
HOLE_MATCH_MM = 1.0
NOT_EVALUATED_CODES = {"part_missing", "part_ambiguous", "part_match_changed"}
SHAPE_VOL_REL, SHAPE_VOL_ABS, SHAPE_EXTENT_MM, PLACE_MM = 1e-3, 1e-3, 0.01, 0.01   # SPEC 2.2


class NotAProjectResult(ValueError):
    pass


# ---------------------------------------------------------------- input checks

def check_project_result(d, name="input"):
    """Raise NotAProjectResult with a plain message unless d is a SPEC 7 project result."""
    if not isinstance(d, dict):
        raise NotAProjectResult(f"{name} is not a JSON object")
    kind = d.get("kind")
    if kind != PROJECT_KIND:
        if kind == COMPARISON_KIND:
            hint = "it is a comparison; compare two project results"
        elif "holes" in d and "verdict" in d:
            hint = "it is a `motioncheck holes check` result; compare project results from `motioncheck project check`"
        elif "rule" in d and "verdict" in d:
            hint = "it is a single-rule `motioncheck check` result; compare project results from `motioncheck project check`"
        else:
            hint = "expected kind = \"motioncheck.project_result\""
        raise NotAProjectResult(f"{name} is not a project result (kind = {kind!r}): {hint}")
    if d.get("schema", 1) != 1:
        raise NotAProjectResult(f"{name} has schema {d.get('schema')!r}; this comparison reads schema 1")
    if not isinstance(d.get("requirements"), list):
        raise NotAProjectResult(f"{name} has no `requirements` list")


def _d(x):
    return x if isinstance(x, dict) else {}


def _eff(v):
    """Verdict used for the change category: unknown strings count as INCONCLUSIVE."""
    if v is None:
        return None
    return v if v in VERDICT_ORDER else "INCONCLUSIVE"


def classify(before, after):
    """SPEC 5 table on two verdicts; None means absent."""
    if before is None and after is None:
        return "unchanged"
    if before is None:
        return "new_failure" if after == "FAIL" else "added"
    if after is None:
        return "removed"
    if after == "FAIL":
        return "still_failing" if before == "FAIL" else "new_failure"
    if before == "FAIL":
        return "fail_before_pass_after" if after == "PASS" else "failure_now_inconclusive"
    if before == after:
        return "unchanged"
    return "new_inconclusive" if before == "PASS" else "now_passing"


def _of(one, change):
    """The change of a verdict; of two different projects a PASS after counts nothing as resolved."""
    return transitions.OTHER if one is not True and change in transitions.PASSING else change


def _margin_change(bm, am, thr):
    if bm is None or am is None:
        return None, None
    delta = round(am - bm, 9)
    if delta < -thr:
        return delta, "reduced_margin"
    if delta > thr:
        return delta, "increased_margin"
    return delta, None


# ---------------------------------------------------------------- one side of a requirement

def _codes(req):
    out = []
    for r in req.get("reasons") or []:
        if isinstance(r, dict) and r.get("code"):
            out.append(str(r["code"]))
        elif isinstance(r, str):
            out.append(r.split(":")[0])
    return out


def _why(req):
    out = []
    for r in req.get("reasons") or []:
        if isinstance(r, dict):
            out.append(": ".join(str(x) for x in (r.get("code"), r.get("message")) if x))
        elif r:
            out.append(str(r))
    return "; ".join(out[:3]) or None


def _side(req):
    """Nominal state of one requirement on one side, or None when absent."""
    if req is None:
        return None
    items = [i for i in req.get("items") or [] if isinstance(i, dict)] if isinstance(req.get("items"), list) else []
    raw = req.get("verdict")
    eff = _eff(raw) or "INCONCLUSIVE"
    codes = _codes(req)
    not_eval = eff != "FAIL" and (any(c in NOT_EVALUATED_CODES for c in codes)
                                  or (not items and req.get("result") is None and eff == "INCONCLUSIVE"))
    return {"raw": raw, "verdict": eff, "evaluated": not not_eval, "why": _why(req), "items": items}


def _applied_declared(req):
    d = _d(req.get("definition"))
    return bool(d.get("tolerances") or d.get("tolerances_applied"))


def _tol_side(req, side):
    """Tolerance state: evaluated | not_evaluated | none (no tolerance applies) | absent."""
    if req is None:
        return {"state": "absent", "verdict": None, "raw": None}
    t = req.get("tolerance")
    if t is None and req.get("tolerance_skipped"):
        # lead, phase 3: the run switched the analysis off (--no-tolerance): nothing to compare, and no
        # new uncertainty either
        return {"state": "skipped", "verdict": None, "raw": None,
                "why": "tolerance analysis switched off for this run (--no-tolerance)"}
    if isinstance(t, dict):
        raw = t.get("verdict")
        return {"state": "evaluated", "verdict": _eff(raw) or "INCONCLUSIVE", "raw": raw, "block": t,
                "why": None if raw in VERDICT_ORDER else "the tolerance block has no verdict"}
    if _applied_declared(req):
        return {"state": "not_evaluated", "verdict": "INCONCLUSIVE", "raw": None, "declared": True,
                "why": "tolerances are declared for this requirement but were not evaluated: " + (side["why"] or "no reason given")}
    if not side["evaluated"]:
        return {"state": "not_evaluated", "verdict": "INCONCLUSIVE", "raw": None, "declared": False,
                "why": "not evaluated: " + (side["why"] or "the nominal check could not run")}
    return {"state": "none", "verdict": None, "raw": None, "why": "no tolerance applies"}


# ---------------------------------------------------------------- items

def _parts_from_key(key):
    return [k.strip() for k in str(key).split(" | ")] if key else []


def _item_view(it, aspect, nominal_by_key):
    key = it.get("key")
    nom = nominal_by_key.get(key) or {}
    if aspect == "nominal":
        m, p = num(it.get("margin_mm")), num(it.get("margin_proved_mm"))
    else:
        m = num(it.get("worst_margin_mm")) if it.get("worst_margin_mm") is not None else num(it.get("margin_mm"))
        p = num(it.get("proved_margin_mm")) if it.get("proved_margin_mm") is not None else num(it.get("margin_proved_mm"))
    v = {"status": it.get("status"), "margin_mm": m, "margin_proved_mm": p,
         "margin_kind": it.get("margin_kind") or ("evaluated" if aspect == "nominal" else it.get("kind")),
         "where": it.get("where") if isinstance(it.get("where"), dict) else nom.get("where"),
         "correction": it.get("correction"),
         "label": transitions.label(it.get("label") or nom.get("label")), "parts": it.get("parts") or nom.get("parts") or _parts_from_key(key),
         "kind": it.get("kind") or nom.get("kind")}
    if aspect == "tolerance":
        v["scenario"] = it.get("scenario")
    return v


def _items(req, aspect, notes, side_name):
    """{key: view} for one aspect of one requirement (None if the requirement is absent)."""
    if req is None:
        return None
    nominal = {i.get("key"): i for i in req.get("items") or [] if isinstance(i, dict) and i.get("key")}
    if aspect == "nominal":
        raw = req.get("items")
    else:
        raw = _d(req.get("tolerance")).get("items")
    out, bad = {}, 0
    for it in (raw if isinstance(raw, list) else []):
        if not isinstance(it, dict) or not it.get("key"):
            bad += 1
            continue
        if it["key"] in out:
            notes.append(f"{side_name} lists {aspect} item {it['key']} twice; the first is compared")
            continue
        out[it["key"]] = _item_view({**it, "where": statements.place(req, it)[0]} if aspect == "nominal" and it.get("where") else it, aspect, nominal)
    if bad:
        notes.append(f"{side_name}: {bad} {aspect} item(s) without a key could not be compared")
    return out


def _centre(view):
    w = _d(view.get("where"))
    p = w.get("xyz_mm")
    if isinstance(p, (list, tuple)) and len(p) == 3 and all(num(c) is not None for c in p):
        return [float(c) for c in p]
    return None


def _hole_map(b_views, a_views):
    """{after_key: (before_key, distance)} for hole keys present on one side only, matched by centre
    within HOLE_MATCH_MM, closest first, one-to-one."""
    bk = [k for k in b_views if k.startswith("hole:") and k not in a_views]
    ak = [k for k in a_views if k.startswith("hole:") and k not in b_views]
    cand = []
    for a in ak:
        ca = _centre(a_views[a])
        for b in bk:
            cb = _centre(b_views[b])
            if ca and cb:
                dist = math.dist(ca, cb)
                if dist <= HOLE_MATCH_MM:
                    cand.append((dist, a, b))
    out, used = {}, set()
    for dist, a, b in sorted(cand):
        if a not in out and b not in used:
            out[a] = (b, round(dist, 6))
            used.add(b)
    return out


def _side_view(view, state):
    if view is None:
        return None if state == "absent" else {"status": None, "evaluated": False, "margin_mm": None}
    out = {"status": view["status"], "margin_mm": view["margin_mm"], "margin_proved_mm": view["margin_proved_mm"],
           "margin_kind": view["margin_kind"]}
    if "scenario" in view:
        out["scenario"] = view["scenario"]
    return out


def _item_row(aspect, bkey, akey, b, a, bstate, astate, thr, match, why_b, why_a):
    """bstate/astate: present | not_evaluated | absent."""
    key = akey or bkey
    notes = []
    appeared = disappeared = False
    if b is None and bstate == "absent":
        change = "new_failure" if _eff(a["status"]) == "FAIL" else "appeared"
        appeared = True
        status_change = classify(None, _eff(a["status"]))
    elif a is None and astate == "absent":
        change, status_change, disappeared = "disappeared", "removed", True
        if _eff(b["status"]) == "FAIL":
            notes.append("was failing; gone in AFTER, which is not a proof the failure is resolved: check whether the part "
                         "or the item's name changed")
    else:
        bs = _eff(b["status"]) if b else "INCONCLUSIVE"
        as_ = _eff(a["status"]) if a else "INCONCLUSIVE"
        status_change = change = classify(bs, as_)
        if b is None:
            notes.append(f"BEFORE did not evaluate it ({why_b or 'not evaluated'})")
        if a is None:
            notes.append(f"AFTER did not evaluate it ({why_a or 'not evaluated'})")
    bm = b["margin_mm"] if b else None
    am = a["margin_mm"] if a else None
    delta, mchange = _margin_change(bm, am, thr)
    if change in ("unchanged", "still_failing") and mchange:
        change = mchange
    if b and a and (bm is None or am is None):
        notes.append("margin not available " + ("before and after" if bm is None and am is None else
                                                "before" if bm is None else "after") + ": cannot say whether it changed")
    for side, v in (("before", b), ("after", a)):
        if v and v.get("margin_kind") == "at_most":
            notes.append(f"{side} margin is an upper bound (failure without a measured dimension)")
    order = (("before", b), ("after", a)) if change == "fail_before_pass_after" else (("after", a), ("before", b))
    where, where_from = next(((v["where"], n) for n, v in order if v and v.get("where")), (None, None))
    row = {"key": key, "label": (a or b or {}).get("label"), "parts": (a or b or {}).get("parts") or _parts_from_key(key),
           "aspect": aspect, "change": change, "status_change": status_change,
           "before": _side_view(b, bstate), "after": _side_view(a, astate), "delta_mm": delta,
           "where": where, "where_from": where_from, "correction": (a or {}).get("correction"),
           "appeared": appeared, "disappeared": disappeared, "notes": notes}
    if match and bkey and akey and bkey != akey:
        row["before_key"] = bkey
        row["matched_by"] = "hole_centre"
        notes.append(f"hole renamed {bkey} -> {akey}; matched by centre ({match:.3f} mm apart)")
    elif bkey and akey:
        row["matched_by"] = "key"
    return row


def _compare_items(aspect, breq, areq, bstate, astate, hmap, thr, notes, why_b, why_a):
    bv = _items(breq, aspect, notes, "BEFORE") if bstate == "present" else {}
    av = _items(areq, aspect, notes, "AFTER") if astate == "present" else {}
    bv, av = bv or {}, av or {}
    rows, used = [], set()
    for akey, a in av.items():
        if akey in bv:
            bkey, dist = akey, None
        elif akey in hmap and hmap[akey][0] in bv:
            bkey, dist = hmap[akey]
        else:
            bkey, dist = None, None
        if bkey is not None:
            used.add(bkey)
            rows.append(_item_row(aspect, bkey, akey, bv[bkey], a, "present", "present", thr, dist, why_b, why_a))
        else:
            st = bstate if bstate != "present" else "absent"
            rows.append(_item_row(aspect, None, akey, None, a, st, "present", thr, None, why_b, why_a))
    for bkey, b in bv.items():
        if bkey not in used:
            st = astate if astate != "present" else "absent"
            rows.append(_item_row(aspect, bkey, None, b, None, "present", st, thr, None, why_b, why_a))
    return rows


# ---------------------------------------------------------------- one requirement

def _canon(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"), default=str)


def _definition_changed(breq, areq):
    if breq.get("kind") != areq.get("kind"):
        return True
    bs, as_ = breq.get("definition_sha256"), areq.get("definition_sha256")
    if bs and as_:
        return bs != as_
    bd, ad = breq.get("definition"), areq.get("definition")
    if isinstance(bd, dict) and isinstance(ad, dict):
        return _canon(bd) != _canon(ad)
    return None


def _definition_diff(breq, areq):
    bd, ad = breq.get("definition"), areq.get("definition")
    if not (isinstance(bd, dict) and isinstance(ad, dict)):
        return []
    out = []
    for k in list(bd) + [k for k in ad if k not in bd]:
        if _canon(bd.get(k)) != _canon(ad.get(k)):
            out.append({"key": k, "before": bd.get(k), "after": ad.get(k)})
    return out


def _limiting_detail(req, aspect):
    """Item key, label, where, scenario and correction of the limiting item / worst scenario."""
    if req is None:
        return {}
    nominal = {i.get("key"): i for i in req.get("items") or [] if isinstance(i, dict)}
    if aspect == "nominal":
        key = _d(req.get("margin")).get("item")
        it = nominal.get(key) or {}
        if not key:
            fails = [i for i in nominal.values() if i.get("status") == "FAIL"]
            it = fails[0] if fails else {}
            key = it.get("key")
        k = statements.hole(req)[1]
        if k is not None and k < len(req["items"]) and isinstance(req["items"][k], dict):
            it = req["items"][k]
            key = it.get("key")
        own = statements.own(req)                                   # a board can fail for more than the room of its screws, and the label and the margin speak of that alone
        return {"item": key, "label": transitions.label(it.get("label")), "says": statements.words(own) if own else None, "parts": it.get("parts") or _parts_from_key(key),
                "where": statements.place(req, it)[0], "correction": it.get("correction")}
    t = _d(req.get("tolerance"))
    we = _d(t.get("worst_evaluated"))
    key = we.get("item")
    ti = next((i for i in t.get("items") or [] if isinstance(i, dict) and i.get("key") == key), {})
    nom = nominal.get(key) or {}
    return {"item": key, "label": transitions.label(nom.get("label")), "parts": nom.get("parts") or _parts_from_key(key),
            "where": we.get("where") or ti.get("where") or nom.get("where"), "scenario": we.get("scenario"),
            "correction": we.get("correction") or ti.get("correction")}


def _aspect_row(change, bv, av, bstate, astate, breq, areq, aspect, why):
    row = {"before": bv, "after": av, "change": change, "before_state": bstate, "after_state": astate}
    if change in ("new_failure", "still_failing", "fail_before_pass_after", "failure_now_inconclusive", "new_inconclusive",
                  "reduced_margin"):
        src = breq if change == "fail_before_pass_after" else areq
        det = _limiting_detail(src, aspect)
        if change == "fail_before_pass_after":
            det["correction"] = _limiting_detail(areq, aspect).get("correction")
            det["where_from"] = "before"
        else:
            det["where_from"] = "after"
        if not det.get("where"):
            det["where_from"] = None
        row.update({k: v for k, v in det.items() if v is not None})
    if why:
        row["why"] = why
    return row


def _mdict(bm, am, thr, same, bitem=None, aitem=None):
    delta, ch = _margin_change(num(bm), num(am), thr)
    out = {"before": num(bm), "after": num(am), "delta": delta}
    if same and ch:
        out["change"] = ch
    if bitem or aitem:
        out["item_before"], out["item_after"] = bitem, aitem
    return out


def _compare_requirement(rid, breq, areq, thr, before=None, after=None):
    bs, as_ = _side(breq), _side(areq)
    presence = "both" if breq and areq else "added" if areq else "removed"
    notes = []
    row = {"id": rid, "kind": (areq or breq).get("kind"), "presence": presence,
           "coverage": {"before": scope.view(breq, None, before) if breq else None, "after": scope.view(areq, None, after) if areq else None}}       # what each side was checked against, and what it left out
    if presence == "both":
        row["definition_changed"] = _definition_changed(breq, areq)
        if row["definition_changed"]:
            row["definition_diff"] = _definition_diff(breq, areq)
            notes.append("definition changed: rows are not like-for-like")
        elif row["definition_changed"] is None:
            notes.append("could not confirm the definition is unchanged (no definition or definition_sha256 on one side)")
    else:
        row["definition_changed"] = None
    row["like_for_like"] = presence == "both" and row["definition_changed"] is False

    # nominal aspect
    bstate = "absent" if bs is None else "present" if bs["evaluated"] else "not_evaluated"
    astate = "absent" if as_ is None else "present" if as_["evaluated"] else "not_evaluated"
    nchange = classify(bs and bs["verdict"], as_ and as_["verdict"])
    why = "; ".join(x for x in (
        f"BEFORE not evaluated: {bs['why']}" if bstate == "not_evaluated" else None,
        f"AFTER not evaluated: {as_['why']}" if astate == "not_evaluated" else None) if x) or None
    row["nominal"] = _aspect_row(nchange, bs and bs["raw"], as_ and as_["raw"], bstate, astate, breq, areq, "nominal", why)

    # tolerance aspect
    bt = _tol_side(breq, bs) if bs else {"state": "absent", "verdict": None, "raw": None}
    at = _tol_side(areq, as_) if as_ else {"state": "absent", "verdict": None, "raw": None}
    # an inferred "not evaluated" against "no tolerance applies" on the other side is no tolerance at all
    for x, y in ((bt, at), (at, bt)):
        if x["state"] == "not_evaluated" and not x.get("declared") and y["state"] in ("none", "absent", "not_evaluated") \
                and not y.get("declared"):
            x.update(state="none", verdict=None)
    tchange = classify(bt["verdict"], at["verdict"])
    skipped = "skipped" in (bt["state"], at["state"])
    if skipped:
        tchange = "not_compared"
    twhy = "; ".join(f"{n}: {t['why']}" for n, t in (("BEFORE", bt), ("AFTER", at))
                     if t["state"] == "not_evaluated" or (t["state"] == "evaluated" and t.get("why"))) or None
    if bt["state"] == "none" and at["state"] == "none":
        twhy = "no tolerance verdict on either side"
    if skipped:
        twhy = "; ".join(f"{n}: {t['why']}" for n, t in (("BEFORE", bt), ("AFTER", at)) if t["state"] == "skipped")
    row["tolerance"] = _aspect_row(tchange, bt["raw"], at["raw"], bt["state"], at["state"], breq, areq, "tolerance", twhy)

    # margins
    bm, am = _d((breq or {}).get("margin")), _d((areq or {}).get("margin"))
    same_n = nchange in ("unchanged", "still_failing") and presence == "both"
    same_t = tchange in ("unchanged", "still_failing") and bt["state"] == at["state"] == "evaluated"
    btw, atw = _d(_d(bt.get("block")).get("worst_evaluated")), _d(_d(at.get("block")).get("worst_evaluated"))
    btp, atp = _d(_d(bt.get("block")).get("proved")), _d(_d(at.get("block")).get("proved"))
    row["margin"] = {
        "nominal": _mdict(bm.get("margin_mm"), am.get("margin_mm"), thr, same_n, bm.get("item"), am.get("item")),
        "nominal_proved": _mdict(bm.get("margin_proved_mm"), am.get("margin_proved_mm"), thr, False),
        "tolerance_worst": _mdict(btw.get("margin_mm"), atw.get("margin_mm"), thr, same_t, btw.get("item"), atw.get("item")),
        "tolerance_proved": _mdict(btp.get("margin_lower_bound_mm"), atp.get("margin_lower_bound_mm"), thr, False),
    }
    row["margin"]["tolerance_proved"]["complete_before"] = btp.get("complete")
    row["margin"]["tolerance_proved"]["complete_after"] = atp.get("complete")
    for k, b_, a_ in (("nominal", bm.get("margin_mm"), am.get("margin_mm")),
                      ("tolerance_worst", btw.get("margin_mm"), atw.get("margin_mm"))):
        if presence == "both" and (num(b_) is None or num(a_) is None) and bstate == astate == "present" \
                and not (k == "tolerance_worst" and (bt["state"] != "evaluated" or at["state"] != "evaluated")):
            notes.append(f"{k.replace('_', ' ')} margin not available "
                         + ("on either side" if num(b_) is None and num(a_) is None else "before" if num(b_) is None else "after")
                         + ": not compared")
    if row["definition_changed"] and (same_n or same_t):
        notes.append("margins are measured against different definitions")

    # items: key match, then holes by centre (computed once from both aspects' positions)
    def views(req):
        if req is None:
            return {}
        v = _items(req, "tolerance", [], "") or {}
        v.update(_items(req, "nominal", [], "") or {})
        return v
    hmap = _hole_map(views(breq), views(areq))
    items = []
    items += _compare_items("nominal", breq, areq, bstate, astate, hmap, thr, notes,
                            bs and bs["why"], as_ and as_["why"])
    tb = "present" if bt["state"] == "evaluated" else "not_evaluated" if bt["state"] == "not_evaluated" else "absent"
    ta = "present" if at["state"] == "evaluated" else "not_evaluated" if at["state"] == "not_evaluated" else "absent"
    if not skipped:
        items += _compare_items("tolerance", breq, areq, tb, ta, hmap, thr, notes, bt.get("why"), at.get("why"))
    row["items"] = items
    row["notes"] = notes
    return row


def _broken_row(rid, breq, areq, err):
    """Last resort when a requirement cannot be compared at all: keep the verdicts, say why."""
    bv = _d(breq).get("verdict") if breq else None
    av = _d(areq).get("verdict") if areq else None
    return {"id": rid, "kind": _d(areq or breq).get("kind"), "presence": "both" if breq and areq else "added" if areq else "removed",
            "definition_changed": None, "like_for_like": False,
            "nominal": {"before": bv, "after": av, "change": classify(_eff(bv), _eff(av)), "why": f"could not be compared: {err}"},
            "tolerance": {"before": None, "after": None, "change": "unchanged", "why": "could not be compared"},
            "margin": {}, "items": [], "notes": [f"could not be compared: {type(err).__name__}: {err}"]}


# ---------------------------------------------------------------- parts

def _bbox6(b):
    if isinstance(b, dict):
        b = (b.get("min") or []) + (b.get("max") or [])
    if isinstance(b, (list, tuple)) and len(b) == 2 and all(isinstance(x, (list, tuple)) for x in b):
        b = list(b[0]) + list(b[1])
    if isinstance(b, (list, tuple)) and len(b) == 6 and all(num(x) is not None for x in b):
        return [float(x) for x in b]
    return None


def _vec3(p):
    if isinstance(p, (list, tuple)) and len(p) == 3 and all(num(x) is not None for x in p):
        return [float(x) for x in p]
    return None


def _fp_nodes(fp):
    if fp is None:
        return []
    nodes = fp if isinstance(fp, list) else fp.get("nodes") if isinstance(fp, dict) and isinstance(fp.get("nodes"), list) \
        else [fp] if isinstance(fp, dict) else []
    out = []
    for n in nodes:
        if not isinstance(n, dict):
            continue
        g = lambda *ks: next((n[k] for k in ks if n.get(k) is not None), None)  # noqa: E731
        out.append({"path": g("path", "selector"), "solids": g("solids", "solid_count"),
                    "volume": num(g("volume_mm3", "volume")), "bbox": _bbox6(g("bbox_mm", "bbox", "box_mm")),
                    "centroid": _vec3(g("centroid_mm", "centroid"))})
    return out


def _node_delta(b, a):
    """Same-shape / same-place test of SPEC 2.2 between two fingerprints, with deltas."""
    out = {"comparable": False}
    if b["volume"] is None or a["volume"] is None or b["bbox"] is None or a["bbox"] is None:
        return out
    out["comparable"] = True
    dv = a["volume"] - b["volume"]
    ext = lambda bb: [bb[i + 3] - bb[i] for i in range(3)]  # noqa: E731
    de = [round(x - y, 6) for x, y in zip(ext(a["bbox"]), ext(b["bbox"]))]
    same_shape = (b["solids"] == a["solids"] if b["solids"] is not None and a["solids"] is not None else True) \
        and abs(dv) <= SHAPE_VOL_REL * max(abs(a["volume"]), abs(b["volume"])) + SHAPE_VOL_ABS \
        and all(abs(x) <= SHAPE_EXTENT_MM for x in de)
    dc = [round(x - y, 6) for x, y in zip(a["centroid"], b["centroid"])] if a["centroid"] and b["centroid"] else None
    same_place = dc is not None and math.hypot(*dc) <= PLACE_MM
    out.update(volume_delta_mm3=round(dv, 6), extent_delta_mm=de, centroid_delta_mm=dc, same_shape=same_shape,
               same_place=same_place if dc is not None else None)
    return out


def _uses(requirements, alias):
    out = []
    for r in requirements:
        if not isinstance(r, dict):
            continue
        d = _d(r.get("definition"))
        for k, v in d.items():
            if k in ("id", "kind", "basis"):
                continue
            vals = v if isinstance(v, list) else [v]
            if alias in vals:
                if str(r.get("id")) not in out:
                    out.append(str(r.get("id")))
                break
    return out


def _part_view(p):
    if p is None:
        return None
    return {"status": p.get("status"), "identity": p.get("identity"), "input": p.get("input"), "select": p.get("select"),
            "many": p.get("many"), "nodes": len(p.get("nodes") or []), "changes": p.get("changes"),
            "candidates": p.get("candidates") or [], "message": p.get("message")}


#: Independent review of rc4 (N1): "case did not change", and two of its mounts stood 0.6 mm off, one to each side. Volume, box and centre of the two were equal: equal sums are no equal part
SAME_MEASURES = "same volume, size and centre; whether a feature moved isn't known"
MOVED_WHOLE = "same volume and size at another place; whether a feature changed isn't known"


def _same_file(b, a, before, after):
    """Does the part come from the same bytes on both sides, by the same nodes? Then, and only then, a result shows that it is the same part."""
    def nodes(p, res):
        sha = {i.get("slot"): i.get("sha256") for i in res.get("inputs") or [] if isinstance(i, dict)} if isinstance(res.get("inputs"), list) else {}
        some = p.get("nodes") if isinstance(p.get("nodes"), list) else []
        out = [(sha.get(n.get("slot")), n.get("node_path") or n.get("path")) if isinstance(n, dict) else (None, None) for n in some]
        return sorted(out) if out and all(isinstance(s, str) and s and isinstance(x, str) for s, x in out) else None
    x, y = nodes(b, before), nodes(a, after)
    return x is not None and x == y


def part_says(p):
    """What a comparison says of one part, on every surface."""
    if p.get("change") == "unchanged":
        return "did not change: the same file" if p.get("same_geometry") is True else SAME_MEASURES
    return f"moved: {MOVED_WHOLE}" if p.get("change") == "moved" else str(p.get("change"))


def _compare_parts(before, after):
    bl = [p for p in before.get("parts") or [] if isinstance(p, dict) and p.get("alias")] if isinstance(before.get("parts"), list) else []
    al = [p for p in after.get("parts") or [] if isinstance(p, dict) and p.get("alias")] if isinstance(after.get("parts"), list) else []
    bmap, amap = {p["alias"]: p for p in bl}, {p["alias"]: p for p in al}
    reqs = (before.get("requirements") or []) + (after.get("requirements") or [])
    rows = []
    for alias in list(amap) + [a for a in bmap if a not in amap]:
        b, a = bmap.get(alias), amap.get(alias)
        notes, moved, deltas = [], None, None
        ast, bst = (a or {}).get("status"), (b or {}).get("status")
        if b is None:
            change = "added"
        elif a is None:
            change = "removed"
        elif ast in ("missing", "ambiguous"):
            change = ast
            c = [(_d(x).get("selector") or _d(x).get("path") or str(x)) for x in a.get("candidates") or []]
            notes.append(f"{ast} in AFTER" + (f"; candidates: {', '.join(map(str, c[:5]))}" if c else "")
                         + ("; requirements that use it were not evaluated"))
            if bst in ("missing", "ambiguous"):
                notes.append(f"already {bst} in BEFORE")
        elif a.get("identity") == "match_changed":
            change = "match_changed"
            notes.append("the selector now names a different occurrence than the pinned one; requirements that use it "
                         "were not evaluated" + (f": {a['message']}" if a.get("message") else ""))
        else:
            bn, an = _fp_nodes(b.get("fingerprint")), _fp_nodes(a.get("fingerprint"))
            if bst in ("missing", "ambiguous"):
                change = "now_matched"
                notes.append(f"was {bst} in BEFORE")
            elif not bn or not an:
                change = "not_comparable"
                notes.append("no fingerprint on " + ("either side" if not bn and not an else "BEFORE" if not bn else "AFTER")
                             + "; see each result's identity against its lock")
            elif len(bn) != len(an):
                change = "count_changed"
                notes.append(f"{len(bn)} matched node(s) before, {len(an)} after")
            else:
                pairs = []
                if len(bn) == 1:
                    pairs = [(bn[0], an[0])]
                else:
                    by = {n["path"]: n for n in bn}
                    pairs = [(by.get(n["path"]), n) for n in an]
                ds = [(_node_delta(x, y) if x else {"comparable": False}, y["path"]) for x, y in pairs]
                if not all(d["comparable"] for d, _ in ds):
                    change = "not_comparable"
                    notes.append("fingerprints lack volume or box (or node paths differ): not compared")
                else:
                    changed = [(d, p) for d, p in ds if not d["same_shape"]]
                    movedn = [(d, p) for d, p in ds if d["same_shape"] and d["same_place"] is False]
                    change = "changed" if changed else "moved" if movedn else "unchanged"
                    deltas = [{"path": p, **{k: v for k, v in d.items() if k != "comparable"}} for d, p in ds]
                    if len(ds) == 1:
                        moved = ds[0][0].get("centroid_delta_mm") if change != "unchanged" else None
                    for d, p in changed:
                        ext = ", ".join(f"{ax} {v:+.3f}" for ax, v in zip("XYZ", d["extent_delta_mm"]) if abs(v) > 5e-4)
                        notes.append(f"{p or alias} changed shape: volume {d['volume_delta_mm3']:+.3f} mm³, "
                                     + (f"extents {ext} mm" if ext else "same outer box")
                                     + (f", centroid moved {fmt_xyz(d['centroid_delta_mm'])} mm" if d["centroid_delta_mm"] else ""))
                    for d, p in movedn:
                        notes.append(f"{p or alias} moved {fmt_xyz(d['centroid_delta_mm'])} mm ({MOVED_WHOLE})")
            if a.get("identity") == "count_changed":
                notes.append("AFTER: matched node count differs from the pin (requirements are at least INCONCLUSIVE)")
        # true: proven, by the bytes of the file. false: they differ in volume, size or centre. None: nobody has compared the faces
        same = True if change == "unchanged" and _same_file(b, a, before, after) else False if change in ("changed", "moved") else None
        rows.append({"alias": alias, "change": change, "same_geometry": same, "before": _part_view(b), "after": _part_view(a),
                     "moved_mm": moved, "deltas": deltas, "used_by": _uses(reqs, alias), "notes": notes})
    return rows


# ---------------------------------------------------------------- headers and inputs

def _header(res, file):
    pj = _d(res.get("project"))
    return {"file": file, "project": pj.get("name"), "project_file": pj.get("file"), "project_sha256": pj.get("sha256"),
            "inputs": [{"role": i.get("role"), "slot": i.get("slot"), "file": i.get("file"), "sha256": i.get("sha256")}
                       for i in res.get("inputs") or [] if isinstance(i, dict)],
            "verdict": _d(res.get("verdict")) or None}


def _inputs(before, after):
    bi = {i.get("role"): i for i in before.get("inputs") or [] if isinstance(i, dict)}
    ai = {i.get("role"): i for i in after.get("inputs") or [] if isinstance(i, dict)}
    out = []
    for role in list(bi) + [r for r in ai if r not in bi]:
        b, a = bi.get(role) or {}, ai.get(role) or {}
        ch = ("added" if not b else "removed" if not a else
              "same file" if b.get("sha256") and b.get("sha256") == a.get("sha256") else
              "changed" if b.get("sha256") and a.get("sha256") else "unknown (no sha256)")
        out.append({"role": role, "before_file": b.get("file"), "after_file": a.get("file"),
                    "before_sha256": b.get("sha256"), "after_sha256": a.get("sha256"), "change": ch})
    return out


def _threshold(before, after, explicit):
    if explicit is not None:
        v = num(explicit)
        if v is None or v < 0:
            raise ValueError(f"reduced_margin_mm must be a finite number >= 0, got {explicit!r}")
        return v, "given on the command line"
    echoed = []
    for name, r in (("AFTER", after), ("BEFORE", before)):
        v = num(_d(_d(r.get("project")).get("compare")).get("reduced_margin_mm"))
        if v is not None and v >= 0:
            echoed.append((v, name))
    if not echoed:
        return DEFAULT_REDUCED_MARGIN_MM, "default"
    v, name = min(echoed)
    if len({x for x, _ in echoed}) > 1:
        return v, f"the smaller of the two projects' [compare] values (from {name})"
    return v, "project [compare] reduced_margin_mm"


# ---------------------------------------------------------------- summary

RANK = {"new_failure": 0, "still_failing": 1, "failure_now_inconclusive": 2, "new_inconclusive": 3, "part_problem": 4,
        "reduced_margin": 5, "not_compared": 6, "definition_changed": 7, "removed": 8, "disappeared": 8,
        "fail_before_pass_after": 9, "now_passing": 10, "increased_margin": 11, "added": 12, "appeared": 12, "part_info": 13,
        "not_established": 9.5, transitions.OTHER: 8}


def scope_lines(r):
    """What the two sides of a row were checked against, where one of them left something out, or they differ."""
    c = _d(r.get("coverage"))
    b, a = (x if isinstance(x, dict) else None for x in (c.get("before"), c.get("after")))
    if not (b or a) or not any(x and scope.left(x) for x in (b, a)) and (not b or not a or sorted(b.get("against") or []) == sorted(a.get("against") or [])):
        return []
    if b and a and b == a:
        return [scope.line(a)]
    return [f"{k}: {scope.line(x)}" for k, x in (("before", b), ("after", a)) if x]


def left_out_lines(cmp):
    """At the head of a comparison: for every check what a side left out, and where the two were made against different parts. (An unchanged row is only counted further down, and a count is
    silent about what its two results never looked at.)"""
    return [f"{r.get('id')}, {x}" for r in cmp.get("requirements") or [] if isinstance(r, dict) for x in scope_lines(r)]


def _halves(v):
    return statements.both(v.get("nominal"), v["tolerance"]) if v.get("tolerance") else f"nominal {v.get('nominal') or 'n/a'}, tolerance none"


def _vtxt(v, state):
    return v if v else {"not_evaluated": "not evaluated", "none": "none", "absent": "absent"}.get(state, "n/a")


def _of_each(r, m):
    """(the place that the margin before is of, the one after) when they, or the one that the row names, are not the same; None when every number of the row is of one place (review of rc4, W6:
    "margin -0.0500 -> +0.0055 mm; hole at (0, 440)", and that hole had +0.25 both times)."""
    names = {i.get("key"): i.get("label") for i in r.get("items") or [] if isinstance(i, dict)}
    names |= {i.get(k): i.get("label") for i in r.get("items") or [] if isinstance(i, dict) for k in ("before_key", "after_key") if i.get(k)}
    a, b = (names.get(m.get(k)) or m.get(k) for k in ("item_before", "item_after"))
    label = next((_d(r.get(x)).get("label") for x in ("nominal", "tolerance") if m is _d(r.get("margin")).get("tolerance_worst" if x == "tolerance" else "nominal")), None)
    return (a, b) if a and b and (a != b or label and label != b) else None


def _margins(m, of):
    x, y = fmt_mm(m.get("before")), fmt_mm(m.get("after"))
    return f"{x} mm at {of[0]} -> {y} mm at {of[1]}" if of else f"{x} -> {y} mm"


def _summarize(rows, parts, before, after, thr):
    lines, new_f, resolved, other, reduced, not_compared = [], set(), set(), set(), 0, []
    counts = {}

    def add(rank, margin, text):
        lines.append((RANK[rank], num(margin) if num(margin) is not None else math.inf, text))

    for r in rows:
        rid = r["id"]
        if isinstance(r.get("transition"), dict):
            add("not_established", None, transitions.open_line(rid, r["transition"]))
        for n in r.get("notes") or []:
            if "not available" in n or "could not" in n or "not compared" in n:
                not_compared.append(f"{rid}: {n}")
        for i in r.get("items") or []:
            for n in i.get("notes") or []:
                if "not available" in n:
                    not_compared.append(f"{rid} ({i.get('aspect')}) {i.get('key')}: {n}")
        if r.get("definition_changed"):
            diff = "; ".join(f"{plain_key(d['key'])} {value_text(d['key'], d['before'])} -> {value_text(d['key'], d['after'])}"
                             for d in r.get("definition_diff") or [])
            add("definition_changed", None, f"DEFINITION CHANGED {rid}: not like-for-like" + (f" ({diff})" if diff else ""))
        for asp, mkey in (("nominal", "nominal"), ("tolerance", "tolerance_worst")):
            a = r.get(asp) or {}
            ch = a.get("change")
            counts[ch] = counts.get(ch, 0) + 1
            m = _d(_d(r.get("margin")).get(mkey))
            label = a.get("label") or a.get("item")
            of = _of_each(r, m)
            label = None if of and of[0] == of[1] == label else f"limiting: {label}" if of and label else label
            mtxt = (f"; {'worst checked ' if asp == 'tolerance' else ''}margin {_margins(m, of)}"
                    + (f" ({fmt_mm(m.get('delta'))})" if m.get("delta") is not None else "")) if m else ""
            head = f"{rid} ({asp}): {_vtxt(a.get('before'), a.get('before_state'))} -> {_vtxt(a.get('after'), a.get('after_state'))}"
            if ch == "new_failure":
                new_f.add((rid, asp))
            if ch == "fail_before_pass_after":
                resolved.add((rid, asp))
            if ch == transitions.OTHER:
                other.add((rid, asp))
            if ch != "unchanged" and not (asp == "tolerance" and {a.get("before_state"), a.get("after_state")} <= {"none", "absent"}):
                txt = (f"{CHANGE_LABEL.get(ch, ch).split(' (')[0].upper()} {head}"
                       + (f", {CHANGE_LABEL[m['change']]}" if m.get("change") else "") + mtxt + (f"; {label}" if label else ""))
                if ch in ("new_failure", "still_failing", "failure_now_inconclusive", "new_inconclusive") and a.get("where"):
                    txt += f"; where: {where_text(a['where'])}"
                if ch in ("failure_now_inconclusive", "new_inconclusive", "removed") and a.get("why"):
                    txt += f" [{a['why']}]"
                add(ch if ch in RANK else "not_compared", m.get("after"), txt)
            items = [i for i in r.get("items") or [] if i.get("aspect") == asp]
            item_reduced = [i for i in items if i["change"] == "reduced_margin"]
            if m.get("change") == "reduced_margin" and not item_reduced:
                reduced += 1
                add("reduced_margin", m.get("after"), f"REDUCED MARGIN {head}{mtxt}" + (f"; {label}" if label else ""))
            for i in items:
                ic = i["change"]
                if ic == "new_failure":
                    new_f.add((rid, asp))
                if ic == "reduced_margin":
                    reduced += 1
                # one line per notable item, except the one the aspect line already names and items whose
                # other side was not evaluated (the aspect line says why)
                same_item = bool(label) and (i.get("label") == label or i["key"] == a.get("item"))
                cited = same_item and (ic == ch or (ic == "reduced_margin" and ch == "still_failing"))
                unevaluated = any(_d(i.get(s_)).get("evaluated") is False for s_ in ("before", "after"))
                notable = ic in ("new_failure", "reduced_margin", "failure_now_inconclusive", "new_inconclusive", "fail_before_pass_after", transitions.OTHER) \
                    or (ic == "disappeared" and _eff(_d(i.get("before")).get("status")) == "FAIL")
                if notable and not cited and not unevaluated and r.get("presence") == "both":
                    b, af = _d(i.get("before")), _d(i.get("after"))
                    txt = (f"{CHANGE_LABEL.get(ic, ic).split(' (')[0].upper()} {rid} ({asp}) {i.get('label') or i['key']}: "
                           f"{b.get('status') or ('not evaluated' if i.get('before') else 'absent')} {fmt_mm(b.get('margin_mm'))} -> "
                           f"{af.get('status') or ('not evaluated' if i.get('after') else 'absent')} {fmt_mm(af.get('margin_mm'))} mm"
                           + (f" ({fmt_mm(i.get('delta_mm'))})" if i.get("delta_mm") is not None else ""))
                    if ic not in ("fail_before_pass_after", transitions.OTHER) and i.get("where"):
                        txt += f"; where: {where_text(i['where'])}"
                    add("disappeared" if ic == "disappeared" else ic, af.get("margin_mm"), txt)
    for p in parts:
        ch = p["change"]
        if ch in ("missing", "ambiguous", "match_changed", "count_changed"):
            add("part_problem", None, f"PART {p['alias']}"
                + (f" (used by {', '.join(p['used_by'])})" if p.get("used_by") else "") + f": {'; '.join(p['notes']) or ch}")
        elif ch in ("moved", "changed", "now_matched", "added", "removed"):
            add("part_info", None, f"part {p['alias']}: {ch}" + (f"; {'; '.join(p['notes'])}" if p["notes"] else ""))
        elif ch == "not_comparable":
            not_compared.append(f"part {p['alias']}: {'; '.join(p['notes'])}")
    lines.sort(key=lambda x: (x[0], x[1]))
    vb, va = _d(before.get("verdict")).get("overall"), _d(after.get("verdict")).get("overall")
    head = transitions.headline(len(new_f), len(resolved), len(other), reduced, vb, va)
    return {"headline": head, "new_failures": len(new_f), "fail_before_pass_after_count": len(resolved), "reduced_margins": reduced,
            "new_failure_rows": [f"{a} ({b})" for a, b in sorted(new_f)], "counts": counts,
            "lines": [t for _, _, t in lines], "not_compared": not_compared}


# ---------------------------------------------------------------- phase 5: equivalence, fix credit (SPEC 1.7)

def _operation_rows(res):
    """{PROC/OP: the operation's per-requirement output, with id = PROC/OP} (phase5/SPEC.md 2.5)."""
    out = {}
    for pr in res.get("procedures") or [] if isinstance(res.get("procedures"), list) else []:
        if not isinstance(pr, dict) or not pr.get("id"):
            continue
        for op in pr.get("operations") or []:
            if not isinstance(op, dict) or not isinstance(op.get("requirement"), dict):
                continue
            key = f"{pr['id']}/{op.get('id')}"
            r = dict(op["requirement"])
            r["id"] = key
            r["procedure"] = pr["id"]
            r.setdefault("kind", op.get("kind"))
            r["_operation"] = {"procedure": pr["id"], "operation": op.get("id"), "kind": op.get("kind"),
                               "state": op.get("state"), "required": op.get("required"),
                               "effective_required": op.get("effective_required"),
                               "required_by": op.get("required_by")}       # data only (P5-E1)
            out[key] = r
    return out


def _match_rows(bq, aq):
    """[(before id, after id, matched_by)]: by id; an id present on one side only is matched to an unmatched one
    on the other side with the same semantic_sha256 (phase5/SPEC.md 1.7)."""
    pairs, used = [], set()
    b_only = [i for i in bq if i not in aq]
    for aid in aq:
        if aid in bq:
            pairs.append((aid, aid, "id"))
            continue
        sem = aq[aid].get("semantic_sha256")
        bid = next((b for b in b_only if b not in used and sem and bq[b].get("semantic_sha256") == sem), None)
        if bid is not None:
            used.add(bid)
            pairs.append((bid, aid, "equivalence"))
        else:
            pairs.append((None, aid, None))
    for bid in b_only:
        if bid not in used:
            pairs.append((bid, None, None))
    return pairs


def _overall_of(req):
    if not isinstance(req, dict):
        return None
    if req.get("overall"):
        return _eff(req["overall"])
    vs = [_eff(req.get("verdict")), _eff(_d(req.get("tolerance")).get("verdict"))]
    vs = [v for v in vs if v]
    return max(vs, key=VERDICT_ORDER.get) if vs else None


def _num_text(v):
    if isinstance(v, bool) or v is None:
        return str(v).lower() if isinstance(v, bool) else "none"
    if isinstance(v, (int, float)):
        return f"{v:g}"
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_num_text(x) for x in v) + "]"
    if isinstance(v, dict):
        if set(v) >= {"select"}:
            return f"{v.get('input')}:{_num_text(v.get('select'))}" + (" (many)" if v.get("many") else "")
        return "{" + ", ".join(f"{k} {_num_text(x)}" for k, x in v.items()) + "}"
    return str(v)


def change_text(c):
    """One definition change as text: 'travel_mm 0.8 → 0.2'."""
    f = c.get("field")
    if f == "tolerance":
        what = {"added": "added", "removed": "removed"}.get(c.get("change"), "range changed")
        return f"tolerance {c.get('id')} {what}"
    if f == "selectors":
        return f"selectors of {c.get('role')} {_num_text(c.get('before'))} → {_num_text(c.get('after'))}"
    return f"{f} {_num_text(c.get('before'))} → {_num_text(c.get('after'))}"


def _definition_changes(breq, areq):
    """phase5/SPEC.md 1.7: each changed field of the semantic definition (travel, start, direction, threshold,
    band, selectors, tolerance coverage, datum, state, envelope, ...)."""
    bs, as_ = _d(breq.get("semantic")), _d(areq.get("semantic"))
    bd, ad = bs.get("definition"), as_.get("definition")
    if not (isinstance(bd, dict) and isinstance(ad, dict)):
        return []
    out = []
    if bd.get("kind") != ad.get("kind"):
        out.append({"field": "kind", "before": bd.get("kind"), "after": ad.get("kind")})
    bv, av = _d(bd.get("values")), _d(ad.get("values"))
    for k in list(bv) + [k for k in av if k not in bv]:
        if _canon(bv.get(k)) != _canon(av.get(k)):
            out.append({"field": k, "before": bv.get(k), "after": av.get(k)})
    br, ar = _d(bd.get("roles")), _d(ad.get("roles"))
    for role in list(br) + [r for r in ar if r not in br]:
        if _canon(br.get(role)) != _canon(ar.get(role)):
            out.append({"field": "selectors", "role": role, "before": br.get(role), "after": ar.get(role)})
    bt = list(zip(bs.get("tolerance_ids") or [], bd.get("tolerances") or []))
    at = list(zip(as_.get("tolerance_ids") or [], ad.get("tolerances") or []))
    bmap, amap = dict(bt), dict(at)
    for i, t in bt:
        if i in amap and _canon(t) != _canon(amap[i]):
            out.append({"field": "tolerance", "id": i, "change": "changed", "before": t, "after": amap[i]})
    b_only = [(i, t) for i, t in bt if i not in amap]
    a_only = [(i, t) for i, t in at if i not in bmap]
    for i, t in list(b_only):
        twin = next(((j, u) for j, u in a_only if _canon(u) == _canon(t)), None)
        if twin is not None:            # renamed tolerance, same definition: no semantic change
            b_only.remove((i, t))
            a_only.remove(twin)
    out += [{"field": "tolerance", "id": i, "change": "removed", "before": t, "after": None} for i, t in b_only]
    out += [{"field": "tolerance", "id": i, "change": "added", "before": None, "after": t} for i, t in a_only]
    bc, ac = bd.get("context"), ad.get("context")
    if _canon(bc) != _canon(ac):
        if isinstance(bc, dict) and isinstance(ac, dict):
            for k in list(bc) + [k for k in ac if k not in bc]:
                if _canon(bc.get(k)) != _canon(ac.get(k)):
                    out.append({"field": k, "before": bc.get(k), "after": ac.get(k)})
        else:
            out.append({"field": "operation", "before": bc, "after": ac})
    return out


def _rebinds_of(req):
    b = _d(_d(_d(req).get("record")).get("binding"))
    alias = {str(x.get("id")): x for x in b.get("rebinds") or [] if isinstance(x, dict) and x.get("id")}
    acc = [str(x) for x in b.get("accepted") or [] if x]
    return alias, acc


def _binding_changes(breq, areq):
    from .project import diff_bindings
    bb = _d(_d(_d(breq.get("record")).get("binding")).get("current"))
    ab = _d(_d(_d(areq.get("record")).get("binding")).get("current"))
    out = diff_bindings(bb, ab) if bb and ab else []
    brb, bacc = _rebinds_of(breq)
    arb, aacc = _rebinds_of(areq)
    for i, x in arb.items():
        if i not in brb:
            out.append({"kind": "rebind_applied", "id": i, "alias": x.get("alias"), "selector": x.get("selector"),
                        "reason": x.get("reason")})
    for i in aacc:
        if i not in bacc:
            out.append({"kind": "rebind_applied", "id": i, "accept_binding": areq.get("id")})
    return out


def _inputs_differ(before, after):
    rows = _inputs(before, after)
    return any(r["change"] != "same file" for r in rows)


def _status(row, breq, areq, before, after):
    """phase5/SPEC.md 1.7, conditions 1 to 6: (the first one that does not hold, in what way), or ("fail_to_pass", None). None of them is a verification, also not when all hold:
    transitions.py says what stays open."""
    ar = _d(areq.get("record"))
    proof = _d(ar.get("proof"))
    if transitions.same_requirement(breq, areq) is not True:
        ch = row.get("definition_changes") or []
        return "requirement_changed", "; ".join(change_text(c) for c in ch) if ch else None
    rb = [c for c in row.get("binding_changes") or [] if c.get("kind") == "rebind_applied"]
    if rb:
        return "reviewed_remap", "a selection was changed between the two runs: " + "; ".join(
            f"rebind {c['id']}: {c.get('alias')} -> {c.get('selector')}" if c.get("alias") else f"accepted {c['id']}" for c in rb)
    narrowed = [c for c in _d(ar.get("binding")).get("changes") or [] if isinstance(c, dict) and c.get("kind") == "narrowed"]
    blocking = [c for c in _d(ar.get("gate")).get("blocking") or [] if isinstance(c, dict)]
    if narrowed or blocking:
        return "binding_changed", ", ".join([f"narrowed ({len(narrowed)})"] * bool(narrowed) + [
            f"{c.get('code')}" + (f" {c.get('alias') or c.get('tolerance')}" if c.get("alias") or c.get("tolerance") else "") for c in blocking[:3]])
    tr = _d(ar.get("tolerances"))
    missing = [t for t in tr.get("applicable") or [] if t not in (tr.get("applied") or [])]
    if areq.get("tolerance_skipped") or (ar and missing):
        return "nominal_only", "switched off with --no-tolerance" if areq.get("tolerance_skipped") else f"not applied: {', '.join(missing)}"
    if not ar:
        return "proof_incomplete", "the later result has no record of it"
    if not proof.get("complete"):
        return "proof_incomplete", f"asked for {proof.get('required')}, got {proof.get('obtained')}"
    if not _inputs_differ(before, after):
        return "same_geometry", None
    return "fail_to_pass", None


def _phase5_row(row, breq, areq, before, after):
    if not (isinstance(breq, dict) and isinstance(areq, dict)):
        return
    bs, as_ = breq.get("semantic_sha256"), areq.get("semantic_sha256")
    row["semantic_changed"] = (bs != as_) if bs and as_ else None
    row["definition_changes"] = _definition_changes(breq, areq)
    row["binding_changes"] = _binding_changes(breq, areq)
    bo, ao = _overall_of(breq), _overall_of(areq)
    row["overall"] = {"before": bo, "after": ao, "change": classify(bo, ao)}
    one = transitions.same_project(_header(before, None), _header(after, None))
    same = transitions.same_requirement(breq, areq)
    row["like_for_like"] = bool(row.get("like_for_like")) and one is True and same is True
    if ao == "PASS" and bo not in (None, "PASS"):
        status, detail = _status(row, breq, areq, before, after)
        either = [transitions.unpinned(q) for q in (breq, areq)]
        row["transition"] = transitions.transition(
            bo, ao, (_header(before, None), _header(after, None)), status=status, why=detail if status == "requirement_changed" else transitions.why(status, detail),
            requirement=same, parts=None if None in either else sorted({*either[0], *either[1]}))
    if not (one is True and same is True):
        transitions.not_counted(row)


def _moves(summary, rows):
    """What passes after, into the summary: which checks, and what is open of each. No comparison of this version holds a credit (`verified_fixes` says so)."""
    moved = [(r.get("id"), r["transition"]) for r in rows if isinstance(r.get("transition"), dict)]
    summary["verified_fixes"], summary["verified_fix_rows"] = 0, []
    summary["fail_to_pass"] = [rid for rid, t in moved if t["counted"] and t["before"] == "FAIL"]
    summary["unverified_resolutions"] = [{"id": rid, "status": t["status"], "why": t["text"]} for rid, t in moved]


def _compare_procedures(before, after):
    one = transitions.same_project(_header(before, None), _header(after, None))
    def idx(res):
        return {p.get("id"): p for p in res.get("procedures") or [] if isinstance(p, dict) and p.get("id")} \
            if isinstance(res.get("procedures"), list) else {}
    bp, ap = idx(before), idx(after)
    out = []
    for pid in list(ap) + [p for p in bp if p not in ap]:
        b, a = bp.get(pid), ap.get(pid)
        bv, av = _eff(_d(b).get("verdict")) if b else None, _eff(_d(a).get("verdict")) if a else None
        row = {"id": pid, "kind": "procedure", "presence": "both" if b and a else "added" if a else "removed",
               "before": bv, "after": av, "change": _of(one, classify(bv, av))}
        fb = _d(_d(a).get("first_blocked"))
        if fb:
            row["first_blocked_after"] = {"operation": fb.get("operation"), "dependents": fb.get("dependents")}
        out.append(row)
    return out


# ---------------------------------------------------------------- public API

def compare(before: dict, after: dict, reduced_margin_mm: float | None = None, *,
            before_file: str | None = None, after_file: str | None = None) -> dict:
    """The comparison of two project results (_compare). Of a damaged file nothing is compared: NotAProjectResult."""
    def told(*a, **k):
        cmp = _compare(*a, **k)
        format_comparison_text(copy.deepcopy(cmp))                            # (what is only copied is read here for the first time)
        return cmp
    try:
        return told(before, after, reduced_margin_mm, before_file=before_file, after_file=after_file)
    except NotAProjectResult:
        raise
    except (AttributeError, IndexError, KeyError, TypeError, ValueError) as e:
        for name, x in (("BEFORE", before), ("AFTER", after)):
            try:
                told(x, x)
            except Exception:  # noqa: BLE001 - this is the one that cannot be read
                raise NotAProjectResult(f"{name} is damaged: a value in it is not of the kind that belongs there ({type(e).__name__}: {e}). Nothing is compared") from e
        raise


def _compare(before: dict, after: dict, reduced_margin_mm: float | None = None, *,
             before_file: str | None = None, after_file: str | None = None) -> dict:
    """SPEC 5 comparison of two project results; returns the SPEC 7 comparison JSON.

    reduced_margin_mm: None reads the `[compare] reduced_margin_mm` echoed in the results' `project`
    block (the smaller one if they differ), else 0.01. Raises NotAProjectResult for a wrong input."""
    check_project_result(before, "BEFORE")
    check_project_result(after, "AFTER")
    thr, src = _threshold(before, after, reduced_margin_mm)
    notes = []

    def index(res, name):
        out = {}
        for r in res.get("requirements") or []:
            if not isinstance(r, dict) or not r.get("id"):
                notes.append(f"{name}: a requirement entry without an id was skipped")
                continue
            if r["id"] in out:
                notes.append(f"{name}: requirement {r['id']} appears twice; the first is compared")
                continue
            out[r["id"]] = r
        return out
    bq, aq = index(before, "BEFORE"), index(after, "AFTER")
    for res, q, name in ((before, bq, "BEFORE"), (after, aq, "AFTER")):
        for key, r in _operation_rows(res).items():          # phase5/SPEC.md 1.7: PROC/OP rows
            if key in q:
                notes.append(f"{name}: operation {key} has the id of a requirement; the requirement is compared")
            else:
                q[key] = r
    pairs = _match_rows(bq, aq)
    rows = []
    for bid, aid, how in pairs:
        rid = aid or bid
        try:
            row = _compare_requirement(rid, bq.get(bid) if bid else None, aq.get(aid) if aid else None, thr, before, after)
        except Exception as e:  # never crash on an odd result; the row says why
            row = _broken_row(rid, bq.get(bid) if bid else None, aq.get(aid) if aid else None, e)
        op = (aq.get(aid) if aid else None) or (bq.get(bid) if bid else None) or {}
        if isinstance(op.get("_operation"), dict):
            row["operation"] = {**op["_operation"],
                                "before": (bq.get(bid) or {}).get("_operation") if bid else None}
            row["operation"]["before"] = {k: v for k, v in (row["operation"]["before"] or {}).items()
                                          if k in ("required", "effective_required", "required_by")} or None
        if bid and aid:
            row["matched_by"] = how
            if bid != aid:
                row["before_id"] = bid
                row.setdefault("notes", []).append(f"requirement id changed {bid} -> {aid}; matched by its semantic "
                                                   "definition (equivalence)")
        try:
            _phase5_row(row, bq.get(bid) if bid else None, aq.get(aid) if aid else None, before, after)
        except Exception as e:  # noqa: BLE001 - the phase-3 row stands; say why the rest is missing
            row.setdefault("notes", []).append(f"fix verification could not be computed: {type(e).__name__}: {e}")
        rows.append(row)
    try:
        _add_enough(rows, [aq.get(aid) if aid else None for _bid, aid, _how in pairs])
    except Exception as e:  # noqa: BLE001 - same rule: the checker's corrections stand; say why the rest is missing
        notes.append(f"how much is enough for a PASS could not be worked out: {type(e).__name__}: {e}")
    try:
        parts = _compare_parts(before, after)
    except Exception as e:  # same rule as above
        parts = []
        notes.append(f"parts could not be compared: {type(e).__name__}: {e}")
    summary = _summarize(rows, parts, before, after, thr)
    summary["not_compared"] = notes + summary["not_compared"]
    _moves(summary, rows)
    vb, va = _d(before.get("verdict")), _d(after.get("verdict"))
    one = transitions.same_project(_header(before, None), _header(after, None))
    return {"kind": COMPARISON_KIND, "schema": 1,
            "before": _header(before, before_file), "after": _header(after, after_file),
            "settings": {"reduced_margin_mm": thr, "reduced_margin_source": src, "hole_match_mm": HOLE_MATCH_MM},
            "verdict": {"overall": {"before": vb.get("overall"), "after": va.get("overall"),
                                    "change": _of(one, classify(_eff(vb.get("overall")), _eff(va.get("overall"))))}},
            "same_project": one, "same_requirements": transitions.of_all(
                transitions.same_requirement(bq.get(b), aq.get(a)) for b, a, _how in pairs if b and a),
            "inputs": _inputs(before, after),
            "requirements": rows, "parts": parts, "procedures": _compare_procedures(before, after),
            "summary": summary}


def _add_enough(rows, checks):
    """`correction_for_pass` beside each `correction` (always the AFTER result's): the checker's amount reaches the minimum, this one a PASS (enough.py). Where none is known, or the checker's sentence
    says what is not true of this pair, `correction` is the sentence that holds. Each by its own check and pair: another one can have the same sentence."""
    for r, q in zip(rows, checks):
        if not isinstance(q, dict):
            continue
        op = enough._d(q.get("_operation")).get("kind")
        finals, every = enough._finals(q, opening=op), enough.fixes(q, opening=op)
        for x, key, half in ((r.get("nominal"), _d(q.get("margin")).get("item"), "nominal"), (r.get("tolerance"), _d(_d(q.get("tolerance")).get("worst_evaluated")).get("item"), "tolerance"),
                             *((i, i.get("key"), i.get("aspect")) for i in r.get("items") or [] if isinstance(i, dict))):
            if not isinstance(x, dict) or not isinstance(x.get("correction"), str):
                continue
            mine = [f for f in finals if f["said"] == x["correction"] and f["key"] == key and (f["at"][0] == "items") == (half != "tolerance")]
            x["correction_kind"] = r.get("kind")                            # (the advice for board holes is enough by itself: enough.with_limits)
            if mine and mine[0]["entry"]:
                x["correction_for_pass"], x["correction_reaches"] = mine[0]["entry"]["text"], enough.aside(x["correction"], mine[0]["entry"])
                x["correction"] = mine[0]["fit"]
            else:
                x["correction"] = mine[0]["text"] if mine else every.get(x["correction"], x["correction"])


def _change(x):
    return x.get("correction_for_pass") or enough.with_limits(x["correction"], x.get("correction_kind"))


def format_comparison_text(cmp: dict) -> str:
    """_comparison_text; verified-fix claims are off, and nothing about curved parts is called proven (words.py)."""
    names = words.doubtful(words.of_comparison(cmp)) if cmp.get("not_proven") else []
    head, *rest = words.fixes(_comparison_text(transitions.plain(cmp))).split("\n")
    return "\n".join([head, *([f"  {words.note(names)}"] if names else []), *words.lines(rest, names)])


def _two_projects(cmp):
    b, a = _d(cmp.get("before")), _d(cmp.get("after"))
    if cmp.get("same_project") is True:
        return []
    if cmp.get("same_project") is None:
        return [f"  It is not recorded whether both results are of one project: nothing is counted as resolved. {transitions.ONE}"]
    return [f"  TWO PROJECTS: before {b.get('project') or 'no name'} ({b.get('project_file') or 'no file'}), after {a.get('project') or 'no name'} "
            f"({a.get('project_file') or 'no file'}): nothing is counted as resolved. {transitions.ONE}"]


def _comparison_text(cmp: dict) -> str:
    """Console text: header, worst-first lines, then per requirement what changed with where and the
    correction for every new failure, reduced margin and resolved failure."""
    sm = _d(cmp.get("summary"))
    b, a = _d(cmp.get("before")), _d(cmp.get("after"))
    st = _d(cmp.get("settings"))
    vb, va = _d(b.get("verdict")), _d(a.get("verdict"))
    out = [f"Revision comparison: {a.get('project') or b.get('project') or 'project'}",
           f"  before: {b.get('file') or '(in memory)'}: overall {vb.get('overall') or 'n/a'} "
           f"({_halves(vb)})",
           f"  after:  {a.get('file') or '(in memory)'}: overall {va.get('overall') or 'n/a'} "
           f"({_halves(va)})",
           f"  {sm.get('headline', '')}", f"  {transitions.NOTE}", *_two_projects(cmp),
           *(f"  {x}" for x in left_out_lines(cmp)),
           f"  reduced margin = same status and margin down by more than {st.get('reduced_margin_mm')} mm "
           f"({st.get('reduced_margin_source')})"]
    for i in cmp.get("inputs") or []:
        if i.get("change") != "same file":
            out.append(f"  input {i.get('role')}: {i.get('change')}: {i.get('before_file') or 'absent'} -> {i.get('after_file') or 'absent'}")
    if sm.get("lines"):
        out.append("")
        out.append("Worst first:")
        out += [f"  {ln}" for ln in sm["lines"]]
    for r in cmp.get("requirements") or []:
        ch = [r.get(x, {}).get("change") for x in ("nominal", "tolerance")]
        items = [i for i in r.get("items") or [] if (i.get("change") != "unchanged" or i.get("matched_by") == "hole_centre")
                 and not (r.get("presence") != "both" and i.get("change") in ("appeared", "disappeared"))]
        if all(c == "unchanged" for c in ch) and not items and not r.get("definition_changed") and not r.get("notes") \
                and not r.get("transition") and not r.get("semantic_changed"):
            continue
        out.append("")
        out.append(f"{r.get('id')} ({r.get('kind')})" + {"added": ": added (AFTER only)", "removed": ": removed (BEFORE only)"}.get(r.get("presence"), "")
                   + (": DEFINITION CHANGED, not like-for-like" if r.get("definition_changed") else ""))
        for d in r.get("definition_diff") or []:
            out.append(f"    {plain_key(d['key'])}: {value_text(d['key'], d['before'])} -> {value_text(d['key'], d['after'])}")
        if r.get("semantic_changed"):
            out.append("    semantic definition changed: " + "; ".join(change_text(c) for c in r.get("definition_changes") or []))
        t = _d(r.get("transition"))
        if t:
            out.append(f"  recorded as {t.get('before')} before and as {t.get('after')} after. Not established:")
            out += [f"    - {x.get('text')}" for x in t.get("not_established") or []]
        mg = _d(r.get("margin"))
        if r.get("kind") == "pcb_mounting":
            out.append("  (the margin of a hole is the smaller of two: the room for its screw beyond the required one, and what is left of the offset that is allowed; it can fail for its tilt or its seat as well)")
        stated = _d(r.get("tolerance"))                                      # a check with tolerances has one verdict; its halves are said in words (statements.HALF)
        two = bool(stated.get("before") or stated.get("after"))
        for asp, mk in (("nominal", "nominal"), ("tolerance", "tolerance_worst")):
            x = _d(r.get(asp))
            m = _d(mg.get(mk))
            if asp == "tolerance" and {x.get("before_state"), x.get("after_state")} <= {"none", "absent"}:
                out.append("  tolerance none applies")
                continue
            told = [statements.half(x[k]) if two and x.get(k) else _vtxt(x.get(k), x.get(f"{k}_state")) for k in ("before", "after")]
            out.append(f"  {({'nominal': 'as drawn:', 'tolerance': 'with tolerances:'}[asp] if two else f'{asp:<9}')} {told[0]} -> {told[1]}: "
                       f"{CHANGE_LABEL.get(x.get('change'), x.get('change'))}"
                       + (f", {CHANGE_LABEL[m['change']]}" if m.get("change") else "")
                       + (f"; {'worst checked ' if asp == 'tolerance' else ''}margin {_margins(m, _of_each(r, m))}"
                          + (f" ({fmt_mm(m.get('delta'))})" if m.get("delta") is not None else "")
                          if m.get("before") is not None or m.get("after") is not None else ""))     # (what either result proves is in that result alone)
            if x.get("change") in ("new_failure", "still_failing", "fail_before_pass_after", transitions.OTHER, "failure_now_inconclusive", "new_inconclusive") \
                    or m.get("change") == "reduced_margin":
                if x.get("label") or x.get("item"):
                    out.append(f"      {'was limited by' if x.get('change') in ('fail_before_pass_after', transitions.OTHER) else 'limiting'}: "
                               f"{x.get('says') or x.get('label') or x.get('item')}"
                               + (f"; scenario {scenario_text(x['scenario'])}" if x.get("scenario") is not None else ""))
                if where_text(x.get("where")):
                    out.append(f"      {'was at' if x.get('where_from') == 'before' else 'where'}: {where_text(x['where'])}")
                if x.get("correction"):
                    out.append(f"      change: {_change(x)}")
            if x.get("why") and x.get("change") != "unchanged":
                out.append(f"      ({x['why']})")
        for i in items:
            bb, aa = _d(i.get("before")), _d(i.get("after"))
            st = [(statements.half(x["status"]) if two else x["status"]) if x.get("status") else "not evaluated" if i.get(k) else "absent" for k, x in (("before", bb), ("after", aa))]
            half = {"nominal": "as drawn", "tolerance": "with tolerances"}[i["aspect"]] if two else i["aspect"]
            out.append(f"    {CHANGE_LABEL.get(i['change'], i['change'])} ({half}) {i.get('label') or i['key']}: "
                       f"{st[0]} {fmt_mm(bb.get('margin_mm'))} -> {st[1]} {fmt_mm(aa.get('margin_mm'))} mm"
                       + (f" ({fmt_mm(i.get('delta_mm'))})" if i.get("delta_mm") is not None else ""))
            if i["change"] in ("new_failure", "reduced_margin", "fail_before_pass_after", transitions.OTHER, "still_failing", "failure_now_inconclusive"):
                if where_text(i.get("where")):
                    out.append(f"        {'was at' if i.get('where_from') == 'before' else 'where'}: {where_text(i['where'])}")
                if i.get("correction"):
                    out.append(f"        change: {_change(i)}")
            for n in i.get("notes") or []:
                out.append(f"        ({n})")
        for n in r.get("notes") or []:
            out.append(f"  note: {n}")
    procs = [p for p in cmp.get("procedures") or [] if isinstance(p, dict)]
    if procs:
        out.append("")
        out.append("Procedures:")
        for p in procs:
            out.append(f"  {p.get('id')}: {p.get('before') or 'absent'} -> {p.get('after') or 'absent'}: "
                       f"{CHANGE_LABEL.get(p.get('change'), p.get('change'))}")
    shown = [p for p in cmp.get("parts") or [] if p.get("change") != "unchanged"]
    unsure = [p["alias"] for p in cmp.get("parts") or [] if p.get("change") == "unchanged" and p.get("same_geometry") is not True]
    if shown or unsure:
        out.append("")
        out.append("Parts:")
        out += [f"  {', '.join(unsure)}: {SAME_MEASURES}"] if unsure else []
        for p in shown:
            out.append(f"  {p['alias']}: {p['change']}" + (f" (used by {', '.join(p['used_by'])})" if p.get("used_by") else "")
                       + (f": {'; '.join(p['notes'])}" if p.get("notes") else ""))
    if sm.get("not_compared"):
        out.append("")
        out.append("Could not be compared:")
        out += [f"  {x}" for x in sm["not_compared"]]
    return "\n".join(out)


def _load(path, name):
    try:
        with open(path) as fh:
            d = json.load(fh)
    except OSError as e:
        raise NotAProjectResult(f"{name} {path}: cannot read: {e.strerror or e}")
    except json.JSONDecodeError as e:
        raise NotAProjectResult(f"{name} {path}: not valid JSON ({e})")
    check_project_result(d, f"{name} {path}")
    return words.of_file(d)                             # (a PASS that is not proven is none: before anything is compared)


def _write(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w") as fh:
        fh.write(text)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="motioncheck compare", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("before", help="project result of the earlier revision")
    ap.add_argument("after", help="project result of the later revision")
    ap.add_argument("--out", help="write the comparison JSON here")
    ap.add_argument("--html", help="write the comparison as one offline HTML page here")
    ap.add_argument("--reduced-margin-mm", type=float, default=None,
                    help="flag a margin drop larger than this (default: the project's [compare] value, else 0.01)")
    a = ap.parse_args(argv)
    try:
        before, after = _load(a.before, "BEFORE"), _load(a.after, "AFTER")
        cmp = compare(before, after, a.reduced_margin_mm, before_file=a.before, after_file=a.after)
    except (NotAProjectResult, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    words.both(cmp, before, after)
    if a.out:
        _write(a.out, json.dumps(words.texts(cmp), indent=1))
    if a.html:
        from .project_report import render_comparison
        page = words.page(render_comparison(cmp), words.doubtful(cmp) if cmp.get("not_proven") else [])
        _write(a.html, words.out(page, cmp, before, after))
    print(format_comparison_text(cmp))
    for p in (a.out, a.html):
        if p:
            print(f"wrote {p}")
    return 1 if cmp["summary"]["new_failures"] else words.code(0, {"not_proven": (cmp.get("not_proven") or {}).get("after")})


if __name__ == "__main__":
    sys.exit(main())
