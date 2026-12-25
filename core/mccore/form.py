"""Has the checker's record of a run the form that the checker gives it, and is it about this problem? (review 0.1.4 rc2, C2)

The pinned checker writes one form of record, and much in it follows from the rest: what was asked stands in it at a dozen places, a pair is
named wherever it is spoken of, every verdict word follows from numbers beside it. A record in which one of these is another one was
not written by the checker for this problem. Two questions, each answered with a list of what is wrong ([]: nothing):

- `static_result`, `move_result`: the table of results that `check` takes evidence from. Every table has its fields and no other, each of
  its kind; every pair has its own name (a solid, not the alias of a part) and is there once; the requirement is this one, in every
  row; and the words, runs, gaps and counts follow from the distances. Asked by `check` and by `replay`: from a record that is not in
  form nothing is concluded, and in `replay` it is a disagreement;
- `project_record`: everything around these tables. Asked by `replay` alone, because `check` takes nothing from it.

Distances and stations are written with 6 decimals. Where two values that round to the written ones lead to different words, both words
are in form. What is not asked, on purpose, is listed in docs/DATA_MODEL.md, section 3: texts to read, drawings, places and boxes.
`replay --recheck` compares these with a new run, like everything else."""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from types import SimpleNamespace

from . import motion, policy

HALF = 5.1e-7                                           # half a step of the 6 decimals, and a little for the arithmetic here
WORDS = ("PASS", "INCONCLUSIVE", "FAIL")
CODES = {"interference": "FAIL", "below_minimum": "FAIL", "overlap_unknown": "INCONCLUSIVE", "near_threshold": "INCONCLUSIVE",
         "coverage_gap": "INCONCLUSIVE", "search_limit": "INCONCLUSIVE", "evaluation_failure": "INCONCLUSIVE"}
UNKNOWN_OVERLAP, TOUCH = "contact; overlap volume could not be computed", "contact (touching; any overlap within the volume tolerance)"
BELOW = "below minimum clearance", "below minimum clearance, reaching contact"
MEMBER = ("member", "base_member", "other_member", "members")           # what the checker adds to a table that speaks of a rigid group


# ---------------------------------------------------------------------------------------------------------- kinds of values
def _text(x):
    return isinstance(x, str)


def _flag(x):
    return isinstance(x, bool)


def _table(x):
    return isinstance(x, dict)


def _list(x):
    return isinstance(x, (list, tuple))


def _word(x):
    return isinstance(x, str) and x in WORDS


def size(x):
    return motion.is_number(x) and x >= 0


def count(x):
    return isinstance(x, int) and not isinstance(x, bool) and x >= 0


def _maybe(kind):
    return lambda x: x is None or kind(x)


def _each(kind, n=None):
    return lambda x: _list(x) and (n is None or len(x) == n) and all(map(kind, x))


_number, _point = motion.is_number, _each(motion.is_number, 3)
_span = lambda x: _each(motion.is_number, 2)(x) and x[0] <= x[1]  # noqa: E731


def same(a, b):
    """Equal as JSON writes them: the same kinds, the same characters."""
    return _canon(a) == _canon(b)


def _canon(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"), default=str)


def _digest(x):
    return hashlib.sha256(_canon(x).encode()).hexdigest()


def _worst(words):
    return max(words, key=WORDS.index, default="PASS")


def _near(a, b, by=2 * HALF):
    """Can these be the same, when `by` holds one half step for every rounded value that takes part?"""
    return motion.is_number(a) and motion.is_number(b) and abs(a - b) <= by


class _Bad(list):
    """What is wrong, each with its place."""

    def need(self, ok, what):
        if not ok:
            self.append(what)
        return ok

    def form(self, x, where, fields, more=None):
        """x is a table with exactly these fields (and maybe some of `more`), each of its kind: a function, or the value itself."""
        if not isinstance(x, dict):
            return self.need(False, f"{where} is no table")
        kinds, before = {**(more or {}), **fields}, len(self)
        gone, other = sorted(set(fields) - set(x)), sorted(map(str, set(x) - set(kinds)))
        self.need(not gone, f"{where} has no {', '.join(gone[:4])}")
        self.need(not other, f"{where} has a field of no such record: {', '.join(other[:4])[:80]}")
        for k in sorted(set(kinds) & set(x)):
            ok = kinds[k](x[k]) if callable(kinds[k]) else same(x[k], kinds[k])
            self.need(ok, f"{where}: {k} is {_canon(x[k])[:60]}" + ("" if callable(kinds[k]) else f", not {_canon(kinds[k])[:60]}"))
        return len(self) == before


def _names(bad, rows, keys, want):
    """Every wanted pair once, under its own names, and no other."""
    have, need = Counter((p[keys[0]], p[keys[1]]) for p in rows), Counter(want)
    for label, diff in (("missing", need - have), ("repeated or not required", have - need)):
        bad.need(not diff, f"pair(s) {label}: " + ", ".join(sorted(f"{a} / {b}" for a, b in diff))[:200])


# ------------------------------------------------------------------------------------------------------------ a static check
def _settings(F, band):
    from motioncheck.engine import Settings
    return Settings(min_clearance=F, band=band)


def static_result(c, res, pairs):
    """What is wrong with the checker's table of results for a static check. `pairs`: [("@slot:path", "@slot:path")] that it has to hold."""
    bad, F, band = _Bad(), c.min_clearance_mm, c.band_mm
    if not bad.form(res, "it", {"kind": "static_clearance", "verdict": _word, "requirement": {"min_clearance_mm": F, "band_mm": band, "basis": c.basis},
                                "reasons": _each(_table), "closest": _maybe(_table), "pairs": _list, "coverage": _table}):
        return bad
    rows, st = res["pairs"], _settings(F, band)
    reason = {"code": _text, "status": _word, "message": _text}
    for n, p in enumerate(rows, 1):
        if bad.form(p, f"row {n}", {"a": _text, "b": _text, "status": _word, "distance_mm": _maybe(size), "requirement_mm": F, "point_a": _maybe(_point),
                                    "point_b": _maybe(_point), "overlap_mm3": _maybe(size), "contained": _flag, "pruned_bound_mm": _maybe(_number),
                                    "reasons": _list}) and all(
                [bad.form(r, f"row {n}: a reason", reason, {"next_step": _maybe(_text)}) for r in p["reasons"]]):
            bad.need((p["status"], [(r["code"], r["status"]) for r in p["reasons"]]) in _static_words(p, F, band, st),
                     f"row {n}: {p['status']} does not follow from its numbers")
    if bad:
        return bad
    _names(bad, rows, "ab", pairs)
    seen = [p for p in rows if p["distance_mm"] is not None]
    bad.need(res["verdict"] == _worst(p["status"] for p in rows), f"its verdict {res['verdict']} is not the worst of its rows")
    bad.need(same(res["reasons"], sorted(({"a": p["a"], "b": p["b"], **r} for p in rows for r in p["reasons"]), key=lambda r: -WORDS.index(r["status"]))),
             "its reasons are not those of its rows")
    least = min((p["distance_mm"] for p in seen), default=None)
    bad.need(res["closest"] is None if not seen else any(same(res["closest"], {k: p[k] for k in ("a", "b", "distance_mm", "point_a", "point_b")})
                                                         for p in seen if p["distance_mm"] == least), "its closest pair is not the closest of its rows")
    bad.form(res["coverage"], "its coverage", {"pairs": len(rows), "evaluated": len(seen), "pruned": sum(p["pruned_bound_mm"] is not None for p in rows),
                                               "method": _text})
    return bad


def _static_words(p, F, band, st):
    """The (status, [(code, status)]) that a row can have with these numbers (motioncheck.project._static_pair)."""
    d, v, box, bare = p["distance_mm"], p["overlap_mm3"], p["pruned_bound_mm"], p["point_a"] is None and p["point_b"] is None

    def says(code):
        return CODES[code], [(code, CODES[code])]
    if box is not None:
        return [("PASS", [])] if d is None and v is None and not p["contained"] and bare and box + HALF >= F + band + st.margin else []
    if d is None:
        return [says("evaluation_failure")] if v is None and not p["contained"] and bare else []
    if p["point_a"] is None or p["point_b"] is None or v is not None and d > 0:
        return []
    if p["contained"]:
        return [says("interference")] if d == 0 and v is None else []
    out = []
    for x in (d - HALF, d, d + HALF) if d > 0 else (0.0,):
        out.append(says("below_minimum") if x < F - band else says("near_threshold") if x < F + band else ("PASS", []))
    if d == 0:
        if v is None:
            return [says("overlap_unknown")]
        out = (out if v - HALF <= st.overlap_vol_tol else []) + ([says("interference")] if v + HALF > st.overlap_vol_tol else [])
    return out


# ------------------------------------------------------------------------------------------------------------------- a move
SAMPLE = {"distance_mm": size, "travel_mm": _number, "stroke_mm": _number, "translation_mm": _point, "point_on_moving": _maybe(_point),
          "point_on_obstacle": _maybe(_point), "overlap_mm3": _maybe(size)}
RUN = {"s_from": _number, "s_to": _number, "min": size, "overlap_max": size, "bracket_from": _span, "bracket_to": _span, "kind": _text,
       "stroke_from_mm": _number, "stroke_to_mm": _number, "witness": _table}


def move_result(c, res, pairs):
    """The same for a move. `pairs`: [(path of a moving solid, path of an obstacle)]."""
    bad, res = _Bad(), _without_members(res)
    F, band = c.min_clearance_mm, policy.sweep_band(c.band_mm)
    st, u, lo, hi = _settings(F, band), motion.checker_direction(c.direction), c.from_mm, c.from_mm + (c.to_mm - c.from_mm)
    from motioncheck.check import SETTING_KEYS
    if not bad.form(res, "it", {
            "tool": _table, "rule": _table, "assembly": _table, "selection": _table,
            "motion": {"moving": sorted({a for a, _ in pairs}), "direction": u, "travel_mm": [lo, hi]},
            "stroke": _table, "requirement": {"min_clearance_mm": F, "band_mm": band, "basis": c.basis, "overrides": [], "allowed_contact": []},
            "verdict": _word, "reasons": _each(_table), "closest_approach": _maybe(_table), "first_violation": _maybe(_table),
            "contact_intervals": _each(_table),
            "coverage": _table, "settings": {k: getattr(st, k) for k in SETTING_KEYS}, "pairs": _list, "seconds": size, "summary": _table,
            "mode": "general", "start_pose": {"inside_bounding_boxes_of": []}}):
        return bad
    bad.form(res["stroke"], "its stroke", {"start_travel_mm": lo, "end_travel_mm": hi, "length_mm": round(hi - lo, 6), "note": _text})
    movers = len({a for a, _ in pairs}) if len(set(pairs)) == len(pairs) else None
    if bad.form(res["selection"], "its selection", {"moving": _each(_table), "stops": [], "obstacles": count, "excluded": 0, "note": _text}):
        got = [x.get("path") for x in res["selection"]["moving"]]
        bad.need(len(got) * res["selection"]["obstacles"] == len(pairs) and (movers is None or len(got) == movers) and set(got) == {a for a, _ in pairs},
                 "its selection is not the one of this move")
    pose, before = _Pose(c, u, lo), len(bad)
    for n, p in enumerate(res["pairs"], 1):
        _move_row(bad, f"row {n}", p, F, band, st, pose)
    if len(bad) > before:
        return bad
    rows = res["pairs"]
    _names(bad, rows, ("moving", "obstacle"), pairs)
    seen, boxed = [p for p in rows if "pruned" not in p], [p["pruned"]["bounding_box_lower_bound_mm"] for p in rows if "pruned" in p]
    bad.need(all("pruned" in p for p in rows[len(seen):]), "its rows are not in order")
    of = lambda p: {"moving": p["moving"], "obstacle": p["obstacle"]}  # noqa: E731
    bad.need(res["verdict"] == _worst(p["status"] for p in rows), f"its verdict {res['verdict']} is not the worst of its rows")
    bad.need(sorted(map(_canon, res["reasons"])) == sorted(_canon({**of(p), **r}) for p in rows for r in p["reasons"]) and
             [r["status"] for r in res["reasons"]] == sorted((r["status"] for r in res["reasons"]), key=lambda w: -WORDS.index(w)),
             "its reasons are not those of its rows")
    bad.need(same(res["contact_intervals"], [{**of(p), **v} for p in seen for v in p["contact_intervals"]]), "its contacts are not those of its rows")
    bad.form(res["coverage"], "its coverage", {
        "method": _text, "distance": _text, "not_computed": _text, "declared_delta_mm": band, "pairs_evaluated": len(seen), "pairs_pruned": len(boxed),
        "poses_evaluated": sum(p["coverage"]["poses_evaluated"] for p in seen), "pruned_pairs_lower_bound_mm": min(boxed, default=None),
        "unproven_intervals": sum(len(p["coverage"]["not_proven_above_band_mm"]) for p in seen if p["status"] != "FAIL")})
    hint = res["summary"].get("dimension")
    bad.need(hint is None or any(same(hint, p["dimension"]) for p in seen), "its summary has a dimension of none of its rows")
    _closest(bad, res["closest_approach"], [p for p in seen if p["closest"]], F, band, of)
    runs = [(p, v) for p in seen for v in p["violations"]]
    first, x = min((v["s_from"] for _, v in runs), default=None), res["first_violation"]
    bad.need(x is None if not runs else any(fits(x, {
        **of(p), "kind": v["kind"], "travel_bracket_note": _text, "travel_mm": first, "stroke_mm": v["stroke_from_mm"], "bracket_mm": v["bracket_from"],
        "translation_mm": lambda t, s=first: pose.fits(t, s)}) for p, v in runs if v["s_from"] == first), "its first violation is not the first of its rows")
    return bad


def fits(x, fields, more=None):
    """Is x a table of exactly these fields?"""
    return _Bad().form(x, "", fields, more)


def _closest(bad, x, seen, F, band, of):
    """The closest approach of the whole move is that of one of its rows with the least distance; and it is held at poses of that row."""
    least = min((p["closest"]["distance_mm"] for p in seen), default=None)
    rows = [p for p in seen if p["closest"]["distance_mm"] == least and fits(x, {
        **of(p), "requirement_mm": F, **p["closest"], "certified_lower_bound_mm": p["certified_lower_bound_mm"],
        "proven_lower_bound_after_band_mm": round(max(0.0, p["certified_lower_bound_mm"] - band), 6), "attained_over_travel_mm": _span,
        "attained_runs_travel_mm": _each(_span), "value_kind": _text})]
    if not bad.need(rows or not seen and x is None, "its closest approach is not the closest of its rows") or not seen:
        return
    runs, prof = x["attained_runs_travel_mm"], rows[0]["profile"]
    at = {s for s, d in prof if d <= least + 1e-6 + 2 * HALF}                      # (within 1e-6 mm of it: held there)
    bad.need(runs and x["attained_over_travel_mm"] == [runs[0][0], runs[-1][1]] and all(s in at for r in runs for s in r) and
             all(a[1] < b[0] for a, b in zip(runs, runs[1:])) and all(any(a <= s <= b for a, b in runs) for s, d in prof if d == least),
             "the stations of its closest approach do not fit together")


class _Pose:
    def __init__(self, c, u, lo):
        self.u, self.lo = u, lo

    def fits(self, t, s):
        """t is the translation at the station s, both as written."""
        return _point(t) and all(_near(x, k * s) for x, k in zip(t, self.u))

    def sample(self, x, poses):
        """A pose of the profile, as it is written elsewhere. A volume is measured where the solids touch, and nowhere else."""
        return (x["travel_mm"], x["distance_mm"]) in poses and _near(x["stroke_mm"], x["travel_mm"] - self.lo) and \
            self.fits(x["translation_mm"], x["travel_mm"]) and (x["overlap_mm3"] is None or x["distance_mm"] == 0)


def _move_row(bad, where, p, F, band, st, pose):
    """One pair of a move (motioncheck.engine.PairSearch, motioncheck.check._result): its form, and what follows from its profile."""
    R, before = F + band + st.margin, len(bad)
    common = {"moving": _text, "obstacle": _text, "status": _word, "reason": _text, "requirement_mm": F, "allowed_contact": None, "reasons": _list,
              "bbox_moving": _each(_number, 6), "bbox_obstacle": _each(_number, 6), "dimension": _maybe(_table)}
    if isinstance(p, dict) and "pruned" in p:
        if bad.form(p, where, {**common, "status": "PASS", "reasons": [], "dimension": None, "pruned": _table}) and \
                bad.form(p["pruned"], f"{where}: pruned", {"bounding_box_lower_bound_mm": _number}):
            box = p["pruned"]["bounding_box_lower_bound_mm"]
            bad.need(box >= round(R, 4) and p["reason"] == f"no surface within {R:.3f} mm of the swept path (bounding-box bound {box} mm)",
                     f"{where}: boxes that are {box!r} mm apart do not rule it out")
        return
    if not bad.form(p, where, {**common, "closest": _maybe(_table), "end_of_travel_window": None, "stop_certificate": None, "contact_intervals": _list,
                               "certified_lower_bound_mm": _maybe(size), "violations": _list, "allowed_contacts": [], "coverage": _table, "probes": [],
                               "seconds": size, "profile": _each(_each(_number, 2))}):
        return
    cov, prof, runs = p["coverage"], p["profile"], [*p["contact_intervals"], *p["violations"]]
    bad.form(cov, f"{where}: coverage", {"poses_evaluated": count, "spacing_mm": _maybe(_span), "could_hide_violation_mm": _each(_span),
                                         "not_proven_above_band_mm": _each(_span), "faces_used_moving_obstacle": _each(_text, 2)})
    for r in p["reasons"]:
        bad.form(r, f"{where}: a reason", {"code": lambda x: isinstance(x, str) and x in CODES, "status": _word, "message": _text},
                 {"interval": _span, "s": _maybe(_number), "next_step": _maybe(_text)})
    for x in [p["closest"]] if p["closest"] else []:
        bad.form(x, f"{where}: closest", SAMPLE)
    for v in runs:
        bad.form(v, f"{where}: a run", RUN, {"overlap_unknown": True}) and bad.form(v["witness"], f"{where}: a witness", {**SAMPLE, "note": _text})
    if len(bad) > before:
        return
    codes, hint = [r["code"] for r in p["reasons"]], p["dimension"]
    bad.need(hint is None or p["status"] == "FAIL" and same(hint.get("requirement_mm"), F), f"{where}: its dimension is about another requirement")
    bad.need(all(r["status"] == CODES[r["code"]] for r in p["reasons"]), f"{where}: a reason with another word than its code has")
    bad.need(p["status"] == _worst(r["status"] for r in p["reasons"]), f"{where}: {p['status']} does not follow from its reasons")
    low = p["certified_lower_bound_mm"]
    bad.need(p["reason"] == ("; ".join(r["message"] for r in p["reasons"] if r["status"] == p["status"]) if p["reasons"] else
                             "" if low is None else f"proven >= {low:.4f} mm over the stroke"), f"{where}: its reason is not the text of its reasons")
    bad.need(0 <= cov["poses_evaluated"] - len(prof) <= codes.count("evaluation_failure"),           # (the pose that failed is counted, too)
             f"{where}: {cov['poses_evaluated']} poses, and {len(prof)} in its profile")
    if not prof:
        bad.need(not runs and p["closest"] is None and low is None and codes == ["evaluation_failure"], f"{where}: it has no pose")
        return
    poses, at = {(s, d) for s, d in prof}, [s for s, _ in prof]
    if not bad.need(at == sorted(at) and low is not None and p["closest"] is not None, f"{where}: its poses are out of order, or nothing follows from them"):
        return
    gaps = [t - s for s, t in zip(at, at[1:])]
    bad.need(cov["spacing_mm"] is None if not gaps else cov["spacing_mm"] is not None and _near(cov["spacing_mm"][0], min(gaps), 3 * HALF) and
             _near(cov["spacing_mm"][1], max(gaps), 3 * HALF), f"{where}: its spacing is not that of its poses")
    near = p["closest"]
    bad.need(pose.sample(near, poses) and near["distance_mm"] == min(d for _, d in prof), f"{where}: its closest pose is not the closest one")
    bad.need(all(_touches(x, p["contact_intervals"]) for x in [near, *(v["witness"] for v in runs)]), f"{where}: at a pose it touches as none of its contacts says")
    _runs(bad, where, p, F - band, R, st, pose, poses)
    _gaps(bad, where, p, F, band, R)
    hits, below = [v for v in p["contact_intervals"] if v["kind"] == "interference"], [v for v in p["violations"] if v["kind"] in BELOW]
    want = ["interference"] * len(hits) + ["below_minimum"] * bool(below)
    if not want:
        d = min(d for _, d in prof)
        want = ["overlap_unknown"] * any(v["kind"] == UNKNOWN_OVERLAP for v in p["contact_intervals"])
        want += ["near_threshold"] * (d - HALF < F + band and ("near_threshold" in codes or d + HALF < F + band))
        want += ["coverage_gap"] if cov["could_hide_violation_mm"] or cov["not_proven_above_band_mm"] else ["search_limit"] * ("search_limit" in codes)
    bad.need([x for x in codes if x != "evaluation_failure"] == want, f"{where}: the reasons {codes} do not follow from its poses")
    spans = [[v["s_from"], v["s_to"]] for v in hits] + ([[below[0]["s_from"], below[-1]["s_to"]]] if below else [])
    for r in p["reasons"]:
        if CODES[r["code"]] == "FAIL" and spans:
            x = spans.pop(0)
            bad.need("interval" in r and _near(r["interval"][0], x[0]) and _near(r["interval"][1], x[1]),
                     f"{where}: the interval of a reason is not that of its run")
        elif r["code"] == "near_threshold":
            bad.need(_near(r.get("s"), p["closest"]["travel_mm"]), f"{where}: the station of a reason is not the closest one")
        elif r["code"] == "coverage_gap":
            open_ = cov["not_proven_above_band_mm"] or cov["could_hide_violation_mm"]
            bad.need("interval" in r and _near(r["interval"][0], open_[0][0]) and _near(r["interval"][1], open_[-1][1]),
                     f"{where}: the interval of a reason is not what is not proven")


def _touches(x, contact):
    """At a pose with distance 0 a volume was measured, or could not be: as the stretch of contact says that holds this pose."""
    return x["distance_mm"] > 0 or any(v["s_from"] <= x["travel_mm"] <= v["s_to"] and (
        x["overlap_mm3"] is None if v["kind"] == UNKNOWN_OVERLAP else x["overlap_mm3"] is not None and x["overlap_mm3"] <= v["overlap_max"]) for v in contact)


def _runs(bad, where, p, viol, R, st, pose, poses):
    """The stretches of contact and of too little distance: each made of poses of the profile, all of them, and no other; and how far each
    can reach towards the poses before and after it, which the distance there tells (1 mm of distance takes 1 mm of the way)."""
    prof, tol = p["profile"], st.overlap_vol_tol
    at = [s for s, _ in prof]
    alone = len(set(at)) == len(at)                                                 # (a stroke of 1e-7 mm: its stations are written alike)
    contact, below = p["contact_intervals"], [v for v in p["violations"] if v["kind"] in BELOW]
    kinds = {"interference": lambda v: v["overlap_max"] + HALF > tol, UNKNOWN_OVERLAP: lambda v: v.get("overlap_unknown") is True,
             TOUCH: lambda v: v["overlap_max"] - HALF <= tol}
    bad.need(all(v["kind"] in kinds and kinds[v["kind"]](v) and v["min"] == 0 for v in contact), f"{where}: a contact that is none by its own numbers")
    bad.need([v["s_from"] for v in contact] == sorted(v["s_from"] for v in contact), f"{where}: its contacts are out of order")
    bad.need(same(p["violations"], below + [v for v in contact if v["kind"] == "interference"]), f"{where}: its violations are not its runs")
    for v in contact + below:
        inside = [d for s, d in prof if v["s_from"] <= s <= v["s_to"]]
        ok = v["s_from"] in at and v["s_to"] in at and inside and v["min"] in inside and \
            v["bracket_from"][1] == v["s_from"] and v["bracket_to"][0] == v["s_to"] and \
            _near(v["stroke_from_mm"], v["s_from"] - pose.lo) and \
            _near(v["stroke_to_mm"], v["s_to"] - pose.lo) and pose.sample({k: v["witness"][k] for k in SAMPLE}, poses)
        if ok and alone:
            k, w = at.index(v["s_from"]), v["witness"]
            ok = v["min"] == min(inside) and [w["travel_mm"], w["distance_mm"]] == list(prof[max(k - 1, 0)])
            level, last = viol if v["kind"] in BELOW else st.contact_tol, at.index(v["s_to"])
            free = lambda n: max(0.0, min(prof[n][1], R) - level)  # noqa: E731, B023
            ok = ok and _near(v["bracket_from"][0], min(at[k], at[k - 1] + free(k - 1)) if k else at[0], 3 * HALF) and _near(
                v["bracket_to"][1], max(at[last], at[last + 1] - free(last + 1)) if last + 1 < len(at) else at[last], 3 * HALF)
        if ok and v["kind"] in BELOW:
            ok = v["kind"] == BELOW[v["min"] == 0] and (not alone or v["overlap_max"] == max(
                [x["overlap_max"] for x in contact if v["s_from"] <= x["s_from"] and x["s_to"] <= v["s_to"]], default=0.0) and max(inside) - HALF < viol)
        bad.need(ok, f"{where}: the run from s = {v['s_from']!r} is not one of its poses")
    if alone:
        for s, d in prof:
            for runs, there in ((contact, d == 0), (below, d + HALF < viol)):
                bad.need(not there or any(v["s_from"] <= s <= v["s_to"] for v in runs), f"{where}: its pose at s = {s!r} is in none of its runs")


def _gaps(bad, where, p, F, band, R):
    """Between which poses the checker says that nothing is proven: those where it follows, and no other. (Not between a pose that touches,
    or is too close, and one that is not: there a stretch begins.)"""
    prof, cov = p["profile"], p["coverage"]

    def state(d):
        return None if abs(d - (F - band)) <= HALF else (d == 0, d < F - band)
    for name, line in (("could_hide_violation_mm", F - band), ("not_proven_above_band_mm", F + band)):
        said, ends = cov[name], {s for s, _ in prof}
        bad.need(all(x in ends for r in said for x in r) and all(a[1] <= b[0] for a, b in zip(said, said[1:])), f"{where}: {name} is not made of its poses")
        for (s, d), (t, e) in zip(prof, prof[1:]):
            a, b = state(d), state(e)
            if a is None or b is None or t - s <= 4 * HALF:
                continue
            low = max(0.0, (min(d, R) + min(e, R) - (t - s)) / 2)
            if a == b and not a[1] and abs(low - line) <= 3 * HALF:                        # (at the line: either word is in form)
                continue
            there = a == b and not a[1] and low < line
            bad.need(there == any(x <= s and t <= y for x, y in said), f"{where}: {name} does not follow from its poses at s = {s!r} and {t!r}")


def _without_members(x):
    """The table without what the checker adds for a rigid group (motioncheck.groups.post_process)."""
    if isinstance(x, dict):
        return {k: _without_members(v) for k, v in x.items() if k not in MEMBER and not (k == "group" and "verdict" in x)}
    return [_without_members(v) for v in x] if isinstance(x, (list, tuple)) else x


# ----------------------------------------------------------------------------------- everything around the tables of results
def project_record(core, chosen, asm, raw):
    """What is wrong in the checker's record outside of these tables: the head of the run, its inputs and parts, exactly the checks that
    were asked for, each once and in order, and for each of them its definition, its verdict words, its items and margins."""
    bad = _Bad()
    try:
        _project_record(bad, core, chosen, asm, raw)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) as e:
        bad.append(f"malformed ({type(e).__name__})")
    return bad


def _project_record(bad, core, chosen, asm, raw):
    from motioncheck.project import _tool, _units_in_file

    from .schema import Clearance
    roles = [i.role for i in core.inputs]
    moves = [c for c in core.checks if not isinstance(c, Clearance)]
    if raw.get("reasons") and not raw.get("requirements") and not raw.get("procedures"):
        return                                                  # it stopped at the start: nothing is delivered, and its reasons are public
    fields = {"kind": "motioncheck.project_result", "schema": 1, "tool": _tool(), "project": _table, "inputs": _list, "lock": _table, "parts": _list,
              "requirements": _each(_table), "reasons": [], "comparison": None, "options": {"tolerance": False}, "design_revision": None,
              "verdict": _table, "summary": _table, "seconds": size, **({"procedures": _each(_table, 1)} if moves else {}),
              **({"groups": _list} if core.groups else {})}
    if not bad.form(raw, "the record", fields):
        return
    see = _Scene(core, chosen, asm)
    bad.form(raw["project"], "project", {"file": _text, "sha256": _text, "name": _text, "units": "mm", "compare": {"reduced_margin_mm": 0.01}})
    bad.form(raw["lock"], "lock", {"file": _text, "present": False})
    if bad.need(len(raw["inputs"]) == len(roles), "its inputs are not those of the project"):
        for n, (x, i) in enumerate(zip(raw["inputs"], core.inputs), 1):
            bad.form(x, f"inputs[{n - 1}]", {"role": i.role, "slot": n, "file": _text, "sha256": i.sha256, "solids": sum(lf.slot == n for lf in asm.leaves),
                                             "placement_check_ok": True, "units_in_file": _units_in_file(i.file)})
    if bad.need(len(raw["parts"]) == len(core.parts), "its parts are not those of the project"):
        for x, p in zip(raw["parts"], core.parts):
            _part(bad, x, p, see)
    if core.groups and bad.need(len(raw["groups"]) == len(core.groups), "its groups are not those of the project"):
        for x, g in zip(raw["groups"], core.groups):
            _group(bad, x, g, see)
    words = {}
    asked = [c for c in core.checks if isinstance(c, Clearance)]
    if bad.need([q.get("id") for q in raw["requirements"]] == [c.id for c in asked],
                "its requirements are not the static checks of the project, each once"):
        for c, q in zip(asked, raw["requirements"]):
            words[c.id] = _requirement(bad, c.id, q, c, see)
    done = []
    if moves:
        pr = raw["procedures"][0]
        if bad.form(pr, "its procedure", {"id": "core", "basis": _text, "verdict": _word, "first_blocked": _maybe(_table), "first_unresolved": _maybe(_table),
                                          "informational_failures": [], "transitions": [], "states": [see.state],
                                          "operations": _each(_table), "assumptions": _each(_table), "summary": _table}) and \
                bad.need([o.get("id") for o in pr["operations"]] == [c.id for c in moves], "its operations are not the moves of the project, each once"):
            done = [_operation(bad, o, c, see) for c, o in zip(moves, pr["operations"])]
            bad.need(pr["verdict"] == _worst(done), f"its procedure says {pr['verdict']}, and not what its operations say")
            for name, word in (("first_blocked", "FAIL"), ("first_unresolved", "INCONCLUSIVE")):
                if word not in done or word != "FAIL" and "FAIL" in done:
                    bad.need(pr[name] is None, f"{name}: there is none")
                    continue
                c, q = next((c, o["requirement"]) for c, w, o in zip(moves, done, pr["operations"]) if w == word)
                margins, own = [None, *(it.get("margin_mm") for it in q["items"])], {x for p in see.pairs(c) for x in (p, _paths(" | ".join(p)))}
                bad.form(pr[name], name, {
                    "operation": c.id, "key": f"core/{c.id}", "kind": "move", "state": "assembled", "required": True, "effective_required": True,
                    "required_by": [], "dependents": [], "reasons": [r["code"] for r in q["reasons"] if r.get("code")][:8],
                    "pair": lambda x, own=own: x is None or _list(x) and tuple(x) in own, "margin_mm": lambda x, m=margins: x in m,
                    "pose": _maybe(_table), "where": _maybe(_table), "aspect": _maybe(_text), "source": _maybe(_text), "margin_note": _maybe(_text)})
    static = _worst(words.values()) if words else None
    whole = {"nominal": static, "tolerance": None, "overall": _worst([w for w in (static, *done) if w]),
             **({"procedures": _worst(done)} if moves else {})}
    bad.need(len(done) != len(moves) or same(raw["verdict"], whole), f"its verdict {_canon(raw['verdict'])[:80]} is not what its checks say")


def _unnamed(x):
    """The table with every name of a file as "", and the version of Python without its patch level."""
    if isinstance(x, dict):
        return {k: "" if k == "file" and _text(v) else ".".join(v.split(".")[:2]) if k == "python" and _text(v) else _unnamed(v) for k, v in x.items()}
    return [_unnamed(v) for v in x] if _list(x) else x


class _Scene:
    """What the checker finds under each name of the project. It knows a component by its name alone, and takes all solids of it (SCOPE.md)."""

    def __init__(self, core, chosen, asm):
        self.core, self.chosen, self.groups = core, chosen, {g.name: list(g.members) for g in core.groups}
        self.at = {}
        for lf in asm.leaves:
            self.at.setdefault((lf.slot, lf.node_path), []).append(f"@{lf.slot}:{lf.path}")
        self.leaves, self.boxes = {f"@{lf.slot}:{lf.path}": lf for lf in asm.leaves}, {}
        self.asm, self.state = asm, {"id": "assembled", "from": None, "present": "*", "present_solids": len(asm.leaves), "chain": ["assembled"], **{
            k: [] for k in ("removed", "added", "after", "after_keys", "actions", "unresolved")}}

    def key(self, alias):
        return f"@{self.chosen[alias]['slot']}:{self.chosen[alias]['path']}"

    def solids(self, name):
        if name in self.groups:                                                     # all of its members, or nothing
            of = [self.solids(m) for m in self.groups[name]]
            return [k for x in of for k in x] if all(of) else []
        return self.at.get((self.chosen[name]["slot"], self.chosen[name]["path"]), [])

    def select(self, name):
        if name in self.groups:
            return {"members": [self.select(m) for m in self.groups[name]]}
        return {"input": next(p.input for p in self.core.parts if p.alias == name), "select": [self.key(name)], "many": False}

    def apart(self, a, b):
        """How far the kernel's boxes of two solids are apart, as the checker writes it. (No bound for a curved one; what it says is known, though.)"""
        from motioncheck.engine import _box_gap
        from motioncheck.step_loader import bbox
        for k in (a, b):
            if k not in self.boxes:
                self.boxes[k] = bbox(self.leaves[k].shape)
        return round(_box_gap(self.boxes[a], self.boxes[b]), 6)

    def around(self, res, c):
        """Does a table of results for a move speak of the loaded files and of the solids that move? (The names of files are those of copies: record.py.)"""
        from motioncheck.check import _describe, _tool
        asm = self.asm
        files = {"file": "", "sha256": asm.sha256, "root": asm.root_label, "files": asm.load_check.get("files"), "solids": len(asm.leaves),
                 "placement_cross_check": asm.load_check}
        got = [res.get("tool"), res.get("assembly"), (res.get("selection") or {}).get("moving")]
        return same(_unnamed(got), _unnamed([_tool(), files, [_describe(asm, self.leaves[k]) for k in self.solids(c.moving)]])) and \
            fits(res.get("rule"), {"file": _text, "sha256": _text, "name": lambda x: _text(x) and x.endswith(f": core/{c.id}")})

    def sides(self, c):
        """{role: the names that the check gives for it}."""
        if hasattr(c, "against"):
            return {"parts": list(c.parts), "against": list(c.against)}
        return {"moving": [c.moving], "obstacles": list(c.obstacles)}

    def pairs(self, c):
        """The pairs of solids that the checker measures for a check, in its order."""
        a, b = ([k for n in names for k in self.solids(n)] for names in self.sides(c).values())
        return [(x, y) for x in a for y in b]


def _written(c):
    """The direction of a move as the checker repeats it: with 12 decimals."""
    return [round(x, 12) + 0.0 for x in motion.checker_direction(c.direction)]


def _group(bad, x, g, see):
    there, where = bool(see.solids(g.name)), f"group {g.name}"
    if not bad.form(x, where, {"group": g.name, "status": _text, "code": None if there else _text, "identity": "not_pinned" if there else _maybe(_text),
                               "members": _each(_table, len(g.members)), "solids": see.solids(g.name), "problems": [] if there else _list,
                               "message": _maybe(_text)}):
        return
    bad.need((x["status"] == "matched") == there, f"{where}: {x['status']}, and it has {len(x['solids'])} solids")
    for m, have in zip(g.members, x["members"]):
        found = see.solids(m)
        bad.form(have, f"{where}: {m}", {"alias": m, "select": [see.key(m)], "solids": found, "status": "matched" if found else _text,
                                         "identity": "not_pinned" if found else _text})


def _part(bad, x, p, see):
    found, where = see.solids(p.alias), f"part {p.alias}"
    if bad.form(x, where, {"alias": p.alias, "input": p.input, "select": [see.key(p.alias)], "many": False, "status": _text, "identity": "not_pinned",
                           "nodes": _each(_table), "fingerprint": _maybe(_table), "pinned": None, "changes": None, "candidates": _each(_table),
                           "message": _maybe(_text), "next_step": _maybe(_text), "binding_source": "selector"}):
        bad.need((x["status"] == "matched") == bool(found), f"{where}: {x['status']}, and it has {len(found)} solids")
        slot, path = see.key(p.alias)[1:].split(":", 1)
        nodes = [{k: n.get(k) for k in ("slot", "node_path", "solids")} for n in x["nodes"]]
        bad.need(same(nodes, [{"slot": int(slot), "node_path": path, "solids": len(found)}] if found else []), f"{where}: its component is another one")


def _requirement(bad, rk, q, c, see):
    """The checker's record of one check around its table of results. Returns its overall word."""
    static, sides, where, F = hasattr(c, "against"), see.sides(c), f"check {c.id}", c.min_clearance_mm
    band, kind = c.band_mm if static else policy.sweep_band(c.band_mm), "clearance" if static else "insertion"
    way = {} if static else {"direction": motion.checker_direction(c.direction), "start_mm": c.from_mm, "travel_mm": c.to_mm - c.from_mm}
    values, names = {"min_clearance_mm": F, "band_mm": band, **way}, [n for side in sides.values() for n in side]
    asked = {"id": rk, "kind": kind, "basis": c.basis, **values, **(sides if static else {
        "moving": c.moving, "obstacles": sides["obstacles"], "direction": _written(c), "travel_mm": round(c.to_mm - c.from_mm, 12)})}
    if not bad.form(q, where, {
            "id": rk, "kind": kind, "definition": {"requirement": asked, "parts": {n: see.select(n) for n in names}, "tolerances": []},
            "definition_sha256": _text, "basis": c.basis, "parts": sides, "verdict": _word, "evaluated": _flag, "reasons": _each(_table),
            "margin": _maybe(_table), "items": _each(_table), "summary": _table, "tolerance": None, "result": _maybe(_table),
            "sections": _each(_table), "seconds": size, "tolerance_skipped": False, "record": _table, "witnesses": _each(_table),
            "overall": _word, "semantic_sha256": _text, "binding_sha256": _text, "semantic": _table}):
        return q["overall"] if isinstance(q, dict) and _word(q.get("overall")) else "FAIL"
    bad.need(q["overall"] == q["verdict"], f"{where}: overall {q['overall']}, and its verdict {q['verdict']}")
    _digests(bad, where, rk, q, c, see, sides, values, kind)
    lost = [n for n in names if not see.solids(n)]                                  # a name that the checker finds nothing under
    gate = _surroundings(bad, where, rk, q, see, sides, bool(lost), static)
    res = q["result"] or {}
    ended = bool(res) and not static and "stroke" not in res and not res.get("pairs")               # the move could not be set up
    if gate is None or not bad.need(q["evaluated"] == (bool(res) and not ended) and (q["evaluated"] or ended or lost),
                                    f"{where}: evaluated is {q['evaluated']}"):
        return q["overall"]
    if q["evaluated"]:
        _evaluated(bad, where, rk, q, res, gate["blocking"], c, see, SimpleNamespace(kind=kind, values=values))
    else:
        bad.need(q["verdict"] == "INCONCLUSIVE" and not q["items"] and q["margin"] is None and not q["sections"] and not q["witnesses"] and
                 q["reasons"], f"{where}: it was not evaluated, and says something")
    return q["overall"]


def _evaluated(bad, where, rk, q, res, blocking, c, see, asked):
    """What follows from the table of results: word, reasons, one item for each pair that was measured, the margin; and whom sections and
    witnesses are about."""
    static, F = asked.kind == "clearance", c.min_clearance_mm
    bad.need(q["verdict"] == res.get("verdict") or blocking and q["verdict"] == "INCONCLUSIVE", f"{where}: its verdict is not that of its result")
    own = res.get("reasons", [])
    bad.need(same(q["reasons"], [*own, *(r for r in blocking if r not in own)]), f"{where}: its reasons are not those of its result")
    if static:
        bad.need(all(p["pruned_bound_mm"] is None or same(p["pruned_bound_mm"], see.apart(p["a"], p["b"])) for p in res.get("pairs", [])),
                 f"{where}: a pair was ruled out by boxes that are not that far apart")
    else:
        bad.need(see.around(res, c), f"{where}: its result names other files or other moving solids")
        bad.need(_members(q, res, see.groups.get(c.moving), c.moving, see), f"{where}: its result is about another group, or names other members of it")
    seen = [p for p in res.get("pairs", []) if isinstance(p, dict) and p.get("pruned_bound_mm") is None and "pruned" not in p]
    items, by = _without_members(q["items"]), {}
    for x in see.pairs(c):
        by.setdefault(tuple(k if static else k.split(":", 1)[1] for k in x), []).append(x)
    if not bad.need(len(items) == len(seen), f"{where}: {len(items)} items for {len(seen)} pairs"):
        return
    for it, p in zip(items, seen):
        names = by.get((p["a"], p["b"]) if static else (p["moving"], p["obstacle"]), [])
        _item(bad, f"{where}: item {str(it.get('key'))[:60]}", it, p, F, names, static)
    from motioncheck.project import _req_margin
    try:
        fits_ = same(_without_members(q["margin"]), _req_margin(items, res, asked))
    except (KeyError, TypeError, ValueError):
        fits_ = False
    bad.need(fits_, f"{where}: its margin is not that of its items")
    # (of two solids with one path in two files the checker names the first one here: it looks for them by their paths)
    known, line = {_paths(it.get("key")) for it in items}, [round(F, 6), asked.values["band_mm"]]
    for s in q["sections"]:
        bad.need(str(s.get("id")).startswith(rk + "/") and ("error" in s or _paths(s.get("item")) in known and same(s.get("requirement_mm"), F)),
                 f"{where}: a section of another check")
    for w in q["witnesses"]:
        bad.need("error" in w or w.get("rule") == rk and _paths(w.get("item")) in known and isinstance(w.get("expected"), dict) and
                 same([w["expected"].get(k) for k in ("requirement_mm", "band_mm")], line), f"{where}: a witness of another check")


def _paths(item):
    """The paths of the two solids in the name of a pair ("@1:a | @2:b"), or None."""
    return tuple(k.split(":", 1)[-1] for k in item.split(" | ")) if _text(item) else None


def _members(q, res, members, name, see):
    """Does the record of a move say of a rigid group what the checker adds for it, and of a part nothing? (motioncheck.groups.post_process)"""
    from motioncheck.groups import _Attribution
    kept = [{k: v for k, v in res.items() if k != "group"}, q["items"], q["witnesses"], q["margin"]]
    bare = _without_members(kept)
    if members is None:
        return "group" not in res and same(kept, bare)
    who = [(m, k) for m in members for k in see.solids(m)]
    adds = _Attribution({k: ("moving", name, m) for m, k in who})
    adds.walk(bare[0])
    adds.walk(bare[1], "items")
    adds.walk(bare[2], "witnesses")
    adds.attribute(bare[3])
    return same(kept, bare) and fits(res.get("group"), {
        "moving": {"group": name, "members": [{"alias": m, "solid": k} for m, k in who]}, "base": None, "internal_contacts": _each(_table),
        "start_contacts": _each(_table)}, {"start_contacts_error": _text})


def _digests(bad, where, rk, q, c, see, sides, values, kind):
    """What the check means, without its texts, and to which solids it was bound: both with their digests."""
    sem, chosen = q["semantic"].get("definition"), {role: [see.select(n) for n in names] for role, names in sides.items()}
    bad.need(q["definition_sha256"] == _digest(q["definition"]), f"{where}: the digest of its definition is another one")
    bad.need(same(q["semantic"], {"definition": sem, "tolerance_ids": []}) and q["semantic_sha256"] == _digest(sem),
             f"{where}: the digest of its meaning is another one")
    if bad.form(sem, f"{where}: its meaning", {"kind": kind, "values": values, "roles": chosen, "tolerances": [],
                                               "context": None if kind == "clearance" else _table}) and kind != "clearance":
        bad.need(same(sem["context"].get("operation"), {
            "kind": "move", "min_clearance_mm": values["min_clearance_mm"], "band_mm": values["band_mm"], "roles": chosen, "from_mm": c.from_mm,
            "to_mm": c.to_mm, "direction": values["direction"]}), f"{where}: its meaning is another move")
    if bad.form(q["record"].get("binding"), f"{where}: binding", {"pinned": False, "sha256": q["binding_sha256"], "pinned_sha256": None, "changes": [],
                                                                  "rebinds": [], "accepted": [], "current": _table}):
        now = q["record"]["binding"]["current"]
        bad.need(set(now) == {"rule", "roles", "tolerances", "datums", "context", "rebinds"} and now["rule"] == rk and
                 _digest({k: v for k, v in now.items() if k != "rule"}) == q["binding_sha256"], f"{where}: the digest of its solids is another one")


def _surroundings(bad, where, rk, q, see, sides, lost, static):
    """The record of who took part, and of what was let pass (`lost`: the checker finds nothing under a name). Returns its gate, or None."""
    rec, solids = q["record"], {role: [k for n in names for k in see.solids(n)] for role, names in sides.items()}
    passed = q["verdict"] == "PASS"
    if not bad.form(rec, f"{where}: record", {
            "schema": 1, "rule": rk, "frame": _table, "dependencies": _each(_table), "binding": _table, "gate": _table,
            "occurrences": [{"role": role, "selection": "alias", "aliases": names, "solids": solids[role], "count": len(solids[role]),
                             "membership_sha256": _digest(solids[role])} for role, names in sides.items()],
            "tolerances": {k: [] for k in ("declared", "applicable", "applied", "not_applied", "out_of_scope")},
            "proof": {"required": "nominal", "obtained": "nominal_proved" if passed else "none", "complete": passed},
            "semantic_sha256": q["semantic_sha256"], "binding_sha256": q["binding_sha256"], "definition_sha256": q["definition_sha256"]}):
        return None
    inputs = [{"role": i.role, "slot": n, "file": "", "sha256": i.sha256} for n, i in enumerate(see.core.inputs, 1)]
    if bad.form(rec["frame"], f"{where}: frame", {"units": "mm", "inputs": _each(_table), "datums": [], "envelopes": [],
                                                  "state": None if static else see.state}):
        bad.need(same(_unnamed(rec["frame"]["inputs"]), inputs), f"{where}: its inputs are others")
    names = [(n, role) for role, side in sides.items() for n in side]
    if bad.need(len(rec["dependencies"]) == len(names), f"{where}: it depends on other parts"):
        for x, (n, role) in zip(rec["dependencies"], names):
            there = bool(see.solids(n))
            bad.form(x, f"{where}: part {n}", {
                "alias": n, "roles": [role], "via": [f"role {role}"], "required": True, "usable": there, "irrelevant_because": None,
                "status": "matched" if there else _text, "identity": "not_pinned" if there else _text, "state": "resolved" if there else _text,
                "candidate_rebind": None if there else _maybe(_table)})
    gate = rec["gate"]
    if not bad.form(gate, f"{where}: gate", {"pass_allowed": not lost, "blocking": _each(_table), "verified_failure": _maybe(_flag),
                                             "unverified_failure": _maybe(_table)}, {"usable_part": _table}):
        return None
    bad.need(bool(gate["blocking"]) == lost and not (lost and passed), f"{where}: what blocks it is not what is missing")
    bad.need(lost or gate["unverified_failure"] is None and "usable_part" not in gate and gate["verified_failure"] is (
        True if q["verdict"] == "FAIL" else None), f"{where}: its gate does not say what it let pass")
    return gate


def _item(bad, where, it, p, F, names, static):
    """One line of the checker's list of pairs with their margins (project._static_items, project._motion_items). `names`: the pairs of solids
    that the row p can be about (two solids of different files may share a path)."""
    failed, change = p["status"] == "FAIL", None
    if static:
        d, high = p["distance_mm"], failed and (p["contained"] or (p["overlap_mm3"] or 0) > 1e-3)
    else:
        d, change = (p["closest"] or {}).get("distance_mm"), (p["dimension"] or {}).get("change_mm") if failed else None
        high = failed and change is None and d is not None
    if not bad.form(it, where, {
            "key": _text, "kind": "pair", "label": _text, "parts": lambda x: _each(_text, 2)(x) and tuple(x) in names, "status": p["status"], "value_mm": d,
            "requirement_mm": F, "margin_mm": _maybe(_number), "margin_proved_mm": _maybe(_number), "margin_kind": "at_most" if high else "evaluated",
            "where": _maybe(_table), "correction": _maybe(_text)}):
        return
    m = it["margin_mm"]
    bad.need(it["key"] == " | ".join(it["parts"]), f"{where}: its name is not that of its parts")
    bad.need(m is None if d is None and change is None else motion.is_number(m) and (_near(m, d - F) if change is None else m == -round(change, 6)),
             f"{where}: a margin of {m!r} mm")
    proven = None if p["status"] != "PASS" else m if static else None if p["certified_lower_bound_mm"] is None else round(p["certified_lower_bound_mm"] - F, 6)
    bad.need(same(it["margin_proved_mm"], proven), f"{where}: a proven margin of {it['margin_proved_mm']!r} mm")


def _operation(bad, o, c, see):
    """One move, as the checker's procedure lists it. Returns its overall word."""
    F, band, where, q, u = c.min_clearance_mm, policy.sweep_band(c.band_mm), f"check {c.id}", o.get("requirement"), _written(c)
    if not bad.need(isinstance(q, dict), f"{where}: it has no record"):
        return "FAIL"
    frame = {"axis": None, "target": None, "origin_mm": None, "direction": u, "frame": _text, "origin_note": _text}
    bad.form(o, where, {
        **{k: [] for k in ("required_by", "depends_on", "blocked_by", "prerequisites", "blocked_by_transitions", "assumed_prerequisites", "datums",
                           "claims_conditional_on")},
        "id": c.id, "key": f"core/{c.id}", "kind": "move", "state": "assembled", "required": True, "effective_required": True, "basis": c.basis,
        "prerequisite_status": "met", "result_conditional": False, **{k: q.get(k) for k in ("verdict", "overall", "evaluated")},
        "mover": {"kind": "part", "alias": c.moving, "solids": see.solids(c.moving)}, "frame": lambda x: fits(x, frame),
        "path": {"from_mm": c.from_mm, "to_mm": c.to_mm, "direction": u}, "condition": {"min_clearance_mm": F, "band_mm": band, "stop": None},
        "claims": [f"straight-line path clear by {F:g} mm"] if q.get("overall") == "PASS" else [], "not_claimed": _each(_text), "requirement": _table})
    return _requirement(bad, f"core/{c.id}", q, c, see)
