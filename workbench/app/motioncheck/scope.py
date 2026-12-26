"""What a check looked at, and what was there and was left out: from the record of the check, and from nothing else.

Independent review of the rc4 packages (W1): a lid was lifted from its pads under a beam, and the check had `exclude = ["beam"]`. Its report said "Against: lbase, lip and beam" and "the answer
holds against the parts named here", for the page had listed every part that was present. So each surface (terminal, page of the command line, comparison, exported report, window) takes from
here what a check was made against, and names what it was not: a PASS that is silent about a part reads as if it covered it. Where the record does not say, that is said, and nothing is assumed.

Standard library only: the Workbench's server reads this file by its text, as it does overlaps.py."""
from __future__ import annotations

import re

#: the roles of a record (project.py `_record`): the subject of a check, what it was made against, and what it was told to leave out. Another role counts as none of them: nothing is assumed
SUBJECT = ("moving", "tool", "plug", "board", "parts")
AGAINST = ("obstacles", "against", "base", "receptacle", "mounts")
STOP = ("stop", "stops")
STOPS = "the declared end stop: the part touches it at the end of the way, as declared"
NEAR_MM, SHARED_MM3 = 1e-4, 1e-3                                       # engine.Settings: contact_tol, overlap_vol_tol
OUT = ("exclude",)
UNKNOWN = "which parts this check looked at is not recorded"


def _d(x):
    return x if isinstance(x, dict) else {}


def _keys(x):
    return [k for k in x if isinstance(k, str)] if isinstance(x, list) else []


def _named(result, known):
    """For a motion outside of a procedure, which has no list of what was there: ([a part or a branch that the project names and the check did not look at], the number of the other solids of the
    files, which the project does not name), from `parts` and `inputs` of the result."""
    rest, n = [], 0
    for x in _d(result).get("parts") or [] if isinstance(_d(result).get("parts"), list) else []:
        for node in _d(x).get("nodes") or [] if isinstance(_d(x).get("nodes"), list) else []:
            k, many = f"@{_d(node).get('slot')}:{_d(node).get('path')}", _d(node).get("solids")
            if isinstance(many, int) and many > 0 and not any(o == k or o.startswith((k + "/", k + "#")) or k.startswith((o + "/", o + "#")) for o in [*known, *rest]):
                rest.append(k)
                n += many
    total = [_d(i).get("solids") for i in _d(result).get("inputs") or []] if isinstance(_d(result).get("inputs"), list) else [None]
    return rest, max(0, sum(total) - len(known) - n) if all(isinstance(i, int) and not isinstance(i, bool) for i in total) else 0


def _number(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) and abs(x) < 1e12 else None


def seat(p):
    """What was measured of a declared end stop where the way ends, from its own row of the result: ("touches", None); ("not_reached", what is left); ("early", how far before the end of the way
    the part meets it, or None where that is not recorded); ("unknown", None). The role of a part says what somebody wants, never what was found."""
    c = _d(_d(p).get("stop_certificate"))
    left, shared = _number(c.get("seat_distance_mm")), _number(c.get("seat_overlap_mm3"))
    runs = [x for x in p.get("violations") if isinstance(x, dict)] if isinstance(_d(p).get("violations"), list) else []
    hit = [x for x in _d(p).get("reasons") or [] if isinstance(x, dict) and x.get("code") == "interference"] if isinstance(_d(p).get("reasons"), list) else []
    if p.get("status") == "FAIL" and ((shared or 0) > SHARED_MM3 or hit or any(x.get("kind") == "interference" for x in runs)):
        met = [_number(x.get("s_from")) for x in [*runs, *(p["contact_intervals"] if isinstance(p.get("contact_intervals"), list) else [])] if isinstance(x, dict)]
        met, end = [x for x in met if x is not None], _number(c.get("seat_travel_mm"))
        return "early", round(end - min(met), 6) if met and end is not None and end >= min(met) else None
    if left is None or (shared or 0) > SHARED_MM3:
        return "unknown", None
    if left > NEAR_MM:
        return "not_reached", left
    return ("touches", None) if shared is not None else ("unknown", None)


def _plain(x):
    return f"{x:.6f}".rstrip("0").rstrip(".")


def holds(q, solid=None):
    """Where the bound of a whole check holds, when that is not between all of its parts and for the whole way: what lifts from a seat, slides on a guide or turns about a hinge touches it there, by
    declaration, and near a seat less is asked for. None when there is no such exception."""
    q, solid = _d(q), solid or _short
    res = _d(q.get("result"))
    two = [names(_keys(_d(res.get("solids")).get(k)), solid, 3) for k in ("moving", "base")]
    pair = f"{two[0]} and {two[1]}" if all(two) else "the declared parts"
    kind = q.get("kind")
    if kind == "lift_off":
        near, floor = _number(_d(res.get("path")).get("near_seat_mm")), _number(_d(res.get("requirement")).get("near_seat_floor_mm"))
        if not near:
            return f"apart from the declared faces of the seat, where {pair} touch at the start"
        return f"from {_plain(near)} mm on; before that {pair} leave their seat, where they touch at the start" + (f" and {_plain(floor)} mm are asked for beside its declared faces" if floor is not None else "")
    if kind in ("slide", "swing"):
        what = "hinge" if kind == "swing" else "guide"
        name = _d(res.get(what)).get("id")
        return f"not between {pair} at the declared {what}{f' {name}' if isinstance(name, str) else ''}, where they touch or come closer all the way"
    n = sum(1 for p in res["pairs"] if _d(p).get("allowed_contact")) if isinstance(res.get("pairs"), list) else 0
    return f"apart from {n} pair{'s' if n > 1 else ''} with a declared contact" if n else None


def _stop(k, res, all_):
    """One declared end stop: {"solid", "state", "says"} (`seat`)."""
    rows = [p for p in res.get("pairs") if isinstance(p, dict) and p.get("allowed_contact") == "end_of_travel" and _bare(p.get("obstacle")) == _bare(k)] if isinstance(res.get("pairs"), list) else []
    found = [seat(p) for p in rows] if sum(_bare(x) == _bare(k) for x in all_) == 1 else []       # (two stops of one name: the rows do not say which is whose)
    states = {s for s, _x in found}
    state = next((s for s in ("early", "touches", "not_reached") if s in states), "unknown")         # of a part of several solids, the first that sits on the stop holds all of them
    x = {"early": max, "not_reached": min}.get(state, max)([v for s, v in found if s == state and v is not None], default=None)
    return {"solid": k, "state": state, "says": {
        "touches": STOPS,
        "early": "the declared end stop: the part runs into it" + (f" {x:.3f} mm before the end of the way" if x is not None and x >= 0.0005 else " before the end of the way"),
        "not_reached": f"the declared end stop: the part does not reach it; {_left(x)} mm are left at the end of the way" if x is not None else "",
        "unknown": "the declared end stop: whether the part touches it at the end of the way is not decided or not recorded"}[state]}


def _left(x):
    return next((t for t in (f"{x:.{n}f}" for n in (3, 4, 5)) if float(t) > 0), f"{x:.6f}")


def _bare(k):
    return str(k).split(":", 1)[-1] if str(k)[:1] == "@" else str(k)


def _measured(q, res):
    """The solids that the rows of a check are about: of its items, and of the pairs of its result (those have no input in their names)."""
    rows = [_keys(_d(i).get("parts")) for i in q["items"]] if isinstance(q.get("items"), list) else []
    if isinstance(res.get("pairs"), list):
        rows += [[p[k] for k in ("moving", "obstacle", "a", "b") if isinstance(p.get(k), str)] for p in res["pairs"] if isinstance(p, dict)]
    return {_bare(k).split("#")[0] for ks in rows for k in ks}


def of(q, present=None, result=None):
    """{"subject": [keys], "against": [keys] or None, "left_out": [{"solid", "why"}] or None, "others": number} of one check: a requirement of a result, or the one of a step. `present`: the parts of its state,
    where the caller has them. `against` is None when the record does not say; `left_out` when nobody can tell what else was there (a check at rest names its own parts, and no state).
    `result`: the whole result, for a motion that is no step of a procedure (an insertion, a plug): it has no state, and what it left out is found among the parts that the project names; `others` is
    the number of the solids that the project does not name either. `why`: "excluded" (the check has an `exclude`), or "not_named" (its `obstacles` are a list, and this is not on it)."""
    q, subject, against, out, stops = _d(q), [], None, [], []
    rec, res = _d(q.get("record")), _d(q.get("result"))
    roles = [(o.get("role"), _keys(o.get("solids"))) for o in rec["occurrences"] if isinstance(o, dict)] if isinstance(rec.get("occurrences"), list) else []
    if not roles and isinstance(res.get("solids"), dict):                                    # (an older record: a lift, a slide or a swing)
        roles = [(k, _keys(v)) for k, v in res["solids"].items()]
    if roles:
        subject = list(dict.fromkeys(k for role, ks in roles if role in SUBJECT for k in ks))
        out = [k for role, ks in roles if role in OUT for k in ks]
        stops = list(dict.fromkeys(k for role, ks in roles if role in STOP for k in ks))
        against = list(dict.fromkeys(k for role, ks in roles if role in AGAINST for k in ks if k not in subject and k not in out and k not in stops))
    # a list of roles that does not have a solid which the check measured is not whole: then nobody can say from it what the check was made against, and what it left out
    whole = roles and {_bare(k).split("#")[0] for _role, ks in roles for k in ks} | {_bare(k) for k in out}
    if roles and q.get("kind") != "pcb_mounting" and _measured(q, res) - whole:
        return {"subject": [], "against": None, "left_out": None, "others": 0, "stops": [_stop(k, res, stops) for k in stops], "base": []}
    there = _keys(present) or _keys(_d(_d(_d(_d(rec.get("binding")).get("current")).get("context")).get("state")).get("present"))
    if against:                                                     # those that it measured first, in the order of its items (the one that decides leads), so that a list that is cut never hides it
        rows = [_keys(_d(i).get("parts")) for i in q["items"]] if isinstance(q.get("items"), list) else []
        against = list(dict.fromkeys([k for ks in rows for k in ks if k in against] + against))
    left = None
    if against is not None and (there or out):                                              # (without a state only what the check was told to leave out is known)
        left = [{"solid": k, "why": "excluded" if k in out else "not_named"} for k in dict.fromkeys([*there, *out]) if k not in subject and k not in against and k not in stops]
    others = 0
    if against is not None and not there and result is not None and q.get("kind") in ("insertion", "usb_mating"):
        known = list(dict.fromkeys([*subject, *against, *out, *stops]))
        rest, others = _named(result, known)
        left = [*(left or []), *({"solid": k, "why": "not_named"} for k in rest)]
    return {"subject": subject, "against": against, "left_out": left, "others": others, "stops": [_stop(k, res, stops) for k in stops],
            "base": list(dict.fromkeys(k for role, ks in roles if role == "base" for k in ks if k in (against or [])))}


def view(q, present=None, result=None):
    """What a document says of it: {"against", "left_out"}, and "others" where there are any."""
    s = of(q, present, result)
    return {k: s[k] for k in ("against", "left_out", "others", "stops", "subject", "base") if k in ("against", "left_out") or s[k]}


def of_result(result):
    """[(id of the check, its scope)] of a whole project result: the requirements, then the steps of each procedure."""
    some = lambda x, k: [v for v in x.get(k) if isinstance(v, dict)] if isinstance(_d(x).get(k), list) else []  # noqa: E731 - a file can hold anything
    return [(str(q.get("id")), of(q, None, result)) for q in some(result, "requirements")] + [
        (f"{p.get('id')}/{o.get('id')}", of(o["requirement"])) for p in some(result, "procedures") for o in some(p, "operations") if isinstance(o.get("requirement"), dict)]


def _short(k):
    return str(k).split(":", 1)[-1].rsplit("/", 1)[-1]


def names(keys, solid=_short, most=12):
    """The first `most` names and the number of the others; all of them with most=None (the terminal without --brief, the HTML page, and the report's own list of what each check was made
    against). Nobody can put those near the moving part first: the record holds no distance of a part that was not looked at."""
    keys = list(dict.fromkeys(keys))
    said = [solid(k) for k in keys]
    # two solids of one name, from two files: each with its input ("wall" once, for two of them, hid that there were two)
    some = list(dict.fromkeys(str(k) if said.count(x) > 1 and str(k)[:1] == "@" else x for k, x in zip(keys, said)))
    most = len(some) if most is None else most
    head, more = (some, []) if len(some) <= most else (some[:most], [f"{len(some) - most} more"])
    *first, last = [", ".join(head), *more] if more else head or [""]
    return (", ".join(first) + " and " if first else "") + last


def against(s, solid=_short, most=12):
    return UNKNOWN if s["against"] is None else names(s["against"], solid, most) or "no other part"


def left(s, solid=_short, most=12):
    """What was there and was not checked, by name; None when nothing was left out, or nobody can tell."""
    n = s.get("others") or 0
    more = f"{n} solid{'s' if n != 1 else ''} that the project does not name" if n else ""
    some = names([x["solid"] for x in s["left_out"] or []], solid, most)
    return f"{some + ' and ' if some and more else some}{more}, left out in the check" if some or more else None


_EVERY = re.compile(r"\bevery other present solid\b")
#: the fields of a check in which the checker's claim stands (its witnesses, its definition and its record stay as they are: a replay reads them)
_SAYS, _NOT = {"claim", "claims", "headline", "lines"}, {"definition", "semantic", "record", "witnesses", "witness", "sections"}


def claim(text, s, solid=_short):
    """The claim of a lift-off, a slide or a hinge names "every other present solid", also when the check left some of them out (independent review of the rc5 packages, N2). It says here what the
    line of this check says. Unchanged when the record shows that nothing was left out."""
    if not isinstance(text, str) or not _EVERY.search(text) or s["left_out"] == [] and not s.get("others"):
        return text
    # what it lifts from, slides on or turns about touches it, and has a clause of its own in the claim: it is none of the "others" that keep the floor over the whole way
    others = [k for k in s["against"] or [] if k not in (s.get("base") or [])]
    which = "which ones is not recorded" if s["against"] is None else (names(others, solid) or ("none but the base" if s.get("base") else "no other part")) + (f"; not checked: {left(s, solid)}" if left(s) else "")
    return _EVERY.sub(lambda m: f"every other solid that this check was made against ({which})", text)


def _tell(x, s):
    for k, v in x.items() if isinstance(x, dict) else enumerate(x):
        if isinstance(v, str) and k in _SAYS:
            x[k] = claim(v, s)
        elif isinstance(v, list) and k in _SAYS:
            x[k] = [claim(y, s) for y in v]
        elif isinstance(v, (dict, list)) and k not in _NOT and not str(k).startswith("checker_"):
            _tell(v, s)


def apart(result):
    """In place: in a check with several rows of one label ("m / wall", for a wall of each of two files) every one of them is called by the whole names of its parts."""
    ops = [_d(_d(o).get("requirement")) for p in _d(result).get("procedures") or [] for o in _d(p).get("operations") or []]
    for q in [*(_d(result).get("requirements") or []), *ops]:
        items = [i for i in q["items"] if isinstance(i, dict)] if isinstance(q, dict) and isinstance(q.get("items"), list) else []
        labels = [i.get("label") for i in items]
        for i, x in zip(items, labels):
            if isinstance(x, str) and labels.count(x) > 1 and len(_keys(i.get("parts"))) == 2:
                i["label"] = " / ".join(i["parts"])
                if isinstance(q.get("margin"), dict) and q["margin"].get("item") == i.get("key") and q["margin"].get("label"):
                    q["margin"]["label"] = i["label"]
    return result


def tell(result):
    """`claim` for every check and step of a project result. In place."""
    some = lambda x: x if isinstance(x, list) else []  # noqa: E731 - (a damaged file)
    for q in some(_d(result).get("requirements")):
        if isinstance(q, dict):
            _tell(q, of(q, None, result))
    for p in some(_d(result).get("procedures")):
        for o in some(_d(p).get("operations")):
            if isinstance(o, dict):
                _tell(o, of(_d(o.get("requirement")), None, result))
    return result


def line(s, solid=_short, most=12):
    """The same for the terminal."""
    more = left(s, solid, most)
    return f"checked against: {against(s, solid, most)}" + "".join(f"; {solid(x['solid'])}: {x['says']}" for x in s.get("stops") or []) + (f"; not checked: {more}" if more else "")
