"""Rigid groups (phase8/SPEC.md section 2; errata P8-E1 items 1, 4, 5, 6 and P8-E3 items 2, 6, 7, 8).

A group names part aliases that move together as one rigid body, for example the seven solids of a header-equipped
Pico:

    [groups.pico]
    members = ["pico_board", "pico_header_a", ...]
    basis = "..."

What this module does, and who calls it:
  * parse_groups()            project.load_project: names, members (>= 2 distinct, many = false, one input role);
  * check_states(),           procedure.parse_procedures: the alias-level rules for states that remove or add a group;
    gone_aliases(), expand()
  * with_groups()             procedure._Run: one GroupMatch per group, added to a copy of the alias matches the
                              procedures use. A group is `matched` only when every member is matched with usable identity
                              and no two members share a solid; otherwise it has no solids at all (it is never evaluated
                              with fewer solids than declared);
  * op_pre_reasons()          procedure._Run.compile: an operation that uses an unmatched group, or whose state chain
                              removes or adds one, is not evaluated (group_member_missing / _ambiguous / _unusable);
  * check_shared_solids()     procedure._Run.compile: the moving group shares no solid with its seat base, obstacles, stop;
  * coverage()                procedure._Transitions: members, per-segment moving solids, left_behind, the coverage codes
                              and the moved set of the escape test (2.4, P8-E1 items 1 and 5);
  * post_process()            procedure.run_procedures: result.group (moving, base, internal_contacts, start_contacts),
                              member attribution of pairs, faces, items, witnesses, first_failure, closest, limiting,
                              the FAIL headline naming the moving member, and "fastening between members" not claimed;
  * variation_unsupported()   seat.run_lift_off: a seat with a height-variation table whose moving or base is a group
                              (1.6, 2.5, P8-E3 item 7).

The motion itself needs no new engine code. The motion engine (check.py) and the lift-off certificate (seat.py) already
translate every solid of the moving role by the same vector at every pose, and never pair two moving solids with each
other; a group only supplies its member solids as that role. Projects without [groups] never reach this module."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from .errors import SetupError
from .project_types import AliasMatch, solid_key

NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
GROUP_KEYS = {"members", "basis", "note"}
CONTACT_TOL = 1e-4                  # mm: within this, two solids touch (phase6/SPEC.md 2.4 (a))
ACCEPTED = ("the moving part of a move; the moving and base parts of a seat; obstacles and exclude lists; a state's "
            "remove and add lists and the keys of its checked_by, assumed and cleared tables (phase8/SPEC.md 2.1)")
NOT_CLAIMED = "fastening between members"
CODES = ("group_member_missing", "group_member_ambiguous", "group_member_unusable")
_IDENTITY_ORDER = ("unchanged", "not_pinned", "moved", "changed")


# =============================================================================================
# declaration
# =============================================================================================

@dataclass
class GroupDef:
    """[groups.NAME] (phase8/SPEC.md 2.1)."""
    id: str
    members: list                   # part aliases, declared order
    input: str                      # the one input role of every member
    basis: str | None = None
    raw: dict = field(default_factory=dict)


def parse_groups(d, parts, *, err, envelope_names=()):
    """[groups.NAME] tables -> {name: GroupDef}. Every problem raises err(message, code) before any geometry."""
    raw = d.get("groups")
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise err("[groups] must be a table of group tables, e.g. [groups.pico] members = [\"a\", \"b\"]")
    out = {}
    for name, gv in raw.items():
        w = f"[groups.{name}]"
        if not NAME_RE.match(name):
            raise err(f"group name {name!r} must be lower case letters, digits and _")
        if name in parts:
            raise err(f"{w}: the name is also a part alias in [parts]; a group needs its own name", "duplicate_id")
        if name in envelope_names:
            raise err(f"{w}: the name is also an envelope in [envelopes]; a group needs its own name", "duplicate_id")
        if not isinstance(gv, dict):
            raise err(f"{w} must be a table: members = [\"ALIAS\", \"ALIAS\", ...]")
        extra = set(gv) - GROUP_KEYS
        if extra:
            raise err(f"{w}: unknown key(s) {sorted(extra)} (known: {sorted(GROUP_KEYS)})", "unknown_key")
        mem = gv.get("members")
        if mem is None:
            raise err(f"{w}: missing members, the part aliases that move together")
        if not isinstance(mem, list) or not all(isinstance(x, str) and x for x in mem):
            raise err(f"{w}: members must list part aliases from [parts]")
        if len(mem) < 2:
            raise err(f"{w}: a group needs at least two members (got {len(mem)}); a single part is named by its alias",
                      "bad_range")
        if len(set(mem)) != len(mem):
            dup = sorted({x for x in mem if mem.count(x) > 1})
            raise err(f"{w}: members must be distinct ({', '.join(dup)} listed more than once)", "bad_range")
        for a in mem:
            if a in raw and a not in parts:
                raise err(f"{w}: member {a!r} is a group; a group's members are part aliases", "group_unsupported")
            if a not in parts:
                raise err(f"{w}: member {a!r} is not a part alias in [parts] (aliases: {', '.join(parts) or 'none'})",
                          "unknown_part")
            if parts[a].many:
                raise err(f"{w}: member {a!r} has many = true; every member of a group names one part (many = false)",
                          "group_member_many")
        roles = {parts[a].input for a in mem}
        if len(roles) != 1:
            raise err(f"{w}: the members come from several input roles ({', '.join(sorted(roles))}); a group's members "
                      "come from one input role", "group_unsupported")
        basis = gv.get("basis")
        if basis is not None and (not isinstance(basis, str) or not basis.strip()):
            raise err(f"{w}: basis must be a short text")
        out[name] = GroupDef(id=name, members=list(mem), input=parts[mem[0]].input,
                             basis=basis.strip() if isinstance(basis, str) else None, raw=dict(gv))
    return out


def groups_of(prj):
    return getattr(prj, "groups", None) or {}


def is_group(prj, a):
    return a in groups_of(prj)


def expand(prj_or_groups, a):
    """The member aliases of a group, or [a] for a part alias."""
    groups = prj_or_groups if isinstance(prj_or_groups, dict) else groups_of(prj_or_groups)
    return list(groups[a].members) if a in groups else [a]


def expand_all(prj_or_groups, aliases):
    out = []
    for a in aliases or []:
        for m in expand(prj_or_groups, a):
            if m not in out:
                out.append(m)
    return out


def selector(prj, a):
    """Semantic form of a group (P8-E1 item 6): {"members": [part selectors in declared order]}."""
    out = []
    for m in groups_of(prj)[a].members:
        p = prj.parts[m]
        out.append({"input": p.input, "select": list(p.select), "many": bool(p.many)})
    return {"members": out}


def unsupported(what, a):
    return SetupError(f"{what}: {a!r} is a group ([groups.{a}]); a group is accepted only as {ACCEPTED}",
                      code="group_unsupported",
                      next_step="name a part alias here, or move the group as one body with a move or a lift_off")


# =============================================================================================
# states at the alias level (phase8/SPEC.md 2.1)
# =============================================================================================

def gone_aliases(groups, states, chain):
    """Part aliases removed (and not added back) along a state chain (root first), with groups expanded to members."""
    gone = set()
    for st in chain:
        gone |= set(expand_all(groups, st.remove))
        gone -= set(expand_all(groups, st.add))
    return gone


def check_states(states, parts, groups, err):
    """Removing a group needs every member present in the source state, adding one every member absent, at the alias
    level (transition_unaccounted). Only states that remove or add a group are checked."""
    present = {}

    def pres(sid):
        if sid in present:
            return present[sid]
        st = states[sid]
        if st.from_state is None:
            s = set(parts) if st.present == "*" else set(st.present or [])
        else:
            s = set(pres(st.from_state))
            for a in st.remove:
                if a in groups:
                    miss = [m for m in groups[a].members if m not in s]
                    if miss:
                        raise err(f"state {sid} removes group {a!r}, but its member(s) {', '.join(miss)} are not present "
                                  f"in state {st.from_state} (alias level): removing a group needs every member present",
                                  "transition_unaccounted",
                                  next_step="remove the group before any of its members, or remove the members one by one")
                s -= set(expand(groups, a))
            for a in st.add:
                if a in groups:
                    there = [m for m in groups[a].members if m in s]
                    if there:
                        raise err(f"state {sid} adds group {a!r}, but its member(s) {', '.join(there)} are already "
                                  f"present in state {st.from_state} (alias level): adding a group needs every member "
                                  "absent", "transition_unaccounted",
                                  next_step="add the group to a state without any of its members")
                s |= set(expand(groups, a))
        present[sid] = s
        return s
    for sid in states:
        pres(sid)
    return present


def check_op_roles(op, seat, groups, err):
    """Within one operation the moving group and its seat base, obstacles and stop share no member (alias level;
    bad_range). Solids are compared again at compile time (check_shared_solids)."""
    moving = (op.aliases.get("moving") or [None])[0]
    base = seat.base if seat is not None else None
    if seat is not None:
        moving = seat.moving
    if moving not in groups and base not in groups:
        return
    mv = set(expand(groups, moving)) if moving else set()
    others = []
    if base:
        others.append(("seat base", expand(groups, base)))
    obs = op.aliases.get("obstacles")
    if obs and obs != "*":
        others.append(("obstacles", expand_all(groups, obs)))
    if op.aliases.get("stop"):
        others.append(("stop", expand_all(groups, op.aliases["stop"])))
    for role, al in others:
        both = [a for a in al if a in mv]
        if both:
            raise err(f"operation {op.key}: the moving {'group ' + moving if moving in groups else 'part ' + moving} and "
                      f"its {role} share {', '.join(both)}; they must share no solid", "bad_range")


# =============================================================================================
# resolution (phase8/SPEC.md 2.2)
# =============================================================================================

@dataclass
class GroupMatch(AliasMatch):
    """A group resolved on one revision. `leaves` and `nodes` are the members' in member order when the group is
    matched, and empty otherwise."""
    group: bool = True
    members: list = field(default_factory=list)
    member_records: list = field(default_factory=list)
    code: str | None = None
    problems: list = field(default_factory=list)
    member_of: dict = field(default_factory=dict)       # solid key -> member alias (matched members only)

    def to_json(self):
        return {"group": self.alias, "status": self.status, "code": self.code, "identity": self.identity,
                "members": [dict(r) for r in self.member_records],
                "solids": [solid_key(lf) for lf in self.leaves], "problems": [dict(p) for p in self.problems],
                "message": self.message}


def _cand_brief(c):
    if not isinstance(c, dict):
        return c
    return {k: c.get(k) for k in ("selector", "path", "reason", "slot", "bbox_mm", "solid_keys") if k in c}


def resolve_group(prj, g, matches):
    gd = groups_of(prj)[g]
    recs, problems, leaves, nodes, member_of = [], [], [], [], {}
    seen = {}
    idents = []
    for a in gd.members:
        m = matches.get(a)
        sel = list(prj.parts[a].select)
        rec = {"alias": a, "select": sel, "status": m.status if m is not None else "missing",
               "identity": m.identity if m is not None else "unresolved",
               "solids": [solid_key(lf) for lf in m.leaves] if m is not None and m.status == "matched" else []}
        recs.append(rec)
        if m is None or m.status == "missing":
            problems.append({"member": a, "code": "group_member_missing", "select": sel,
                             "candidates": [_cand_brief(c) for c in (m.candidates if m is not None else [])]})
            continue
        if m.status == "ambiguous":
            cands = [_cand_brief(c) for c in m.candidates or []]
            problems.append({"member": a, "code": "group_member_ambiguous", "select": sel,
                             "occurrences": [c.get("selector") or c.get("path") for c in cands if isinstance(c, dict)],
                             "candidates": cands})
            continue
        if not m.usable or m.identity in ("match_changed", "unresolved", "partial", "count_changed") or not m.leaves:
            problems.append({"member": a, "code": "group_member_unusable", "select": sel, "identity": m.identity,
                             "why": f"identity {m.identity}" if m.leaves else "no solid",
                             "candidates": [_cand_brief(c) for c in m.candidates or []]})
            continue
        idents.append(m.identity)
        for lf in m.leaves:
            k = solid_key(lf)
            if id(lf) in seen:
                problems.append({"member": a, "code": "group_member_unusable", "select": sel, "shared_solid": k,
                                 "shared_with": seen[id(lf)], "why": f"shares solid {k} with member {seen[id(lf)]}"})
                continue
            seen[id(lf)] = a
            member_of[k] = a
            leaves.append(lf)
        for n in m.nodes or []:
            if n not in nodes:
                nodes.append(n)
    if problems:
        kinds = {p["code"] for p in problems}
        code = next(c for c in CODES if c in kinds)
        status = {"group_member_missing": "missing", "group_member_ambiguous": "ambiguous",
                  "group_member_unusable": "unusable"}[code]
        p0 = next(p for p in problems if p["code"] == code)
        msg = f"group {g} is not matched on this revision: " + "; ".join(_problem_text(p) for p in problems)
        gm = GroupMatch(alias=g, input=gd.input, select=[s for a in gd.members for s in prj.parts[a].select],
                        many=True, status=status, identity="unresolved", nodes=[], leaves=[],
                        candidates=list(p0.get("candidates") or []), message=msg,
                        next_step=("fix the member's selector in [parts] (or the name in the CAD) so that every member "
                                   "names exactly one part; a group is never evaluated with fewer solids than declared"),
                        members=list(gd.members), member_records=recs, code=code, problems=problems)
        return gm
    order = {k: i for i, k in enumerate(_IDENTITY_ORDER)}
    ident = max(idents, key=lambda x: order.get(x, -1)) if idents else "not_pinned"
    return GroupMatch(alias=g, input=gd.input, select=[s for a in gd.members for s in prj.parts[a].select], many=True,
                      status="matched", identity=ident, nodes=nodes, leaves=leaves, candidates=[],
                      message=f"group {g}: {len(gd.members)} members, {len(leaves)} solid(s)", next_step=None,
                      members=list(gd.members), member_records=recs, code=None, problems=[], member_of=member_of)


def _problem_text(p):
    a = p["member"]
    if p["code"] == "group_member_missing":
        names = [c.get("selector") or c.get("path") for c in p.get("candidates") or [] if isinstance(c, dict)]
        return (f"member {a} (select {', '.join(repr(s) for s in p['select'])}) matches nothing"
                + (f"; candidates: {', '.join(repr(n) for n in names if n)}" if names else ""))
    if p["code"] == "group_member_ambiguous":
        occ = p.get("occurrences") or []
        return f"member {a} matches {len(occ)} occurrences ({', '.join(repr(o) for o in occ)})"
    return f"member {a} is unusable ({p.get('why')})"


def with_groups(prj, matches):
    """The alias matches plus one GroupMatch per declared group (a new dict); `matches` itself when no group is
    declared, so projects without groups are untouched."""
    groups = groups_of(prj)
    if not groups:
        return matches
    out = dict(matches)
    for g in groups:
        out[g] = resolve_group(prj, g, matches)
    return out


def group_records(prj, matches):
    """The project output's `groups` list (phase8/SPEC.md 2.2 record)."""
    return [resolve_group(prj, g, matches).to_json() for g in groups_of(prj)]


# =============================================================================================
# operations
# =============================================================================================

def op_groups(prj, op):
    """{"moving": group | None, "base": group | None, "others": [groups in obstacles / exclude]} of an operation."""
    groups = groups_of(prj)
    info = {"moving": None, "base": None, "others": []}
    if not groups:
        return info
    if op.kind == "lift_off":
        sd = (getattr(prj, "seats", None) or {}).get(op.seat)
        if sd is not None:
            info["moving"] = sd.moving if sd.moving in groups else None
            info["base"] = sd.base if sd.base in groups else None
    elif op.kind == "slide":            # phase9/SPEC.md 1.1: the guide's moving and base may be groups
        g = (getattr(prj, "guides", None) or {}).get(op.guide)
        if g is not None:
            info["moving"] = g.moving if g.moving in groups else None
            info["base"] = g.base if g.base in groups else None
    elif op.kind == "swing":            # phase10/SPEC.md 1.1: the hinge's moving and base may be groups
        h = (getattr(prj, "hinges", None) or {}).get(op.hinge)
        if h is not None:
            info["moving"] = h.moving if h.moving in groups else None
            info["base"] = h.base if h.base in groups else None
    elif op.kind == "move":
        mv = (op.aliases.get("moving") or [None])[0]
        info["moving"] = mv if mv in groups else None
    for role in ("obstacles", "exclude"):
        v = op.aliases.get(role)
        if v and v != "*":
            info["others"] += [a for a in v if a in groups and a not in info["others"]]
    return info


def uses_groups(prj, op):
    i = op_groups(prj, op)
    return bool(i["moving"] or i["base"] or i["others"])


def group_reason(gm, rule, *, role=None, state=None, change=None):
    p0 = next((p for p in gm.problems if p["code"] == gm.code), gm.problems[0])
    if state is not None:
        lead = (f"state {state} {change} group {gm.alias}, which is not matched on this revision; the state's scene is "
                "never built from part of a group (phase8/SPEC.md P8-E1 item 4)")
    else:
        lead = (f"{role} group {gm.alias} is not matched on this revision; a group is never evaluated with fewer solids "
                "than declared (phase8/SPEC.md 2.2)")
    r = {"code": gm.code, "status": "INCONCLUSIVE", "alias": gm.alias, "group": gm.alias, "member": p0["member"],
         "rule": rule, "message": f"{lead}: " + "; ".join(_problem_text(p) for p in gm.problems),
         "next_step": gm.next_step, "members": [dict(p) for p in gm.problems],
         "candidates": list(p0.get("candidates") or [])}
    if p0.get("occurrences") is not None:
        r["occurrences"] = list(p0["occurrences"])
    if role is not None:
        r["role"] = role
    if state is not None:
        r["state"] = state
    return r


def op_pre_reasons(run, op, rule, chain):
    """phase8/SPEC.md 2.2 and P8-E1 item 4: an operation that uses an unmatched group, or whose state chain (root first)
    removes or adds one, is not evaluated."""
    prj = run.prj
    groups = groups_of(prj)
    if not groups:
        return []
    out, done = [], set()
    info = op_groups(prj, op)
    used = ([("moving", info["moving"])] if info["moving"] else []) + \
           ([("base", info["base"])] if info["base"] else []) + \
           [("obstacles" if g in (op.aliases.get("obstacles") or []) else "exclude", g) for g in info["others"]]
    for role, g in used:
        gm = run.matches.get(g)
        if gm is not None and gm.status != "matched" and g not in done:
            done.add(g)
            out.append(group_reason(gm, rule, role=role))
    for st in chain:
        for change, lst in (("removes", st.remove), ("adds", st.add)):
            for g in lst:
                if g not in groups:
                    continue
                gm = run.matches.get(g)
                if gm is not None and gm.status != "matched" and (g, st.id) not in done:
                    done.add((g, st.id))
                    out.append(group_reason(gm, rule, state=st.id, change=change))
    return out


def check_shared_solids(run, c):
    """phase8/SPEC.md 2.1: within one operation the moving group and its seat base, obstacles and stop share no solid
    (bad_range). Only for operations that move a group or lift off a group base."""
    prj, op = run.prj, c.op
    info = op_groups(prj, op)
    if not (info["moving"] or info["base"]):
        return
    ids = lambda al: {id(lf) for a in al for lf in (run.leaves_of(a) or [])}     # noqa: E731
    if op.kind == "lift_off":
        sd = prj.seats[op.seat]
        mv, others = ids([sd.moving]), [("seat base", ids([sd.base]))]
    elif op.kind == "slide":            # phase9/SPEC.md 2: moving and base share no solid
        g = prj.guides[op.guide]
        mv, others = ids([g.moving]), [("guide base", ids([g.base]))]
    elif op.kind == "swing":            # phase10/SPEC.md 2: moving and base share no solid
        h = prj.hinges[op.hinge]
        mv, others = ids([h.moving]), [("hinge base", ids([h.base]))]
    else:
        mv, others = ids(op.aliases.get("moving") or []), []
    obs = op.aliases.get("obstacles")
    if obs and obs != "*":
        others.append(("obstacles", ids(obs)))
    if op.aliases.get("stop"):
        others.append(("stop", ids(op.aliases["stop"])))
    for role, s in others:
        both = mv & s
        if both:
            keys = sorted(solid_key(lf) for lf in run.asm.leaves if id(lf) in both)
            raise SetupError(f"operation {c.key}: the moving part and its {role} share solid(s) {', '.join(keys[:4])}; "
                             "they must share no solid (phase8/SPEC.md 2.1)", code="bad_range",
                             next_step="make the groups' members disjoint from the other roles of the operation")


def not_claimed(prj, op):
    i = op_groups(prj, op)
    return [NOT_CLAIMED] if (i["moving"] or i["base"]) else []


# =============================================================================================
# transitions (phase8/SPEC.md 2.4, P8-E1 items 1 and 5)
# =============================================================================================

def is_group_transition(run, a, segments):
    """A transition whose alias is a group, or one of whose chain segments moves a group."""
    prj = run.prj
    if is_group(prj, a):
        return True
    for c in segments:
        if c is not None and op_groups(prj, c.op)["moving"]:
            return True
    return False


def member_solids(run, a):
    """[{"alias", "solid"}] of an alias's solids: a group's members by member, a part's under its own alias."""
    prj = run.prj
    out = []
    for m in expand(prj, a):
        for lf in run.leaves_of(m) or []:
            out.append({"alias": m, "solid": solid_key(lf)})
    return out


def coverage(run, a, seg_moving):
    """Coverage of the moved set (2.4): seg_moving is [(segment key, [leaves])]. Returns (codes, left_behind,
    moved_extra) with left_behind as [{"alias", "solid"}] of the alias's solids that no segment moves, in the order
    of the alias's solids; None when the alias is unresolved."""
    want = run.leaves_of(a)
    if want is None:
        return None
    want_keys = [solid_key(lf) for lf in want]
    codes, extra, left = [], [], []
    for _, lv in seg_moving:
        if lv is None:
            continue
        got = {solid_key(lf) for lf in lv}
        out_of = [k for k in sorted(got) if k not in want_keys]
        if out_of:
            if "transition_moving_mismatch" not in codes:
                codes.append("transition_moving_mismatch")
            extra += [k for k in out_of if k not in extra]
        elif got != set(want_keys):
            if "transition_group_incomplete" not in codes:
                codes.append("transition_group_incomplete")
            left += [k for k in want_keys if k not in got and k not in left]
    alias_of = {x["solid"]: x["alias"] for x in member_solids(run, a)}
    left_behind = [{"alias": alias_of.get(k, a), "solid": k} for k in want_keys if k in left]
    return codes, left_behind, extra


# =============================================================================================
# the result post-pass (phase8/SPEC.md 2.3, P8-E3 item 2)
# =============================================================================================

def _role_map(run, info):
    """solid key -> (role, group, member alias) for the groups an operation uses (the moving group first)."""
    out = {}
    for role, g in ([("moving", info["moving"])] + [("base", info["base"])] + [("other", x) for x in info["others"]]):
        if not g:
            continue
        gm = run.matches.get(g)
        if gm is None or gm.status != "matched":
            continue
        for k, m in gm.member_of.items():
            out.setdefault(k, (role, g, m))
    return out


def _bare(k):
    return k.split(":", 1)[1] if isinstance(k, str) and k.startswith("@") and ":" in k else k


def _refs(v):
    """Solid references in a value: a key or path, a pair key 'a | b', or a list of those."""
    if isinstance(v, str):
        return [x.strip() for x in v.split(" | ")] if " | " in v else [v]
    if isinstance(v, list) and all(isinstance(x, str) for x in v):
        out = []
        for x in v:
            out += _refs(x)
        return out
    return []


_REF_KEYS = ("pair", "parts", "moving", "obstacle", "base", "key", "solids", "item")
_FACE_SIDES = ("moving", "base", "obstacle")
_ALWAYS = ("first_failure", "closest", "limiting", "first_violation", "closest_approach")


class _Attribution:
    def __init__(self, roles):
        self.roles = roles
        self.by_path = {}
        for k, v in roles.items():
            p = _bare(k)
            self.by_path[p] = None if p in self.by_path and self.by_path[p] != v else v

    def lookup(self, ref):
        if ref in self.roles:
            return self.roles[ref]
        return self.by_path.get(ref)

    def refs_of(self, d):
        """(face refs, other refs). The faces of an entry hold its witness points, so they are the precise solids; a
        `pair` may be a representative pair (the seat's first moving and base solids, for a near-seat or clear-segment
        criterion)."""
        refs, face_refs = [], []
        for k in _REF_KEYS:
            if k in d:
                refs += _refs(d[k])
        faces = d.get("faces")
        if isinstance(faces, dict):
            for side in _FACE_SIDES:
                f = faces.get(side)
                if isinstance(f, dict) and isinstance(f.get("solid"), str):
                    face_refs.append(f["solid"])
        mover = d.get("mover")
        if isinstance(mover, dict) and isinstance(mover.get("key"), str):
            refs.append(mover["key"])
        return face_refs, refs

    def attribute(self, d, always=False):
        """member / base_member / other_member: the member alias of the moving / base / other-group solid the entry
        names, or null. The face solids decide a role when the entry has faces for it. An entry that names several
        members of one role (a witness over the whole group, say) gives null there and lists them all under
        `members`."""
        face_refs, refs = self.refs_of(d)
        by = {}
        for role, _, alias in (h for h in (self.lookup(r) for r in face_refs) if h):
            lst = by.setdefault(role, [])
            if alias not in lst:
                lst.append(alias)
        from_faces = set(by)
        hits = [h for h in (self.lookup(r) for r in face_refs + refs) if h]
        for role, _, alias in hits:
            if role in from_faces:
                continue
            lst = by.setdefault(role, [])
            if alias not in lst:
                lst.append(alias)
        if not (always or hits):
            return
        for role, key in (("moving", "member"), ("base", "base_member"), ("other", "other_member")):
            lst = by.get(role) or []
            d[key] = lst[0] if len(lst) == 1 else None
        many = [a for role in ("moving", "base", "other") for a in by.get(role) or []]
        if any(len(by.get(r) or []) > 1 for r in by):
            d["members"] = many

    def walk(self, obj, parent=None):
        if isinstance(obj, dict):
            if "solid" in obj and "face_index" in obj and isinstance(obj.get("solid"), str):
                h = self.lookup(obj["solid"])
                if h is not None:
                    obj["member"] = h[2]
            elif parent is not None or "verdict" not in obj:      # never the result block itself
                self.attribute(obj, always=parent in _ALWAYS)
            for k, v in list(obj.items()):
                if k in ("group", "solids") and parent is None:     # the group block; the role listing
                    continue
                if isinstance(v, (dict, list)):
                    self.walk(v, k)
        elif isinstance(obj, list):
            for v in obj:
                if isinstance(v, (dict, list)):
                    self.walk(v, parent)


def _bnd(shape):
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    b = Bnd_Box()
    BRepBndLib.Add_s(shape, b)
    lo, hi = b.CornerMin(), b.CornerMax()
    return (lo.X(), lo.Y(), lo.Z(), hi.X(), hi.Y(), hi.Z())


def _box_gap(a, b):
    d = [max(0.0, a[i] - b[i + 3], b[i] - a[i + 3]) for i in range(3)]
    return math.sqrt(sum(x * x for x in d))


def _distance(a, b):
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    d = BRepExtrema_DistShapeShape()
    d.LoadS1(a)
    d.LoadS2(b)
    d.Perform()
    if not d.IsDone():
        return None
    return d.Value()


def _common_volume(a, b):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    op = BRepAlgoAPI_Common(a, b)
    op.Build()
    if not op.IsDone():
        return None
    p = GProp_GProps()
    BRepGProp.VolumeProperties_s(op.Shape(), p)
    return abs(p.Mass())


def _r(x, k=6):
    return None if x is None else round(float(x), k) + 0.0


def internal_contacts(run, g):
    """Contacts and overlaps between the members of a group at the CAD pose (information, reported once per group and
    run): [{"group", "members": [a, b], "solids": [k1, k2], "distance_mm", "common_volume_mm3"}]."""
    cache = run.__dict__.setdefault("_group_internal", {})
    if g in cache:
        return [dict(x) for x in cache[g]]
    gm = run.matches.get(g)
    out = []
    if gm is not None and gm.status == "matched":
        mem = [(a, run.leaves_of(a) or []) for a in gm.members]
        for i, (a, la) in enumerate(mem):
            for b, lb in mem[i + 1:]:
                for x in la:
                    for y in lb:
                        if _box_gap(_bnd(x.shape), _bnd(y.shape)) > CONTACT_TOL:
                            continue
                        d = _distance(x.shape, y.shape)
                        if d is None or d > CONTACT_TOL:
                            if d is None:
                                out.append({"group": g, "members": [a, b], "solids": [solid_key(x), solid_key(y)],
                                            "distance_mm": None, "common_volume_mm3": None,
                                            "note": "kernel distance query failed (information only)"})
                            continue
                        cv = _common_volume(x.shape, y.shape)
                        out.append({"group": g, "members": [a, b], "solids": [solid_key(x), solid_key(y)],
                                    "distance_mm": _r(d, 9), "common_volume_mm3": _r(cv, 6)})
    cache[g] = out
    return [dict(x) for x in out]


def _translate(shape, v):
    from OCP.TopLoc import TopLoc_Location
    from OCP.gp import gp_Trsf, gp_Vec
    t = gp_Trsf()
    t.SetTranslation(gp_Vec(*v))
    return shape.Moved(TopLoc_Location(t))


def start_translation(c):
    """The moving group's translation at the start pose: 0 for a lift-off; origin + from * u for a move."""
    op, v = c.op, c.op.values
    if op.kind in ("lift_off", "slide", "swing"):
        return [0.0, 0.0, 0.0]
    o = [float(x) for x in (v.get("origin_mm") or (0.0, 0.0, 0.0))]
    u = c.u or [0.0, 0.0, 0.0]
    return [o[i] + v["from_mm"] * u[i] for i in range(3)]


def start_contacts(run, c, info):
    """Every present non-member solid, other than the seat base, within 1e-4 mm of a moving member at the start pose
    (information only): [{"member", "solid", "other", "distance_mm"}]."""
    g = info["moving"]
    gm = run.matches.get(g) if g else None
    if gm is None or gm.status != "matched":
        return []
    tr = start_translation(c)
    mover_keys = set(gm.member_of)
    base_keys = set()
    if c.op.kind == "lift_off":
        sd = run.prj.seats[c.op.seat]
        base_keys = {solid_key(lf) for lf in run.leaves_of(sd.base) or []}
    elif c.op.kind == "slide":
        g = run.prj.guides[c.op.guide]
        base_keys = {solid_key(lf) for lf in run.leaves_of(g.base) or []}
    elif c.op.kind == "swing":          # phase10: the start pose is from_deg about the hinge axis
        h = run.prj.hinges[c.op.hinge]
        base_keys = {solid_key(lf) for lf in run.leaves_of(h.base) or []}
    others = [lf for lf in getattr(c.scene, "part_leaves", c.scene.leaves)
              if solid_key(lf) not in mover_keys and solid_key(lf) not in base_keys]
    out = []
    turn = None
    if c.op.kind == "swing":
        ax = ((getattr(c, "hinge_record", None) or {}).get("axis") or {})
        th0 = float(c.op.values.get("from_deg", 0.0))
        if th0 and ax.get("point_mm") is not None:
            from .swing import posed_shape
            turn = (ax, th0, posed_shape)
    for a in gm.members:
        for lf in run.leaves_of(a) or []:
            sh = _translate(lf.shape, tr) if any(abs(x) > 0.0 for x in tr) else lf.shape
            if turn is not None:
                sh = turn[2](sh, turn[0], turn[1])
            bm = _bnd(sh)
            for o in others:
                if _box_gap(bm, _bnd(o.shape)) > CONTACT_TOL:
                    continue
                d = _distance(sh, o.shape)
                if d is not None and d <= CONTACT_TOL:
                    out.append({"member": a, "solid": solid_key(lf), "other": solid_key(o), "distance_mm": _r(d, 9)})
    return out


def _group_block(run, g):
    if not g:
        return None
    gm = run.matches.get(g)
    if gm is None:
        return None
    members = []
    for a in gm.members:
        lv = run.leaves_of(a) if gm.status == "matched" else None
        if lv:
            members += [{"alias": a, "solid": solid_key(lf)} for lf in lv]
        else:
            members.append({"alias": a, "solid": None})
    return {"group": g, "members": members}


_KIND_TEXT = {"below_minimum": "below the floor", "below_near_seat_floor": "below the near-seat floor",
              "interference": "interferes", "undeclared_contact": "in undeclared contact",
              "seat_penetration": "penetrates", "contact": "in contact"}


def _label(k):
    return _bare(k).split("/")[-1] if isinstance(k, str) else str(k)


def _headline(res, att, kind):
    """The FAIL headline naming the moving member and its solid (P8-E3 item 2), or None."""
    if kind in ("lift_off", "slide", "swing"):
        ff = res.get("first_failure") or {}
        pair = ff.get("pair") or []
        if len(pair) != 2:
            return None
        mk, ok, what = pair[0], pair[1], ff.get("kind")
        at = f"{ff.get('angle_deg')} deg" if kind == "swing" else f"t = {ff.get('t_mm')} mm"
    else:
        ff = res.get("first_violation") or {}
        if not ff.get("moving"):
            return None
        mk, ok, what, at = ff["moving"], ff.get("obstacle"), ff.get("kind"), f"s = {ff.get('stroke_mm')} mm"
    h = att.lookup(mk)
    if h is None or h[0] != "moving":
        return None
    o = att.lookup(ok) if ok else None
    other = _label(ok) + (f" ({o[2]})" if o else "")
    return f"FAIL: {h[2]} ({_label(mk)}) {_KIND_TEXT.get(what, what)} against {other} at {at}"


def _seat_item_member(res, item, att):
    """The seat item aggregates the moving group: it carries the member of its limiting value (P8-E3 item 2)."""
    if item.get("status") == "FAIL":
        return
    best = None
    for stage, floor in (("near_seat", (res.get("requirement") or {}).get("near_seat_floor_mm")),
                         ("clear_segment", (res.get("requirement") or {}).get("min_clearance_mm"))):
        cl = (res.get(stage) or {}).get("closest")
        if not isinstance(cl, dict) or cl.get("distance_mm") is None or floor is None:
            continue
        m = cl["distance_mm"] - floor
        if best is None or m < best[0]:
            best = (m, cl)
    if best is not None:
        item["member"] = best[1].get("member")


def post_process(run, c, out):
    """result.group, member attribution and the FAIL headline of an operation that uses a group."""
    info = op_groups(run.prj, c.op)
    if not (info["moving"] or info["base"] or info["others"]):
        return
    res = out.get("result")
    att = _Attribution(_role_map(run, info))
    if isinstance(res, dict):
        block = {"moving": _group_block(run, info["moving"]), "base": _group_block(run, info["base"]),
                 "internal_contacts": [], "start_contacts": []}
        for g in (info["moving"], info["base"]):
            if g:
                block["internal_contacts"] += internal_contacts(run, g)
        if out.get("evaluated") and not res.get("variation_unsupported"):
            try:
                block["start_contacts"] = start_contacts(run, c, info)
            except Exception as e:  # noqa: BLE001 - information only
                block["start_contacts_error"] = f"{type(e).__name__}: {e}"
        att.walk({k: v for k, v in res.items() if k != "group"})
        for it in out.get("items") or []:
            if isinstance(it, dict) and it.get("kind") == "seat_pair":
                _seat_item_member(res, it, att)
        res["group"] = block
        if res.get("verdict") == "FAIL":
            h = _headline(res, att, c.op.kind)
            sm = res.get("summary")
            if h and isinstance(sm, dict):
                old = sm.get("headline")
                sm["headline"] = h
                sm["lines"] = [h] + ([old] if old else []) + list(sm.get("lines") or [])[1:]
        if (info["moving"] or info["base"]) and isinstance(res.get("not_claimed"), list) \
                and NOT_CLAIMED not in res["not_claimed"]:
            res["not_claimed"].append(NOT_CLAIMED)
    for key in ("items", "witnesses"):
        if isinstance(out.get(key), list):
            att.walk(out[key], key)
    if isinstance(out.get("margin"), dict):
        att.attribute(out["margin"])
    if isinstance(out.get("summary"), dict) and isinstance(res, dict) and res.get("verdict") == "FAIL":
        h = (res.get("summary") or {}).get("headline")
        if h and h.startswith("FAIL: ") and h not in (out["summary"].get("lines") or []):
            out["summary"]["lines"] = list(out["summary"].get("lines") or []) + [h]


# =============================================================================================
# 1.6 / 2.5: a group seat with a height-variation table
# =============================================================================================

def seat_groups(prj, sd):
    groups = groups_of(prj)
    return [(role, g) for role, g in (("moving", sd.moving), ("base", sd.base)) if g in groups]


def variation_unsupported(prj, req, scene, matches, progress, budget):
    """INCONCLUSIVE variation_unsupported before any geometry proof (phase8/SPEC.md 1.6, P8-E3 item 7): the seat
    measurement is reported (faces, pairs, allowance) and the group members (post_process); no certificate stage
    runs, so there is no first_failure and no witness."""
    import time
    from . import seat as _seat
    lo = _seat._LiftOff(prj, req, scene, matches, progress, budget)
    ctx = req.context or {}
    op = ctx.get("operation")
    seat_id = getattr(op, "seat", None) or (req.raw or {}).get("seat")
    sd = prj.seats[seat_id]
    rec = ctx.get("seat")
    if not isinstance(rec, dict):
        rec = _seat.resolve_seat(sd, scene, matches)
    lo.sd, lo.rec = sd, rec
    lo.M, lo.B = lo.leaves("moving"), lo.leaves("base")
    mb = {id(lf) for lf in lo.M + lo.B}
    excl = {id(lf) for lf in lo.leaves("exclude")}
    lo.obstacles = [lf for lf in lo.leaves("obstacles") if id(lf) not in mb and id(lf) not in excl]
    lo.z0 = rec.get("plane_offset_mm")
    lo.out = out = lo._skeleton()
    which = ", ".join(f"its {role} is the group {g}" for role, g in seat_groups(prj, sd))
    lo.reason("variation_unsupported", "INCONCLUSIVE",
              f"seat {sd.id} declares a height-variation table ([seats.{sd.id}.variation]) and {which}: height "
              "variation on a seat whose moving or base is a group is not supported (phase8/SPEC.md 1.6, 2.5). The "
              "seat measurement and the group members are reported; no certificate stage runs.",
              stage="variation", next_step="remove the variation table to certify the nominal lift-off of the group")
    for r in rec.get("reasons") or []:
        lo.reasons.append(dict(r, stage="seat"))
    out["reasons"] = lo.reasons
    out["verdict"] = "INCONCLUSIVE"
    out["variation_unsupported"] = True
    for k in ("seated", "near_seat", "clear_segment"):
        out[k]["status"] = "not_run"
    out["first_failure"] = None
    out["first_unproved"] = {"interval_mm": [0.0, lo.T], "pair": None, "code": "variation_unsupported",
                             "stage": "variation"}
    out["limiting"] = None
    out["reverse"] = {"status": "INCONCLUSIVE", "claim": "not certified: no certificate stage ran (variation_unsupported)"}
    out["claims"] = []
    out["not_claimed"] = list(_seat.NOT_CLAIMED)
    out["coverage"] = {"poses_evaluated": 0, "searches": 0, "others_evaluated": 0, "others_pruned": 0,
                       "method": "not run: variation_unsupported (phase8/SPEC.md 1.6)"}
    out["witnesses"] = []
    codes = []
    for r in lo.reasons:
        if r["code"] not in codes:
            codes.append(r["code"])
    out["summary"] = {"headline": f"INCONCLUSIVE: {', '.join(codes)}",
                      "lines": [f"INCONCLUSIVE: {', '.join(codes)}", lo.reasons[0]["message"]]}
    out["seconds"] = round(time.time() - lo.t0, 2)
    return out, [], _seat.LiftOffContext(requirement_id=lo.rid, result=out, witnesses=[])
