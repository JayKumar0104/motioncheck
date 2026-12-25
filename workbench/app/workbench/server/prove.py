"""Does a verdict of the checker stand when nothing its kernel says is taken on trust? (Phase 17; found by the rehearsal of the audit.)

A check has two runs. The first is the pinned checker as it is: its result is the project's result. While its files are still
watched, `check(result)` runs the same checker a second time, in a process of its own (channel.prove), with the same project, the same
files and the same options, and with a referee between it and the kernel (referee.py): every distance of curved shapes, every
point in a solid and every box is then either proven or another one. The rules, the seats, guides and hinges, the plugs, tolerances and
earlier steps are the checker's own in both. What differs is named:

- a PASS that is none in the second run is `unproven`: something is closer than the kernel said, or what it said could not be proven;
- a FAIL that is a PASS in the second run is `refuted`: the kernel saw a contact or an overlap where there is none;
- a check that only the first run could decide is `undecided`, with what the checker says in the second (a FAIL stays: it says so);
- when a solid that was measured is not valid (`broken`), nothing about it is known, neither a PASS nor a FAIL;
- every check of which a value differs, with the same verdict or not, is `searched`, with its solids: its distances are shown as
  upper bounds, and nothing certified is shown for it (evidence.py). What a PASS among them says was proven all the same.

A result of which a verdict does not stand is shown as recorded, never as the project's current verification (ownership.held). Common
volumes are the kernel's in both runs."""
from __future__ import annotations

import math

CLOSE = 2e-6                # the same value in two runs: the checker writes six decimals
UNHURRIED_S = 1e6
PASSING = ("seconds", "generated", "generated_at", "created", "evals", "evaluations", "samples_evaluated")
NAMES = ("binding", "binding_sha256")      # by what a part is known (its box to four decimals, and digests of that): nothing measured
KINDS = {"PASS": "a PASS", "FAIL": "a FAIL", "INCONCLUSIVE": "not decided"}


def check(doc):
    """{"searched": {item: [solid]}, "undecided": {item: why}, "unproven": [[item, why]], "refuted": [[item, why]], "broken": the solid
    of which something was measured and that is none, with the reason, or None, "again": what became of the kernel's answers} of a
    project result. Loads the checker: for a process of its own."""
    from . import referee
    referee.install()
    from motioncheck import step_loader
    from motioncheck.project import load_project, run_project
    from motioncheck.project_types import ToleranceBudget
    prj, loaded, load = load_project(doc["project"]["file"], {i["role"]: i["file"] for i in doc["inputs"]}), [], step_loader.load_steps
    step_loader.load_steps = lambda *a, **k: loaded.append(load(*a, **k)) or loaded[-1]                    # (run_project imports it)
    # the checker gives up on a requirement after 600 seconds; this run is slower and has an end of its own (referee.WORK)
    res = run_project(prj, progress=lambda *_: None, no_tolerance=(doc.get("options") or {}).get("tolerance") is False,
                      budget=ToleranceBudget(max_seconds_per_requirement=UNHURRIED_S))
    for what, a, b in (("project file", *(d["project"].get("sha256") for d in (doc, res))),
                       ("input files", *([i["sha256"] for i in d["inputs"]] for d in (doc, res))),
                       ("lock file", *((d.get("lock") or {}).get("sha256") for d in (doc, res)))):
        if a != b:
            raise ValueError(f"the {what} is not what was checked")
    referee.said.ask([lf for asm in loaded for lf in asm.leaves])
    return compared(doc, res, referee.said)


def compared(doc, res, said):
    """The answer of `check`: two results of the same checks, the second with the referee, and what that said."""
    out = {"searched": {}, "undecided": {}, "unproven": [], "refuted": [], "broken": said.broken, "again": dict(said.summary(), verdicts=0)}
    first, second = dict(items(doc)), dict(items(res))
    if list(first) != list(second):
        raise ValueError("a second run has other checks than the first")
    for name, a in first.items():
        b = second[name]
        was, now = verdict(a), verdict(b)
        out["again"]["verdicts"] += was != now
        if was != now or not same(a, b):
            out["searched"][name] = solids(a)
        if was in ("PASS", "FAIL") and now not in ("PASS", "FAIL"):
            out["undecided"][name] = reason(b) + (f" ({said.unknown})" if said.unknown else "")
        if was == "PASS" != now:
            out["unproven"].append([name, f"the second run, which proves what the checker's kernel says, could not decide it: "
                                          f"{out['undecided'][name]}" if name in out["undecided"] else
                                    f"measured again and proven, it is {KINDS.get(now, now)}: {reason(b)}"])
        elif was == "FAIL" and now == "PASS":
            out["refuted"].append([name, "measured again and proven, it is a PASS: the checker's kernel saw a contact or an overlap where "
                                         "there is none"])
    a, b = (d.get("verdict") or {} for d in (doc, res))
    if a.get("overall") == "PASS" != b.get("overall") and not out["unproven"]:
        out["unproven"].append(["the whole", f"measured again and proven, it is {KINDS.get(b.get('overall'), b.get('overall'))}"])
    return out


def items(doc):
    """(name, item) for every requirement and every operation of a result."""
    for r in doc.get("requirements") or []:
        yield str(r.get("id")), r
    for p in doc.get("procedures") or []:
        for o in p.get("operations") or []:
            yield str(o.get("key") or o.get("id")), o


def verdict(x):
    return x.get("overall") or x.get("verdict")


def reason(x):
    """What the checker says about an item that is no PASS, in its own words: the first reason of the worst status."""
    found, todo = [], [x]
    while todo:
        v = todo.pop(0)
        if isinstance(v, dict):
            if isinstance(v.get("message"), str) and v.get("status") != "PASS":
                found.append(v)
            v = list(v.values())
        todo += [w for w in v if isinstance(w, (dict, list))]
    return min(found, key=lambda v: {"FAIL": 0, "INCONCLUSIVE": 1}.get(v.get("status"), 2))["message"] if found else "it gives no reason"


def solids(x):
    """The solids that an item names, by the checker's names ("@1:lid")."""
    out, todo = set(), [x]
    while todo:
        v = todo.pop()
        if isinstance(v, dict):
            todo += [*v.values(), *v.keys()]
        elif isinstance(v, (list, tuple)):
            todo += v
        elif isinstance(v, str) and v.startswith("@") and v[1:2].isdigit() and ":" in v and " " not in v:
            out.add(v)
    return sorted(out)


def same(a, b):
    """Two items of the same content, but for the time they took and the last digit of a number."""
    if isinstance(a, dict) and isinstance(b, dict):
        return all(same(a.get(k), b.get(k)) for k in {*a, *b} if k not in PASSING and k not in NAMES)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(map(same, a, b))
    if isinstance(a, float) or isinstance(b, float):
        try:
            return abs(a - b) <= CLOSE or (math.isnan(a) and math.isnan(b))
        except TypeError:
            return False
    return a == b
