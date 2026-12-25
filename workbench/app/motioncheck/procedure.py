"""Assembly and service procedures (phase5/SPEC.md section 2).

A procedure is an ordered list of operations, each evaluated in a named assembly state:
  * tool_approach: a modeled envelope (envelopes.py) moved along an axis datum towards a target datum;
  * move: a part of the assembly moved in a straight line (inserting or withdrawing);
  * clearance: static clearance in the state.
Every operation is compiled into a phase-3 requirement (tool_approach and move -> insertion, clearance ->
clearance) and run by the same engines through project.evaluate_requirement, on a scene restricted to the
state's present solids plus the envelope (StateScene). Datums are measured on each revision (datums.py).

Phase 6 (phase6/SPEC.md 1): the effective dependency graph is checked for cycles at parse time (setup error
`dependency_cycle`); checked_by names a chain of move / lift_off operations from the installed pose outward, and each
removed or added part gets a transition record with its evidence and credit (granted / failed / unresolved /
incomplete / assumed); operations report their prerequisites; transitions without credit prevent procedure PASS;
`origin_mm` starts a move away from the CAD pose; states may carry assumed `actions`.

Interfaces (phase5/PLAN.md): parse_procedures(), compiled_operations(), run_procedures(); StateScene.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re

from . import datums as _datums
from . import envelopes as _envelopes
from . import groups as _groups
from . import seat as _seat
from . import seat_variation as _variation
from . import slide as _slide
from . import swing as _swing
from .errors import SetupError
from .project_types import (AliasMatch, DatumDef, EnvelopeDef, OperationDef, PartDef, ProcedureDef, StateDef,
                            solid_key, worst)
from .step_loader import Assembly

NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
OP_KINDS = ("tool_approach", "move", "clearance", "lift_off")
DATUM_KINDS = ("axis", "plane", "point")
DATUM_KEYS = {"kind", "part", "feature", "radius_mm", "near_mm", "direction", "normal", "point_mm", "basis", "note"}
ENVELOPE_KEYS = {"kind", "diameter_mm", "length_mm", "basis", "note"}
STATE_KEYS = {"id", "present", "from", "remove", "add", "after", "assumed", "checked_by", "basis", "note",
              "cleared", "actions"}                     # the last two: phase6/SPEC.md 1.2, 1.4
PROC_KEYS = {"id", "basis", "operation", "note"}
OP_COMMON = {"id", "state", "kind", "required", "basis", "min_clearance_mm", "band_mm", "note"}
OP_KEYS = {
    "tool_approach": OP_COMMON | {"tool", "axis", "target", "from_mm", "to_mm", "obstacles", "exclude", "stop"},
    "move": OP_COMMON | {"moving", "direction", "axis", "from_mm", "to_mm", "obstacles", "exclude", "stop",
                         "origin_mm"},                  # origin_mm: phase6/SPEC.md 1.2
    "clearance": OP_COMMON | {"parts", "against"},
    "lift_off": OP_COMMON | _seat.LIFT_OFF_KEYS,                # phase6/SPEC.md 2.3
    "slide": OP_COMMON | _slide.SLIDE_KEYS,                     # phase9/SPEC.md 2 (only with [guides])
    "swing": OP_COMMON | _swing.SWING_KEYS,                     # phase10/SPEC.md 2 (only with [hinges])
}
ALWAYS_NOT_CLAIMED = ["tip engagement", "hand/handle access", "thread engagement", "force", "deformation"]
FRAME = _envelopes.FRAME
UNUSABLE_IDENTITY = ("match_changed", "count_changed", "partial", "unresolved")


# =============================================================================================
# parsing (called at the end of project.load_project)
# =============================================================================================

def parse_procedures(d, prj, *, err, num, vec3, alias_list):
    """Fill prj.datums, prj.envelopes, prj.states, prj.procedures from the project file `d`. Every problem
    raises err(message, code) (a SetupError) before any geometry is touched."""
    def text(v, what):
        if v is not None and (not isinstance(v, str) or not v.strip()):
            raise err(f"{what} must be a short text")
        return v.strip() if isinstance(v, str) else None

    def point(v, what):
        if not isinstance(v, list) or len(v) != 3:
            raise err(f"{what} must be three numbers (mm), e.g. [0, 0, 10]", "bad_range")
        return tuple(num(x, f"{what} component") for x in v)

    def one_alias(v, what, groups_ok=False):
        lst = alias_list(v, what, groups_ok=groups_ok) if groups_ok else alias_list(v, what)
        if len(lst) != 1:
            raise err(f"{what} must be one part alias" + (" or one group" if groups_ok else ""))
        return lst[0]

    groups = _groups.groups_of(prj)

    def group_list(v, what, allow_star=False):
        """alias_list where phase8/SPEC.md 2.1 accepts a group; the phase-5 call when no group is declared."""
        if groups:
            return alias_list(v, what, allow_star=allow_star, groups_ok=True)
        return alias_list(v, what, allow_star=allow_star) if allow_star else alias_list(v, what)

    def table(v, what):
        if not isinstance(v, dict):
            raise err(f"{what} must be a table")
        return v

    def unknown(v, allowed, what):
        extra = set(v) - allowed
        if extra:
            raise err(f"{what}: unknown key(s) {sorted(extra)} (known: {sorted(allowed)})", "unknown_key")

    # ---- [datums.NAME] -----------------------------------------------------------------------
    datums = {}
    for name, dv in table(d.get("datums") or {}, "[datums]").items():
        w = f"[datums.{name}]"
        if not NAME_RE.match(name):
            raise err(f"datum name {name!r} must be lower case letters, digits and _")
        table(dv, w)
        unknown(dv, DATUM_KEYS, w)
        kind = dv.get("kind")
        if kind not in DATUM_KINDS:
            raise err(f"{w}: kind must be one of {', '.join(DATUM_KINDS)} (got {kind!r})")
        dd = DatumDef(id=name, kind=kind, source="measured" if "part" in dv else "declared",
                      basis=text(dv.get("basis"), f"{w}: basis"), raw=dict(dv))
        if dd.source == "measured":
            if kind == "point":
                raise err(f"{w}: a point datum is declared (point_mm), not measured; measure an axis or a plane")
            for k in ("point_mm",):
                if k in dv:
                    raise err(f"{w}: a measured datum (part = ...) takes near_mm, not {k}")
            dd.part = one_alias(dv["part"], f"{w}: part")
            feat = dv.get("feature", "cylinder" if kind == "axis" else "plane")
            want = "cylinder" if kind == "axis" else "plane"
            if feat != want:
                raise err(f"{w}: a measured {kind} datum is found from feature = \"{want}\" (got {feat!r})")
            dd.feature = feat
            if "near_mm" not in dv:
                raise err(f"{w}: a measured datum needs near_mm, a point the feature passes within 0.5 mm of")
            dd.near_mm = point(dv["near_mm"], f"{w}: near_mm")
            if kind == "axis":
                if "radius_mm" not in dv:
                    raise err(f"{w}: a measured axis needs radius_mm, the radius of the cylindrical face")
                dd.radius_mm = num(dv["radius_mm"], f"{w}: radius_mm", lo=0.0, lo_incl=False)
                if "direction" not in dv:
                    raise err(f"{w}: an axis needs direction (its sign: the approach direction)")
                dd.direction = tuple(vec3(dv["direction"], f"{w}: direction"))
                if "normal" in dv:
                    raise err(f"{w}: an axis takes direction, not normal")
            else:
                if "normal" not in dv:
                    raise err(f"{w}: a measured plane needs normal, the face's outward normal")
                dd.normal = tuple(vec3(dv["normal"], f"{w}: normal"))
                for k in ("radius_mm", "direction"):
                    if k in dv:
                        raise err(f"{w}: a plane takes normal and near_mm, not {k}")
        else:
            for k in ("feature", "radius_mm", "near_mm"):
                if k in dv:
                    raise err(f"{w}: {k} is used only by a measured datum (give part = ALIAS), "
                              "a declared datum takes point_mm")
            if "point_mm" not in dv:
                raise err(f"{w}: give part = ALIAS (measured datum) or point_mm (declared datum)")
            dd.point_mm = point(dv["point_mm"], f"{w}: point_mm")
            if kind == "axis":
                if "direction" not in dv:
                    raise err(f"{w}: a declared axis needs direction")
                dd.direction = tuple(vec3(dv["direction"], f"{w}: direction"))
            elif kind == "plane":
                if "normal" not in dv:
                    raise err(f"{w}: a declared plane needs normal")
                dd.normal = tuple(vec3(dv["normal"], f"{w}: normal"))
            for k, ok in (("direction", kind == "axis"), ("normal", kind == "plane")):
                if k in dv and not ok:
                    raise err(f"{w}: a {kind} datum does not take {k}")
        datums[name] = dd

    # ---- [envelopes.NAME] --------------------------------------------------------------------
    envelopes = {}
    for name, ev in table(d.get("envelopes") or {}, "[envelopes]").items():
        w = f"[envelopes.{name}]"
        if not NAME_RE.match(name):
            raise err(f"envelope name {name!r} must be lower case letters, digits and _")
        if name in prj.parts:
            raise err(f"{w}: the name is also a part alias in [parts]; an envelope needs its own name",
                      "duplicate_id")
        table(ev, w)
        unknown(ev, ENVELOPE_KEYS, w)
        if ev.get("kind") != "cylinder":
            raise err(f"{w}: kind must be \"cylinder\" (got {ev.get('kind')!r})")
        for k in ("diameter_mm", "length_mm"):
            if k not in ev:
                raise err(f"{w}: missing {k}")
        envelopes[name] = EnvelopeDef(id=name, kind="cylinder",
                                      diameter_mm=num(ev["diameter_mm"], f"{w}: diameter_mm", lo=0.0, lo_incl=False),
                                      length_mm=num(ev["length_mm"], f"{w}: length_mm", lo=0.0, lo_incl=False),
                                      basis=text(ev.get("basis"), f"{w}: basis"), raw=dict(ev))

    # ---- [seats.NAME] (phase6/SPEC.md 2.2) ------------------------------------------------------
    seats = _seat.parse_seats(d, prj, err=err, num=num, vec3=vec3, alias_list=alias_list)
    prj.seats = seats
    if "guides" in d:                   # phase9/SPEC.md 1.1: [guides.NAME] (only when declared)
        prj.guides = _slide.parse_guides(d, prj, err=err, num=num, alias_list=alias_list)
    hinged = "hinges" in d
    if hinged:                          # phase10/SPEC.md 1.1: [hinges.NAME] (only when declared)
        prj.hinges = _swing.parse_hinges(d, prj, err=err, num=num, alias_list=alias_list)
    state_keys = STATE_KEYS | {"pose"} if hinged else STATE_KEYS     # phase10/SPEC.md 6.1: listed only with [hinges]

    # ---- [[state]] ---------------------------------------------------------------------------
    states = {}
    raw_states = d.get("state") or []
    if not isinstance(raw_states, list):
        raise err("[[state]] must be an array of tables")
    for sv in raw_states:
        table(sv, "each [[state]]")
        sid = sv.get("id")
        if not isinstance(sid, str) or not NAME_RE.match(sid):
            raise err(f"[[state]] id {sid!r} must be lower case letters, digits and _")
        w = f"state {sid}"
        if sid in states:
            raise err(f"duplicate state id {sid!r}", "duplicate_id")
        unknown(sv, state_keys, w)
        st = StateDef(id=sid, raw=dict(sv))
        has_present, has_from = "present" in sv, "from" in sv
        if has_present == has_from:
            raise err(f"{w}: give either present (\"*\" or a list of aliases) or from = STATE with remove / add")
        # phase6/SPEC.md 1.4: assumed actions (declared steps that change no modeled geometry), on any state
        acts = sv.get("actions", [])
        acts = [acts] if isinstance(acts, str) else acts
        if not isinstance(acts, list) or not all(isinstance(x, str) and x.strip() for x in acts):
            raise err(f"{w}: actions must list short texts, e.g. actions = [\"untie the sleeve (leads stay at their "
                      "CAD pose)\"]")
        st.actions = [x.strip() for x in acts]
        if has_present:
            st.present = alias_list(sv["present"], f"{w}: present", allow_star=True)
            for k in ("remove", "add", "checked_by", "assumed", "cleared"):
                if k in sv:
                    raise err(f"{w}: {k} describes a transition and needs from = STATE")
            if "pose" in sv:                # P10-E1 10 (R16)
                raise err(f"{w}: pose describes a transition and needs from = STATE", "bad_range")
        else:
            if not isinstance(sv["from"], str):
                raise err(f"{w}: from must name a state")
            st.from_state = sv["from"]
            st.remove = group_list(sv["remove"], f"{w}: remove") if "remove" in sv else []
            st.add = group_list(sv["add"], f"{w}: add") if "add" in sv else []
            if "pose" in sv:                # phase10/SPEC.md 6.1, P10-E1 10
                st.pose = _parse_pose(sv["pose"], w, prj, st, err=err, num=num, group_list=group_list)
            if not st.remove and not st.add and not st.actions and not st.pose:
                raise err(f"{w}: a state made from another state must remove or add at least one alias, or declare "
                          "actions")
            both = set(st.remove) & set(st.add)
            if both:
                raise err(f"{w}: {sorted(both)} both removed and added")
            v = sv.get("assumed", {})
            if not isinstance(v, dict) or not all(isinstance(x, str) and x.strip() for x in v.values()):
                raise err(f"{w}: assumed must be a table alias = \"reason\"")
            v = sv.get("checked_by", {})
            if not isinstance(v, dict) or not all(
                    (isinstance(x, str) and x.strip()) or
                    (isinstance(x, list) and x and all(isinstance(y, str) and y.strip() for y in x)) for x in v.values()):
                raise err(f"{w}: checked_by must be a table alias = \"OPERATION\" or alias = [\"OP1\", \"OP2\", ...] "
                          "(a chain listed from the installed pose outward)")
            # phase6/SPEC.md 1.2: every value is a chain (operation references, installed pose outward)
            st.checked_by = {a: ([o.strip()] if isinstance(o, str) else [x.strip() for x in o]) for a, o in v.items()}
            for a, ch in st.checked_by.items():
                if len(set(ch)) != len(ch):
                    raise err(f"{w}: checked_by {a} names an operation twice ({ch})", "duplicate_id")
            st.assumed = {a: r.strip() for a, r in sv.get("assumed", {}).items()}
            cl = sv.get("cleared", {})
            if not isinstance(cl, dict):
                raise err(f"{w}: cleared must be a table alias = \"escape\" or alias = {{ translation_mm = [x, y, z] }}")
            st.cleared = {}
            for a, c in cl.items():
                if c == "escape":
                    st.cleared[a] = "escape"
                elif isinstance(c, dict) and set(c) == {"translation_mm"}:
                    tv = c["translation_mm"]
                    if not isinstance(tv, list) or len(tv) != 3:
                        raise err(f"{w}: cleared {a}: translation_mm must be three numbers (mm)", "bad_range")
                    st.cleared[a] = {"translation_mm": [num(x, f"{w}: cleared {a} translation_mm component")
                                                        for x in tv]}
                else:
                    raise err(f"{w}: cleared {a} must be \"escape\" or {{ translation_mm = [x, y, z] }} (got {c!r})")
            moved = st.remove + st.add + list(st.pose)
            for k in ("checked_by", "assumed"):
                for a in getattr(st, k):
                    if a not in moved:
                        raise err(f"{w}: {k} names {a!r}, which this state neither removes nor adds", "unknown_key")
            for a in st.cleared:
                if a in st.pose:            # phase10/SPEC.md 6.1: cleared does not apply to a pose
                    raise err(f"{w}: cleared names {a!r}, which this state poses; a pose has no cleared condition",
                              "bad_range")
                if a not in st.checked_by:
                    raise err(f"{w}: cleared names {a!r}, which is not checked_by an operation in this state (a "
                              "cleared condition applies to a checked removal or addition)", "unknown_key")
            for a in moved:
                if a in st.checked_by and a in st.assumed:
                    raise err(f"{w}: {a!r} is both checked_by an operation and assumed; keep one")
                if a not in st.checked_by and a not in st.assumed:
                    verb = "removes" if a in st.remove else "poses" if a in st.pose else "adds"
                    raise err(f"{w} {verb} {a!r} without accounting for it: name the move operation that checks it "
                              f"(checked_by = {{ {a} = \"OPERATION\" }}) or state why it is assumed "
                              f"(assumed = {{ {a} = \"reason\" }})", "transition_unaccounted",
                              next_step="every removed or added part is checked by a move operation or assumed "
                                        "with a reason (phase5/SPEC.md 2.4)")
        after = sv.get("after", [])
        after = [after] if isinstance(after, str) else after
        if not isinstance(after, list) or not all(isinstance(x, str) and x for x in after):
            raise err(f"{w}: after must list operation ids")
        st.after = list(after)
        states[sid] = st
    for st in states.values():
        if st.from_state is not None and st.from_state not in states:
            raise err(f"state {st.id}: from names no state ({st.from_state!r}; states: {', '.join(states)})",
                      "unknown_state")
    for st in states.values():          # no cycle in the from chain
        seen, cur = set(), st
        while cur.from_state is not None:
            if cur.id in seen:
                raise err(f"state {st.id}: the from chain loops ({' -> '.join(sorted(seen))})", "state_cycle")
            seen.add(cur.id)
            cur = states[cur.from_state]
    if groups:                          # phase8/SPEC.md 2.1: removing / adding a group, at the alias level
        _groups.check_states(states, prj.parts, groups, err)
    if any(st.pose for st in states.values()):      # phase10/SPEC.md 6.1, P10-E1 10: chain limits of a pose
        _check_pose_chains(states, groups, err)

    # ---- [[procedure]] and [[procedure.operation]] -------------------------------------------------
    procs, pids = [], set()
    raw_procs = d.get("procedure") or []
    if not isinstance(raw_procs, list):
        raise err("[[procedure]] must be an array of tables")
    for pv in raw_procs:
        table(pv, "each [[procedure]]")
        pid = pv.get("id")
        if not isinstance(pid, str) or not NAME_RE.match(pid):
            raise err(f"[[procedure]] id {pid!r} must be lower case letters, digits and _")
        if pid in pids:
            raise err(f"duplicate procedure id {pid!r}", "duplicate_id")
        pids.add(pid)
        unknown(pv, PROC_KEYS, f"procedure {pid}")
        pr = ProcedureDef(id=pid, basis=text(pv.get("basis"), f"procedure {pid}: basis"),
                          raw={k: v for k, v in pv.items() if k != "operation"})
        ops = pv.get("operation") or []
        if not isinstance(ops, list) or not ops:
            raise err(f"procedure {pid}: needs at least one [[procedure.operation]]")
        oids = set()
        for ov in ops:
            table(ov, f"procedure {pid}: each operation")
            oid = ov.get("id")
            if not isinstance(oid, str) or not NAME_RE.match(oid):
                raise err(f"procedure {pid}: operation id {oid!r} must be lower case letters, digits and _")
            if oid in oids:
                raise err(f"procedure {pid}: duplicate operation id {oid!r}", "duplicate_id")
            oids.add(oid)
            pr.operations.append(_parse_op(pid, oid, ov, prj, datums, envelopes, states, err=err, num=num,
                                           vec3=vec3, alias_list=alias_list, one_alias=one_alias, text=text,
                                           unknown=unknown, group_list=group_list))
            if groups:                  # phase8/SPEC.md 2.1: the moving group shares no member with the other roles
                o = pr.operations[-1]
                _groups.check_op_roles(o, (getattr(prj, "seats", None) or {}).get(o.seat), groups, err)
        procs.append(pr)

    # ---- cross references: states <-> operations ---------------------------------------------------
    keys = {o.key: o for p in procs for o in p.operations}
    # phase6/SPEC.md 1.1: the effective dependency graph has no cycle (before any geometry). Checked first, so a
    # direct self-dependency (an operation in the state whose removal it would check) is named as the cycle it is.
    _check_cycles(procs, states, keys, err)
    for p in procs:
        for o in p.operations:
            for st in _chain(states, o.state):
                for ref in st.after:
                    if _ref_key(p.id, ref) not in keys:
                        raise err(f"state {st.id}: after names operation {ref!r}, which procedure {p.id} (operation "
                                  f"{o.id} is evaluated in this state) does not have", "unknown_operation")
                for a, chain in st.checked_by.items():
                    for ref in chain:           # phase6/SPEC.md 1.2: every element of a chain
                        k = _ref_key(p.id, ref)
                        if k not in keys:
                            raise err(f"state {st.id}: checked_by {a} = {ref!r} names no operation of procedure {p.id}",
                                      "unknown_operation")
                        co = keys[k]
                        if a in st.pose:            # P10-E1 10: a pose is checked by swings of its hinge only
                            if co.kind != "swing" or co.hinge != st.pose[a]["hinge"]:
                                raise err(f"state {st.id}: the pose of {a!r} is not accounted for: checked_by {ref!r} is "
                                          f"a {co.kind} operation (checked_by_invalid); only swings of hinge "
                                          f"{st.pose[a]['hinge']} check a pose", "transition_unaccounted")
                        elif co.kind not in ("move", "lift_off", "slide"):     # slide: phase9/SPEC.md 6
                            raise err(f"state {st.id}: {a!r} is not accounted for: checked_by {ref!r} is a {co.kind} "
                                      "operation (checked_by_invalid); only a move or a lift_off of that part can check a "
                                      "removal or an addition", "transition_unaccounted")
                        mv = _moving_alias(prj, co)
                        if a in st.remove and _is_gone(states, co.state, a, groups):
                            raise err(f"state {st.id}: {a!r} is not accounted for: checked_by {ref!r}, but that "
                                      f"operation's state {co.state} has already removed {a!r} (checked_by_invalid)",
                                      "transition_unaccounted")
                        if mv is not None and _is_gone(states, co.state, mv, groups):
                            raise err(f"state {st.id}: {a!r} is not accounted for: checked_by {ref!r} moves {mv!r}, which "
                                      f"that operation's state {co.state} has removed (checked_by_invalid)",
                                      "transition_unaccounted")
            if any(st.pose for st in _chain(states, o.state)) or o.kind == "swing":
                _check_posed_roles(prj, states, o, datums, groups, err)      # P10-E1 10
            # an operation may not name a part its state chain has removed (alias level; solids at run time)
            gone = _removed_in_chain(states, o.state, groups)
            for role, v in o.aliases.items():
                if v == "*" or role == "exclude":
                    continue
                for a in v:
                    if any(m in gone for m in _groups.expand(groups, a)):
                        raise err(f"procedure {p.id}: operation {o.id} names {a!r} ({role}), but its state {o.state} "
                                  "has removed it", "part_not_in_state")
    prj.datums, prj.envelopes, prj.states, prj.procedures = datums, envelopes, states, procs
    if envelopes:
        prj.parts = PartsWithEnvelopes(prj.parts, envelopes, prj.inputs[0][0] if prj.inputs else "env")


class PartsWithEnvelopes(dict):
    """prj.parts once envelopes are declared: iteration, `in`, .get() and .items() see the [parts] aliases only
    (identity resolves exactly those), while prj.parts[NAME] of an envelope gives a PartDef with selector
    @env:NAME, so code that maps every alias of a compiled operation to its selectors finds the envelope too."""

    def __init__(self, parts, envelopes, slot1_role):
        super().__init__(parts)
        self.envelope_names = tuple(envelopes)
        self.slot1_role = slot1_role

    def __missing__(self, key):
        if key in self.envelope_names:
            return PartDef(alias=key, input=self.slot1_role, select=[f"@env:{key}"], many=False)
        raise KeyError(key)

    def __copy__(self):
        return PartsWithEnvelopes(dict(self), self.envelope_names, self.slot1_role)


def _parse_op(pid, oid, ov, prj, datums, envelopes, states, *, err, num, vec3, alias_list, one_alias, text, unknown,
              group_list=None):
    group_list = group_list or (lambda v, what, allow_star=False: alias_list(v, what, allow_star=allow_star))
    groups = _groups.groups_of(prj)
    kind = ov.get("kind")
    w = f"operation {pid}/{oid}"
    if kind not in OP_KINDS and kind not in ("slide", "swing"):
        kinds = (OP_KINDS + (("slide",) if getattr(prj, "guides", None) is not None else ())   # phase9: listed with [guides]
                 + (("swing",) if getattr(prj, "hinges", None) is not None else ()))        # phase10: with [hinges]
        raise err(f"{w}: kind must be one of {', '.join(kinds)} (got {kind!r})")
    unknown(ov, OP_KEYS[kind], w)
    sid = ov.get("state")
    if not isinstance(sid, str) or sid not in states:
        raise err(f"{w}: state {sid!r} is not a [[state]] id ({', '.join(states) or 'none declared'})", "unknown_state")
    req = ov.get("required", True)
    if not isinstance(req, bool):
        raise err(f"{w}: required must be true or false")
    op = OperationDef(id=oid, procedure=pid, kind=kind, state=sid, required=req,
                      basis=text(ov.get("basis"), f"{w}: basis"), raw=dict(ov))
    v = op.values
    v["band_mm"] = num(ov.get("band_mm", 0.005), f"{w}: band_mm", lo=0.0, lo_incl=False)
    if "min_clearance_mm" not in ov:
        raise err(f"{w}: missing min_clearance_mm")
    v["min_clearance_mm"] = num(ov["min_clearance_mm"], f"{w}: min_clearance_mm", lo=0.0)
    if v["min_clearance_mm"] + v["band_mm"] <= 1e-4:
        raise err(f"{w}: min_clearance_mm + band_mm must exceed the contact tolerance 1e-4 mm")
    v["basis"] = op.basis

    def datum(key, kinds):
        name = ov.get(key)
        if not isinstance(name, str) or name not in datums:
            raise err(f"{w}: {key} must name a datum in [datums] ({', '.join(datums) or 'none declared'})",
                      "unknown_datum")
        if datums[name].kind not in kinds:
            raise err(f"{w}: {key} {name!r} is a {datums[name].kind} datum; {key} needs {' or '.join(kinds)}")
        return name

    if kind in ("tool_approach", "move"):
        for k in ("from_mm", "to_mm"):
            if k not in ov:
                raise err(f"{w}: missing {k}")
        v["from_mm"] = num(ov["from_mm"], f"{w}: from_mm")
        v["to_mm"] = num(ov["to_mm"], f"{w}: to_mm")
        if v["to_mm"] <= v["from_mm"]:
            raise err(f"{w}: to_mm must be greater than from_mm (positions along the direction; to withdraw, "
                      "reverse the direction)", "bad_range")
        op.aliases["obstacles"] = group_list(ov.get("obstacles", "*"), f"{w}: obstacles", allow_star=True)
        if "exclude" in ov:
            op.aliases["exclude"] = group_list(ov["exclude"], f"{w}: exclude") if ov["exclude"] else []
        if "stop" in ov:
            st = one_alias(ov["stop"], f"{w}: stop")
            if prj.parts[st].many:
                raise err(f"{w}: stop must name one part (alias {st!r} has many = true)")
            op.aliases["stop"] = [st]
    if kind == "tool_approach":
        tool = ov.get("tool")
        if not isinstance(tool, str) or tool not in envelopes:
            raise err(f"{w}: tool must name an envelope in [envelopes] ({', '.join(envelopes) or 'none declared'})",
                      "unknown_envelope")
        op.tool = tool
        op.axis = datum("axis", ("axis",))
        op.target = datum("target", ("plane", "point"))
    elif kind == "lift_off":
        _seat.parse_lift_off(ov, op, prj, getattr(prj, "seats", None) or {}, err=err, num=num, vec3=vec3,
                             one_alias=one_alias, alias_list=group_list if groups else alias_list, w=w)
    elif kind == "slide":               # phase9/SPEC.md 2, P9-E1 12
        _slide.parse_slide(ov, op, prj, getattr(prj, "guides", None) or {}, err=err, num=num, group_list=group_list, w=w)
        gone = _removed_in_chain(states, sid, groups)
        for role in ("moving", "base"):
            for a in op.aliases[role]:
                hit = [m for m in _groups.expand(groups, a) if m in gone]
                if hit:
                    raise err(f"{w}: the guide's {role} {a!r} is removed in the state chain of {sid} ({', '.join(hit)})",
                              "bad_range")
    elif kind == "swing":               # phase10/SPEC.md 2, P10-E1 10
        _swing.parse_swing(ov, op, prj, getattr(prj, "hinges", None) or {}, err=err, num=num, group_list=group_list, w=w)
        gone = _removed_in_chain(states, sid, groups)
        for role in ("moving", "base"):
            for a in op.aliases[role]:
                hit = [m for m in _groups.expand(groups, a) if m in gone]
                if hit:
                    raise err(f"{w}: the hinge's {role} {a!r} is removed in the state chain of {sid} ({', '.join(hit)})",
                              "bad_range")
    elif kind == "move":
        mv = (one_alias(ov.get("moving"), f"{w}: moving", groups_ok=True) if groups else
              one_alias(ov.get("moving"), f"{w}: moving")) if "moving" in ov else None
        if mv is None:
            raise err(f"{w}: missing moving")
        if mv not in groups and prj.parts[mv].many:
            raise err(f"{w}: moving must name one part (alias {mv!r} has many = true); split it into one alias per "
                      "part and one move per part")
        op.aliases = {"moving": [mv], **op.aliases}
        if ("direction" in ov) == ("axis" in ov):
            raise err(f"{w}: give either direction = [x, y, z] or axis = DATUM")
        if "direction" in ov:
            v["direction"] = vec3(ov["direction"], f"{w}: direction")
        else:
            op.axis = datum("axis", ("axis",))
        if "origin_mm" in ov:           # phase6/SPEC.md 1.2: stored only when declared (phase-5 hashes unchanged)
            org = ov["origin_mm"]
            if not isinstance(org, list) or len(org) != 3:
                raise err(f"{w}: origin_mm must be three numbers (mm), the part's translation at s = 0", "bad_range")
            v["origin_mm"] = [num(x, f"{w}: origin_mm component") for x in org]
    else:   # clearance
        if "parts" not in ov:
            raise err(f"{w}: missing parts")
        op.aliases["parts"] = alias_list(ov["parts"], f"{w}: parts")
        op.aliases["against"] = alias_list(ov.get("against", "*"), f"{w}: against", allow_star=True)
    return op


def _ref_key(pid, ref):
    return ref if "/" in ref else f"{pid}/{ref}"


# ---- phase10/SPEC.md 6.1, P10-E1 10: state poses ----------------------------------------------------------

def _parse_pose(v, w, prj, st, *, err, num, group_list):
    """pose = { ALIAS = { hinge = "H", angle_deg = A } } -> {alias: {"hinge", "angle_deg"}} (bad_range otherwise)."""
    import math as _m
    if not isinstance(v, dict) or not v:
        raise err(f"{w}: pose must be a table ALIAS = {{ hinge = \"HINGE\", angle_deg = A }}", "bad_range")
    hinges = getattr(prj, "hinges", None) or {}
    out = {}
    for a, pv in v.items():
        lst = group_list([a], f"{w}: pose")
        a = lst[0]
        if not isinstance(pv, dict):
            raise err(f"{w}: pose {a} must be a table {{ hinge = \"HINGE\", angle_deg = A }}", "bad_range")
        extra = set(pv) - {"hinge", "angle_deg"}
        if extra:
            raise err(f"{w}: pose {a}: unknown key(s) {sorted(extra)} (known: ['angle_deg', 'hinge'])", "unknown_key")
        hid = pv.get("hinge")
        if not isinstance(hid, str) or hid not in hinges:
            raise err(f"{w}: pose {a}: hinge must name a hinge in [hinges] ({', '.join(hinges) or 'none declared'})",
                      "bad_range")
        if hinges[hid].moving != a:
            raise err(f"{w}: pose {a}: the posed alias must be hinge {hid}'s moving side ({hinges[hid].moving})",
                      "bad_range")
        if "angle_deg" not in pv:
            raise err(f"{w}: pose {a}: missing angle_deg", "bad_range")
        ang = num(pv["angle_deg"], f"{w}: pose {a}: angle_deg")
        if not _m.isfinite(ang) or not 0.0 < abs(ang) <= 360.0:
            raise err(f"{w}: pose {a}: angle_deg must be finite with 0 < |angle_deg| <= 360 (got {ang})", "bad_range")
        if a in st.remove or a in st.add:
            raise err(f"{w}: {a!r} is posed and {'removed' if a in st.remove else 'added'} in the same state",
                      "bad_range")
        out[a] = {"hinge": hid, "angle_deg": float(ang)}
    return out


def _check_pose_chains(states, groups, err):
    """P10-E1 10: an alias is posed at most once along a state chain, is present where it is posed, and is not removed
    or added later."""
    for st in states.values():
        chain = list(reversed(_chain(states, st.id)))           # root first
        posed = {}
        for k, s in enumerate(chain):
            for a in s.pose:
                mem = set(_groups.expand(groups or {}, a))
                for b, (sid, mb) in posed.items():
                    if mem & mb:
                        raise err(f"state {s.id}: {a!r} is posed again (already posed in state {sid}); an alias is "
                                  "posed at most once along a state chain", "bad_range")
                gone = _removed_in_chain(states, chain[k - 1].id, groups) if k > 0 else set()
                if any(m in gone for m in mem):
                    raise err(f"state {s.id}: {a!r} is posed but its state chain has removed it", "bad_range")
                posed[a] = (s.id, mem)
            for b, (sid, mb) in posed.items():
                if sid == s.id:
                    continue
                for lst, verb in ((s.remove, "removes"), (s.add, "adds")):
                    hit = [x for x in lst if set(_groups.expand(groups or {}, x)) & mb]
                    if hit:
                        raise err(f"state {s.id} {verb} {', '.join(hit)}, posed in state {sid}; a posed alias is not "
                                  "removed or added later (P10-E1 10)", "bad_range")


def _posed_in_chain(states, sid, groups=None):
    """{member alias: (state id, alias, pose)} of every alias posed along the chain of state `sid`."""
    out = {}
    for st in reversed(_chain(states, sid)):
        for a, pv in st.pose.items():
            for m in _groups.expand(groups or {}, a):
                out[m] = (st.id, a, pv)
    return out


def _check_posed_roles(prj, states, o, datums, groups, err):
    """P10-E1 10: in a posed state and its descendants a posed alias may not be a datum's part, a seat / guide / hinge
    moving or base, an operation's moving, tool or target; a swing whose hinge's moving or base is posed is rotation
    about a moving axis (bad_range)."""
    posed = _posed_in_chain(states, o.state, groups)
    if not posed:
        return
    w = f"operation {o.procedure}/{o.id}"

    def hit(a):
        return [m for m in _groups.expand(groups or {}, a) if m in posed] if a else []
    for name in (o.axis, o.target):
        dd = datums.get(name) if name else None
        if dd is not None and dd.part and hit(dd.part):
            raise err(f"{w}: datum {name} is measured on {dd.part!r}, which state {posed[hit(dd.part)[0]][0]} poses; a "
                      "posed part cannot carry a datum of a later operation (P10-E1 10)", "bad_range")
    roles = []
    if o.kind == "move":
        roles.append(("moving", (o.aliases.get("moving") or [None])[0]))
    if o.kind == "lift_off":
        sd = (getattr(prj, "seats", None) or {}).get(o.seat)
        if sd is not None:
            roles += [("seat moving", sd.moving), ("seat base", sd.base)]
    if o.kind == "slide":
        g = (getattr(prj, "guides", None) or {}).get(o.guide)
        if g is not None:
            roles += [("guide moving", g.moving), ("guide base", g.base)]
    if o.kind == "swing":
        h = (getattr(prj, "hinges", None) or {}).get(o.hinge)
        if h is not None:
            roles += [("hinge moving", h.moving), ("hinge base", h.base)]
    for role, a in roles:
        if hit(a):
            raise err(f"{w}: its {role} {a!r} is posed in state {posed[hit(a)[0]][0]}"
                      + (": rotation about a moving axis is not expressible (phase10/SPEC.md 4)" if o.kind == "swing"
                         else "; a posed part is not the moving part, tool, target or seat / guide / hinge side of a "
                              "later operation (P10-E1 10)"), "bad_range")


def _cleared(st, alias):
    """SPEC6 1.2: the cleared condition of a checked alias: {"condition": "escape"|"pose", "declared",
    "translation_mm" (pose)}."""
    c = st.cleared.get(alias)
    if isinstance(c, dict):
        return {"condition": "pose", "declared": True, "translation_mm": [float(x) for x in c["translation_mm"]]}
    return {"condition": "escape", "declared": c == "escape"}


def _semantic_checked_by(st, pid):
    """The semantic form of a state's checked_by: the phase-5 sorted list of operation keys when every chain has
    one element (phase-5 hashes unchanged); ordered chains otherwise."""
    if all(len(ch) == 1 for ch in st.checked_by.values()):
        return sorted(_ref_key(pid, ch[0]) for ch in st.checked_by.values())
    return sorted(([_ref_key(pid, x) for x in ch] for ch in st.checked_by.values()), key=json.dumps)


def _moving_alias(prj, op):
    """The alias a checking operation moves: a move's `moving`, a lift_off's seat moving part (SPEC6 1.2)."""
    if op.kind == "move":
        return op.aliases["moving"][0]
    if op.kind == "lift_off":
        sd = (getattr(prj, "seats", None) or {}).get(op.seat)
        return sd.moving if sd is not None else (op.aliases.get("moving") or [None])[0]
    if op.kind == "slide":              # phase9/SPEC.md 6
        g = (getattr(prj, "guides", None) or {}).get(op.guide)
        return g.moving if g is not None else (op.aliases.get("moving") or [None])[0]
    if op.kind == "swing":              # phase10/SPEC.md 6.2
        h = (getattr(prj, "hinges", None) or {}).get(op.hinge)
        return h.moving if h is not None else (op.aliases.get("moving") or [None])[0]
    return None


def _chain_refs(st):
    """Every operation reference of a state's checked_by chains, (alias, ref) in declaration order."""
    return [(a, r) for a, chain in st.checked_by.items() for r in chain]


# ---- phase6/SPEC.md 1.1: the effective dependency graph ------------------------------------------

def _graph_edges(states, ops_by_key, pid, node):
    """Out-edges of one node of procedure `pid`'s graph, in the SPEC's order: (label, node). Nodes are
    ("op", KEY) and ("state", ID); state edges resolve operation references with `pid`."""
    kind, name = node
    if kind == "op":
        o = ops_by_key.get(name)
        return [] if o is None else [("runs in", ("state", o.state))]
    st = states.get(name)
    if st is None:
        return []
    out = []
    if st.from_state:
        out.append(("derived from", ("state", st.from_state)))
    out += [("after", ("op", _ref_key(pid, r))) for r in st.after]
    out += [(f"checked_by {a}", ("op", _ref_key(pid, r))) for a, r in _chain_refs(st)]
    return out


def _find_cycle(pid, procs, states, ops_by_key):
    """The first cycle reachable from an operation of procedure `pid` (depth-first, operations in file order), as
    [node, label, node, ..., node] starting and ending at the cycle's first operation in file order; or None."""
    order = {k: i for i, k in enumerate(ops_by_key)}
    proc = next(p for p in procs if p.id == pid)
    WHITE, GREY, BLACK = 0, 1, 2
    color = {}
    for o in proc.operations:
        start = ("op", o.key)
        if color.get(start, WHITE) != WHITE:
            continue
        # iterative DFS keeping the path (nodes and the labels of the edges between them)
        path, labels = [start], []
        iters = [iter(_graph_edges(states, ops_by_key, pid, start))]
        color[start] = GREY
        while iters:
            nxt = next(iters[-1], None)
            if nxt is None:
                color[path[-1]] = BLACK
                iters.pop()
                path.pop()
                if labels:
                    labels.pop()
                continue
            label, node = nxt
            c = color.get(node, WHITE)
            if c == GREY:               # back edge: the cycle is path[i:] + node
                i = path.index(node)
                nodes = path[i:]
                labs = labels[i:] + [label]
                ops_in = [j for j, n in enumerate(nodes) if n[0] == "op"]
                j0 = min(ops_in, key=lambda j: order.get(nodes[j][1], 1 << 30)) if ops_in else 0
                nodes = nodes[j0:] + nodes[:j0]
                labs = labs[j0:] + labs[:j0]
                out = []
                for n, lab in zip(nodes, labs):
                    out += [n, lab]
                return out + [nodes[0]]
            if c == WHITE:
                color[node] = GREY
                path.append(node)
                labels.append(label)
                iters.append(iter(_graph_edges(states, ops_by_key, pid, node)))
    return None


def _cycle_text(pid, cyc):
    def name(n):
        return _rel(pid, n[1]) if n[0] == "op" else n[1]
    parts = []
    for i in range(0, len(cyc) - 1, 2):
        a, lab, b = cyc[i], cyc[i + 1], cyc[i + 2]
        if a[0] == "op":
            parts.append(f"{name(a)} runs in {name(b)}")
        elif b[0] == "state":
            parts.append(f"{name(a)} derived from {name(b)}")
        else:
            parts.append(f"{name(a)} needs {name(b)} ({lab})")
    return "; ".join(parts)


def _check_cycles(procs, states, ops_by_key, err):
    """SPEC6 1.1: a cycle reachable from any operation (a direct self-dependency included) is a setup error
    `dependency_cycle` naming the chain; the reason carries the structured `cycle`."""
    for p in procs:
        cyc = _find_cycle(p.id, procs, states, ops_by_key)
        if cyc is None:
            continue
        chain = _cycle_text(p.id, cyc)
        first = _rel(p.id, cyc[0][1])
        self_dep = sum(1 for n in cyc[::2] if n[0] == "op") == 2        # the first operation, repeated at the end
        e = err(f"procedure {p.id}: dependency cycle: {chain}", "dependency_cycle",
                next_step=(f"an operation cannot depend on itself: {first} "
                           + ("runs in a state whose chain names it in after or checked_by" if self_dep else
                              "needs its own result through the chain above")
                           + "; evaluate each checking operation in a state that does not need it (for example the "
                             "transition's source state, named in `from`), or drop the after / checked_by entry that "
                             "closes the loop (phase6/SPEC.md 1.1)"))
        e.detail = {"cycle": [({"node": f"{n[0]}:{n[1]}"} if i % 2 == 0 else {"edge": n}) for i, n in enumerate(cyc)],
                    "procedure": p.id}
        raise e


def _chain(states, sid):
    """States from `sid` back to its root (sid first)."""
    out, cur = [], states.get(sid)
    while cur is not None:
        out.append(cur)
        cur = states.get(cur.from_state) if cur.from_state else None
    return out


def _removed_in_chain(states, sid, groups=None):
    """Aliases removed (and not added back later) on the way to state `sid`; with groups (phase8/SPEC.md 2.1), a
    removed or added group counts as its members."""
    if groups:
        return _groups.gone_aliases(groups, states, list(reversed(_chain(states, sid))))
    gone = set()
    for st in reversed(_chain(states, sid)):
        gone |= set(st.remove)
        gone -= set(st.add)
    return gone


def _is_gone(states, sid, a, groups=None):
    """Has the state chain of `sid` removed `a` (a group: any of its members)?"""
    gone = _removed_in_chain(states, sid, groups)
    return any(m in gone for m in _groups.expand(groups or {}, a))


# =============================================================================================
# the state scene view
# =============================================================================================

class StateScene(Assembly):
    """An Assembly restricted to the solids present in one state, plus envelope leaves (slot "env").
    Same interface as step_loader.Assembly (select, resolve, nodes, selector_for, leaves, load_check, files,
    source, sha256, root_label). "@env:NAME" selects an envelope; "*" selects every present solid and the
    envelopes; any other selector resolves among the present solids only."""

    @classmethod
    def of(cls, asm, leaves, envelope_leaves=(), state_id=None):
        sc = cls(source=asm.source, sha256=asm.sha256, root_label=asm.root_label,
                 leaves=list(leaves) + list(envelope_leaves), load_check=asm.load_check,
                 files=list(asm.files), non_solid=list(getattr(asm, "non_solid", [])))
        sc.base = asm
        sc.state_id = state_id
        sc.part_leaves = list(leaves)
        sc.envelope_leaves = {lf.path: lf for lf in envelope_leaves}
        sc._parts = Assembly(source=asm.source, sha256=asm.sha256, root_label=asm.root_label,
                             leaves=list(leaves), load_check=asm.load_check, files=list(asm.files))
        return sc

    def resolve(self, pattern, *, what="part", single=False):
        if pattern.startswith("@env:"):
            lf = self.envelope_leaves.get(pattern[5:])
            if lf is None:
                raise SetupError(f"{what} {pattern!r}: no envelope of that name is built in this operation",
                                 code="unknown_envelope")
            return [lf]
        if pattern == "*":
            try:
                out = self._parts.resolve(pattern, what=what, single=single)
            except SetupError:
                out = []
            return out + list(self.envelope_leaves.values())
        try:
            return self._parts.resolve(pattern, what=what, single=single)
        except SetupError as e:
            try:
                whole = self.base.resolve(pattern, what=what, single=single)
            except SetupError:
                raise e
            if whole and what == "exclude":
                return []               # excluding a part the state does not have changes nothing
            if whole:
                raise SetupError(f"{what} {pattern!r} is not present in state {self.state_id} "
                                 f"({len(whole)} solid(s) in the inputs, none present)", code="part_not_in_state",
                                 next_step="name parts present in the operation's state, or evaluate the operation "
                                           "in a state that has them")
            raise


# =============================================================================================
# compilation
# =============================================================================================

class _Compiled:
    def __init__(self, proc, op):
        self.proc, self.op, self.key = proc, op, op.key
        self.req = None
        self.scene = None
        self.matches = None
        self.prj_view = None
        self.datums = []            # resolved records used by the operation
        self.env_leaf = None
        self.env_record = None
        self.pre_reasons = []       # reasons the operation is not evaluated
        self.state = None           # membership (_Membership)
        self.origin = None          # tool_approach: tip at s = 0
        self.u = None               # direction of motion
        self.origin_move = None     # move with a non-zero origin_mm (phase6/SPEC.md 1.2): the part's translation at s = 0
        self.posed = {}             # solid key -> posed copy of a moving leaf (origin_move)


class _Membership:
    def __init__(self, sid):
        self.sid = sid
        self.leaves = []
        self.removed = []           # [{"alias", "solids", "how", ...}]
        self.added = []
        self.unresolved = []        # [(state id, alias, AliasMatch)]
        self.chain = []             # state ids root..sid
        self.posed = {}             # phase10/SPEC.md 6.1: id(CAD leaf) -> posed copy (every state of the chain)
        self.pose_records = []      # [{"state", "alias", "hinge", "angle_deg", "solids", "axis"}]
        self.pose_problems = []     # pose_unresolved reasons (P10-E1 10)


class _Run:
    """Everything one evaluation (or compilation) of the procedures shares: datum records, state membership."""

    def __init__(self, prj, asm, matches):
        self.prj, self.asm, self.matches = prj, asm, _groups.with_groups(prj, matches)
        self._datum = {}
        self._member = {}
        self.slot_of = {role: i for i, (role, _) in enumerate(prj.inputs, 1)}
        self.ops = [(p, o) for p in prj.procedures for o in p.operations]

    # ---- seats (phase 6) --------------------------------------------------------------------------
    def seat_record(self, seat_id, scene):
        """SPEC6 2.2: the seat's faces measured on this revision (once per seat and state)."""
        cache = self.__dict__.setdefault("_seat", {})
        key = (seat_id, getattr(scene, "state_id", None))
        if key not in cache:
            cache[key] = _seat.resolve_seat(self.prj.seats[seat_id], scene, self.matches)
        return cache[key]

    def hinge_record(self, hinge_id, scene):
        """phase10/SPEC.md 1.2: the hinge's faces measured on this revision (once per hinge and state)."""
        cache = self.__dict__.setdefault("_hinge", {})
        key = (hinge_id, getattr(scene, "state_id", None))
        if key not in cache:
            cache[key] = _swing.resolve_hinge(self.prj.hinges[hinge_id], scene, self.matches)
        return cache[key]

    def pose_axis(self, hinge_id):
        """P10-E1 10: the axis a pose turns about, measured on the CAD revision (once per hinge)."""
        cache = self.__dict__.setdefault("_pose_axis", {})
        if hinge_id not in cache:
            cache[hinge_id] = _swing.pose_axis(self.prj.hinges[hinge_id], self.asm, self.matches)
        return cache[hinge_id]

    def posed_leaf(self, lf, hinge_id, angle, axis):
        """One posed copy per (CAD leaf, hinge, angle): the same object in every state, so presence compares poses."""
        import dataclasses
        cache = self.__dict__.setdefault("_posed_leaf", {})
        key = (id(lf), hinge_id, float(angle))
        if key not in cache:
            cache[key] = dataclasses.replace(lf, shape=_swing.posed_shape(lf.shape, axis, angle))
        return cache[key]

    def guide_record(self, guide_id, scene):
        """phase9/SPEC.md 1.2: the guide's faces measured on this revision (once per guide and state)."""
        cache = self.__dict__.setdefault("_guide", {})
        key = (guide_id, getattr(scene, "state_id", None))
        if key not in cache:
            cache[key] = _slide.resolve_guide(self.prj.guides[guide_id], scene, self.matches)
        return cache[key]

    # ---- datums ---------------------------------------------------------------------------------
    def datum(self, name):
        if name not in self._datum:
            self._datum[name] = _datums.resolve_datum(self.prj.datums[name], self.asm, self.matches)
        return self._datum[name]

    # ---- states ---------------------------------------------------------------------------------
    def leaves_of(self, alias):
        m = self.matches.get(alias)
        if m is None or m.status != "matched":
            return None
        return list(m.leaves)

    def unusable(self, alias):
        m = self.matches.get(alias)
        if m is None:
            return None
        if m.status != "matched" or m.identity in UNUSABLE_IDENTITY or not m.usable:
            return m
        return None

    def membership(self, sid):
        if sid in self._member:
            return self._member[sid]
        st = self.prj.states[sid]
        mb = _Membership(sid)
        if st.from_state is None:
            mb.chain = [sid]
            if st.present == "*":
                ids = {id(lf) for lf in self.asm.leaves}
            else:
                ids = set()
                for a in st.present:
                    ids |= {id(lf) for lf in (self.leaves_of(a) or [])}
                    if self.unusable(a):
                        mb.unresolved.append((sid, a, self.matches[a]))
        else:
            parent = self.membership(st.from_state)
            mb.chain = parent.chain + [sid]
            mb.unresolved = list(parent.unresolved)
            mb.posed, mb.pose_records = dict(parent.posed), list(parent.pose_records)
            mb.pose_problems = list(parent.pose_problems)
            for a, pv in st.pose.items():       # phase10/SPEC.md 6.1: the alias stays present at a new pose
                lv = self.leaves_of(a)
                bad = self.unusable(a)
                if bad:
                    mb.unresolved.append((sid, a, bad))
                axis, why = self.pose_axis(pv["hinge"])
                prec = {"state": sid, "alias": a, "hinge": pv["hinge"], "angle_deg": pv["angle_deg"],
                        "solids": [solid_key(lf) for lf in lv or []], "axis": axis}
                if axis is None or lv is None:
                    prec["status"] = "unresolved"
                    mb.pose_problems.append({
                        "code": "pose_unresolved", "status": "INCONCLUSIVE", "alias": a, "state": sid,
                        "hinge": pv["hinge"],
                        "message": f"state {sid} poses {a} at {pv['angle_deg']:g} deg about hinge {pv['hinge']}, whose "
                                   "axis cannot be resolved on this revision: " + "; ".join(why or [f"alias {a} is "
                                                                                                  "unresolved"]),
                        "next_step": "fix the hinge's cylinder interface (near points, faces on the axis) or the "
                                     "declared axis point (P10-E1 10)"})
                else:
                    prec["status"] = "resolved"
                    for lf in lv:
                        mb.posed[id(lf)] = self.posed_leaf(lf, pv["hinge"], pv["angle_deg"], axis)
                mb.pose_records.append(prec)
            ids = {id(lf) for lf in parent.leaves}
            for change, lst, rec in (("removed", st.remove, mb.removed), ("added", st.add, mb.added)):
                for a in lst:
                    lv = self.leaves_of(a)
                    bad = self.unusable(a)
                    if bad:
                        mb.unresolved.append((sid, a, bad))
                    r = {"alias": a, "solids": [], "how": "checked" if a in st.checked_by else "assumed"}
                    if a in st.checked_by:
                        r["by"] = st.checked_by[a][0]           # phase 5: the (first) checking operation
                        r["chain"] = list(st.checked_by[a])     # phase6/SPEC.md 1.2: the whole chain
                    else:
                        r["reason"] = st.assumed[a]
                    if lv is None:
                        r["status"] = bad.status if bad else "missing"
                        r["message"] = (f"alias {a} is unresolved on this revision ({r['status']}): its solids "
                                        f"cannot be {change}")
                    else:
                        if change == "removed":
                            hit = [lf for lf in lv if id(lf) in ids]
                            ids -= {id(lf) for lf in lv}
                        else:
                            hit = [lf for lf in lv if id(lf) not in ids]
                            ids |= {id(lf) for lf in lv}
                        r["solids"] = [solid_key(lf) for lf in hit]
                        if len(hit) != len(lv):
                            r["message"] = (f"{len(lv) - len(hit)} of {len(lv)} solid(s) of {a} were already "
                                            + ("absent" if change == "removed" else "present"))
                        if bad:
                            r["status"] = f"{bad.status}, identity {bad.identity}"
                    rec.append(r)
        mb.leaves = [lf for lf in self.asm.leaves if id(lf) in ids]
        self._member[sid] = mb
        return mb

    def state_record(self, sid, pid):
        st = self.prj.states[sid]
        mb = self.membership(sid)

        def with_key(lst):
            out = []
            for r in lst:
                r = dict(r)
                if "by" in r:
                    r["operation_key"] = _ref_key(pid, r["by"])
                if "chain" in r:
                    r["chain_keys"] = [_ref_key(pid, x) for x in r["chain"]]
                    r["cleared"] = _cleared(st, r["alias"])
                out.append(r)
            return out
        rec = {"id": sid, "from": st.from_state, "present_solids": len(mb.leaves),
               "present": st.present if st.from_state is None else None,
               "removed": with_key(mb.removed), "added": with_key(mb.added), "after": list(st.after),
               "after_keys": [_ref_key(pid, a) for a in st.after], "chain": list(mb.chain),
               "actions": list(st.actions),
               "unresolved": [{"state": s, "alias": a, "status": m.status, "identity": m.identity}
                              for s, a, m in mb.unresolved]}
        if mb.pose_records:                 # phase10/SPEC.md 6.1: only when a pose exists in the chain
            rec["posed"] = [{k: v for k, v in r.items()} for r in mb.pose_records]
        return rec

    # ---- semantic helpers -----------------------------------------------------------------------
    def selectors(self, a):
        if _groups.is_group(self.prj, a):          # phase8/SPEC.md P8-E1 item 6
            return _groups.selector(self.prj, a)
        if a in self.prj.envelopes:
            e = self.prj.envelopes[a]
            return {"envelope": {"kind": e.kind, "diameter_mm": e.diameter_mm, "length_mm": e.length_mm}}
        pd = self.prj.parts[a]
        return {"input": pd.input, "select": list(pd.select), "many": pd.many}

    def semantic_state(self, sid, pid):
        out = []
        for st in reversed(_chain(self.prj.states, sid)):
            out.append({"present": (st.present if st.present in ("*", None) else
                                    [self.selectors(a) for a in st.present]),
                        "remove": [self.selectors(a) for a in st.remove],
                        "add": [self.selectors(a) for a in st.add],
                        "after": [_ref_key(pid, a) for a in st.after],
                        "checked_by": _semantic_checked_by(st, pid),
                        "assumed": len(st.assumed),
                        # phase 6 keys only when declared, so phase-5 semantic hashes do not change
                        **({"cleared": {a: st.cleared[a] for a in sorted(st.cleared)}} if st.cleared else {}),
                        **({"actions": len(st.actions)} if st.actions else {}),
                        # phase10/SPEC.md 6.1: only when declared
                        **({"pose": {a: {"hinge": _swing.semantic_hinge(self.prj, pv["hinge"]),
                                         "angle_deg": pv["angle_deg"]} for a, pv in sorted(st.pose.items())}}
                           if st.pose else {})})
        return out

    def semantic_datum(self, name):
        dk = _datums.declared_keys(self.prj.datums[name])
        if "part" in dk:
            dk["part"] = self.selectors(dk["part"])
        return dk

    # ---- one operation --------------------------------------------------------------------------
    def compile(self, proc, op):
        from .project import ReqDef
        c = _Compiled(proc, op)
        prj = self.prj
        mb = self.membership(op.state)
        c.state = mb
        v = op.values
        env_leaves = []
        if op.kind == "tool_approach":
            ax, tg = self.datum(op.axis), self.datum(op.target)
            c.datums = [dict(ax, role="axis"), dict(tg, role="target")]
            c.u = list(prj.datums[op.axis].direction)
            for rec in (ax, tg):
                if rec["status"] != "resolved":
                    c.pre_reasons.append(_datum_reason(rec, c.key))
            if not c.pre_reasons:
                A, u = ax["point_mm"], c.u
                if tg["kind"] == "plane":
                    n, P = tg["normal"], tg["point_mm"]
                    den = _dot(n, u)
                    if abs(den) < 1e-9:
                        c.pre_reasons.append({
                            "code": "datum_unresolved", "status": "INCONCLUSIVE", "datum": op.target, "rule": c.key,
                            "message": f"axis {op.axis} is parallel to target plane {op.target}: the tip never meets "
                                       "it, so no pose can be built",
                            "next_step": "check the datum definitions (axis direction, plane normal)"})
                    else:
                        t = _dot(n, _sub(P, A)) / den
                        c.origin = [A[i] + t * u[i] for i in range(3)]
                else:
                    c.origin = _datums.project_on_line(A, u, tg["point_mm"])
            env = prj.envelopes[op.tool]
            if c.origin is not None:
                c.env_leaf = _envelopes.build(env, c.origin, c.u)
                env_leaves = [c.env_leaf]
                c.env_record = c.env_leaf.envelope
            else:
                c.env_record = _envelopes.record(env, None, c.u)
                c.env_record["built"] = False
        elif op.kind in ("lift_off", "slide"):
            c.u = list(v["direction"])
        elif op.kind == "move":
            if op.axis:
                ax = self.datum(op.axis)
                c.datums = [dict(ax, role="axis")]
                c.u = list(prj.datums[op.axis].direction)
                if ax["status"] != "resolved":
                    c.pre_reasons.append(_datum_reason(ax, c.key))
            else:
                c.u = list(v["direction"])
        c.scene = StateScene.of(self.asm, [mb.posed.get(id(lf), lf) for lf in mb.leaves], env_leaves,
                                state_id=op.state)
        c.matches = self.matches_with_envelopes(op, c.env_leaf)
        if mb.posed:                        # phase10/SPEC.md 6.1: aliases naming posed solids name the posed copies
            c.matches = _posed_matches(c.matches, mb.posed)
        if mb.pose_problems:                # P10-E1 10: pose_unresolved, nothing in the state is evaluated
            c.pre_reasons += [dict(r, rule=c.key) for r in mb.pose_problems]
        c.prj_view = prj
        if op.kind == "move" and any(abs(x) > 0.0 for x in v.get("origin_mm") or ()):
            self.pose_mover(c, mb, env_leaves)      # phase6/SPEC.md 1.2: the part's pose at s is origin + s*u
        if op.kind == "lift_off":           # phase6/SPEC.md 2.2: seat faces measured on this revision
            c.seat_record = self.seat_record(op.seat, c.scene)
        if op.kind == "slide":              # phase9/SPEC.md 1.2: guide faces measured on this revision
            c.guide_record = self.guide_record(op.guide, c.scene)
        if op.kind == "swing":              # phase10/SPEC.md 1.2: hinge faces measured on this revision
            c.hinge_record = self.hinge_record(op.hinge, c.scene)

        # parts the operation names must be present in its state (solids; the parser checked aliases)
        present = {id(lf) for lf in mb.leaves}
        for role, al in op.aliases.items():
            if al == "*" or role == "exclude":
                continue
            for a in al:
                lv = self.leaves_of(a)
                if lv and any(id(lf) not in present for lf in lv):
                    miss = [solid_key(lf) for lf in lv if id(lf) not in present]
                    c.pre_reasons.append({
                        "code": "part_not_in_state", "status": "INCONCLUSIVE", "alias": a, "rule": c.key,
                        "message": f"{role} {a!r}: {len(miss)} of {len(lv)} solid(s) are not present in state "
                                   f"{op.state} ({', '.join(miss[:4])})",
                        "next_step": "name parts present in the operation's state"})

        if _groups.groups_of(prj):          # phase8/SPEC.md 2.1, 2.2 and P8-E1 item 4
            gr = _groups.op_pre_reasons(self, op, c.key, list(reversed(_chain(prj.states, op.state))))
            c.pre_reasons = gr + c.pre_reasons
            if not gr:
                _groups.check_shared_solids(self, c)

        # the phase-3 requirement
        if op.kind == "lift_off":           # phase6/SPEC.md 2.3
            sd = prj.seats[op.seat]
            aliases = {"moving": [sd.moving], "base": [sd.base], "obstacles": op.aliases["obstacles"]}
            if "exclude" in op.aliases:
                aliases["exclude"] = list(op.aliases["exclude"])
            values = {k: v[k] for k in ("band_mm", "min_clearance_mm", "to_mm", "near_seat_mm", "near_seat_floor_mm",
                                        "from_mm") if k in v}
            values["basis"] = v.get("basis")
            values["direction"] = list(c.u)
            if "requested_direction" in v:
                values["requested_direction"] = list(v["requested_direction"])
            raw = {"id": c.key, "kind": "lift_off", "seat": op.seat, "moving": sd.moving, "base": sd.base,
                   "direction": [round(x, 12) + 0.0 for x in c.u], "to_mm": v["to_mm"],
                   "near_seat_mm": v["near_seat_mm"], "near_seat_floor_mm": v["near_seat_floor_mm"],
                   "min_clearance_mm": v["min_clearance_mm"], "band_mm": v["band_mm"],
                   "obstacles": op.aliases["obstacles"]}
            if "exclude" in op.aliases:
                raw["exclude"] = op.aliases["exclude"]
            if "requested_direction" in v:
                raw["requested_direction"] = list(v["requested_direction"])
            kind = "lift_off"
        elif op.kind == "slide":            # phase9/SPEC.md 2
            g = prj.guides[op.guide]
            aliases = {"moving": [g.moving], "base": [g.base], "obstacles": op.aliases["obstacles"]}
            if "exclude" in op.aliases:
                aliases["exclude"] = list(op.aliases["exclude"])
            values = {k: v[k] for k in ("band_mm", "min_clearance_mm", "to_mm", "from_mm") if k in v}
            values["basis"] = v.get("basis")
            values["direction"] = list(c.u)
            raw = {"id": c.key, "kind": "slide", "guide": op.guide, "moving": g.moving, "base": g.base,
                   "direction": [round(x, 12) + 0.0 for x in c.u], "to_mm": v["to_mm"],
                   "min_clearance_mm": v["min_clearance_mm"], "band_mm": v["band_mm"],
                   "obstacles": op.aliases["obstacles"]}
            if "exclude" in op.aliases:
                raw["exclude"] = op.aliases["exclude"]
            kind = "slide"
        elif op.kind == "swing":            # phase10/SPEC.md 2
            h = prj.hinges[op.hinge]
            aliases = {"moving": [h.moving], "base": [h.base], "obstacles": op.aliases["obstacles"]}
            if "exclude" in op.aliases:
                aliases["exclude"] = list(op.aliases["exclude"])
            values = {k: v[k] for k in ("band_mm", "min_clearance_mm", "from_deg", "to_deg") if k in v}
            values["basis"] = v.get("basis")
            raw = {"id": c.key, "kind": "swing", "hinge": op.hinge, "moving": h.moving, "base": h.base,
                   "from_deg": v["from_deg"], "to_deg": v["to_deg"], "min_clearance_mm": v["min_clearance_mm"],
                   "band_mm": v["band_mm"], "obstacles": op.aliases["obstacles"]}
            if "exclude" in op.aliases:
                raw["exclude"] = op.aliases["exclude"]
            kind = "swing"
        elif op.kind in ("tool_approach", "move"):
            mover = op.tool if op.kind == "tool_approach" else op.aliases["moving"][0]
            aliases = {"moving": [mover], "obstacles": op.aliases["obstacles"]}
            for k in ("exclude", "stop"):
                if k in op.aliases:
                    aliases[k] = list(op.aliases[k])
            values = {"band_mm": v["band_mm"], "basis": v.get("basis"),
                      "direction": list(c.u) if c.u else None, "min_clearance_mm": v["min_clearance_mm"],
                      "start_mm": v["from_mm"], "travel_mm": v["to_mm"] - v["from_mm"]}
            raw = {"id": c.key, "kind": "insertion", "moving": mover,
                   "direction": [round(x, 12) + 0.0 for x in c.u] if c.u else None,
                   "start_mm": v["from_mm"], "travel_mm": round(v["to_mm"] - v["from_mm"], 12),
                   "min_clearance_mm": v["min_clearance_mm"], "band_mm": v["band_mm"],
                   "obstacles": op.aliases["obstacles"]}
            for k in ("exclude", "stop"):
                if k in op.aliases:
                    raw[k] = op.aliases[k] if k == "exclude" else op.aliases[k][0]
            kind = "insertion"
        else:
            aliases = {"parts": list(op.aliases["parts"]), "against": op.aliases["against"]}
            values = {"band_mm": v["band_mm"], "basis": v.get("basis"), "min_clearance_mm": v["min_clearance_mm"]}
            raw = {"id": c.key, "kind": "clearance", "parts": op.aliases["parts"], "against": op.aliases["against"],
                   "min_clearance_mm": v["min_clearance_mm"], "band_mm": v["band_mm"]}
            kind = "clearance"
        if op.basis:
            raw["basis"] = op.basis
        c.req = ReqDef(c.key, kind, raw, values, aliases, context=self.context(c))
        return c

    def context(self, c):
        op, pid = c.op, c.proc.id
        sem_op = {"kind": op.kind, "min_clearance_mm": op.values["min_clearance_mm"],
                  "band_mm": op.values["band_mm"],
                  "roles": {r: ("*" if al == "*" else [self.selectors(a) for a in al]) for r, al in op.aliases.items()}}
        for k in ("from_mm", "to_mm", "near_seat_mm", "near_seat_floor_mm", "origin_mm", "requested_direction"):
            if k in op.values:
                sem_op[k] = op.values[k]
        if op.kind == "lift_off":           # phase 6: the seat's declared keys are part of the definition
            sem_op["seat"] = _seat.semantic_seat(self.prj, op.seat)
        if op.kind == "move" and not op.axis:
            sem_op["direction"] = list(op.values["direction"])
        if op.kind == "slide":              # phase9/SPEC.md 1.2: the guide's declared keys are part of the definition
            sem_op["guide"] = _slide.semantic_guide(self.prj, op.guide)
            sem_op["direction"] = list(op.values["direction"])
        if op.kind == "swing":              # phase10/SPEC.md 1.2: the hinge's declared keys are part of the definition
            sem_op["hinge"] = _swing.semantic_hinge(self.prj, op.hinge)
            sem_op["from_deg"], sem_op["to_deg"] = op.values["from_deg"], op.values["to_deg"]
        sem_datums = {}
        if op.axis:
            sem_op["axis"] = "axis"
            sem_datums["axis"] = self.semantic_datum(op.axis)
        if op.target:
            sem_op["target"] = "target"
            sem_datums["target"] = self.semantic_datum(op.target)
        sem_env = {}
        if op.tool:
            e = self.prj.envelopes[op.tool]
            sem_env["tool"] = {"kind": e.kind, "diameter_mm": e.diameter_mm, "length_mm": e.length_mm}
        mb = c.state
        binding = {
            "datums": [{"id": r["id"], "role": r.get("role"), "status": r["status"], "point_mm": r["point_mm"],
                        **({"direction": r["direction"]} if "direction" in r else {}),
                        **({"normal": r["normal"]} if "normal" in r else {})} for r in c.datums],
            "state": {"id": op.state, "present": [solid_key(lf) for lf in mb.leaves],
                      "removed": {r["alias"]: r["solids"] for r in mb.removed},
                      "added": {r["alias"]: r["solids"] for r in mb.added}},
            "envelope": None if c.env_record is None else {"name": c.env_record["name"], "tip_mm": c.env_record["tip_mm"],
                                                           "direction": c.env_record["direction"]},
        }
        if c.op.kind == "lift_off":         # phase6/SPEC.md 2.2: measured seat faces (seat_moved when they change)
            binding["seat"] = _seat.binding_seat(getattr(c, "seat_record", None))
        if c.op.kind == "slide":            # phase9/SPEC.md 1.2: measured guide faces (guide_moved when they change)
            binding["guide"] = _slide.binding_guide(getattr(c, "guide_record", None))
        if c.op.kind == "swing":            # phase10/SPEC.md 1.2: measured hinge faces (hinge_moved when they change)
            binding["hinge"] = _swing.binding_hinge(getattr(c, "hinge_record", None))
        if mb.pose_records:                 # P10-E1 10: the pose axes (only when a pose exists)
            binding["state"]["posed"] = [_pose_binding(r) for r in mb.pose_records]
        extra = {"seat": getattr(c, "seat_record", None)} if op.kind == "lift_off" else {}
        if op.kind == "slide":
            extra = {"guide": getattr(c, "guide_record", None)}
        if op.kind == "swing":
            extra = {"hinge": getattr(c, "hinge_record", None)}
        return {"operation": op, "procedure": pid, "operation_key": c.key, **extra,
                "state": self.state_record(op.state, pid),
                "datums": [dict(r) for r in c.datums],
                "envelopes": [dict(c.env_record)] if c.env_record else [],
                "semantic": {"operation": sem_op, "state": self.semantic_state(op.state, pid),
                             "datums": sem_datums, "envelopes": sem_env},
                "binding": binding}

    def pose_mover(self, c, mb, env_leaves):
        """SPEC6 1.2 origin_mm: the moving part starts at translation `origin` (s = 0), so its pose at s is
        origin + s*u. The state scene gets posed copies of the moving leaves (same path and slot, so selectors and
        solid keys resolve as before) and the operation's matches name those copies; every other solid, and the
        state's membership, keep the CAD leaves."""
        import dataclasses
        from .engine import _translate
        origin = [float(x) for x in c.op.values["origin_mm"]]
        a = c.op.aliases["moving"][0]
        lv = self.leaves_of(a) or []
        posed = {id(lf): dataclasses.replace(lf, shape=_translate(lf.shape, origin, 1.0)) for lf in lv}
        c.origin_move = origin
        c.posed = {solid_key(p): p for p in posed.values()}
        c.scene = StateScene.of(self.asm, [posed.get(id(lf), mb.posed.get(id(lf), lf)) for lf in mb.leaves],
                                env_leaves, state_id=c.op.state)
        m = c.matches.get(a)
        if m is not None and posed:
            c.matches[a] = dataclasses.replace(m, leaves=[posed.get(id(lf), lf) for lf in m.leaves])

    def matches_with_envelopes(self, op, env_leaf):
        out = dict(self.matches)
        for name, e in self.prj.envelopes.items():
            built = env_leaf is not None and op.tool == name
            nodes = [{"slot": _envelopes.ENV_SLOT, "node_path": name, "selector": f"@env:{name}", "path": name,
                      "label": name, "solids": 1}] if built else []
            out[name] = AliasMatch(
                alias=name, input=_envelopes.ENV_SLOT, select=[f"@env:{name}"], many=False, status="matched",
                identity="modeled", nodes=nodes, leaves=[env_leaf] if built else [],
                fingerprint=None, message=(f"modeled envelope {name} (not in the STEP)"
                                           + (f": {e.basis}" if e.basis else "")
                                           + ("" if built else "; not built in this operation")))
        return out

    def check_checked_by(self, compiled):
        """SPEC 2.4: a checked_by operation is a move whose moving covers exactly the removed (added) alias's
        solids, evaluated in a state where they are present. A violation is a setup error."""
        by_key = {c.key: c for c in compiled}
        done = set()
        for c in compiled:
            for st in _chain(self.prj.states, c.op.state):
                for a, ref in _chain_refs(st):          # phase6/SPEC.md 1.2: every element of every chain
                    k = _ref_key(c.proc.id, ref)
                    if (st.id, a, k) in done:
                        continue
                    done.add((st.id, a, k))
                    oc = by_key.get(k)
                    if oc is None:
                        continue
                    mv = _moving_alias(self.prj, oc.op)
                    want, got = self.leaves_of(a), (self.leaves_of(mv) if mv else None)
                    if want is None or got is None:
                        continue        # unresolved on this revision: the operations are INCONCLUSIVE anyway
                    # phase8/SPEC.md P8-E1 item 1: a group transition's coverage is judged at evaluation (2.4)
                    group_tr = _groups.is_group(self.prj, a) or (mv is not None and _groups.is_group(self.prj, mv))
                    if not group_tr and {id(x) for x in want} != {id(x) for x in got}:
                        raise SetupError(
                            f"state {st.id}: {a!r} is checked_by {ref!r}, but that {oc.op.kind}'s moving part "
                            f"({mv!r}, {len(got)} solid(s)) does not cover exactly the "
                            f"solids of {a!r} ({len(want)} solid(s)); {a!r} is not accounted for (checked_by_invalid)",
                            code="transition_unaccounted",
                            next_step="check the alias the move operation moves, or account for the change with "
                                      "assumed = { ALIAS = \"reason\" }")
                    present = {id(lf) for lf in oc.state.leaves}
                    if any(id(x) not in present for x in want):
                        raise SetupError(
                            f"state {st.id}: {a!r} is checked_by {ref!r}, but its solids are not present in that "
                            f"operation's state {oc.op.state}; {a!r} is not accounted for (checked_by_invalid)",
                            code="transition_unaccounted",
                            next_step="the checking move must be evaluated in a state where the part is present")

    def compile_all(self):
        compiled = [self.compile(p, o) for p, o in self.ops]
        self.check_checked_by(compiled)
        return compiled


def _pose_binding(r):
    ax = r.get("axis") or {}
    return {"state": r["state"], "alias": r["alias"], "hinge": r["hinge"], "angle_deg": r["angle_deg"],
            "status": r.get("status"),
            "axis_point_mm": None if ax.get("point_mm") is None else [round(float(x), 6) + 0.0 for x in ax["point_mm"]],
            "axis_direction": None if ax.get("direction") is None else [round(float(x), 9) + 0.0 for x in ax["direction"]],
            "z_extent_mm": ax.get("z_extent_mm")}


def _posed_matches(matches, posed):
    """phase10/SPEC.md 6.1: every alias (or group) match whose leaves include a posed solid names the posed copy."""
    import dataclasses
    out = dict(matches)
    for a, m in matches.items():
        lv = getattr(m, "leaves", None) or []
        if any(id(lf) in posed for lf in lv):
            try:
                out[a] = dataclasses.replace(m, leaves=[posed.get(id(lf), lf) for lf in lv])
            except Exception:  # noqa: BLE001 - not a dataclass: copy and set
                m2 = copy.copy(m)
                m2.leaves = [posed.get(id(lf), lf) for lf in lv]
                out[a] = m2
    return out


def _datum_reason(rec, key):
    return {"code": "datum_unresolved", "status": "INCONCLUSIVE", "datum": rec["id"], "rule": key,
            "datum_status": rec["status"], "message": rec.get("message") or f"datum {rec['id']} is {rec['status']}",
            "next_step": ("check the datum's part, radius / normal and near_mm against the CAD; a measured datum must "
                          "resolve to exactly one feature on each revision"),
            **({"candidates": rec["candidates"]} if rec.get("candidates") else {})}


def _sub(a, b):
    return [a[i] - b[i] for i in range(3)]


def _dot(a, b):
    return sum(a[i] * b[i] for i in range(3))


# =============================================================================================
# public interface
# =============================================================================================

def compiled_operations(prj, asm, matches):
    """Every operation compiled into a requirement, without evaluating: [(ReqDef, scene, matches_with_envelopes)].
    An operation whose datum is unresolved is returned too (req.context["datums"] shows the status; its scene
    has no envelope)."""
    if not getattr(prj, "procedures", None):
        return []
    run = _Run(prj, asm, matches)
    return [(c.req, c.scene, c.matches) for c in run.compile_all()]


def op_tolerances(prj, res_tols, env_name, env_leaf):
    """The project's resolved tolerances as one operation sees them: a tolerance whose parts name the
    operation's envelope also moves the envelope leaf."""
    out = []
    for rt in res_tols or []:
        if env_leaf is not None and env_name in (rt.defn.parts or []):
            rt2 = copy.copy(rt)
            rt2.leaf_ids = set(rt.leaf_ids) | {id(env_leaf)}
            rt2.paths = list(rt.paths) + ([solid_key(env_leaf)] if solid_key(env_leaf) not in rt.paths else [])
            out.append(rt2)
        else:
            out.append(rt)
    return out


def run_procedures(prj, asm, matches, res_tols, *, progress=print, no_tolerance=False, budget=None):
    """Evaluate every operation of every procedure (all of them, whatever earlier results are) and build the
    procedure results (SPEC 2.5)."""
    from . import project
    run = _Run(prj, asm, matches)
    compiled = run.compile_all()
    outs = {}
    for c in compiled:
        progress(f"[{c.key}] {c.op.kind} in state {c.op.state}")
        tols = op_tolerances(prj, res_tols, c.op.tool, c.env_leaf)
        if c.posed:                     # origin_mm: a tolerance on the moving part names its posed copies too
            tols = _posed_tolerances(run, c, tols)
        if c.state.posed:               # phase10/SPEC.md 6.1: a tolerance on a posed solid names its posed copy too
            tols = _posed_state_tolerances(c, tols)
        datum_only = bool(c.pre_reasons) and all(r["code"] == "datum_unresolved" for r in c.pre_reasons) \
            and any(d["status"] != "resolved" for d in c.datums)
        if c.pre_reasons and not (datum_only and _gates_datums(project)):
            out = _unevaluated(project, c, tols)
        else:
            try:
                out = project.evaluate_requirement(c.prj_view, c.req, c.scene, c.matches, tols, progress,
                                                   no_tolerance, budget)
            except SetupError:
                raise                   # a definition problem: the project result says which, as for requirements
            except Exception as e:      # noqa: BLE001 - never a PASS: this operation becomes INCONCLUSIVE
                import traceback
                tb = traceback.format_exc(limit=-3).strip().splitlines()
                c.pre_reasons = [{"code": "evaluation_failure", "status": "INCONCLUSIVE", "rule": c.key,
                                  "message": f"evaluating operation {c.key} failed: {type(e).__name__}: {e}",
                                  "traceback": tb[-6:]}]
                out = _unevaluated(project, c, tols)
            if datum_only and (out.get("evaluated") or not any(
                    r.get("code") == "datum_unresolved" for r in out.get("reasons") or [])):
                out = _unevaluated(project, c, tols)      # the verdict layer did not stop it: never evaluate it
        out.setdefault("overall", worst(out.get("verdict"), (out.get("tolerance") or {}).get("verdict"))
                       or "INCONCLUSIVE")
        if c.origin_move is not None:
            _origin_post(c, out)
        if c.state.pose_records:        # phase10/SPEC.md 6.1, P10-E1 10
            _pose_post(c, out, tols)
        if _groups.groups_of(prj):          # phase8/SPEC.md 2.3, P8-E3 item 2
            _groups.post_process(run, c, out)
        _gate_state(run, c, out)
        outs[c.key] = out
    deps = _dependencies(run, compiled)
    order = {c.key: i for i, c in enumerate(compiled)}
    trans = _Transitions(run, compiled, outs)          # phase6/SPEC.md 1.2, after every operation is evaluated
    results = []
    for p in prj.procedures:
        results.append(_procedure_result(run, p, [c for c in compiled if c.proc is p], outs, deps, order, trans))
    return results


def _posed_tolerances(run, c, tols):
    orig = {id(lf) for lf in run.leaves_of(c.op.aliases["moving"][0]) or []}
    posed = {id(p) for p in c.posed.values()}
    out = []
    for rt in tols:
        if set(rt.leaf_ids) & orig:
            rt2 = copy.copy(rt)
            rt2.leaf_ids = set(rt.leaf_ids) | posed
            out.append(rt2)
        else:
            out.append(rt)
    return out


def _posed_state_tolerances(c, tols):
    posed = c.state.posed
    out = []
    for rt in tols:
        hit = [posed[i] for i in rt.leaf_ids if i in posed]
        if hit:
            rt2 = copy.copy(rt)
            rt2.leaf_ids = set(rt.leaf_ids) | {id(p) for p in hit}
            out.append(rt2)
        else:
            out.append(rt)
    return out


def _pose_post(c, out, tols):
    """phase10/SPEC.md 6.1, P10-E1 10: witnesses of an operation in a posed state carry the posed solids' rotations in
    pose.rotations (first, marked "pose": "state"), so `motioncheck replay` rebuilds the scene; a tolerance that applies
    to a posed solid gives tolerance_unsupported (never PASS silently)."""
    recs = [r for r in c.state.pose_records if r.get("status") == "resolved"]
    rots = [{"pose": "state", "state": r["state"], "hinge": r["hinge"], "solids": list(r["solids"]),
             "point_mm": list(r["axis"]["point_mm"]), "axis": list(r["axis"]["direction"]), "angle_deg": r["angle_deg"]}
            for r in recs]
    posed_keys = {k for r in recs for k in r["solids"]}
    for w in out.get("witnesses") or []:
        pose = w.get("pose")
        if not isinstance(pose, dict) or w.get("error"):
            continue
        named = set()
        for side in ("mover", "obstacle"):
            sd = w.get(side) or {}
            named |= set(sd.get("solids") or [])
            if sd.get("key"):
                named.add(sd["key"])
        mine = [dict(r, solids=[k for k in r["solids"] if k in named]) for r in rots]
        mine = [r for r in mine if r["solids"]]
        if mine:
            pose["rotations"] = mine + list(pose.get("rotations") or [])
    res = out.get("result") if isinstance(out.get("result"), dict) else {}
    ff = res.get("first_failure") if res.get("kind") == "swing" else None
    if isinstance(ff, dict) and isinstance(ff.get("pose"), dict) and rots:
        # phase10/SPEC.md 5: the rotation applied, plus any posed solids of the state
        ff["pose"]["rotations"] = [dict(r) for r in rots] + list(ff["pose"].get("rotations") or [])
    rec = out.get("record") if isinstance(out.get("record"), dict) else {}
    applicable = set((rec.get("tolerances") or {}).get("applicable") or [])
    posed_ids = set(c.state.posed)
    hit = sorted({rt.id for rt in tols if rt.id in applicable and (set(rt.leaf_ids) & posed_ids)})
    if not hit or out.get("tolerance_skipped"):
        return
    r = {"code": "tolerance_unsupported", "status": "INCONCLUSIVE", "rule": c.key, "tolerances": hit,
         "message": f"tolerance(s) {', '.join(hit)} apply to a solid posed in the state chain of {c.key} "
                    f"({', '.join(sorted(posed_keys))}): phase 10 does not analyse tolerances on a posed solid "
                    "(P10-E1 10); the nominal result stands",
         "next_step": "scope the tolerance away from this operation with applies_to, or treat the result as nominal"}
    out["tolerance"] = {"verdict": "INCONCLUSIVE", "applied": [], "items": [], "reasons": [r]}
    out["overall"] = worst(out.get("verdict"), "INCONCLUSIVE") or "INCONCLUSIVE"
    out["reasons"] = list(out.get("reasons") or []) + [r]
    if rec:
        gate = rec.setdefault("gate", {})
        gate["pass_allowed"] = False
        gate["blocking"] = list(gate.get("blocking") or []) + [r]


def _origin_post(c, out):
    """A move with a non-zero origin_mm ran on posed copies of the moving part (SPEC6 1.2). Witnesses and section
    poses are re-expressed against the CAD pose (the origin becomes the mover's solid offset, so `motioncheck replay`
    rebuilds the same pose from the input files); tolerances on such a move are out of scope (never PASS silently)."""
    origin = list(c.origin_move)
    for w in out.get("witnesses") or []:
        mk = (w.get("mover") or {}).get("key")
        pose = w.get("pose")
        if mk in c.posed and isinstance(pose, dict):
            offs = pose.setdefault("solid_offsets_mm", {})
            o = offs.get(mk) or [0.0, 0.0, 0.0]
            offs[mk] = [round(o[i] + origin[i], 9) + 0.0 for i in range(3)]
            pose["origin_mm"] = origin
    for sec in out.get("sections") or []:
        pd = sec.get("pose_detail") if isinstance(sec, dict) else None
        if isinstance(pd, dict) and isinstance(pd.get("mover_translation_mm"), list):
            pd["mover_translation_mm"] = [round(pd["mover_translation_mm"][i] + origin[i], 9) + 0.0 for i in range(3)]
            pd["origin_mm"] = origin
    rec = out.get("record") if isinstance(out.get("record"), dict) else {}
    applicable = list((rec.get("tolerances") or {}).get("applicable") or [])
    if out.get("tolerance") is None and not applicable:
        return
    if out.get("tolerance_skipped"):
        return
    ids = applicable or [a.get("id") for a in (out.get("tolerance") or {}).get("applied") or [] if isinstance(a, dict)]
    r = {"code": "tolerance_unsupported", "status": "INCONCLUSIVE", "rule": c.key, "tolerances": ids,
         "message": f"tolerance(s) {', '.join(str(i) for i in ids) or '(applicable)'} apply to {c.key}, a move with a "
                    f"non-zero origin_mm {origin}: phase 6 does not analyse tolerances on such a move (phase6/SPEC.md "
                    "1.2); the nominal result stands",
         "next_step": "scope the tolerance away from this operation with applies_to, or treat the result as nominal"}
    out["tolerance"] = {"verdict": "INCONCLUSIVE", "applied": [], "items": [], "reasons": [r]}
    out["overall"] = worst(out.get("verdict"), "INCONCLUSIVE") or "INCONCLUSIVE"
    out["reasons"] = list(out.get("reasons") or []) + [r]
    if rec:
        gate = rec.setdefault("gate", {})
        gate["pass_allowed"] = False
        gate["blocking"] = list(gate.get("blocking") or []) + [r]


# =============================================================================================
# evaluation helpers
# =============================================================================================

def _gates_datums(project):
    """Does project.evaluate_requirement stop an operation whose datum is unresolved before any geometry (the
    phase-5 verdict layer, SPEC 1.3)? Then it builds the not-evaluated output and its record itself."""
    flag = getattr(project, "GATES_UNRESOLVED_DATUMS", None)
    if flag is not None:
        return bool(flag)
    return hasattr(project, "binding_of")


def _unevaluated(project, c, tols):
    """Per-requirement output of an operation that cannot be evaluated (a datum unresolved: no pose can be
    built; or a named part not present in its state)."""
    hook = getattr(project, "unevaluated_requirement", None)
    if hook is not None:
        return hook(c.prj_view, c.req, c.scene, c.matches, tols, list(c.pre_reasons))
    req = c.req
    names = sorted({x for v in req.aliases.values() if v != "*" for x in v})
    definition = {"requirement": {k: req.raw[k] for k in sorted(req.raw)},
                  "parts": {a: {k: getattr(c.prj_view.parts[a], k) for k in ("input", "select", "many")}
                            for a in names},
                  "tolerances": []}
    blob = json.dumps(definition, sort_keys=True, separators=(",", ":"), default=str)
    dsha = hashlib.sha256(blob.encode()).hexdigest()
    reasons = list(c.pre_reasons)
    first = reasons[0]
    lines = [f"{req.id} ({req.kind}): INCONCLUSIVE (not evaluated)", f"{first['code']}: {first['message']}"]
    return {"id": req.id, "kind": req.kind, "definition": definition, "definition_sha256": dsha,
            "basis": req.values.get("basis"), "parts": dict(req.aliases), "verdict": "INCONCLUSIVE",
            "overall": "INCONCLUSIVE", "evaluated": False, "reasons": reasons, "margin": None, "items": [],
            "summary": {"headline": lines[0], "lines": lines}, "tolerance": None, "tolerance_skipped": False,
            "result": None, "sections": [], "witnesses": [], "seconds": 0.0,
            "record": {"schema": 1, "rule": req.id, "built_by": "procedure.py (operation not evaluated)",
                       "frame": {"units": "mm",
                                 "inputs": [{"role": r, "slot": i, "file": f} for i, (r, f) in
                                            enumerate(c.prj_view.inputs, 1)],
                                 "datums": req.context["datums"], "envelopes": req.context["envelopes"],
                                 "state": req.context["state"]},
                       "occurrences": [], "dependencies": [],
                       "tolerances": {"declared": [t.id for t in tols], "applicable": [], "applied": [],
                                      "not_applied": [], "out_of_scope": []},
                       "binding": None,
                       "proof": {"required": "nominal", "obtained": "none", "complete": False},
                       "gate": {"pass_allowed": False, "blocking": reasons, "verified_failure": None,
                                "unverified_failure": None},
                       "semantic_sha256": None, "binding_sha256": None,
                       "definition_sha256": dsha}}


def _dep_code(m):
    if m.status == "missing":
        return "dependency_missing"
    if m.status == "ambiguous":
        return "dependency_ambiguous"
    return {"match_changed": "dependency_match_changed", "count_changed": "dependency_count_changed",
            "partial": "dependency_partial"}.get(m.identity, "dependency_missing")


def _candidate_keys(run, alias, m):
    slot = run.slot_of.get(m.input)
    keys = set()
    for cd in m.candidates or []:
        p = cd.get("path") or cd.get("selector")
        if not p:
            continue
        for lf in run.asm.leaves:
            if (slot is None or lf.slot == slot) and p in lf.node_chain():
                keys.add(solid_key(lf))
    return keys


def _gate_state(run, c, out):
    """An unresolved alias of the operation's state chain is a required dependency (SPEC 1.1: an operation's
    roles include its state's present set). PASS is prevented; a FAIL stands only when its witness pair involves
    no candidate solid of the unresolved alias. Skipped when evaluate_requirement already reported the alias."""
    if not c.state.unresolved:
        return
    have = {(r.get("code"), r.get("alias") or r.get("part")) for r in out.get("reasons", [])}
    new = []
    for sid, a, m in c.state.unresolved:
        if getattr(m, "group", False):     # phase8/SPEC.md P8-E1 item 4: reported before evaluation, by its own code
            continue
        code = _dep_code(m)
        if (code, a) in have or any(x[1] == a and str(x[0]).startswith("dependency_") for x in have):
            continue
        cands = m.candidates or []
        new.append({"code": code, "status": "INCONCLUSIVE", "alias": a, "rule": c.key, "state": sid,
                    "message": f"state {sid} changes part {a!r}, which is {m.status} (identity {m.identity}) on this "
                               f"revision: the state's present set is not known",
                    "next_step": m.next_step or "fix the part selector or confirm a rebind (motioncheck project rebind)",
                    "candidate_rebind": ({"alias": a, "selector": cands[0].get("selector"),
                                          "solid": cands[0].get("path"), "reason": cands[0].get("reason")}
                                         if cands else None)})
        have.add((code, a))
    if not new:
        return
    cand_keys = set()
    for _, a, m in c.state.unresolved:
        if getattr(m, "group", False):
            continue
        cand_keys |= _candidate_keys(run, a, m)

    def degrade(verdict, items):
        if verdict == "PASS":
            return "INCONCLUSIVE", None
        if verdict == "FAIL":
            failing = [it for it in items or [] if it.get("status") == "FAIL"]
            if any(set(it.get("parts") or []) & cand_keys for it in failing):
                return "INCONCLUSIVE", {"items": [it.get("key") for it in failing],
                                        "why": "the witness pair involves a candidate solid of an unresolved alias "
                                               "of the state"}
        return verdict, None
    out["reasons"] = list(out.get("reasons", [])) + new
    out["verdict"], unv = degrade(out.get("verdict"), out.get("items"))
    tol = out.get("tolerance")
    if tol and tol.get("verdict"):
        tol["verdict"], unv_t = degrade(tol["verdict"], tol.get("items"))
        unv = unv or unv_t
    out["overall"] = worst(out["verdict"], (tol or {}).get("verdict")) or "INCONCLUSIVE"
    rec = out.get("record")
    if isinstance(rec, dict):
        gate = rec.setdefault("gate", {})
        gate["pass_allowed"] = False
        gate["blocking"] = list(gate.get("blocking") or []) + new
        if unv:
            gate["unverified_failure"] = unv
            gate["verified_failure"] = False
    if unv:
        out["unverified_failure"] = unv


def _dependencies(run, compiled):
    """key -> set of operation keys it depends on (SPEC 2.5): the after and checked_by operations of every
    transition in its state's chain, transitively; never itself."""
    states = run.prj.states
    direct = {}
    for c in compiled:
        ds = set()
        for st in _chain(states, c.op.state):
            ds |= {_ref_key(c.proc.id, r) for r in st.after}
            ds |= {_ref_key(c.proc.id, r) for _, r in _chain_refs(st)}
        direct[c.key] = ds
    full = {}
    for k in direct:
        seen, todo = set(), list(direct[k])
        while todo:
            x = todo.pop()
            if x in seen or x not in direct:
                continue
            seen.add(x)
            todo.extend(direct[x])
        seen.discard(k)
        full[k] = seen
    return full


def _rel(pid, key):
    p, o = key.split("/", 1)
    return o if p == pid else key


def _pair_and_pose(c, out):
    """The failing (or unresolved) pair, its pose and where, from a requirement output."""
    res = out.get("result") or {}
    items = out.get("items") or []
    v = c.op.values
    u = c.u
    org = c.origin_move or [0.0, 0.0, 0.0]
    pose = {"stroke_mm": None, "from_start_mm": None, "translation_mm": None, "frame": FRAME}
    if c.op.kind == "tool_approach":
        pose["tip_xyz_mm"] = None
    if c.origin_move is not None:
        pose["origin_mm"] = list(c.origin_move)

    def at(s):
        if s is None or u is None:
            return
        pose["stroke_mm"] = round(s, 6) + 0.0
        pose["from_start_mm"] = round(s - v["from_mm"], 6) + 0.0
        pose["translation_mm"] = [round(org[i] + u[i] * s, 6) + 0.0 for i in range(3)]
        if c.op.kind == "tool_approach" and c.origin is not None:
            pose["tip_xyz_mm"] = [round(c.origin[i] + u[i] * s, 6) + 0.0 for i in range(3)]

    def item_for(mpath, opath):
        for it in items:
            ps = it.get("parts") or []
            if len(ps) == 2 and ps[0].split(":", 1)[-1] == mpath and ps[1].split(":", 1)[-1] == opath:
                return it
        return None

    status = out.get("overall")
    if c.op.kind == "swing":                # phase10/SPEC.md 5: first_failure / first_unproved, an angle
        ff = res.get("first_failure") if out.get("verdict") == "FAIL" else None
        fu = res.get("first_unproved") if (not ff and out.get("verdict") == "INCONCLUSIVE") else None
        rec = ff or fu
        if isinstance(rec, dict):
            iv = rec.get("interval_deg") if isinstance(rec.get("interval_deg"), list) else None
            sgn = 1.0 if v["to_deg"] > v["from_deg"] else -1.0
            th = rec.get("angle_deg") if ff else ((iv[0] if sgn > 0 else iv[1]) if iv else None)
            ax = ((res.get("hinge") or {}).get("axis") or {})
            pose = {"angle_deg": th, "frame": _swing.FRAME,
                    "rotation": {"point_mm": ax.get("point_mm"), "axis": ax.get("direction"), "angle_deg": th}}
            pair = rec.get("pair") if isinstance(rec.get("pair"), list) else None
            it = next((x for x in items if (x.get("parts") or [])[:2] == pair), None) if pair and len(pair) == 2 \
                else None
            wit = rec.get("witness") if isinstance(rec.get("witness"), dict) else {}
            where = {"kind": rec.get("kind") or rec.get("code"), "at_deg": th, "interval_deg": iv,
                     "bracket_deg": rec.get("bracket_deg"), "faces": rec.get("faces"),
                     "distance_mm": rec.get("distance_mm"), "common_volume_mm3": rec.get("common_volume_mm3"),
                     "xyz_mm": wit.get("base_xyz_mm") or wit.get("obstacle_xyz_mm"),
                     "mover_xyz_mm": wit.get("moving_xyz_mm"),
                     "interval_note": "theta = right-hand rotation about the hinge axis from the CAD pose, degrees"}
            return {"pair": pair, "pose": pose, "where": {k: x for k, x in where.items() if x is not None},
                    "margin_mm": (it or {}).get("margin_mm"), "aspect": "nominal",
                    "label": "first failure" if ff else "first unproved interval"}
        return {"pair": None, "pose": {"angle_deg": None, "frame": _swing.FRAME}, "where": None, "margin_mm": None,
                "aspect": "nominal", "label": None}
    if c.op.kind in ("lift_off", "slide"):  # SPEC6 2.5 / phase9 5: first_failure / first_unproved, t along n / u
        src = res.get("variation") if isinstance(res.get("variation"), dict) else res   # phase7/SPEC.md 2.5 (P7-E1)
        ff = src.get("first_failure") if out.get("verdict") == "FAIL" else None
        fu = src.get("first_unproved") if (not ff and out.get("verdict") == "INCONCLUSIVE") else None
        rec = ff or fu
        if isinstance(rec, dict):
            iv = rec.get("interval_mm") if isinstance(rec.get("interval_mm"), list) else None
            t = rec.get("t_mm") if ff else (iv[0] if iv else None)
            at(t)
            pair = rec.get("pair") if isinstance(rec.get("pair"), list) else None
            it = None
            if pair and len(pair) == 2:
                it = next((x for x in items if (x.get("parts") or [])[:2] == pair), None)
            wit = rec.get("witness") if isinstance(rec.get("witness"), dict) else {}
            where = {"kind": rec.get("kind") or rec.get("code"), "at_t_mm": t, "interval_mm": iv,
                     "bracket_mm": rec.get("bracket_mm"), "faces": rec.get("faces"),
                     "distance_mm": rec.get("distance_mm"), "common_volume_mm3": rec.get("common_volume_mm3"),
                     "xyz_mm": wit.get("point_on_obstacle") or wit.get("base_xyz_mm") or wit.get("obstacle_xyz_mm"),
                     "mover_xyz_mm": wit.get("point_on_moving") or wit.get("moving_xyz_mm") or wit.get("mover_xyz_mm"),
                     "interval_note": ("t = translation along the seat normal from the CAD-seated pose"
                                       if c.op.kind == "lift_off" else
                                       "t = translation along the declared direction from the CAD pose")}
            return {"pair": pair, "pose": pose, "where": {k: x for k, x in where.items() if x is not None},
                    "margin_mm": (it or {}).get("margin_mm"), "aspect": "nominal",
                    "label": "first failure" if ff else "first unproved interval"}
    fv = res.get("first_violation") if out.get("verdict") == "FAIL" else None
    if fv:
        it = item_for(fv.get("moving"), fv.get("obstacle"))
        at(fv.get("travel_mm"))
        run = None
        for pr in res.get("pairs") or []:
            if pr.get("moving") == fv.get("moving") and pr.get("obstacle") == fv.get("obstacle"):
                run = min(pr.get("violations") or [{}], key=lambda x: x.get("s_from", float("inf")))
                break
        wit = (run or {}).get("witness") or {}
        lim = dict((it or {}).get("where") or {})
        if lim.get("at_stroke_mm") is not None:
            lim["at_s_mm"] = round(v["from_mm"] + lim["at_stroke_mm"], 6)
        where = {"xyz_mm": wit.get("point_on_obstacle"), "mover_xyz_mm": wit.get("point_on_moving"),
                 "plane": lim.get("plane"), "at_s_mm": wit.get("travel_mm"), "distance_mm": wit.get("distance_mm"),
                 "note": wit.get("note"), "kind": fv.get("kind"), "bracket_mm": fv.get("bracket_mm"),
                 "interval_mm": ([run["s_from"], run["s_to"]] if run and "s_from" in run else None),
                 "interval_note": "positions s (tip or part offset along the direction) where this pair violates the "
                                  "requirement, first stretch",
                 "limiting": lim or None}
        return {"pair": (it or {}).get("parts") or [fv.get("moving"), fv.get("obstacle")], "pose": pose,
                "where": where, "margin_mm": (it or {}).get("margin_mm"), "aspect": "nominal",
                "label": "first violation"}
    want = "FAIL" if status == "FAIL" else "INCONCLUSIVE"
    cand = [it for it in items if it.get("status") == want]
    if out.get("verdict") == want and cand:
        it = min(cand, key=lambda x: x["margin_mm"] if x.get("margin_mm") is not None else float("inf"))
        w = dict(it.get("where") or {})
        if c.op.kind != "clearance" and w.get("at_stroke_mm") is not None:
            at(v["from_mm"] + w["at_stroke_mm"])
            w["at_s_mm"] = round(v["from_mm"] + w["at_stroke_mm"], 6)
        elif c.op.kind == "clearance":
            pose["translation_mm"] = [0.0, 0.0, 0.0]
        return {"pair": it.get("parts"), "pose": pose, "where": w, "margin_mm": it.get("margin_mm"),
                "aspect": "nominal", "label": "limiting item"}
    tol = out.get("tolerance") or {}
    if tol.get("verdict") == want:
        we = tol.get("worst_evaluated") or {}
        titems = [it for it in tol.get("items") or [] if it.get("status") == want]
        key = we.get("item") or (titems[0]["key"] if titems else None)
        pair = key.split(" | ") if isinstance(key, str) and " | " in key else None
        if c.op.kind != "clearance" and we.get("at_stroke_mm") is not None:
            at(v["from_mm"] + we["at_stroke_mm"])
        elif c.op.kind == "clearance":
            pose["translation_mm"] = [0.0, 0.0, 0.0]
        pose["tolerance_scenario"] = we.get("scenario")
        pose["relative_offset_mm"] = we.get("relative_offset_mm")
        return {"pair": pair, "pose": pose, "where": we.get("where"), "margin_mm": we.get("margin_mm"),
                "aspect": "tolerance", "label": "worst tolerance scenario"}
    return {"pair": None, "pose": pose, "where": None, "margin_mm": None, "aspect": None, "label": None}


def _levels_path(res):
    """phase8/SPEC.md 1.5 / P8-E2 1: a lift-off result from a seat with >= 2 levels or a standoff level."""
    lv = ((res or {}).get("seat") or {}).get("levels") if isinstance((res or {}).get("seat"), dict) else None
    return bool(lv) and (len(lv) >= 2 or any((x or {}).get("gap_mm") for x in lv))


def _lift_off_claims(run, c, out):
    """SPEC6 2.5 claims of a passing lift_off, with the numbers of its result."""
    v = c.op.values
    res = out.get("result") or {}
    if isinstance(res.get("variation"), dict):          # phase7/SPEC.md 2.5: the claims of the variation proof
        return _variation.claims_of(res)
    seat = res.get("seat") if isinstance(res.get("seat"), dict) else {}
    if _levels_path(res) and res.get("claims"):        # phase8/SPEC.md P8-E6 2: the result's own claims (levels)
        claims = [x for x in res["claims"] if isinstance(x, str)]
        rv = res.get("reverse") if isinstance(res.get("reverse"), dict) else {}
        T = (res.get("path") or {}).get("to_mm", v["to_mm"])
        if rv.get("status") == "PASS" and not any("reverse" in x for x in claims):
            claims.append(f"the reverse motion: lowering from t = {T:g} mm onto the seat, contact only at t = 0 through "
                          "the declared faces")
        return claims
    path = res.get("path") if isinstance(res.get("path"), dict) else {}
    near = res.get("near_seat") if isinstance(res.get("near_seat"), dict) else {}
    n = path.get("direction") or c.u
    N = len(seat.get("pairs") or []) or len(run.prj.seats[c.op.seat].pairs)
    T = path.get("to_mm", v["to_mm"])
    zn = path.get("near_seat_mm", v["near_seat_mm"])
    g = near.get("floor_mm", v["near_seat_floor_mm"])
    fl = v["min_clearance_mm"]
    nv = "[" + ", ".join(f"{x:g}" for x in _r6v(n)) + "]"
    claims = [f"lift-off from the declared seat ({N} face pair{'' if N == 1 else 's'}) along +n = {nv} to {T:g} mm: "
              f"contact only through the declared faces at t = 0, no penetration for t in [0, {T:g}], near-seat gap "
              f"≥ {g:g} mm over [0, {zn:g}], ≥ {fl:g} mm to the base over [{zn:g}, {T:g}] and to every other present "
              f"solid over [0, {T:g}]"]
    rv = res.get("reverse") if isinstance(res.get("reverse"), dict) else {}
    if rv.get("status") == "PASS":
        claims.append(f"the reverse motion: lowering from t = {T:g} mm onto the seat, contact only at t = 0 through "
                      "the declared faces")
    return claims


def _claims(run, c, out, blocked):
    op, v = c.op, c.op.values
    T = v["min_clearance_mm"]
    claims = []
    if out.get("overall") == "PASS":
        if op.kind == "tool_approach":
            claims.append(f"geometric access for envelope {op.tool} from s={v['from_mm']:g} to s={v['to_mm']:g} "
                          f"along {op.axis}")
        elif op.kind == "move":
            claims.append(f"straight-line path clear by {T:g} mm")
        elif op.kind == "lift_off":
            claims.extend(_lift_off_claims(run, c, out))
        elif op.kind in ("slide", "swing"):     # phase9/SPEC.md 5, phase10/SPEC.md 5: the result's own claim
            claims.extend(x for x in ((out.get("result") or {}).get("claims") or []) if isinstance(x, str))
        else:
            claims.append(f"static clearance >= {T:g} mm in state {op.state}")
        if "stop" in op.aliases:
            claims.append(f"end-of-travel seat on {op.aliases['stop'][0]} at s={v['to_mm']:g}")
    nc = list(ALWAYS_NOT_CLAIMED)
    if op.kind == "tool_approach":
        e = run.prj.envelopes[op.tool]
        nc.append(f"any body beyond envelope {op.tool} (cylinder {e.diameter_mm:g} x {e.length_mm:g} mm): the rest of "
                  "the tool, the handle and the hand")
    if op.kind == "lift_off":           # phase6/SPEC.md 2.5
        nc += ["fit range of printed parts", "screw withdrawal"]
        nc += [x for x in _variation.not_claimed_of(out.get("result")) if x not in nc]      # phase7/SPEC.md 2.5
        if _levels_path(out.get("result")):                                               # phase8/SPEC.md P8-E6 2
            nc += [x for x in ((out.get("result") or {}).get("not_claimed") or []) if isinstance(x, str) and x not in nc]
    if op.kind == "slide":              # phase9/SPEC.md 5, P9-E1 15
        nc += [x for x in ((out.get("result") or {}).get("not_claimed") or _slide.NOT_CLAIMED)
               if isinstance(x, str) and x not in nc]
    if op.kind == "swing":              # phase10/SPEC.md 5
        nc += [x for x in ((out.get("result") or {}).get("not_claimed") or _swing.NOT_CLAIMED)
               if isinstance(x, str) and x not in nc]
    nc += [x for x in _groups.not_claimed(run.prj, op) if x not in nc]                       # phase8/SPEC.md 2.3
    for st in reversed(_chain(run.prj.states, op.state)):
        for a, why in st.assumed.items():
            verb = "removal" if a in st.remove else "pose" if a in st.pose else "addition"
            nc.append(f"{verb} of {a} in state {st.id} (assumed, not checked: {why})")
        for t in st.actions:            # phase6/SPEC.md 1.4
            nc.append(f"action in state {st.id} (assumed, not checked: {t})")
    return claims, nc


# =============================================================================================
# phase6/SPEC.md 1.2: transition evidence and credit
# =============================================================================================

TOL_POSE = 1e-6             # translations match within 1e-6 mm (SPEC6 1.2)
CREDITED = ("granted", "assumed")


def _vsub(a, b):
    return [a[i] - b[i] for i in range(3)]


def _vnorm(a):
    return math.sqrt(sum(x * x for x in a))


def _vunit(a):
    n = _vnorm(a)
    return None if n == 0 else [x / n for x in a]


def _fmt_v(a):
    return "[" + ", ".join(f"{x:g}" for x in _r6v(a)) + "]"


class _Transitions:
    """One record per removed or added alias of every state, per procedure (operation references resolve with the
    procedure's id), built after every operation is evaluated (SPEC6 1.2)."""

    def __init__(self, run, compiled, outs):
        self.run, self.outs = run, outs
        self.by_key = {c.key: c for c in compiled}
        self._rec = {}
        self._support = {}

    # ---- one transition ---------------------------------------------------------------------------
    def record(self, pid, sid, alias):
        k = (pid, sid, alias)
        if k not in self._rec:
            self._rec[k] = self._build(pid, self.run.prj.states[sid], alias)
        return self._rec[k]

    def of_state(self, pid, sid):
        st = self.run.prj.states[sid]
        return [self.record(pid, sid, a) for a in list(st.remove) + list(st.add) + list(st.pose)]

    def of_chain(self, pid, sid):
        """Every transition of the state chain of `sid`, root first."""
        out = []
        for st in reversed(_chain(self.run.prj.states, sid)):
            out += self.of_state(pid, st.id)
        return out

    def _variation_end(self, c):
        """phase7/SPEC.md 2.4, P7-E2 Q3: (far offset along n, record) of a lift-off segment whose seat has a variation
        table; None for any other segment. The conservative rule: (min(s_lo, min_j g_min_j) + T) n against the whole
        nominal base and the other solids; the nominal end T n when the variation model did not run."""
        op = c.op
        if op.kind != "lift_off":
            return None
        sd = (getattr(self.run.prj, "seats", None) or {}).get(op.seat)
        vd = getattr(sd, "variation", None)
        if vd is None:
            return None
        T = op.values["to_mm"]
        res = (self.outs.get(c.key) or {}).get("result")
        if _variation.evaluated(res):
            far, rec = _variation.escape_end(vd, T)
            rec["note"] = ("a lift-off with a height-variation model: its far endpoint for the escape test is "
                           f"(min(s_lo, min_j g_min_j) + T) n = {far:g} mm along n (phase7/SPEC.md P7-E2 Q3)")
            return far, rec
        return T, {"end": "nominal", "rule": "nominal", "offset_mm": T,
                   "note": "the height-variation model was not evaluated (see the operation's reasons): the nominal end "
                           "pose T n is used (phase7/SPEC.md P7-E1 Q5)"}

    def _segment_ends(self, c):
        op, v = c.op, c.op.values
        if op.kind == "lift_off":
            sd = (getattr(self.run.prj, "seats", None) or {}).get(op.seat)
            n = _vunit(list(sd.normal) if sd is not None else list(v["direction"]))
            ve = self._variation_end(c)
            if ve is not None:
                return [0.0, 0.0, 0.0], [ve[0] * x for x in n]
            return [0.0, 0.0, 0.0], [v["to_mm"] * x for x in n]
        if op.kind == "slide":              # phase9/SPEC.md 6: from the CAD pose to to_mm * u
            return [0.0, 0.0, 0.0], [v["to_mm"] * x for x in c.u]
        u = c.u
        o = [float(x) for x in (v.get("origin_mm") or (0.0, 0.0, 0.0))]
        return ([o[i] + v["from_mm"] * u[i] for i in range(3)], [o[i] + v["to_mm"] * u[i] for i in range(3)])

    def _checked_ids(self, c):
        """Solids a segment checks: its obstacles ("*": every present solid) minus exclude, plus its judged stop /
        seat base."""
        run, op = self.run, c.op
        ids = lambda al: {id(lf) for a in al for lf in (run.leaves_of(a) or [])}     # noqa: E731
        excl = ids(op.aliases.get("exclude") or [])
        obs = op.aliases.get("obstacles", "*")
        checked = ({id(lf) for lf in c.state.leaves} if obs == "*" else ids(obs)) - excl
        checked |= ids(op.aliases.get("stop") or [])
        if op.kind == "lift_off":
            sd = (getattr(run.prj, "seats", None) or {}).get(op.seat)
            if sd is not None:
                checked |= ids([sd.base])
        if op.kind == "slide":              # phase9/SPEC.md 6: the guide base counts as checked
            g = (getattr(run.prj, "guides", None) or {}).get(op.guide)
            if g is not None:
                checked |= ids([g.base])
        if op.kind == "swing":              # P10-E1 10 (R13): the hinge base counts as checked
            h = (getattr(run.prj, "hinges", None) or {}).get(op.hinge)
            if h is not None:
                checked |= ids([h.base])
        return checked

    def _extent(self, lf, d, lowest):
        """Conservative extent of a solid along d: max of x.d (or min, `lowest`), exact support extent and, for an
        axis-aligned d, the optimal bounding box too (the more conservative of the two). Raises on a kernel failure."""
        from .engine import _axis_aligned, support
        key = (id(lf), tuple(round(x, 12) for x in d), lowest)
        if key not in self._support:
            if lowest:
                ext, box_hi, _ = support(lf.shape, tuple(-x for x in d))
                val = -ext
                if _axis_aligned(d):
                    val = min(val, -box_hi)
            else:
                ext, box_hi, _ = support(lf.shape, tuple(d))
                val = ext
                if _axis_aligned(d):
                    val = max(val, box_hi)
            self._support[key] = val
        return self._support[key]

    def _build(self, pid, st, a):
        run = self.run
        if a in st.pose:                    # phase10/SPEC.md 6.2
            return self._build_pose(pid, st, a)
        change = "removed" if a in st.remove else "added"
        key = f"{st.id}/{a}"
        rec = {"key": key, "state": st.id, "from": st.from_state, "alias": a, "change": change}
        if a not in st.checked_by:
            why = st.assumed.get(a)
            rec.update({"how": "assumed", "reason": why, "chain": [], "chain_keys": [], "cleared": None,
                        "credit": "assumed", "codes": [], "checks": None,
                        "evidence": f"assumed, not checked: {why}",
                        "message": f"state {st.id}: {a} {change} by assumption, not checked ({why})"})
            return rec
        chain_keys = [_ref_key(pid, r) for r in st.checked_by[a]]
        cleared = _cleared(st, a)
        rec.update({"how": "checked", "chain": [_rel(pid, k) for k in chain_keys], "chain_keys": chain_keys,
                    "cleared": cleared})
        src = run.membership(st.from_state)
        moved = run.leaves_of(a)
        moved_ids = {id(lf) for lf in moved or []}
        # phase8/SPEC.md 2.4 / P8-E1 item 1: a transition of a group, or one whose chain moves a group
        group_tr = _groups.groups_of(run.prj) and _groups.is_group_transition(
            run, a, [self.by_key.get(k) for k in chain_keys])
        seg_moving = []
        codes, problems, segs, joints = [], [], [], []
        initial = {"ok": False, "chain_start_translation_mm": None, "uncovered": None}
        seg_bad = {"FAIL": [], "unresolved": []}
        presence_ok = True
        far = prev_key = None
        last_dir, last_T = None, None
        var_not_last = []
        for i, k in enumerate(chain_keys):
            c = self.by_key.get(k)
            out = self.outs.get(k) or {}
            if c is None:           # cannot happen after the parse-time checks; never credited
                seg_bad["unresolved"].append(k)
                segs.append({"operation": _rel(pid, k), "key": k, "kind": None, "state": None, "overall": None,
                             "evaluated": False, "note": "operation not compiled"})
                continue
            A, B = self._segment_ends(c)
            if i == 0 or far is None:
                if _vnorm(A) <= TOL_POSE:
                    start, end, rev = A, B, False
                elif _vnorm(B) <= TOL_POSE:
                    start, end, rev = B, A, True
                else:
                    start, end, rev = (A, B, False) if _vnorm(A) <= _vnorm(B) else (B, A, True)
                    seg_u = _vunit(_vsub(end, start))
                    # 0 on the first segment's line: an uncovered straight stretch; otherwise a missing link
                    off_line = _vnorm(_vsub(start, [_dot(start, seg_u) * x for x in seg_u])) if seg_u else 0.0
                    on_line = off_line <= TOL_POSE
                    initial["uncovered"] = {
                        "kind": "stretch" if on_line else "missing_link",
                        "from_translation_mm": [0.0, 0.0, 0.0], "to_translation_mm": _r6v(start),
                        "length_mm": round(_vnorm(start), 6), "direction": _r6v(_vunit(start), 12),
                        "note": ("the straight stretch from the installed pose to the chain's start, on the first "
                                 "segment's line, is not covered" if on_line else
                                 "the chain does not start at the installed pose and no segment links them")}
                    problems.append(f"the installed pose is not covered: {_fmt_v([0, 0, 0])} to {_fmt_v(start)} mm "
                                    f"({_vnorm(start):g} mm, " + ("uncovered stretch" if on_line else "missing link")
                                    + f" before {_rel(pid, k)})")
                initial["ok"] = initial["uncovered"] is None
                initial["chain_start_translation_mm"] = _r6v(start)
            else:
                dA, dB = _vnorm(_vsub(A, far)), _vnorm(_vsub(B, far))
                start, end, rev = (A, B, False) if dA <= dB else (B, A, True)
                gap = min(dA, dB)
                ok = gap <= TOL_POSE
                joints.append({"after": _rel(pid, prev_key), "before": _rel(pid, k), "ok": ok,
                               "end_translation_mm": _r6v(far), "start_translation_mm": _r6v(start),
                               "gap_mm": round(gap, 6) + 0.0})
                if not ok:
                    problems.append(f"gap of {gap:.6g} mm between {_rel(pid, prev_key)} (ends at {_fmt_v(far)}) and "
                                    f"{_rel(pid, k)} (starts at {_fmt_v(start)})")
            d = _vunit(_vsub(end, start))
            overall = out.get("overall") if out else None
            if overall == "FAIL":
                seg_bad["FAIL"].append(k)
                problems.append(f"segment {_rel(pid, k)} FAILs")
            elif overall != "PASS":
                seg_bad["unresolved"].append(k)
                problems.append(f"segment {_rel(pid, k)} is {overall or 'not evaluated'}")
            seg_ids = {id(lf) for lf in c.state.leaves}
            missing = [solid_key(lf) for lf in src.leaves if id(lf) not in seg_ids]
            if src.posed or c.state.posed:      # P10-E1 10 (G16): present only at the same pose
                missing += _pose_mismatch(src, c.state)
            mv = _moving_alias(run.prj, c.op)
            mover_ids = {id(lf) for lf in (run.leaves_of(mv) or [])} | moved_ids
            if group_tr:                    # a left-behind member must be checked like any other present solid
                mover_ids = {id(lf) for lf in (run.leaves_of(mv) or [])}
                seg_moving.append((k, run.leaves_of(mv)))
            checked = self._checked_ids(c)
            unchecked = [solid_key(lf) for lf in src.leaves
                         if id(lf) in seg_ids and id(lf) not in mover_ids and id(lf) not in checked]
            if missing:
                presence_ok = False
                if "transition_segment_state_mismatch" not in codes:
                    codes.append("transition_segment_state_mismatch")
                problems.append(f"segment {_rel(pid, k)} runs in state {c.op.state}, which lacks {len(missing)} solid(s) "
                                f"present in {st.from_state} ({', '.join(missing[:4])})")
            if unchecked:
                presence_ok = False
                if "transition_segment_obstacles_partial" not in codes:
                    codes.append("transition_segment_obstacles_partial")
                problems.append(f"segment {_rel(pid, k)} does not check {len(unchecked)} solid(s) present in "
                                f"{st.from_state} ({', '.join(unchecked[:4])})")
            segs.append({"operation": _rel(pid, k), "key": k, "kind": c.op.kind, "state": c.op.state,
                         "overall": overall, "evaluated": bool(out.get("evaluated")),
                         "from_translation_mm": _r6v(start), "to_translation_mm": _r6v(end),
                         "direction": _r6v(d, 12), "length_mm": round(_vnorm(_vsub(end, start)), 6),
                         "reversed": rev, "missing_solids": missing, "unchecked_solids": unchecked})
            if group_tr:
                segs[-1]["moving_solids"] = [solid_key(lf) for lf in (run.leaves_of(mv) or [])]
            ve = self._variation_end(c)
            if ve is not None:                  # phase7/SPEC.md 2.4: only the last segment of a chain
                segs[-1]["variation_end"] = ve[1]
                if i != len(chain_keys) - 1:
                    var_not_last.append(k)
                    problems.append(f"segment {_rel(pid, k)} is a lift-off with a height-variation model: a variation "
                                    "lift-off must be the last segment of its chain (its end pose depends on the "
                                    "configuration; phase7/SPEC.md 2.4, P7-E2 Q4)")
            far, prev_key, last_dir, last_T = end, k, d, c.op.values.get("min_clearance_mm", 0.0)
        continuity = {"ok": all(j["ok"] for j in joints) and not var_not_last, "joints": joints}
        if var_not_last:
            continuity["variation_not_last"] = [_rel(pid, k) for k in var_not_last]
        group_codes, left_behind = [], []
        if group_tr:
            rec["members"] = _groups.member_solids(run, a) if moved is not None else \
                [{"alias": m, "solid": None} for m in _groups.expand(run.prj, a)]
            cov = _groups.coverage(run, a, seg_moving)
            if cov is not None:
                group_codes, left_behind, extra = cov
                if left_behind:
                    problems.append("the chain leaves " + ", ".join(f"{x['alias']} ({x['solid']})" for x in left_behind)
                                    + f" behind: it does not move every solid {a} {change}")
                if extra:
                    problems.append(f"the chain moves solid(s) {', '.join(extra[:4])} that this transition does not "
                                    f"{'remove' if change == 'removed' else 'add'}")
            rec["left_behind"] = left_behind
            # P8-E1 item 5: the escape test moves what the last segment moves; everything else present stays
            last = seg_moving[-1][1] if seg_moving else None
            if last is not None and moved is not None:
                moved, moved_ids = list(last), {id(lf) for lf in last}
        dest = self._destination(st, a, cleared, far, last_dir, last_T, moved, src, moved_ids)
        if not dest["ok"]:
            problems.append(dest["detail"])
        all_codes = []
        if not initial["ok"]:
            all_codes.append("transition_initial_pose_uncovered")
        if not continuity["ok"]:
            all_codes.append("transition_gap")
        if seg_bad["FAIL"]:
            all_codes.append("transition_segment_failed")
        if seg_bad["unresolved"]:
            all_codes.append("transition_segment_unresolved")
        all_codes += group_codes
        all_codes += codes
        if not dest["ok"]:
            all_codes.append("transition_destination_unreached")
        if seg_bad["FAIL"]:
            credit = "failed"
        elif seg_bad["unresolved"]:
            credit = "unresolved"
        elif not (initial["ok"] and continuity["ok"] and presence_ok and dest["ok"]) or group_codes:
            credit = "incomplete"
        else:
            credit = "granted"
        if credit == "granted":
            evidence = (f"installed pose to escape at {_vnorm(far):g} mm" if cleared["condition"] == "escape" else
                        f"installed pose to the declared cleared pose {_fmt_v(far)} mm (motion beyond it is not "
                        "checked)")
        else:
            evidence = "; ".join(problems) or "no evidence"
        chain_txt = " then ".join(rec["chain"])
        rec.update({"credit": credit, "codes": all_codes,
                    "checks": {"initial_pose": initial, "continuity": continuity, "segments": segs,
                               "destination": dest},
                    "evidence": evidence,
                    "message": f"state {st.id}: {a} {change}, checked by {chain_txt}: {credit} ({evidence})"})
        return rec

    def _build_pose(self, pid, st, a):
        """phase10/SPEC.md 6.2 with P10-E1 10: credit for a pose, from a chain of swings of the pose's hinge listed from
        the installed pose (angle 0) outward; angles match within 1e-9 deg."""
        run = self.run
        pv = st.pose[a]
        key = f"{st.id}/{a}"
        rec = {"key": key, "state": st.id, "from": st.from_state, "alias": a, "change": "posed",
               "pose": {"hinge": pv["hinge"], "angle_deg": pv["angle_deg"]}}
        if a not in st.checked_by:
            why = st.assumed.get(a)
            rec.update({"how": "assumed", "reason": why, "chain": [], "chain_keys": [], "cleared": None,
                        "credit": "assumed", "codes": [], "checks": None, "evidence": f"assumed, not checked: {why}",
                        "message": f"state {st.id}: {a} posed at {pv['angle_deg']:g} deg by assumption, not checked "
                                   f"({why})"})
            return rec
        chain_keys = [_ref_key(pid, r) for r in st.checked_by[a]]
        rec.update({"how": "checked", "chain": [_rel(pid, k) for k in chain_keys], "chain_keys": chain_keys,
                    "cleared": None})
        src = run.membership(st.from_state)
        moved_ids = {id(lf) for lf in run.leaves_of(a) or []}
        codes, problems, segs, joints = [], [], [], []
        initial = {"ok": False, "chain_start_deg": None, "uncovered": None}
        seg_bad = {"FAIL": [], "unresolved": []}
        presence_ok = True
        far, prev_key = None, None
        TOL = 1e-9
        for i, k in enumerate(chain_keys):
            c = self.by_key.get(k)
            out = self.outs.get(k) or {}
            if c is None or c.op.kind != "swing":
                seg_bad["unresolved"].append(k)
                segs.append({"operation": _rel(pid, k), "key": k, "kind": None if c is None else c.op.kind,
                             "note": "not a swing of the pose's hinge"})
                continue
            A, B = float(c.op.values["from_deg"]), float(c.op.values["to_deg"])
            if i == 0 or far is None:
                if abs(A) <= TOL:
                    start, end, rev = A, B, False
                elif abs(B) <= TOL:
                    start, end, rev = B, A, True
                else:
                    start, end, rev = (A, B, False) if abs(A) <= abs(B) else (B, A, True)
                    initial["uncovered"] = {"kind": "stretch", "from_deg": 0.0, "to_deg": start,
                                            "note": "the chain does not start at the installed pose (angle 0)"}
                    problems.append(f"the installed pose is not covered: the chain starts at {start:g} deg, not 0")
                initial["ok"] = initial["uncovered"] is None
                initial["chain_start_deg"] = start
            else:
                dA, dB = abs(A - far), abs(B - far)
                start, end, rev = (A, B, False) if dA <= dB else (B, A, True)
                gap = min(dA, dB)
                ok = gap <= TOL
                joints.append({"after": _rel(pid, prev_key), "before": _rel(pid, k), "ok": ok, "end_deg": far,
                               "start_deg": start, "gap_deg": gap})
                if not ok:
                    problems.append(f"gap of {gap:.6g} deg between {_rel(pid, prev_key)} (ends at {far:g}) and "
                                    f"{_rel(pid, k)} (starts at {start:g})")
            overall = out.get("overall") if out else None
            if overall == "FAIL":
                seg_bad["FAIL"].append(k)
                problems.append(f"segment {_rel(pid, k)} FAILs")
            elif overall != "PASS":
                seg_bad["unresolved"].append(k)
                problems.append(f"segment {_rel(pid, k)} is {overall or 'not evaluated'}")
            seg_ids = {id(lf) for lf in c.state.leaves}
            missing = [solid_key(lf) for lf in src.leaves if id(lf) not in seg_ids]
            if src.posed or c.state.posed:
                missing += _pose_mismatch(src, c.state)
            mv = _moving_alias(run.prj, c.op)
            mover_ids = {id(lf) for lf in (run.leaves_of(mv) or [])} | moved_ids
            checked = self._checked_ids(c)
            unchecked = [solid_key(lf) for lf in src.leaves
                         if id(lf) in seg_ids and id(lf) not in mover_ids and id(lf) not in checked]
            if missing:
                presence_ok = False
                if "transition_segment_state_mismatch" not in codes:
                    codes.append("transition_segment_state_mismatch")
                problems.append(f"segment {_rel(pid, k)} runs in state {c.op.state}, which lacks {len(missing)} solid(s) "
                                f"present in {st.from_state} ({', '.join(missing[:4])})")
            if unchecked:
                presence_ok = False
                if "transition_segment_obstacles_partial" not in codes:
                    codes.append("transition_segment_obstacles_partial")
                problems.append(f"segment {_rel(pid, k)} does not check {len(unchecked)} solid(s) present in "
                                f"{st.from_state} ({', '.join(unchecked[:4])})")
            segs.append({"operation": _rel(pid, k), "key": k, "kind": c.op.kind, "state": c.op.state,
                         "overall": overall, "evaluated": bool(out.get("evaluated")), "from_deg": start, "to_deg": end,
                         "reversed": rev, "missing_solids": missing, "unchecked_solids": unchecked})
            far, prev_key = end, k
        continuity = {"ok": all(j["ok"] for j in joints), "joints": joints}
        dest = {"ok": far is not None and abs(far - pv["angle_deg"]) <= TOL, "condition": "pose",
                "end_deg": far, "declared_angle_deg": pv["angle_deg"]}
        dest["detail"] = ("the chain reaches the posed angle" if dest["ok"] else
                          "no segment: the chain reaches no pose" if far is None else
                          f"the chain ends at {far:g} deg, not at the posed angle {pv['angle_deg']:g} deg")
        if not dest["ok"]:
            problems.append(dest["detail"])
        all_codes = []
        if not initial["ok"]:
            all_codes.append("transition_initial_pose_uncovered")
        if not continuity["ok"]:
            all_codes.append("transition_gap")
        if seg_bad["FAIL"]:
            all_codes.append("transition_segment_failed")
        if seg_bad["unresolved"]:
            all_codes.append("transition_segment_unresolved")
        all_codes += codes
        if not dest["ok"]:
            all_codes.append("transition_destination_unreached")
        if seg_bad["FAIL"]:
            credit = "failed"
        elif seg_bad["unresolved"]:
            credit = "unresolved"
        elif not (initial["ok"] and continuity["ok"] and presence_ok and dest["ok"]):
            credit = "incomplete"
        else:
            credit = "granted"
        evidence = (f"installed pose (0 deg) to the posed angle {pv['angle_deg']:g} deg about hinge {pv['hinge']}"
                    if credit == "granted" else "; ".join(problems) or "no evidence")
        rec.update({"credit": credit, "codes": all_codes,
                    "checks": {"initial_pose": initial, "continuity": continuity, "segments": segs, "destination": dest},
                    "evidence": evidence,
                    "message": f"state {st.id}: {a} posed at {pv['angle_deg']:g} deg, checked by "
                               f"{' then '.join(rec['chain'])}: {credit} ({evidence})"})
        return rec

    def _destination(self, st, a, cleared, far, d, T, moved, src, moved_ids):
        """SPEC6 1.2 check 5: the chain's far endpoint achieves the cleared condition."""
        dest = {"ok": False, "condition": cleared["condition"], "end_translation_mm": _r6v(far), "margin_mm": None,
                "detail": None}
        if far is None:
            dest["detail"] = "no segment: the chain reaches no pose"
            return dest
        if cleared["condition"] == "pose":
            want = cleared["translation_mm"]
            dist = _vnorm(_vsub(far, want))
            dest["declared_translation_mm"] = list(want)
            dest["distance_mm"] = round(dist, 6) + 0.0
            dest["ok"] = dist <= TOL_POSE
            dest["detail"] = ("declared cleared pose reached; motion beyond it is not checked" if dest["ok"] else
                              f"the chain ends at {_fmt_v(far)} mm, {dist:.6g} mm from the declared cleared pose "
                              f"{_fmt_v(want)} mm")
            return dest
        dest["direction"] = _r6v(d, 12)
        dest["min_clearance_mm"] = T
        if moved is None:
            dest["detail"] = f"escape not established: alias {a} is unresolved on this revision"
            return dest
        others = [src.posed.get(id(lf), lf) for lf in src.leaves if id(lf) not in moved_ids]   # P10-E1 10: posed shapes
        try:
            lo = min(self._extent(lf, d, True) for lf in moved) + _dot(far, d)
            hi = max((self._extent(lf, d, False) for lf in others), default=None)
        except Exception as e:     # noqa: BLE001 - a failed kernel query is never credit
            dest["detail"] = (f"escape not established: kernel_failure in the support-extent query "
                              f"({type(e).__name__}: {getattr(e, 'message', e)})")
            dest["kernel_failure"] = True
            return dest
        dest["moved_min_mm"] = round(lo, 6) + 0.0
        if hi is None:
            dest["ok"] = True
            dest["detail"] = "escape: no other solid is present in the source state"
            return dest
        margin = lo - hi - T
        dest["others_max_mm"] = round(hi, 6) + 0.0
        dest["margin_mm"] = round(margin, 6) + 0.0
        dest["ok"] = margin >= 0.0
        dest["detail"] = (f"escape along {_fmt_v(d)} at {_fmt_v(far)} mm: the moved solids lie {lo - hi:.4f} mm beyond "
                          f"every other solid present in {st.from_state} (floor {T:g} mm, margin {margin:+.4f} mm)"
                          if dest["ok"] else
                          f"escape not reached at {_fmt_v(far)} mm along {_fmt_v(d)}: "
                          + (f"the moved solids still overlap the extent of the other solids present in {st.from_state} "
                             f"by {hi - lo:.4f} mm along d" if lo < hi else
                             f"the moved solids lie only {lo - hi:.4f} mm beyond the other solids present in "
                             f"{st.from_state} along d")
                          + f", floor {T:g} mm (margin {margin:+.4f} mm)")
        return dest


def _pose_mismatch(src, seg):
    """Solids present in both states but at different poses (P10-E1 10 G16), named with their poses."""
    out = []
    seg_ids = {id(lf) for lf in seg.leaves}
    for lf in src.leaves:
        if id(lf) not in seg_ids:
            continue
        a, b = src.posed.get(id(lf)), seg.posed.get(id(lf))
        if a is not b:
            def pose_of(mb):
                for r in mb.pose_records:
                    if solid_key(lf) in r.get("solids") or []:
                        return f"{r['hinge']} {r['angle_deg']:g} deg"
                return "the CAD pose"
            out.append(f"{solid_key(lf)} (at {pose_of(src)} in the source state, {pose_of(seg)} in the segment's)")
    return out


def _prereq_item(t):
    return {"kind": "transition", "key": t["key"], "state": t["state"], "alias": t["alias"], "change": t["change"],
            "how": t["how"], "credit": t["credit"], "chain": list(t["chain"]), "codes": list(t["codes"])}


def _procedure_result(run, p, comp, outs, deps, order, trans):
    pid = p.id
    all_keys = sorted(outs, key=order.get)
    by_key = trans.by_key
    states = run.prj.states
    # P5-E1: an operation named in the after / checked_by of a state in the chain of a required operation is
    # effectively required (transitively: deps is the transitive closure; checked_by chains included, SPEC6 1.3)
    eff = {c.key for c in comp if c.op.required}
    for k in list(eff):
        eff |= deps.get(k, set())

    def required_by(key):
        return [_rel(pid, r) for r in all_keys if r in eff and r != key and key in deps.get(r, set())]

    def chain_transitions(key):
        """Transitions in the state chain of an operation (its own procedure resolves the references)."""
        c = by_key[key]
        return trans.of_chain(c.proc.id, c.op.state)

    def upstream_transitions(key):
        """SPEC6 1.3: the transitions of the operation's state chain, then those of every operation it depends on
        (in file order), unique by key."""
        seen, out = set(), []
        for k in [key] + sorted(deps.get(key, set()), key=lambda x: order.get(x, 1 << 30)):
            if k not in by_key:
                continue
            for t in chain_transitions(k):
                if t["key"] not in seen:
                    seen.add(t["key"])
                    out.append(t)
        return out

    ops = []
    for c in comp:
        out = outs[c.key]
        dep = sorted(deps[c.key], key=lambda k: order.get(k, 1 << 30))
        blocked = [k for k in dep if (outs.get(k) or {}).get("overall") != "PASS"]
        claims, nc = _claims(run, c, out, blocked)
        op, v = c.op, c.op.values
        # prerequisites (SPEC6 1.3), in chain order: per state, its transitions, its after operations, its actions
        prereq, assumed_pre = [], []
        for st in reversed(_chain(states, op.state)):
            for t in trans.of_state(c.proc.id, st.id):
                prereq.append(_prereq_item(t))
                if t["credit"] == "assumed":
                    assumed_pre.append({"kind": "transition", "key": t["key"], "state": t["state"], "alias": t["alias"],
                                        "change": t["change"], "reason": t.get("reason"),
                                        "text": f"state {t['state']}: {t['alias']} {t['change']} by assumption "
                                                f"({t.get('reason')})"})
            for r in st.after:
                k = _ref_key(c.proc.id, r)
                prereq.append({"kind": "after", "state": st.id, "operation": _rel(pid, k), "key": k,
                               "overall": (outs.get(k) or {}).get("overall")})
            for a in st.actions:
                prereq.append({"kind": "action", "state": st.id, "text": a, "status": "assumed"})
                assumed_pre.append({"kind": "action", "state": st.id, "text": a})
        up = upstream_transitions(c.key)
        no_credit = [t["key"] for t in up if t["credit"] not in CREDITED]
        if any((outs.get(k) or {}).get("overall") == "FAIL" for k in dep):
            pstatus = "blocked"
        elif no_credit or blocked:
            pstatus = "unresolved"
        else:
            pstatus = "met"
        if op.kind == "tool_approach":
            mover = {**(c.env_record or {}), "kind": "envelope", "shape": (c.env_record or {}).get("kind")}
        elif op.kind in ("move", "lift_off", "slide", "swing"):
            a = _moving_alias(run.prj, op)
            mover = {"kind": "part", "alias": a, "solids": [solid_key(x) for x in (run.leaves_of(a) or [])]}
            if op.kind == "swing":
                mover.update({"hinge": op.hinge, "base": run.prj.hinges[op.hinge].base})
            if op.kind == "lift_off":
                sd = run.prj.seats[op.seat]
                mover.update({"seat": op.seat, "base": sd.base})
            if op.kind == "slide":
                mover.update({"guide": op.guide, "base": run.prj.guides[op.guide].base})
        else:
            mover = {"kind": "static", "aliases": list(op.aliases["parts"]),
                     "solids": [solid_key(x) for a in op.aliases["parts"] for x in (run.leaves_of(a) or [])]}
        frame = {"axis": op.axis, "target": op.target, "origin_mm": _r6v(c.origin), "direction": _r6v(c.u, 12),
                 "frame": FRAME,
                 "origin_note": ("tip position at s = 0: where the axis meets the target" if op.kind == "tool_approach"
                                 else "s = 0 is the CAD pose" if op.kind == "move"
                                 else "t = 0 is the CAD-seated pose; t is the translation along the seat normal"
                                 if op.kind == "lift_off" else
                                 "t = 0 is the CAD pose; t is the translation along the declared direction"
                                 if op.kind == "slide" else
                                 "theta = 0 is the CAD pose; theta is the right-hand rotation about the hinge axis"
                                 if op.kind == "swing" else "CAD pose (static)")}
        if op.kind == "move" and "origin_mm" in v:          # phase6/SPEC.md 1.2: declared only
            frame["origin_mm"] = _r6v(v["origin_mm"])
            frame["origin_note"] = "translation of the part at s = 0 (declared origin_mm); its pose at s is origin + s*u"
        if op.kind == "swing":              # phase10/SPEC.md 5
            hr = getattr(c, "hinge_record", None) or {}
            path = {"from_deg": v["from_deg"], "to_deg": v["to_deg"],
                    "axis_point_mm": (hr.get("axis") or {}).get("point_mm"),
                    "axis_direction": (hr.get("axis") or {}).get("direction")}
        else:
            path = None if op.kind == "clearance" else {"from_mm": v["from_mm"], "to_mm": v["to_mm"],
                                                         "direction": _r6v(c.u, 12)}
        if path is not None and op.kind == "move" and "origin_mm" in v:
            path["origin_mm"] = _r6v(v["origin_mm"])
        if path is not None and op.kind == "lift_off":
            path["near_seat_mm"] = v["near_seat_mm"]
        cond = {"min_clearance_mm": v["min_clearance_mm"], "band_mm": v["band_mm"],
                "stop": (op.aliases.get("stop") or [None])[0]}
        if op.kind == "lift_off":
            cond.update({"seat": op.seat, "near_seat_mm": v["near_seat_mm"],
                         "near_seat_floor_mm": v["near_seat_floor_mm"]})
        if op.kind == "slide":
            cond.update({"guide": op.guide})
        if op.kind == "swing":
            cond.update({"hinge": op.hinge})
        ops.append({
            "id": op.id, "key": c.key, "kind": op.kind, "state": op.state, "required": op.required,
            "effective_required": c.key in eff, "required_by": required_by(c.key), "basis": op.basis,
            "depends_on": [_rel(pid, k) for k in dep], "blocked_by": [_rel(pid, k) for k in blocked],
            "prerequisites": prereq, "prerequisite_status": pstatus, "blocked_by_transitions": no_credit,
            "assumed_prerequisites": assumed_pre,
            "result_conditional": pstatus != "met",
            "verdict": out.get("verdict"), "overall": out.get("overall"), "evaluated": bool(out.get("evaluated")),
            "mover": mover, "frame": frame, "path": path, "condition": cond,
            "datums": [dict(r) for r in c.datums],
            "claims": claims, "claims_conditional_on": [_rel(pid, k) for k in blocked],
            "not_claimed": nc,
            "requirement": out})

    def dependents(key):
        return [_rel(pid, k) for k in all_keys if key in deps.get(k, set())]

    def first(status):
        # P5-E2: only effectively required operations can be the first blocked / first unresolved one
        for c in comp:
            if c.key in eff and outs[c.key].get("overall") == status:
                info = _pair_and_pose(c, outs[c.key])
                return {"operation": c.op.id, "key": c.key, "kind": c.op.kind, "state": c.op.state,
                        "required": c.op.required, "effective_required": True, "required_by": required_by(c.key),
                        "pair": info["pair"], "pose": info["pose"],
                        "where": info["where"], "margin_mm": info["margin_mm"], "aspect": info["aspect"],
                        "source": info["label"],
                        "margin_note": ("worst evaluated margin of this pair over the operation (an upper bound on "
                                        "its true minimum), not the margin at `pose`"
                                        if info["margin_mm"] is not None else None),
                        "reasons": [r.get("code") for r in outs[c.key].get("reasons", []) if r.get("code")][:8],
                        "dependents": dependents(c.key)}
        return None

    # transitions in the state chain of an effectively required operation (SPEC6 1.3), in file order of those
    # operations and chain order (root first) within each
    eff_trans, seen = [], set()
    for k in all_keys:
        if k in eff and k in by_key:
            for t in chain_transitions(k):
                if t["key"] not in seen:
                    seen.add(t["key"])
                    eff_trans.append(t)

    # procedure verdict (SPEC6 1.3; P5-E1 and P5-E2 kept)
    req_overall = [(outs.get(k) or {}).get("overall") or "INCONCLUSIVE" for k in all_keys if k in eff]
    if any(x == "FAIL" for x in req_overall):
        verdict = "FAIL"
    elif any(x != "PASS" for x in req_overall) or any(t["credit"] not in CREDITED for t in eff_trans):
        verdict = "INCONCLUSIVE"
    else:
        verdict = "PASS"
    fb = first("FAIL")
    fu = None if fb else first("INCONCLUSIVE")
    if fb is None and fu is None and verdict == "INCONCLUSIVE":
        t = next((t for t in eff_trans if t["credit"] not in CREDITED), None)
        if t is not None:
            chk = t.get("checks") or {}
            unc = (chk.get("initial_pose") or {}).get("uncovered")
            if unc is None:
                j = next((j for j in (chk.get("continuity") or {}).get("joints") or [] if not j.get("ok")), None)
                if j is not None and "end_deg" in j:      # phase10/SPEC.md 6.2: a pose chain's gap, in angles
                    unc = {"kind": "gap", "from_deg": j["end_deg"], "to_deg": j["start_deg"], "gap_deg": j["gap_deg"]}
                elif j is not None:
                    unc = {"kind": "gap", "from_translation_mm": j["end_translation_mm"],
                           "to_translation_mm": j["start_translation_mm"], "length_mm": j["gap_mm"],
                           "direction": _r6v(_vunit(_vsub(j["start_translation_mm"], j["end_translation_mm"])), 12)}
            fu = {"operation": None, "transition": t["key"], "kind": "transition", "state": t["state"],
                  "alias": t["alias"], "change": t["change"], "credit": t["credit"], "codes": list(t["codes"]),
                  "uncovered": unc, "chain": list(t["chain"]), "evidence": t["evidence"],
                  "destination": (chk.get("destination") or None),
                  "dependents": [_rel(pid, k) for k in all_keys if k in by_key and
                                 t["state"] in [s.id for s in _chain(states, by_key[k].op.state)]]}
    informational = []
    for c in comp:
        if c.key not in eff and outs[c.key].get("overall") == "FAIL":
            info = _pair_and_pose(c, outs[c.key])
            informational.append({"operation": c.op.id, "key": c.key, "kind": c.op.kind, "state": c.op.state,
                                  "pair": info["pair"], "pose": info["pose"], "margin_mm": info["margin_mm"],
                                  "where": info["where"], "aspect": info["aspect"], "source": info["label"],
                                  "note": "not required by the procedure: reported, never its first blocked operation"})

    # states used by the procedure, with their chains, in declaration order
    used = []
    for c in comp:
        for st in reversed(_chain(states, c.op.state)):
            if st.id not in used:
                used.append(st.id)
    decl = list(states)
    used.sort(key=decl.index)
    state_recs = [run.state_record(s, pid) for s in used]
    transitions = [t for s in used for t in trans.of_state(pid, s)]
    assumptions = []
    for s in used:
        st = states[s]
        for a, why in st.assumed.items():
            change = "removed" if a in st.remove else "added"
            assumptions.append({"kind": "transition", "state": s, "alias": a, "change": change, "reason": why,
                                "text": f"state {s}: {a} {change} by assumption, not checked ({why})"})
        for a in st.actions:            # phase6/SPEC.md 1.4
            assumptions.append({"kind": "action", "state": s, "text": a})
    for name in sorted({c.op.tool for c in comp if c.op.tool}):
        e = run.prj.envelopes[name]
        assumptions.append({"kind": "envelope", "envelope": name, "basis": e.basis,
                            "text": f"envelope {name}: modeled cylinder {e.diameter_mm:g} x {e.length_mm:g} mm "
                                    f"(declared value{': ' + e.basis if e.basis else ''})"})
    for name in sorted({d for c in comp for d in (c.op.axis, c.op.target) if d}):
        dd = run.prj.datums[name]
        if dd.source == "declared":
            assumptions.append({"kind": "datum", "datum": name, "basis": dd.basis,
                                "text": f"datum {name}: declared ({dd.kind} at {list(dd.point_mm)}), not measured "
                                        "on the CAD"})
    assumptions.append({"kind": "pose", "text": "every pose is the CAD pose of the input files unless an operation "
                                                "moves the part; motion is rigid, straight-line, without rotation"})

    # summary (SPEC6 1.5): headline; every transition with its credit and evidence; every assumption; the first
    # blocked or unresolved item; then informational failures and the operations
    lines = [f"procedure {pid}: {verdict}"]
    for t in transitions:
        if t["how"] == "assumed":
            lines.append(f"{t['state']}: {t['alias']} {t['change']} by assumption: assumed ({t.get('reason')})")
        else:
            lines.append(f"{t['state']}: {t['alias']} {t['change']}, checked by {' then '.join(t['chain'])}: "
                         f"{t['credit']} ({t['evidence']})")
    for a in assumptions:
        if a["kind"] == "action":
            lines.append(f"assumed: state {a['state']}: {a['text']}")
        else:
            lines.append(f"assumed: {a['text']}")
    if fb:
        lines.append(f"first blocked: {fb['operation']} ({fb['kind']}, state {fb['state']})"
                     + (f", pair {' / '.join(str(x) for x in fb['pair'])}" if fb.get("pair") else "")
                     + (f", {fb['source'] if fb.get('source') in ('first violation', 'first failure') else 'pose'} at "
                        f"{'t' if fb['kind'] in ('lift_off', 'slide') else 's'} = {fb['pose']['stroke_mm']:g} mm"
                        if fb["pose"].get("stroke_mm") is not None else "")
                     + (f", {fb['source']} at theta = {fb['pose']['angle_deg']:g} deg"
                        if fb["kind"] == "swing" and fb["pose"].get("angle_deg") is not None else "")
                     + (f", worst margin of this pair {fb['margin_mm']:+.4f} mm" if fb.get("margin_mm") is not None
                        else "")
                     + (f"; dependents: {', '.join(fb['dependents'])}" if fb["dependents"] else ""))
    elif fu and fu.get("kind") == "transition":
        unc = fu.get("uncovered")
        lines.append(f"first unresolved: transition {fu['transition']} ({fu['change']} {fu['alias']}, credit "
                     f"{fu['credit']}): " + ", ".join(fu["codes"][:4])
                     + ((f"; uncovered {unc['from_deg']:g} to {unc['to_deg']:g} deg" if "from_deg" in unc else
                         f"; uncovered {_fmt_v(unc['from_translation_mm'])} to {_fmt_v(unc['to_translation_mm'])} mm")
                        if isinstance(unc, dict) else "")
                     + (f"; dependents: {', '.join(fu['dependents'])}" if fu["dependents"] else ""))
    elif fu:
        lines.append(f"first unresolved: {fu['operation']} ({fu['kind']}, state {fu['state']}): "
                     + ", ".join(fu["reasons"][:3]))
    for f in informational:
        lines.append(f"informational failure (not required): {f['operation']}"
                     + (f", pair {' / '.join(str(x) for x in f['pair'])}" if f.get("pair") else ""))
    for o in ops:
        req = ("" if o["required"] else
               f", required by {', '.join(o['required_by'])}" if o["effective_required"] else ", not required")
        lines.append(f"  {o['id']} ({o['kind']}, state {o['state']}{req}): "
                     f"{o['overall']}" + (f" [blocked by {', '.join(o['blocked_by'])}]" if o["blocked_by"] else "")
                     + (f" [prerequisites {o['prerequisite_status']}"
                        + (f": {', '.join(o['blocked_by_transitions'])}" if o["blocked_by_transitions"] else "") + "]"
                        if o["prerequisite_status"] != "met" else ""))
        if o["kind"] == "lift_off":         # phase7/SPEC.md 2.5: the height-variation proof, when declared
            lines += ["    " + ln for ln in _variation.summary_lines((o.get("requirement") or {}).get("result"))]
    return {"id": pid, "basis": p.basis, "verdict": verdict, "first_blocked": fb, "first_unresolved": fu,
            "informational_failures": informational, "transitions": transitions,
            "states": state_recs, "operations": ops, "assumptions": assumptions,
            "summary": {"headline": lines[0], "lines": lines}}


def _r6v(v, k=6):
    return None if v is None else [round(float(x), k) + 0.0 for x in v]
