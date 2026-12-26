"""The first page of an exported report, for somebody who has never seen the program (Phase 19, cold user, problems 1 and 2).

It says which file was checked, what moves where, against what, how much room was asked for and found, what is missing and where, and what the
answer covers. The complete record with digests, paths and claims stays below it (report.py). Nothing is judged here: verdicts, gaps and margins are those of
the finding (evidence.py); a place on the way is counted from the start of the motion. No digest, no JSON path and no word of the
program's own custody stands here.
"""
from __future__ import annotations

import datetime as _dt
import html
import os
import re
from decimal import Decimal

from . import bounds
from .bounds import dec
from .evidence import overlaps as _overlaps
from .evidence import scope as _scope
from .evidence import statements as _statements

CSS = """
.plain{border:1px solid #c9d0d7;border-radius:8px;padding:14px 18px 10px;margin:12px 0 26px;font-size:14px}
.plain h2{border:0;margin:18px 0 4px;font-size:16px}.plain p{margin:6px 0}.plain td,.plain th{font-size:13.5px}
.plain th{width:190px;background:none;color:#3a424b}.plain ul{margin:2px 0;padding-left:18px}.plain .foot{border-top:1px solid #e6e9ed;padding-top:8px}
@media print{.plain{border:0;padding:0;break-after:page}.plain h2,.plain tr{break-inside:avoid}}
"""
NOTE = "The numbers come from one result file, which the complete record below names. Lengths are in millimetres (mm)."
FOOT = "This page reports a calculation on the CAD file. It is no approval to build, buy, release or use anything."
WRITTEN = "Written {}. It speaks of the files as they were then, and not of what was changed since."
UNTRIED = "Nobody has tried this. After a change the check has to run again."
MINIMUM = "This reaches the minimum alone; a PASS takes more, and how much is not known here."

def _e(x):
    return html.escape("" if x is None else str(x), quote=True)


def _mm(x, digits=3):
    return f"{x:.{digits}f} mm"


def _digits(margin):
    """How many decimals the numbers of one check need: three, and more when a gap that is a little too small would read as the required one."""
    x, value, need = margin.get("margin_mm"), margin.get("value_mm"), margin.get("requirement_mm")
    for n in (3, 4, 5):
        if (not x or round(abs(x), n) > 0) and (not value or round(abs(value), n) > 0) and (None in (value, need) or (value < need) == (round(value, n) < round(need, n))):
            return n
    return 6


def _least(*x):
    """The sum of these numbers for a sentence that says "at least" or "proven": rounded down, never to the nearest."""
    return f"{bounds.floor_text(sum(map(dec, x)), 3)} mm"


def _most(x):
    """A number for a sentence that says "at most": rounded up."""
    return f"{bounds.ceil_text(dec(x), 3)} mm"


def _list(names, most=12):
    names = list(dict.fromkeys(names))
    if len(names) > most:
        return ", ".join(names[:most]) + f" and {len(names) - most} more"
    return " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)


def _axis(u):
    """'+X' for a direction along an axis, else its three numbers."""
    k = max(range(3), key=lambda i: abs(u[i]))
    if abs(u[k]) > 0.999999:
        return ("+" if u[k] > 0 else "-") + "XYZ"[k]
    return "the direction (" + ", ".join(f"{x:.3f}" for x in u) + ")"


def _point(p, digits=2):
    return ", ".join(f"{a} {x:.{digits}f}" for a, x in zip("XYZ", p)) + " mm"


#: what the form calls a check by itself (web/src/authoring/forms.ts, blankSpec), with a number when the name is taken
AUTOMATIC = re.compile(r"(clearance|no_interference|pcb_mounts|removal|insertion|rotation|tool_access|lift_off|slide)(?:_\d+)?")


def names_of(checks, motions, solid):
    """{id of a check: its heading}: the name that the user gave it, without its procedure as long as that is one check. Two that have the same automatic name
    ("removal", "removal_2") are told apart by what moves (second cold user)."""
    ends = [str(k).rsplit("/", 1)[-1] for k in checks]
    kinds, out = [m[1] if (m := AUTOMATIC.fullmatch(e)) else None for e in ends], {}
    for k, e, kind in zip(checks, ends, kinds):
        if kind and kinds.count(kind) > 1:
            f = checks[k].get("main") or checks[k]["tolerance"]
            m = motions.get(f.get("motion_id")) or {}
            who = _list([solid(x) for x in m.get("moving") or f.get("parts") or []], 4)
            out[k] = f"{kind.replace('_', ' ')}: {who}" if who else e
        else:
            out[k] = e if ends.count(e) == 1 else str(k)
    return {k: v if list(out.values()).count(v) == 1 else f"{v} ({str(k).rsplit('/', 1)[-1]})" for k, v in out.items()}


def objects(raw, key):
    """The objects of a list of a result; a file can hold anything there."""
    v = raw.get(key) if isinstance(raw, dict) else None
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


def files_of(raw):
    """The names of the STEP files that were checked."""
    return list(dict.fromkeys(os.path.basename(i["file"]) for i in objects(raw, "inputs") if isinstance(i.get("file"), str) and i["file"]))


def title(raw, project, given=None):
    """The checked file first: a project often keeps the name of its first file (cold user, problem 15). `project`: the one of the result, by its own record."""
    files = _list(files_of(raw or {}))
    if given or not files:
        return given or project or "MotionCheck report"
    return files + ", with the requirements of " + (f"project {project}" if project else "a project that the result does not name")


def overall_of(raw):
    """The overall verdict of a result, when it is a word; a file can hold anything there."""
    v = (raw or {}).get("verdict")
    v = v.get("overall") if isinstance(v, dict) else None
    return v if isinstance(v, str) else None


def reasons(claim):
    """Why a result is not the current one, for somebody who does not know the program: the claim's own sentences for a page that is saved (ownership.THEN). This page has none of its
    own: it said of a copied result "it was not made by this Workbench", and the claim "an authentic run result, copied" (found by the interface lane)."""
    some = claim.get("reasons") or []
    # another STEP file in the project is a change of the project file, and the one that says something. Whether its checks were changed as well cannot be told
    # here (the result holds the digest of the earlier file, not its text): it is not claimed
    said = [r for r in some if r.get("code") != "project_changed" or "input_redeclared" not in {x.get("code") for x in some}]          # (a trial brings its STEP file itself: there both are said)
    return list(dict.fromkeys(r["then"] for r in said if isinstance(r.get("then"), str)))


def movement(m):
    """(what the motion is, in words; a function that says where a position lies on it) of the motion of a finding."""
    t, r = m.get("translation"), m.get("rotation")
    if t:
        a, b, u = t["from_mm"], t["to_mm"], t["direction"]
        if abs(a) < 5e-7:
            how = ", starting at the drawn position"
        elif abs(b) < 5e-7:
            how = ", ending at the drawn position"
        else:
            how = f", from {_mm(a)} to {_mm(b)} seen from the drawn position"
        return (f"{_mm(abs(b - a))} in a straight line along {_axis(u)}{how}",
                lambda v: "at the start of the motion" if abs(v - a) < 5e-7 else f"{_overlaps.station(abs(v - a), 3, (0, abs(b - a)))} mm after the start of the motion")
    if r:
        return (f"turned from {r['from_deg']:.1f} to {r['to_deg']:.1f} degrees about the axis through {_point(r['axis_point_mm'])} along "
                f"{_axis(r['axis_direction'])}; 0 degrees is the drawn position", lambda v: f"at {_overlaps.station(v, 1, (r['from_deg'], r['to_deg']))} degrees")
    return None, None


def _range(way, motion):
    """'from about 60.60 to 74.40 mm after the start of the motion': where there is less room than required, or the checker's own range and its limit."""
    at, t = way.get("about"), motion.get("translation")
    lo, hi = (at["from"], at["to"]) if at else (way["from"], way["to"])
    r = motion.get("rotation")
    if t:
        lo, hi, tail, whole = lo - t["from_mm"], hi - t["from_mm"], " mm after the start of the motion", (0.0, t["to_mm"] - t["from_mm"])
    else:
        tail, whole = " degrees", (r["from_deg"], r["to_deg"]) if r else None
    say = lambda x: _overlaps.station(x, 2, whole)  # noqa: E731
    if at:
        return f"less than required from about {say(lo)} to {say(hi)}{tail}"
    lo, hi = map(say, _overlaps.outward(lo, hi, 2, whole))         # (the checker's own range: not shorter than it is, and not longer than the way)
    if way.get("below_mm") is not None and way["below_mm"] <= 0:
        return f"they reach into each other from {lo} to {hi}{tail}"
    return (f"found below {_mm(way['below_mm'])} " if way.get("below_mm") is not None else "too close ") + f"from {lo} to {hi}{tail}"


def scope_of(f):
    """What the check was made against and what it left out (motioncheck/scope.py), by the record of the check. The list of the parts that were there is no answer to it: a page that took it named
    a beam that the check had been told to leave out, and said that the answer holds against it (independent review of the rc4 packages, W1)."""
    c = f.get("coverage") or {}
    return {"subject": c.get("subject") or [], "against": c.get("against"), "left_out": c.get("left_out"), "others": c.get("others") or 0, "stops": c.get("stops") or []}


def _against(what, solid):
    """What the check was made against. A declared end stop is named as that: the parts touch there, and that is what was asked for (known issue of rc6)."""
    return _scope.against(what, solid) + "".join(f". {solid(x['solid'])}: {x['says']}" for x in what["stops"])


VERDICTS = ("PASS", "FAIL", "INCONCLUSIVE", "ERROR", "NOT_RUN")
_RANK = {"FAIL": 0, "ERROR": 1, "INCONCLUSIVE": 1, "NOT_RUN": 1, "PASS": 2}


def whole_verdict(f, tolerance):
    """The verdict of a check: with its tolerances, where it states some (C-TO1: a check that fails with its tolerances was headed PASS)."""
    some = [f.get("verdict"), *([tolerance.get("verdict")] if tolerance and tolerance.get("verdict") != "NOT_RUN" else [])]       # (left out in this run: its own line says so)
    return min(some, key=lambda v: _RANK.get(v, 1))


def _between(f, m, claim):
    """The three numbers of a motion in one line: what was measured, what is certain for the whole way, what is required; and what that leaves open between the measured
    positions (critic, second look, C; second cold user: "is 4.000 or 0.801 the answer?"). The word for what is certain stays off a page that
    certifies nothing (Phase 17, test_an_exported_page_says_why)."""
    g = f.get("margin") or {}
    value, low, need = g.get("value_mm"), g.get("proved_mm"), g.get("requirement_mm", f.get("floor_mm"))
    certain = claim.get("current") and f.get("verdict") == "PASS" and low is not None and need is not None and need + low > 0
    if not m or value is None and not certain or value is not None and value <= 0:
        return ""
    seen = f"Measured: {_mm(value, _digits(g))} at the closest position tried. " if value is not None else ""      # (a part that stayed far away was not measured)
    asks = f"Required: {_mm(need, _digits(g))}." if need is not None else ""
    if not claim.get("current"):
        return f"{seen}{asks} Between the measured positions the gap can be smaller. How small it can be is said only for a current result."
    if certain:
        if g.get("proved_where") and f.get("kind") in SILENT:       # what lifts, slides or turns touches the part that it does so on: the number is said with where it holds
            return f"{seen}Proven: at least {_least(need, low)}, {g['proved_where']}. {asks}"
        return f"{seen}Proven for the whole way{', the end stop apart' if scope_of(f)['stops'] else ''}: at least {_least(need, low)}. {asks}"
    return f"{seen}{asks} Between the measured positions the gap can be smaller."


def deciding(f):
    """What is said of a check: the first of its statements (motioncheck/statements.py), all of it from one row of the result. This page puts no value of one row beside a place of another
    (browser review of rc3: "17.106 mm" stood beside a contact at 18). A finding without them has its margin, which is one row, too, and no place."""
    some = f.get("statements") or []
    if some and (some[0]["value"] is not None or not (f.get("margin") or {}).get("margin_mm")):
        return some[0]
    g = f.get("margin") or {}
    value, left = g.get("value_mm"), g.get("margin_mm")
    pair = g.get("pair") if len(g.get("pair") or []) == 2 else None
    room = f.get("kind") == "pcb_mounting"
    return {"role": "deciding", "status": f.get("verdict"), "quantity": "screw_room" if room else "gap", "says": "room for the screw in its hole" if room else "gap", "between": None if room else pair,
            "of": g.get("label") if room else None, "value": value, "unit": "mm", "at_most": bool(g.get("upper_bound")), "overlap": g.get("overlap"), "overlap_mm": g.get("overlap_mm"), "limit": g.get("requirement_mm"),
            "sense": "min", "difference": None if left is None else abs(left), "side": None if left is None else "missing" if left < 0 else "spare",
            "difference_at_least": bool(value is not None and value <= 0 and g.get("overlap") and not g.get("overlap_mm") and g.get("basis") != "suggested_change" and not room), "at": None, "point_mm": None,
            "points_mm": None, "scenario": None, "bound": g.get("kind") == "at_least"}


def _decimals(s):
    left = None if s["difference"] is None else s["difference"] if s["side"] == "spare" else -s["difference"]
    return _digits({"margin_mm": left, "value_mm": s["value"], "requirement_mm": s["limit"]})


def _amount(x, s):
    return f"{x:.{_decimals(s)}f} mm" if s["unit"] == "mm" else f"{x:.0f}" if s["unit"] == "count" else f"{x:.{_decimals(s)}f} degrees"


def _same_gap(s, m):
    """(first position, last position, on every measured position between them) at which the gap of this statement was measured: a part that slides past another at
    the same distance has no special place (second cold user). None without such positions."""
    pair, value = set(s.get("between") or []), s.get("value")
    rows = sorted((t["value"], t["distance_mm"]) for t in ((m or {}).get("tracks") or {}).get("sampled") or [] if set(t.get("pair") or []) == pair and
                  isinstance(t.get("value"), (int, float)) and isinstance(t.get("distance_mm"), (int, float)))
    here = [i for i, r in enumerate(rows) if value is not None and abs(r[1] - value) <= 1e-6]
    return (rows[here[0]][0], rows[here[-1]][0], here[-1] - here[0] == len(here) - 1) if here else None


def found(s, m, solid, place, verdict=None):
    """How much there is, between what, at which position and point: of one statement."""
    value, pair = s["value"], s["between"] or []
    if value is None:
        if s.get("at_least_mm") is not None:
            return f"at least {_least(s['at_least_mm'])}{f' between {solid(pair[0])} and {solid(pair[1])}' if len(pair) == 2 else ''}, everywhere on the way: proven, and nothing had to be measured"
        return "not measured: the checker proved a distance without measuring it, or could not decide" if verdict != "PASS" else \
            "not measured: the checker ruled out the parts that this check was made against, without measuring a distance"
    who = f"between {' and '.join(solid(x) for x in pair)}" if len(pair) == 2 else ""
    if s["quantity"] != "gap":
        text = f"{'+' if s['quantity'] == 'screw_room' and value >= 0 else ''}{_amount(value, s)}: {s['says']}" + (f", {who}" if who else "") + (f" ({s['of']})" if s["of"] else "")
    elif value <= 0 and pair:
        text = f"none: {' and '.join(solid(x) for x in pair)} {zero(s)}"
    else:
        text = f"{'at most ' + _most(value) if s['at_most'] else _amount(value, s)} {who}"
    same = _same_gap(s, m) if value > 0 and s["quantity"] == "gap" and s["role"] != "first" else None
    if place and same and same[1] - same[0] > 1e-6:
        t = (m or {}).get("translation")
        a, b = (x - t["from_mm"] if t else x for x in same[:2])
        text += f", {'the same at every measured position' if same[2] else 'first'} from {a:.3f}" + (f" to {b:.3f}" if same[2] else "") + (" mm after the start of the motion" if t else " degrees")
    elif place and s["at"]:
        text += f", {'beginning ' if s.get('begins') else ''}{place(s['at']['value'])}"
    if s["point_mm"]:
        text += f", {'for example ' if same and same[1] > same[0] else ''}at {_point(s['point_mm'])}"
    return text + (f" ({s['scenario']})" if s["scenario"] else "")


def zero(s):
    """What a distance of 0 is, by the record (motioncheck/overlaps.py): an overlap, with its depth where one is recorded, or not."""
    over = s.get("overlap")
    return _overlaps.SAID[over] + (f" by {_mm(s['overlap_mm'])}" if over and s.get("overlap_mm") else "")


def left_over(s, searched=False):
    """('Missing', 'Too much' or 'To spare', how much): the difference of this very quantity and its limit; None when the row has no difference."""
    x = s["difference"]
    if x is None and s.get("at_least_mm") is not None and s["limit"] is not None and s["status"] == "PASS":
        return "To spare", f"at least {_least(s['at_least_mm'], -s['limit'])}"
    if x is None or s["status"] not in ("PASS", "FAIL"):
        return None
    if s["side"] == "missing":
        name = "Missing" if s["sense"] == "min" else "Too much"
        if s["at_most"] and s["value"] is not None and s["value"] > 0:
            return name, "at least " + _least(x)                    # the gap can be smaller than what was found
        if s["quantity"] == "gap" and s["overlap"] and s["overlap_mm"]:
            return name, _amount(x, s) + " (the overlap and the required gap together)"
        if s["difference_at_least"]:
            return name, f"more than {_least(x)}: the required gap, and the depth of the overlap, which the check does not give"
        if s["quantity"] == "gap" and s["value"] is not None and s["value"] <= 0 and s["overlap"] is None:
            return name, f"{_amount(x, s)}, the required gap; if the parts overlap, which the check does not say, its depth as well"
        if s.get("sampled"):                                        # of a way: what is missing where it was measured, and never offered as enough (C-SW1)
            return name, f"{_amount(x, s)} where it was measured; between the measured positions it can be more"      # (no "at least": a measured number is rounded to the nearest)
        return name, _amount(x, s)
    return "To spare", "at least " + _least(x) if s.get("bound") else "at most " + _most(x) if searched or s["at_most"] else _amount(x, s)


def asked(s):
    """The limit of the statement, and which way it goes."""
    if s["limit"] is None:
        return None
    if s["quantity"] == "gap":
        return _amount(s["limit"], s)
    return f"{'at least' if s['sense'] == 'min' else 'at most'} {_amount(s['limit'], s)}: {s['says']}"


def _proven_with(tolerance, current):
    """What is proven of a check that passes with its tolerances: of every case of them. What is proven of the drawing alone says nothing of that."""
    g = (tolerance or {}).get("margin") or {}
    if not current or (tolerance or {}).get("verdict") != "PASS" or not g.get("proved_complete") or g.get("proved_mm") is None:
        return None
    return f"at least {_least(g['proved_mm'])} more than required, in every case of the declared tolerances"


def _proven(f, m, current):
    """What is proven of a check at rest that passed; of a motion `_between` says it. None when there is nothing to say."""
    g = f.get("margin") or {}
    if m and (g.get("value_mm") or 0) > 0:
        return None
    low, need = g.get("proved_mm"), g.get("requirement_mm")
    if not current or f.get("verdict") != "PASS" or low is None or need is None:
        return None
    where = f" ({g['proved_where']})" if g.get("proved_where") else " everywhere on the way" if m else ""
    return f"at least {_least(low)} more than required{where}, which is a gap of {_least(need, low)}"


#: the checker names these for every operation; they are about a driver in its screw (the complete record keeps the whole list)
OF_A_TOOL = {"tip engagement", "thread engagement"}
IN_WORDS = {"hand/handle access": "room for a hand or a handle"}


#: codes of the checker's reasons (engine.py, procedure.py) for a reader who does not know it; its own words stay in the complete record
OPEN = {
    **_statements.REASONS,
    "near_threshold": "the gap is so close to the required one that the calculation cannot tell on which side it is",
    "coverage_gap": "between two measured positions too little could be proven", "evaluation_failure": "the geometry could not be measured there: the part may be broken in the file",
    "part_missing": "a part of the check is not in the file", "part_ambiguous": "a part of the check fits several parts of the file",
    "tolerance_unproven": "with the tolerances too little could be proven", "tolerance_unsupported": "the tolerances of this check cannot be calculated",
    "stop_not_reached": "the part does not reach its declared end stop", "prerequisite_unresolved": "a step before it has no answer", "transition_destination_unreached": "the motion before it does not reach the position that this check starts from",
}


def _where_open(way, place):
    """The stretch of a motion that is not decided, as a part of a sentence ("from at the start of the motion to at the start of the motion": known issue of rc6)."""
    a, b = place(way[0]), place(way[1])
    bare = lambda x: x[3:] if x.startswith("at ") else x  # noqa: E731
    return a if a == b else f"from {bare(a)} to {bare(b)}"


def _undecided(f):
    codes = [r.get("code") for r in f.get("reasons") or [] if isinstance(r.get("code"), str)]
    said = list(dict.fromkeys(OPEN[c] for c in codes if c in OPEN))
    if f.get("verdict") == "NOT_RUN":
        return "this check was not made"
    return "; ".join(said[:2]) if said else "the calculation gave no answer; its own words are in the complete record"


def _covers(f, m, top=None, solid=str, tolerance=None):
    """What the answer holds for. `f` with the verdict of the whole check; `top`: the row that decides, `tolerance`: the finding with the declared tolerances."""
    v, what = f.get("verdict"), scope_of(f)
    varied = bool(tolerance) and tolerance.get("verdict") in ("PASS", "FAIL", "INCONCLUSIVE")               # (not when they were declared and left out in this run)
    if unsound(f, tolerance):
        return "Nothing: the record of this check contradicts itself, and no conclusion is drawn from it."
    # (up to its colon: what follows explains it in the checker's own terms)
    end = [IN_WORDS.get(x, x).split(":", 1)[0] for x in f.get("not_claimed") or [] if isinstance(x, str) and (x not in OF_A_TOOL or f.get("kind") == "tool_approach")]
    if v == "PASS":
        said = ("The answer holds for this one " + ("rotation" if (m or {}).get("rotation") else "straight way") if m else
                "The answer holds for the parts where they are drawn") + ", for rigid parts as they are drawn in the file" + (" and in every case of the declared tolerances" if varied else "") + ", and against the parts named here" + \
            (f", not against {_scope.left(what, solid).removesuffix(', left out in the check')}." if _scope.left(what) else f"; {_scope.UNKNOWN}." if what["against"] is None else ".")
    elif v == "FAIL":
        less = not top or top["sense"] == "min" or top["quantity"] == "hole_count"
        why = "at the place above there is less room than required." if less else f"{top['says']}: more than allowed."
        if top and top["scenario"]:
            said = f"The answer holds for the declared tolerances, in the case that is named above: {why}"
        else:
            said = "The answer holds for the parts as they are drawn in the file: " + why
    else:
        said = "There is no answer: this is neither a pass nor a failure."
    others = ["parts that are not named here"] if v == "PASS" and what["against"] is not None and what["left_out"] is None else []        # (nobody recorded what else was there)
    loose = "bending, and more play or difference in manufacture than declared" if varied else "bending, play and differences in manufacture"
    return said + " Not covered: " + ", ".join([*others, *(["other ways"] if m else []), loose, *end[:6]]) + (
        f" and {len(end) - 6} more (complete record)" if len(end) > 6 else "") + "."


def unsound(f, tolerance=None):
    """Does the record of a check that is called a PASS hold a row that says otherwise? (An edited or damaged file: every row of a PASS keeps its limit, ownership._all_pass.)"""
    def low(x):
        m, v, need = (x.get(k) if isinstance(x.get(k), (int, float)) else None for k in ("margin_mm", "value_mm", "requirement_mm"))
        return m is not None and m < -1e-5 or x.get("sense") in (None, "min") and None not in (v, need) and v < need - 1e-5
    for x in (f, tolerance or {}):
        if x.get("verdict") == "PASS" and (
                any(i.get("status") in ("FAIL", "INCONCLUSIVE") or low(i) for i in x.get("items") or [] if isinstance(i, dict)) or low(x.get("margin") or {}) or
                any(s.get("status") == "FAIL" or s.get("side") == "missing" and (s.get("difference") or 0) > 1e-5 for s in x.get("statements") or [] if x is not f or not s.get("scenario"))):
            return True
    return False


def _counted(checks, overall, whole=True):
    """The sentence about all checks. It says of them what each one says, and nothing where none is left, or where one contradicts the whole or itself. A step that the procedure does not require
    decides nothing (procedure.py, `effective_required`): it is named beside them. `whole`: no contradiction and no gap was found in the file."""
    asked = {k: x for k, x in checks.items() if not any(f.get("effective_required") is False for f in x.values())}
    more = [k for k in checks if k not in asked]
    n, bad = len(asked), sum(any(f.get("verdict") == "FAIL" for f in x.values()) for x in asked.values())
    odd = sum(unsound(x.get("main") or {}, x.get("tolerance")) for x in checks.values())
    if not checks:
        return None, "This file records no check: its heading is all that it says, and nothing here bears it out."
    if odd:
        return None, f"This file contradicts itself: {'1 of its checks is' if odd == 1 else f'{odd} of its checks are'} called a pass, and the record of it says otherwise."
    if overall == "PASS" and any(f.get("verdict") not in ("PASS", "NOT_RUN") for x in asked.values() for f in x.values()):          # (an edited file: "PASS as recorded ... All passed" stood above its own FAIL)
        return None, f"This file contradicts itself: its heading says PASS, and {bad} of its {n} checks failed." if bad else "This file contradicts itself: its heading says PASS, and not all of its checks passed."
    if not whole:
        line = f"{len(checks)} check{'s are' if len(checks) != 1 else ' is'} recorded in it. Whether these are all of them is not known: the file contradicts itself or is not complete, as said above."
    elif n == 1:
        line = "1 check was made. " + {"FAIL": "It failed.", "PASS": "It passed."}.get(overall, "It could not be decided.")
    else:
        line = f"{n} checks were made. " + {"FAIL": f"{'All' if bad == n else bad} failed." if bad else "None failed by itself, but the whole does.", "PASS": "All passed."}.get(overall, "Not all could be decided.")
    if more and whole:
        lost = sum(any(f.get("verdict") == "FAIL" for f in checks[k].values()) for k in more)
        line += f" {len(more)} more {'is' if len(more) == 1 else 'are'} not required, and {'decides' if len(more) == 1 else 'decide'} nothing" + (f": {'it' if len(more) == 1 else lost} failed." if lost else ".")
    return line, None


#: the kinds of checks for which the checker works out no advice. That is said: a report with a place and no advice read as if one was missing (review of rc4, W10)
SILENT = ("lift_off", "slide", "swing")
NO_ADVICE = ("No advice is worked out for a lift-off, a slide or a hinge. The place above is where the room is missing: more room there, or another way, and then the check again.")


def _help(f, solid):
    """What the checker says would help, for every pair that fails."""
    some, out = f.get("changes") or [], []
    for c in some:
        if c.get("text"):
            out.append(f"{c['label']}: {c['text'].rstrip('.')}." + ("" if c.get("contains") or c.get("checker_mm") is None or f.get("kind") == "pcb_mounting" else f" {MINIMUM}"))
    if not out:
        return None
    return "<ul>" + "".join(f"<li>{_e(x)}</li>" for x in out) + "</ul>" + (f"<div>{_e(f['changes_note'])}</div>" if f.get("changes_note") else "") + f"<div>{UNTRIED}</div>"


def _check(name, f, tolerance, m, solid, claim, chip):
    """One check: a heading and a table of plain lines."""
    said, place = movement(m) if m else (None, None)
    g, rows, group, what = f.get("margin") or {}, [], (m or {}).get("group") or {}, scope_of(f)
    if m:
        rows.append(("What moves", _e(_list([solid(x) for x in m.get("moving") or []]) + (f" (group {group['name']})" if isinstance(group, dict) and group.get("name") else ""))))
        rows.append(("How", _e(said)))
        rows.append(("Against", _e(_against(what, solid))))
    else:
        mine = what["subject"] or [x for x in f.get("parts") or [] if x not in (what["against"] or [])]          # (every part that the record names, not the closest pair alone)
        rows.append(("What is checked", _e("the holes of a board over their mounts" if f.get("kind") == "pcb_mounting" else "the room between parts where they are drawn") +
                     (_e(": " + _list([solid(x) for x in mine])) if mine else "")))
        rows.append(("Against", _e(_against(what, solid))))
    if _scope.left(what):
        rows.append(("Not checked", _e(_scope.left(what, solid) + ". Nothing is said about " + ("it" if len(what["left_out"] or []) + what["others"] == 1 else "them") + " here.")))
    drawn = [deciding(f)] + (f.get("statements") or [])[1:]
    drawn = [x for x in drawn if not (tolerance and x["scenario"])] or drawn     # (an operation has the row of its tolerance case in its own list, too)
    said = _statements.together(drawn, (tolerance or {}).get("statements") or [])
    top, first = said[0], next((x for x in said[1:] if x["role"] == "first"), None)
    whole = whole_verdict(f, tolerance)
    stop = top["quantity"] in ("stop_gap", "stop_early")                         # the end stop is asked for contact at the end; the required gap is that to every other part
    need = f"contact with the end stop at the end of the way{'; ' + _mm(f['floor_mm']) + ' to every other part' if f.get('floor_mm') is not None else ''}" if stop else asked(top) or (_mm(f["floor_mm"]) if f.get("floor_mm") is not None else None)                      # (a check that was settled by boxes alone has no row with a limit)
    rows.append(("Required", _e(need or "not stated")))
    rows.append(("Reason given", f"“{_e(f['basis'])}”" if f.get("basis") else "none"))
    if whole in ("PASS", "FAIL"):
        more = _between(f, m, claim) if not top["scenario"] and not stop else ""
        rows.append(("Found" if top["quantity"] != "gap" else "Smallest measured gap" if m and top["value"] is not None else "Smallest gap", _e(found(top, m, solid, place, whole)) + (f"<div>{_e(more)}</div>" if more else "")))
        left = left_over(top, (f.get("margin") or {}).get("searched"))
        rows += [(left[0], _e(left[1]))] if left else []
        if first and first["at"] and first["at"] != top["at"]:
            rows.append(("First too close", _e(found(first, m, solid, place, "FAIL"))))
        if top["scenario"]:                                          # with its tolerances the check is decided by the worst case; what the drawing alone has stands beside it, and says so
            plain, more = drawn[0], left_over(drawn[0], (f.get("margin") or {}).get("searched"))
            rows.append(("As drawn", _e(f"{_statements.half(plain['status'])}: " + found(plain, m, solid, place, plain["status"]) + (f"; {more[0].lower()}: {more[1]}" if more else "") +
                                        ". This is without the declared tolerances.")))
        elif any(x["scenario"] for x in said[1:]):
            worst = next(x for x in said[1:] if x["scenario"])
            more = left_over(worst)
            rows.append(("Worst case" if set(worst["between"] or []) == set(top["between"] or []) else "Worst case of the parts with a tolerance", _e(found(worst, m, solid, place, worst["status"]) + (f"; {more[0].lower()}: {more[1]}" if more else ""))))
        rest = [x for x in said[1:] if x["role"] == "other" and not x["scenario"] and x is not drawn[0] and x["row"] != drawn[0]["row"] and (x["status"] == "FAIL" or f.get("kind") == "pcb_mounting")]
        if rest:
            def one(x):
                more_ = left_over(x)
                return f"{found(x, m, solid, place, x['status'])}; required {asked(x) or 'not stated'}" + (f"; {more_[0].lower()}: {more_[1]}" if more_ else "")
            rows.append(("Also asked for" if all(x["status"] == "PASS" for x in rest) else "Also", "<ul>" + "".join(f"<li>{_e(one(x))}</li>" for x in rest[:8]) + "</ul>" +
                         (f"<div>{len(rest) - 8} more stand in the complete record.</div>" if len(rest) > 8 else "")))
        ways = [(c["label"], w) for c in f.get("changes") or [] for w in c.get("stretches") or []] if m else []
        if ways:
            rows.append(("Where", "<ul>" + "".join(f"<li>{_e(a)}: {_e(_range(w, m))}</li>" for a, w in ways[:6]) + "</ul>"))
        sure = _proven_with(tolerance, claim.get("current")) if top["scenario"] or tolerance and whole == "PASS" else _proven(f, m, claim.get("current"))
        rows += [("Proven", _e(sure))] if sure else []
        better = _help(f if f.get("changes") or not tolerance else tolerance, solid)
        rows += [("What would help", better or _e(NO_ADVICE))] if better or whole == "FAIL" and f.get("kind") in SILENT else []
    else:
        if top["value"] is not None:
            rows.append(("Found" if top["quantity"] != "gap" else "Smallest measured gap" if m else "Smallest gap", _e(found(top, m, solid, place)) + "<div>This was measured; it is no answer.</div>"))
        ways = [r["interval"] for r in f.get("reasons") or [] if place and len(r.get("interval") or []) == 2]
        rows.append(("Why not decided", _e(_undecided(f) + (f": {_where_open(ways[0], place)}" if ways else ""))))
        if f.get("next_steps"):
            rows.append(("Next step", "".join(f"<div>{_e(x)}</div>" for x in f["next_steps"][:4])))
    if tolerance is None:
        rows.append(("Tolerances", "none: the dimensions of the drawing alone were checked"))
    else:
        rows.append(("With tolerances", "declared, but left out in this run" if tolerance.get("verdict") == "NOT_RUN" else _statements.half(tolerance.get("verdict"))))
    rows.append(("What this covers", _e(_covers({**f, "verdict": whole} if not unsound(f, tolerance) else f, m, top, solid, tolerance))))
    return f"<h2>{_e(name)}: {chip({**f, 'verdict': whole})}</h2><table>" + "".join(f"<tr><th>{k}</th><td>{v}</td></tr>" for k, v in rows) + "</table>"


def is_trial(claim):
    """Was this a trial with another STEP file? The claim says so (ownership.is_trial)."""
    return bool(claim.get("trial"))


def when(at, zone=True):
    """A time of a run record ("2026-12-24T14:53:55.224014+00:00") for a reader: in the time of this computer, with its distance from UTC. None for anything else."""
    try:
        t = _dt.datetime.fromisoformat(at)
        return t.astimezone().strftime("%Y-%m-%d %H:%M" + (" (UTC%z)" if zone else "")) if t.tzinfo else None
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def render(doc, raw, claim, solid, declared, picked, chip, verdict_chip, now, of=None, asked_for=None):
    """The first page. `doc`: the evidence document, or None when no verdict may be printed; `raw`: the result; `declared`: {role: STEP file} of the project
    now; `of`: whose requirements the result answers (report._subject), `asked_for`: the project that the page was asked for; `picked`: was the result chosen by the export itself; `chip`: how a verdict is drawn; `now`: when this is written."""
    foot = f"<p class='foot'>{_e(WRITTEN.format(now))}<br><strong>{FOOT}</strong></p></section>"
    out, files = ["<section class='plain'>"], files_of(raw or {})
    overall = overall_of(raw)
    if doc is None and not raw:
        return "<section class='plain'><p><strong>There was no result to show.</strong> When this page was written the project had not been checked " \
               f"as it then was, or no check of it had finished. Run the checks and export again.</p>{foot}"
    if picked:
        out.append(f"<p><strong>No result was chosen for this report. It shows what was the newest run of this project when it was written: {_e(_list(files) or 'no STEP file named')}, "
                   f"{_e(overall)}.</strong></p>")
    holds = [os.path.basename(p) for p in declared.values() if p]
    if is_trial(claim) and doc is not None:
        at = when((claim.get("run") or {}).get("finished_at"))
        out.append(f"<div class='box'><strong>Trial with {_e(_list(files))}{_e(f', calculated {at}' if at else '')}; the project then held {_e(_list(holds) or 'no STEP file')}.</strong> "
                   "All checks of the project were calculated for this file, completely and afresh. The answers are about this file.</div>")
    elif of and not of["own"]:
        out.append("<div class='box stale'><strong>As recorded, of another project.</strong> The checks on this page and their requirements are those of "
                   f"{_e(of['title'] or 'a project that the result does not name')}{_e(' (' + of['file'] + ')' if of['file'] else '')}. This page was asked for in {_e(asked_for or 'another project')}, "
                   f"and it says nothing about that one.<br>Checked: {_e(_list(files) or 'not stated')}.</div>")
    elif not claim.get("current"):
        out.append("<div class='box stale'><strong>As recorded, not current.</strong> This is what an earlier calculation said. When this page was written it "
                   f"did not speak for the project: {_e('; '.join(reasons(claim)))}.<br>Checked: {_e(_list(files) or 'not stated')}. The project then held: "
                   f"{_e(_list(holds) or 'no STEP file')}.</div>")
    if doc is None:
        return "".join(out) + f"<p>Its answer is not printed here.</p>{foot}"
    checks = {}
    for f in doc.get("findings") or []:
        if f.get("aspect") != "procedure" and f.get("kind") != "project_setup":            # (that one stands for a result without any check)
            slot = checks.setdefault(f.get("requirement_id"), {})
            slot["tolerance" if f.get("aspect") == "tolerance" else "main"] = f
    line, wrong = _counted(checks, overall, not any(r.get("status") == "malformed" for r in claim.get("reasons") or [] if isinstance(r, dict)))
    if wrong:
        out.append(f"<p>{_e(wrong)}" + (" Only the checks below are told, as they are recorded." if checks else "") + "</p>")
    else:
        out.append(f"<p>{verdict_chip(overall)} {_e(line)}</p>")
    motions = {m.get("id"): m for m in doc.get("motions") or []}
    short = names_of(checks, motions, solid)
    for name, x in checks.items():
        f = x.get("main") or x["tolerance"]
        out.append(_check(short[name], f, x.get("tolerance"), motions.get(f.get("motion_id")), solid, claim, chip))
    cmp = doc.get("comparison") or {}
    rows = [(r["id"], r.get("overall") or r.get("nominal") or {}, r.get("pairs_note")) for r in cmp.get("rows") or []]
    rows = [r for r in rows if r[2] or r[1].get("before") != r[1].get("after")]
    if rows and cmp.get("same_project") is not True:
        out.append("<h2>Compared with the earlier result</h2><p>The earlier result is of another project, or does not say of which: nothing is compared on this page.</p>")
    elif rows:
        out.append("<h2>Compared with the earlier result</h2><ul>" + "".join(
            f"<li>{_e(short.get(i, i))}: {_e(o.get('before') or 'not there')} before, {_e(o.get('after') or 'not there')} after. {_e(note or '')}</li>" for i, o, note in rows) +
                   "</ul><p>These are two recorded answers side by side. Nobody checked that a change of the design is the reason for the difference.</p>")
    return "".join(out) + f"<p>{NOTE}</p>{foot}"
