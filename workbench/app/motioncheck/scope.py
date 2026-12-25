"""What a check looked at, and what was there and was left out: from the record of the check, and from nothing else.

Independent review of the rc4 packages (W1): a lid was lifted from its pads under a beam, and the check had `exclude = ["beam"]`. Its report said "Against: lbase, lip and beam" and "the answer
holds against the parts named here", for the page had listed every part that was present. So each surface (terminal, page of the command line, comparison, exported report, window) takes from
here what a check was made against, and names what it was not: a PASS that is silent about a part reads as if it covered it. Where the record does not say, that is said, and nothing is assumed.

Standard library only: the Workbench's server reads this file by its text, as it does overlaps.py."""
from __future__ import annotations

#: the roles of a record (project.py `_record`): the subject of a check, what it was made against, and what it was told to leave out. Another role counts as none of them: nothing is assumed
SUBJECT = ("moving", "tool", "plug", "board", "parts")
AGAINST = ("obstacles", "against", "base", "receptacle", "mounts", "stop", "stops")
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


def of(q, present=None, result=None):
    """{"subject": [keys], "against": [keys] or None, "left_out": [{"solid", "why"}] or None, "others": number} of one check: a requirement of a result, or the one of a step. `present`: the parts of its state,
    where the caller has them. `against` is None when the record does not say; `left_out` when nobody can tell what else was there (a check at rest names its own parts, and no state).
    `result`: the whole result, for a motion that is no step of a procedure (an insertion, a plug): it has no state, and what it left out is found among the parts that the project names; `others` is
    the number of the solids that the project does not name either. `why`: "excluded" (the check has an `exclude`), or "not_named" (its `obstacles` are a list, and this is not on it)."""
    q, subject, against, out = _d(q), [], None, []
    rec, res = _d(q.get("record")), _d(q.get("result"))
    roles = [(o.get("role"), _keys(o.get("solids"))) for o in rec["occurrences"] if isinstance(o, dict)] if isinstance(rec.get("occurrences"), list) else []
    if not roles and isinstance(res.get("solids"), dict):                                    # (an older record: a lift, a slide or a swing)
        roles = [(k, _keys(v)) for k, v in res["solids"].items()]
    if roles:
        subject = list(dict.fromkeys(k for role, ks in roles if role in SUBJECT for k in ks))
        out = [k for role, ks in roles if role in OUT for k in ks]
        against = list(dict.fromkeys(k for role, ks in roles if role in AGAINST for k in ks if k not in subject and k not in out))
    there = _keys(present) or _keys(_d(_d(_d(_d(rec.get("binding")).get("current")).get("context")).get("state")).get("present"))
    if against:                                                     # those that it measured first, in the order of its items (the one that decides leads), so that a list that is cut never hides it
        rows = [_keys(_d(i).get("parts")) for i in q["items"]] if isinstance(q.get("items"), list) else []
        against = list(dict.fromkeys([k for ks in rows for k in ks if k in against] + against))
    left = None
    if against is not None and (there or out):                                              # (without a state only what the check was told to leave out is known)
        left = [{"solid": k, "why": "excluded" if k in out else "not_named"} for k in dict.fromkeys([*there, *out]) if k not in subject and k not in against]
    others = 0
    if against is not None and not there and result is not None and q.get("kind") in ("insertion", "usb_mating"):
        known = list(dict.fromkeys([*subject, *against, *out]))
        rest, others = _named(result, known)
        left = [*(left or []), *({"solid": k, "why": "not_named"} for k in rest)]
    return {"subject": subject, "against": against, "left_out": left, "others": others}


def view(q, present=None, result=None):
    """What a document says of it: {"against", "left_out"}, and "others" where there are any."""
    s = of(q, present, result)
    return {k: s[k] for k in ("against", "left_out", "others") if k != "others" or s[k]}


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
    some = list(dict.fromkeys(solid(k) for k in keys))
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


def line(s, solid=_short, most=12):
    """The same for the terminal."""
    more = left(s, solid, most)
    return f"checked against: {against(s, solid, most)}" + (f"; not checked: {more}" if more else "")
