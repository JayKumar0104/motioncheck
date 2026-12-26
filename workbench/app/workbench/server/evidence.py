"""Result JSON -> EvidenceDoc (phase11/SPEC.md 3.4, 3.5). Lane E.

    load_evidence(path)              -> EvidenceDoc (source.sha256 = sha256 of the file bytes)
    build_evidence(obj, path=None)   -> EvidenceDoc from an already parsed result
    resolve_path(obj, json_path)     -> the value a `json_path` names (for tests and the UI)

The adapter never decides a verdict. Every verdict, code, number and interval below is copied from the result JSON
with the `json_path` it came from; a certified number is lowered by what its rounding can hide (bounds.py, Phase 18). Nothing is inferred: no PASS is made up, no interval is marked proved unless the
JSON states it, no missing field gets an optimistic default. Structure the adapter cannot read becomes an
`unsupported` entry ({code, message, json_path}) and, where a verdict cannot be read, a Finding with verdict "ERROR".
Pure Python (no OCP), so it is fast and safe to call from the HTTP server.

load_evidence raises OSError for an unreadable path and ValueError for a file that is empty, not JSON or not a
JSON object (not a result). build_evidence never raises.

Supported inputs
- `motioncheck.project_result` (project check, including setup-error results and the `comparison` block of a
  `--baseline` run);
- `motioncheck.comparison` (compare);
- legacy single-rule `motioncheck check` results (no `kind` field; detected by `tool` + a `rule` object + `verdict`;
  source.kind is reported as "motioncheck.check", with source.kind_inferred = true) and legacy `motioncheck holes
  check` results (detected by `tool` + a `holes` list + `verdict`; reported as "motioncheck.holes");
- `motioncheck.replay` reports: listed in a `replay` block. A replay re-measures witnesses; it carries no design
  verdict, so verdict.overall is "NOT_RUN" and there are no findings;
- anything else (`motioncheck.run_archive`, `motioncheck.design_pair`, `motioncheck.reexport_result`, unknown kinds)
  -> `unsupported` with code `result_kind_unsupported`, verdict.overall "ERROR" and one ERROR finding.

Verdict mapping (Finding.verdict, EvidenceDoc.verdict.*), with the raw string always kept in `verdict_raw`:

    JSON value                                         -> mapped
    "PASS" / "FAIL" / "INCONCLUSIVE"                   -> the same string (exact match, case-sensitive)
    "not_run", "not run", "not_evaluated", "skipped"   -> "NOT_RUN"
    null where the JSON marks the item not evaluated   -> "NOT_RUN" (an operation with evaluated: false and no
      (evaluated: false, tolerance_skipped: true)          verdict; a tolerance analysis switched off)
    null or missing where a verdict is expected        -> "ERROR" + unsupported `verdict_unreadable`
    any other value (e.g. "pass", "agree")             -> "ERROR" + unsupported `verdict_unreadable`

INCONCLUSIVE codes are findings, not `unsupported`. Part problems (part_missing, part_ambiguous, part_match_changed,
part_count_changed, part_partial), group problems, non-solid occurrences and stages whose status is "not_run" are
listed in `warnings` (text) and in the structured `part_status` / `stages` lists.

Finding granularity
- project requirement: two findings, `requirement:<id>:nominal` (verdict = requirements[i].verdict) and, when the
  JSON has a tolerance block, `requirement:<id>:tolerance` (verdict = requirements[i].tolerance.verdict). With
  `tolerance_skipped: true` the tolerance finding is NOT_RUN. The requirement's `overall` is copied onto both
  findings as `overall: {raw, json_path}`;
- procedure: `procedure:<pid>` (verdict = procedures[i].verdict), with first_blocked / first_unresolved, the
  transitions and the assumptions;
- operation: `operation:<pid>/<op>` (verdict = operations[j].overall: the operation verdict the procedure uses;
  `verdicts` keeps nominal (operations[j].verdict), tolerance and overall separately), with prerequisite status,
  blocked_by and `conditional` copied;
- legacy check: `rule:<name>` (verdict = verdict); legacy holes: `rule:<name>` with one item per hole;
- a project result without requirements or procedures (a setup error): `project:setup` from verdict.overall and the
  top-level reasons.
Every finding has `verdict_path`, the json_path of the string its verdict was copied from.

Pose conventions (Motion.param; the transform of every moving solid is poses.motion_pose(motion, value), applied to
the solid at its CAD pose, then `base_poses[key]` when the motion lists one: pose = compose(motion_pose, base)):

    kind                param  unit  range (JSON)                         transform (JSON fields)
    move (procedure)    s      mm    path.from_mm .. path.to_mm            translate(path.direction * s); s = engine
                                                                           travel_mm (rule start = from_mm, so s is the
                                                                           offset from the CAD pose); origin_mm (when
                                                                           declared) is base_poses = translate(origin)
    tool_approach       s      mm    path.from_mm .. path.to_mm            the envelope `@env:NAME` built with its tip
                                                                           at frame.origin_mm (s = 0), moved by
                                                                           translate(path.direction * s)
    insertion /         travel mm    result.motion.travel_mm [lo, hi]      translate(result.motion.direction * travel);
    usb_mating (req)                 (= stroke.start/end_travel_mm)        travel_mm = offset from the STEP pose;
    legacy check                                                           stroke_mm = travel_mm - start (not used)
    lift_off            t      mm    path.from_mm .. path.to_mm            translate(path.direction * t), t from the
                                     (+ variation.s_range_mm)              CAD-seated pose; variation results write the
                                                                           same coordinate as s (their t is s - s0)
    slide               t      mm    path.from_mm .. path.to_mm            translate(path.direction * t)
    swing               theta  deg   path.from_deg .. path.to_deg          rotation(path.axis_point_mm,
                                     (min/max sorted; from/to kept)        path.axis_direction, theta), right-hand

Witness poses (Motion.witness_poses): for every witness of the operation that carries a pose, `mat4` is the moving
solid's transform exactly as `motioncheck replay` builds it (witnesses.pose_trsf for the insertion family; state
rotations then mover_translation_mm for lift_off / slide; state rotations then the "swing" rotation for swing), and
`value` is the witness's own parameter (pose.travel_mm, pose.t_mm (variation: pose.s_mm), or the swing rotation's
angle_deg). `base` (only when not the identity) is the part of the transform the JSON states outside the motion:
rotations listed for the mover (state poses, angular tolerance), solid_offsets_mm (origin_mm, placement tolerance).
Then compose(motion_pose(motion, value), base or identity) reproduces mat4; the tests check 1e-9. Legacy check
results carry no witness list: their evaluated poses (first_violation, closest_approach, pair closest points,
violation and contact witnesses, probes) give translation_mm rounded to 1e-6 per component, so those entries carry
`precision_mm: 1e-6`.

Certified intervals (Motion.tracks.certified) are only the intervals the JSON states: violation stretches
(first_failure.interval_*, pairs[].violations, FAIL reasons with an interval), interference stretches, unproved
stretches (first_unproved, INCONCLUSIVE reasons, coverage.could_hide_violation_mm / not_proven_above_band_mm),
contact windows (contact_intervals, allowed_contacts, end_of_travel_window, mating sliding_contact) and
`proved_clear` intervals. Scope (lead ruling P11-E2): every interval has `scope`. "operation" means stated for
every pair the operation evaluates; only a whole-range proved_clear synthesized from the verdict (or an unproved
reason that names no pair) has it. Anything stated for a stage or a subset of pairs has scope "stage", `stage` (the
JSON's own name: near_seat, clear_segment, non_separated, others, pairs, variation, ...) and `pairs` (solid-key
pairs or the JSON's pair-set descriptions); a stage proved_clear is true only for those pairs. Violation,
interference and unproved intervals count against the operation whatever their scope. lift_off: the stages that state an interval of t (near_seat, clear_segment) give proved_clear when the stage's own
status is PASS and unproved otherwise, plus their violations[] / unproved[] stretches. A whole-range proved_clear
(scope "operation") is synthesized only when no finer stated interval exists and both the engine result and the
(gated) nominal verdict are PASS; its note says it is synthesized from the verdict. A conditional PASS (prerequisites
not met: result_conditional, blocked_by, blocked_by_transitions) is kept as the checker's PASS, never changed; its
proved_clear intervals, the Motion and the Finding carry `conditional: true` and `conditional_note` ("conditional:
prerequisite swing_door not credited (FAIL); transition door_open/door not credited (failed: ...)"). Sampled values (tracks.sampled) are the checker's evaluated poses (profiles, closest points).

What a motion may credit to which pair (Phase 17, contract P) is decided here, once; the client draws exactly this and
has no rule of its own to pick a pair:
- Motion.pairs lists the rows of result.pairs. A row's identity is its place in that table (`id` "pairs[7]"), because the
  engine names solids by leaf path without the input slot: two rows may carry the same names. `pair` is the ordered
  (moving, obstacle) pair of solid keys, `roles` says "limiting" and / or "first_violation";
- Motion.curve is the one curve of the limiting record (closest_approach): its pair, the certified lower bound between
  that pair's evaluated poses (certified_line: nowhere above what they prove, also between them, and `lowered_mm` below
  the recorded values for their rounding), the pair's own requirement, and `coverage`
  (the bound holds for this one pair, never for the check). When the record names no single row with a usable profile
  the curve is `available: false` with a `reason`; no other pair ever takes its place. tracks.envelope and
  tracks.envelope_pair repeat an available curve for older readers; tracks.envelopes has every pair's bound;
- a recorded distance is exact only up to `exact_up_to_mm`. The straight-line checker measures the faces within
  R = requirement + band + settings.margin of the swept path, so above R its distances are upper bounds; a swing does
  not evaluate parts it has already proven to keep requirement + band, so there the limit is requirement + band.
  Samples and marks above the limit carry `upper_bound: true`: they are not clearances and are never drawn at their value.
  The limit is each pair's own (a rule may override the requirement per obstacle);
- Motion.floor is the requirement the limiting record is judged against (its pair's, or its lift-off stage's);
- marks and events name their pair, their row, where the record has one their stage, and the scenario of a lift-off
  height variation. The first failure of a variation is placed at s_mm, the translation from the CAD pose (the motion's
  axis, then named "s"), not at its t_mm, which counts from the varied seat height; `scope` "nominal geometry" marks the
  limiting record of such an operation, which the checker takes from the nominal geometry alone;
- Finding.margin names its pair. A procedure's margin is that of its first blocked (or unresolved) pair (`role`), which
  need not be the limiting one; when a height variation failed, it is the operation's own variation item (`scenario`),
  because first_blocked.margin_mm then states the pair's margin in the nominal geometry;
- a location (Finding.where, event `near`) carries the pair and the motion value it was recorded at, and keeps the
  mover's point only when both points come from the same recorded pose. A comparison row's location says which of the two
  results recorded it (`side`).

Datum faces (lead erratum P11-E1): motioncheck/datums.py numbers faces from 0, so `datums[].measured_on.face_index`
and `datums[].candidates[].face_index` are 0-based while every other face reference is 1-based. Faces taken from a
datum record get face_index + 1, `raw_face_index` (the JSON value) and an `index_note`; nothing else is shifted.

Extensions beyond phase11/SPEC.md 3.4 (extra keys, never replacing a SPEC key): Finding.verdict_raw, verdict_path,
kind_raw, lines, items, verdicts, overall, evaluated, conditional, required, effective_required,
prerequisite_status, blocked_by, blocked_by_transitions, transitions, assumptions, first, datums, scenario, applied,
next_steps, operations, statements (motioncheck/statements.py: what a page may say of a check, each from one row of the result, the deciding one first; ComparisonView.rows[].statements
has that one of either side), coverage (motioncheck/scope.py: {"against", "left_out": [{"solid", "why"}], "others": number of solids that the project does not name}; ComparisonView.rows[].coverage by side); Motion.limits (lift-off: the required gap by stretch) and Interval.requirement_mm; FaceRole.json_path / raw_face_index / index_note; Interval.scope / pair; Motion.base_poses,
envelope (tool envelope record), translation.origin_mm, engine_verdict, first_unproved, pairs, curve, floor,
tracks.envelopes / envelope_pair, sampled[].pair_id / upper_bound / stage / scenario, witness_poses[].base /
base_parts / kind / solid / precision_mm / source / scenario; Finding.where.pair / pair_id / value / source / scenario;
Finding.margin.pair / role / scenario / proved_scope / pair_bound / stage / basis / upper_bound / searched / searched_note; first_failure, limiting,
worst and curve .scope; ComparisonView.rows[].where.side;
EvidenceDoc.part_status, groups, stages, replay, adapter, source.kind_inferred. ComparisonView.parts[] gains
selectors_before / selectors_after and nodes_before / nodes_after ({slot, node_path, selector, solids count}),
read from the AFTER result's own parts[] (a --baseline run) or the result files the comparison names; a file is used
only when it exists, parses, is a project result and its input sha256s match the comparison's record
(ComparisonView.binding_sources says which). solids_before / solids_after stay empty: solid keys are never guessed
from node paths.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import types

try:
    from . import bounds, custody, poses
    from .contents import few
except ImportError:                                  # imported as a top-level module (tests, tools)
    import bounds                                    # type: ignore
    import custody                                   # type: ignore
    import poses                                     # type: ignore
    from contents import few                         # type: ignore

PROJECT_KIND = "motioncheck.project_result"
COMPARISON_KIND = "motioncheck.comparison"
REPLAY_KIND = "motioncheck.replay"
LEGACY_CHECK_KIND = "motioncheck.check"
LEGACY_HOLES_KIND = "motioncheck.holes"
ADAPTER = {"name": "workbench.evidence", "version": 4}      # 4: Phase 18, no certified number above the truth (bounds.py)

VERDICTS = ("PASS", "FAIL", "INCONCLUSIVE")
NOT_RUN_STRINGS = {"not_run", "not run", "not_evaluated", "not evaluated", "skipped"}
PART_PROBLEM = {"missing": "part_missing", "ambiguous": "part_ambiguous"}
IDENTITY_PROBLEM = {"match_changed": "part_match_changed", "count_changed": "part_count_changed",
                    "partial": "part_partial", "unresolved": "part_unresolved"}
FACE_ROLES = {"moving": "moving", "base": "base", "obstacle": "obstacle", "moving_face": "moving",
              "base_face": "base", "obstacle_face": "obstacle"}
DATUM_INDEX_NOTE = ("datum face_index is 0-based in the checker's JSON; converted to "
                    "1-based")
LEGACY_PRECISION_MM = 1e-6          # check.py _pose / _sample: translation_mm and travel_mm rounded to 6 decimals
MAX_SAMPLES_PER_TRACK = 20000       # above it only the pairs with a role (limiting, first violation) keep their samples
ENGINE_MARGIN_MM = 1.0              # engine.Settings.margin and swing.MARGIN: stage results do not record it
ROUND_MM = 5e-7                     # the checker writes distances and stations to 6 decimals
PRUNE_MM = 5e-5                     # the bound of a pair that it left out to 4: half a step (for comparisons; what is shown: bounds.py)
CERT_MM = 2e-6                      # recorded against worked out again: a bound, two distances, two stations, half a step each
PRECISION = {"step_mm": 1e-6, "note": "The checker records distances, margins and stations with 6 decimals, rounded to nearest: measured "
             "values are approximate to that. A certified bound or margin is lower than its record by all that this rounding and the "
             "geometry kernel can have added, and is rounded down: it is not above the true value. A stroke that ends between two such "
             "steps ends up to 0.000001 mm after the last recorded station."}
FOREIGN = "this file is not an unchanged run of this Workbench in the place where the run wrote it. Guaranteed values are shown for a current result only"
NOT_CURRENT = ("this result is not the current verification of this project ({}): its measured values are shown as recorded, and nothing of it is "
               "certified. Guaranteed values are shown for a current result only")
TRIAL = ("this run checked another STEP file than the project's own and is not the current verification of this project: its measured values are shown as recorded, and nothing of it is certified for the project")
NOT_CURRENT_PAIR = "is in a result that is not the current verification of this project"
FOREIGN_PAIR = "is in a file that is not an unchanged run of this Workbench in the place where the run wrote it"                      # it (this value) ...
SEARCHED = ("measured again and proven, this check has other values: what the checker's kernel found was not right ({}). Its "
            "distances are upper bounds, and its bounds are not proven")                            # Phase 17, prove.py
SEARCHED_PAIR = "is in a check in which what the checker's kernel found was not right"
UNDECIDED = ("the second run, which proves what the checker's kernel says, could not decide this check: {}. Its distances are upper "
             "bounds, and its bounds are not proven")
UNDECIDED_PAIR = "is in a check that the second run could not decide"
BROKEN = "a solid that was measured is not valid as the importer hands it over: {}"
BROKEN_PAIR = "is in a result about a solid that is not valid"
NOT_KNOWN = "what the checker's kernel said was not measured again ({})"
NOT_KNOWN_PAIR = "is in a check that was not measured again"
BY_CONTACT = "may touch by design, and is judged by a certificate of its own"
ANY_KERNEL = bounds.Kernel({"again": {}})                            # for a text of which nothing more is known
_SAYS_PROVEN = re.compile(r"\bproven\b|\bproved\b|certif", re.IGNORECASE)
NOT_A_PROFILE = "a {kind} result records closest points, not a distance profile"


def _whole_scene():
    """Finding.state / Motion.state of a top-level requirement or legacy rule: every solid of the inputs, nothing
    removed or posed (they are not evaluated in a procedure state)."""
    return {"id": None, "present": "*", "removed": [], "posed": [],
            "note": "whole scene: a requirement or rule outside any procedure state"}


# ============================================================================== small helpers

def _d(x):
    return x if isinstance(x, dict) else {}


def _l(x):
    return x if isinstance(x, list) else []


def _text(x):
    return x if isinstance(x, str) else None


def _num(x):
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    x = float(x)
    return x if math.isfinite(x) else None


def _vec3(v):
    if isinstance(v, (list, tuple)) and len(v) == 3 and all(_num(c) is not None for c in v):
        return [float(c) for c in v]
    return None


def _pair2(v):
    if isinstance(v, (list, tuple)) and len(v) == 2 and all(_num(c) is not None for c in v):
        return [float(v[0]), float(v[1])]
    return None


def _str(x):
    return x if isinstance(x, str) else None


def P(base, *keys):
    """JSON path: P("procedures", 0, "operations") -> "procedures[0].operations"."""
    out = base or ""
    for k in keys:
        if isinstance(k, int):
            out += f"[{k}]"
        else:
            out = f"{out}.{k}" if out else str(k)
    return out


_TOKEN = re.compile(r"\.?([^.\[\]]+)|\[(\d+)\]")


def resolve_path(obj, json_path):
    """The value `json_path` names in obj (KeyError / IndexError when it does not exist)."""
    cur = obj
    if not json_path:
        return cur
    pos = 0
    while pos < len(json_path):
        m = _TOKEN.match(json_path, pos)
        if not m or m.end() == pos:
            raise KeyError(f"bad json path {json_path!r} at {pos}")
        if m.group(2) is not None:
            if not isinstance(cur, list):
                raise KeyError(f"{json_path}: not a list before [{m.group(2)}]")
            cur = cur[int(m.group(2))]
        else:
            if not isinstance(cur, dict):
                raise KeyError(f"{json_path}: not an object before {m.group(1)!r}")
            cur = cur[m.group(1)]
        pos = m.end()
    return cur


def map_verdict(raw, *, not_run=False):
    """The Finding verdict for a raw JSON value (module docstring, verdict mapping)."""
    if isinstance(raw, str) and raw in VERDICTS:
        return raw
    if raw is None:
        return "NOT_RUN" if not_run else "ERROR"
    if isinstance(raw, str) and raw.strip().lower().replace("-", "_") in NOT_RUN_STRINGS:
        return "NOT_RUN"
    return "ERROR"


def _band_of(q):
    """phase 12 (margins, SPEC 7): the requirement's numerical band as the result states it (definition, then the
    engine's own requirement block); None when the result does not state it."""
    for path in (("definition", "requirement", "band_mm"), ("result", "requirement", "band_mm"),
                 ("semantic", "definition", "values", "band_mm"), ("definition", "values", "band_mm")):
        cur = q
        for k in path:
            cur = cur.get(k) if isinstance(cur, dict) else None
        if isinstance(cur, (int, float)) and not isinstance(cur, bool):
            return float(cur)
    return None


def _drop_none(d, keep=()):
    return {k: v for k, v in d.items() if v is not None or k in keep}


def _unique(seq):
    out, seen = [], set()
    for x in seq:
        k = json.dumps(x, sort_keys=True) if not isinstance(x, str) else x
        if k not in seen:
            seen.add(k)
            out.append(x)
    return out


def lower_bound_envelope(profile, cap):
    """motioncheck/report.py lower_bound_envelope, unchanged: the proven lower bound between consecutive samples under
    the 1 mm/mm rule, f(x) >= max(f(a) - (x - a), f(b) - (b - x)), sample values clipped to `cap`. Its least value is the checker's
    bound (_unsupported). Not for drawing: between its points it can be above the proof (certified_line)."""
    pts = []
    for (a, fa), (b, fb) in zip(profile, profile[1:]):
        fa, fb = min(fa, cap), min(fb, cap)
        x = min(max((a + b + fa - fb) / 2, a), b)
        pts += [(a, fa), (x, max(0.0, max(fa - (x - a), fb - (b - x))))]
    if profile:
        pts.append((profile[-1][0], min(profile[-1][1], cap)))
    return [[float(a), float(b)] for a, b in pts]


line_off, certified_line = bounds.line_off, bounds.certified_line                    # (motioncheck/bounds.py: the page of the bare command line draws the same line)


def exact_limit(requirement, band, margin):
    """R, the largest distance the straight-line checker measures exactly for a pair (engine.PairSearch: the faces within
    max(requirement, 0) + band + margin of the swept path); None when the result does not record the three numbers."""
    if requirement is None or band is None or margin is None:
        return None
    return max(requirement, 0.0) + band + margin


def exact_up_to(requirement, band, margin, kernel):
    """The same as it is shown ("more than ..."), and up to which a pose proves anything: a face that is farther off was left out
    by its box."""
    if requirement is None or band is None or margin is None:
        return None
    return bounds.down(max(bounds.dec(requirement), 0) + bounds.dec(band) + bounds.dec(margin) - kernel.box)


def left_out_mm(x):
    """The least bound that a raw result, or a part of one, states for a pair or a search that was left out, as it is recorded;
    None when nothing was."""
    least, todo = None, [x]
    while todo:
        x = todo.pop()
        if isinstance(x, dict):
            for v in (_num(x.get("pruned_bound_mm")), _num(x.get("bounding_box_lower_bound_mm"))):
                least = v if least is None or v is not None and v < least else least
            todo.extend(x.values())
        elif isinstance(x, list):
            todo.extend(v for v in x if isinstance(v, (dict, list)))
    return least


def proven_text(x):
    """A bound in a text of this program: rounded down to 6 decimals."""
    return bounds.text(x)


def as_proven(text, kernel=bounds.Kernel(), coarse=True):
    """A text of the checker, with every number that it calls proven no higher than what was (bounds.said)."""
    return bounds.said(text, kernel, coarse)


def above(distance, limit):
    """Is a recorded distance only an upper bound (above the exact limit by more than the record's rounding)?"""
    return distance is not None and limit is not None and distance > limit + ROUND_MM


def _tail(name):
    """A solid key or engine name without its input slot: "@1:left/plate" -> "left/plate"."""
    return name.split(":", 1)[1] if isinstance(name, str) and name.startswith("@") and ":" in name else name


def _short(name):
    return _tail(name).rsplit("/", 1)[-1] if isinstance(name, str) else "?"


def _names(pair):
    return " / ".join(_short(x) for x in pair)


# the sentences of the checker's corrections (mating.py, project.py _static_correction, tolerance.py, holes/advice.py) that name a number in the words alone
_MOVE_SURFACE = re.compile(r"^move the .+? surface near \([^)]*\) at least (\d+\.\d+) mm toward ((?:[+-][XYZ])+) \(")
_MOVE_MOUNT = re.compile(r"^move the (?:mount under the .+?|.+? mount) by ([+-])(\d+\.\d+) mm in ([XYZ]), or move ")
_BOTH_SIDES = re.compile(r" on both ([XYZ]) sides ")
_AT = re.compile(r"\b(?:its face at|near) ([XYZ]) = (-?\d+\.\d+) mm")


def by_text(name):
    """motioncheck/NAME.py (enough, private) by its text: standard library alone. The server's process does not load the checker for it (referee.install), and nothing is
    written beside the checker's files."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, os.pardir, "motioncheck", name + ".py")
    mod = types.ModuleType("workbench_" + name)
    mod.__file__ = os.path.normpath(path)
    with open(path, encoding="utf-8") as fh:
        exec(compile(fh.read(), os.path.normpath(path), "exec"), mod.__dict__)  # noqa: S102 - a file of this package
    return mod


enough = by_text("enough")
overlaps = by_text("overlaps")                               # motioncheck/overlaps.py: what a distance of 0 says, and what it does not
scope = by_text("scope")                                     # motioncheck/scope.py: what a check was made against, and what was there and was left out
private = by_text("private")                                 # motioncheck/private.py: a printed command as it can be typed
statements = by_text("statements")                           # motioncheck/statements.py: what is said of a check, each sentence from one row of the result
transitions = by_text("transitions")                         # motioncheck/transitions.py: what a comparison may say


def _correction(text, dimension, parts):
    """What one correction of the checker asks for: {"part": the solid that gives way, "direction": "+Z", "+X+Z" or "both Y sides", "checker_mm": how much, which reaches
    the minimum alone, "at": (axis, where the face is) or None}. What is not told is None: it is not guessed."""
    out = {"part": None, "direction": None, "checker_mm": None, "at": None}
    if not isinstance(text, str):
        return out
    m, hole, both = _MOVE_SURFACE.match(text), _MOVE_MOUNT.match(text), _BOTH_SIDES.search(text)
    if dimension:
        out.update(checker_mm=_num(dimension.get("change_mm")), direction=dimension.get("direction") if not both else f"both {both[1]} sides")
    elif m:
        out.update(checker_mm=float(m[1]), direction=m[2])
    elif hole:
        out.update(checker_mm=float(hole[2]), direction=hole[1] + hole[3])
    if len(parts) > 1 and (out["checker_mm"] is not None or out["direction"]):
        out["part"] = parts[1]
    at = _AT.search(text)
    if dimension and at and out["direction"] and out["direction"][1:] == at[1]:
        out["at"] = (at[1], float(at[2]))
    return out


def _about(rows, lo, hi, need):
    """Where the measured distances of a pair cross `need` around the stretch lo .. hi: {"from", "to", "within"}, each interpolated between the two measured
    positions on either side, which are at most `within` apart; None when they do not show it. `rows`: [(position, distance)] in order."""
    def cross(some):
        inner = None
        for v, d in some:
            if d >= need:
                return None if inner is None or inner[1] >= need else (v + (d - need) / (d - inner[1]) * (inner[0] - v), abs(inner[0] - v))
            inner = (v, d)
        return None if inner is None else (inner[0], 0.0)                      # already so at the end of the way
    a, b = cross([r for r in reversed(rows) if r[0] <= hi]), cross([r for r in rows if r[0] >= lo])
    if a is None or b is None or a[0] > lo + 1e-6 or b[0] < hi - 1e-6 or max(a[1], b[1]) > 0.5:
        return None
    return {"from": round(a[0], 6), "to": round(b[0], 6), "within": round(max(a[1], b[1]), 6)}


def _stretches(motion, parts, need=None, band=None):
    """[{"param", "unit", "from", "to", "below_mm", "about"}]: where on the way this pair is too near or overlaps, in the parameter of the finding's own
    motion. The checker calls a position too near when it is below the requirement less the band (`below_mm`): that is `from` .. `to`. `about` is
    where it is below the requirement itself."""
    m, out = _d(motion), []
    if len(parts) != 2:
        return []
    mine = [t for t in _l(_d(m.get("tracks")).get("certified")) if t.get("kind") in ("violation", "interference") and set(_l(t.get("pair"))) == set(parts)]
    for lo, hi in sorted((t["lo"], t["hi"]) for t in mine):
        if out and lo <= out[-1][1]:
            out[-1][1] = max(out[-1][1], hi)
        else:
            out.append([lo, hi])
    param, need, band = _d(m.get("param")), _num(need), _num(band)
    rows = sorted((t["value"], t["distance_mm"]) for t in _l(_d(m.get("tracks")).get("sampled")) if set(_l(t.get("pair"))) == set(parts) and
                  _num(t.get("value")) is not None and _num(t.get("distance_mm")) is not None)
    return [{"param": param.get("name"), "unit": param.get("unit"), "from": lo, "to": hi,
             "below_mm": None if need is None or band is None else round(need - band, 6),
             "about": _about(rows, lo, hi, need) if rows and need is not None else None} for lo, hi in out]


def _box_change(before, after):
    """(how far each of the six sides of a part's bounding box moved, that in words), or (None, None). A box says nothing about what is inside it."""
    if not all(isinstance(b, list) and len(b) == 6 and None not in map(_num, b) for b in (before, after)):
        return None, None
    d, said = [round(x - y, 6) + 0.0 for x, y in zip(after, before)], []
    for i, a in enumerate("XYZ"):
        low, high = d[i], d[i + 3]
        if max(abs(low), abs(high)) < 0.0005:
            continue
        size = high - low
        if abs(size) < 0.0005:
            said.append(f"moved {abs(high):.3f} mm toward {'+' if high > 0 else '-'}{a}")
        else:
            still = "lower" if abs(low) < 0.0005 else "upper" if abs(high) < 0.0005 else None
            said.append(f"{abs(size):.3f} mm {'more' if size > 0 else 'less'} in {a}" + (f" (the {still} {a} side of its box has not moved)" if still else ""))
    return d, "; ".join(said) or "its bounding box has not changed"


#: what to do about a check that has no answer, by the code of its reason: for a reader who works with the forms. (No amount: how much room is enough is not known here.)
NEXT = {
    "coverage_gap": "Give the parts a little more room there and check again: a wider gap is proven with fewer positions. Or let the check try more positions: max_evals under [search] in the project "
                    "file (no form offers this setting).",
    "tilted_hole": "Look at the hole in the CAD model: one that should be straight has to be corrected there. For one that is meant to be tilted this check has no answer.",
    "stepped_hole": "Look at the hole in the CAD model and check it by hand: this check measures only a bore that goes through the board and is nowhere narrower.",
    "unsupported_hole_shape": "Check this opening by hand. If it is no hole for a screw, name a range of diameters that leaves it out.",
    "non_cylindrical_wall": "Look at the hole in the CAD model: it needs a straight round wall. For one that is meant to have another shape this check has no answer.",
    "near_threshold": "Make the gap there clearly wider than the required one and check again. A lower requirement is right only if the design allows it.",
}


def next_steps(f):
    """What to do about a check that has no answer (browser review of rc3, B5): from the reasons that the result records, each step once."""
    if f.get("verdict") not in ("INCONCLUSIVE", "ERROR"):
        return None
    return _unique([x for x in (NEXT.get(r.get("code")) or r.get("next_step") for r in _l(f.get("reasons")) if isinstance(r, dict)) if isinstance(x, str) and x]) or None


def _volume(run):
    """The common volume that was measured in a stretch, for `overlap`."""
    v = _num(_d(run).get("overlap_max"))
    return {} if v is None or "could not be computed" in str(_d(run).get("kind")) else {"volume_mm3": v}


def _mark_overlaps(m):
    """`overlap` (true, false, null) beside every distance of a motion that can be 0: from what the stretch around it was measured to share (overlaps.py), never from the 0."""
    tracks = _d(m.get("tracks"))
    for e, key in [*((t, "distance_mm") for t in _l(tracks.get("sampled"))), (m.get("first_failure"), "distance_mm"), (m.get("worst"), "distance_mm"), (m.get("limiting"), "worst_observed_mm")]:
        if isinstance(e, dict) and _num(e.get(key)) is not None:
            at, way = _num(e.get("value")), [t for t in _l(tracks.get("certified")) if t.get("kind") == "interference" and set(_l(t.get("pair"))) == set(_l(e.get("pair")))]
            if way and e in (m.get("worst"), m.get("limiting")):                    # these two stand for the whole way: the checker names the first 0, where the parts may only touch yet
                e["overlap"] = True
                continue
            e["overlap"] = overlaps.at(tracks.get("certified"), e.get("pair"), at, e[key]) if at is not None else (False if e[key] > 0 else None)


def _pairs_note(pairs, changed, some=None):
    """The pairs of one check before and after, in words; None when neither side failed and the limiting pair is the same."""
    def gap(x):
        return "not measured" if x is None or x["value_mm"] is None else f"they {overlaps.SAID[x.get('overlap')]}" if x["value_mm"] <= 0 else f"{x['value_mm']:.3f} mm"
    def need(p):
        a, b = p["requirement_before_mm"], p["requirement_after_mm"]
        return f" ({a:.3f} mm required before, {b:.3f} mm after)" if None not in (a, b) and a != b else f" ({p['requirement_mm']:.3f} mm required)" if p["requirement_mm"] is not None else ""
    if any(s and s["quantity"] not in ("gap", "plug_room") for s in (some or {}).values()):       # a board on its mounts: what decided on each side, with its own limit (B2)
        return " ".join(f"{k.capitalize()}: {statements.words(s, digits=3)}." for k, s in some.items() if s) or None
    said = [f"{p['label']}: {gap(p['before'])} before, {gap(p['after'])} after{need(p)}." for p in pairs if {"failed_before", "fails_now"} & set(p["roles"])]
    now = next((p for p in pairs if "limiting_after" in p["roles"]), None)
    if changed and now:
        said.append(f"The smallest measured gap was at another pair before; after, it is at {now['label']}: {gap(now['after'])}.")
    return " ".join(said) or None


def _related(changes):
    """How the corrections of one check relate, as data (`included_in`) and in words, or None for a single one. One includes another only when it moves
    the same face of the same solid in the same direction, by at least as much: a second face of that solid can point the same way and stay
    where it is. A face is told by its height along the direction, to the last decimal that the checker writes."""
    asked, groups, said = [c for c in changes if c["text"]], {}, []
    for c in asked:
        if c["at"] and c["amount_mm"] is not None:
            groups.setdefault((c["part"], c["direction"], c["at"]), []).append(c)
    for (part, direction, at), some in groups.items():
        top = max(some, key=lambda c: c["amount_mm"])
        rest = [c for c in some if c is not top]
        for c in rest:
            c["included_in"] = top["item"]
        if rest:
            said.append(f"The {top['amount_mm']:.3f} mm for {top['label']} include " + ", ".join(f"the {c['amount_mm']:.3f} mm for {c['label']}" for c in rest) +
                        f": the same face of {_short(part)} ({at[0]} = {at[1]:.3f} mm), the same direction {direction}.")
    alone = [c for c in asked if not c["included_in"]]
    if len(alone) > 1:
        said.append(("None of these settles another" if not said else "Apart from that none settles another") + ": each has to be seen to by itself.")
        same = {(c["part"], c["direction"], c["amount_mm"] or c["checker_mm"]) for c in alone}
        if len(same) == 1 and None not in (one := next(iter(same))):
            said.append(f"All {len(alone)} ask the same of {_short(one[0])}: {one[2]:.3f} mm toward {one[1]}.")
    for part in dict.fromkeys(c["part"] for c in alone if c["part"]):
        ways = {c["direction"] for c in alone if c["part"] == part and c["direction"] and len(c["direction"]) == 2}
        for a in "XYZ":
            if {"+" + a, "-" + a} <= ways:
                said.append(f"{_short(part)} is asked for both ways along {a}: to move it as a whole cannot do both.")
    none = [c["label"] for c in changes if not c["text"]]
    if none:
        said.append(f"For {', '.join(none[:4])}" + (f" and {len(none) - 4} more" if len(none) > 4 else "") + " the checker gives no correction.")
    return " ".join(said) or None


def _ordered(pair, moving):
    """The pair as (moving, obstacle). A stage record may list the two solids the other way round; a pair whose second solid
    is the only one that moves is turned, any other pair is left as recorded."""
    if isinstance(pair, list) and len(pair) == 2 and pair[0] not in moving and pair[1] in moving:
        return [pair[1], pair[0]]
    return pair


def _tolerance_case(sc, path):
    """The scenario of a tolerance worst case as shown: {text, values, json_path} (project._fmt_scenario, with units)."""
    if not isinstance(sc, dict):
        return None
    out = []
    for tid, vals in sc.items():
        moved = [f"{k.rsplit('_', 1)[0].replace('_', ' ')} {_num(v):+.3f} {'deg' if k.endswith('_deg') else 'mm'}"
                 for k, v in _d(vals).items() if _num(v)]
        if moved:
            out.append(f"{tid} ({', '.join(moved)})")
    return {"text": "tolerance case: " + ("; ".join(out) if out else "nominal values"), "values": sc, "json_path": path}


def _settle_stations(motions, findings):
    """The checker writes stations to 6 decimals, so a pose it evaluated at an end of the stroke can be recorded up to half a
    step outside [param.min, param.max] (Phase 17, ledger C1, here for the display). Such a station is given as the end of the
    stroke itself, the nearest pose that exists; it is at most as far from the evaluated pose as the record is. Anything
    farther out stays as recorded. Distances are never changed, and the recorded number stays at its json_path."""
    def at(v, lo, hi):
        slack = ROUND_MM + 1e-9
        return lo if lo - slack <= v < lo else hi if hi < v <= hi + slack else v

    ends = {}
    for m in motions:
        lo, hi = m["param"]["min"], m["param"]["max"]
        ends[m["id"]] = (lo, hi)
        tr, curve = _d(m.get("tracks")), _d(m.get("curve"))
        marks = [_d(m.get(k)) for k in ("first_failure", "first_unproved", "worst", "limiting")]
        rows = marks + [_d(x.get("near")) for x in marks] + _l(tr.get("sampled")) + _l(m.get("witness_poses"))
        spans = [(x, k) for x in marks for k in ("bracket", "stretch_bracket", "interval")] + [(curve, "covers")]
        for ev in _l(m.get("events")):
            spans.append((ev, "bracket_mm"))
            pose = _d(ev.get("pose"))
            for k in ("s_mm", "angle"):
                if _num(pose.get(k)) is not None:
                    pose[k] = at(pose[k], lo, hi)
        for x in rows:
            if _num(x.get("value")) is not None:
                x["value"] = at(x["value"], lo, hi)
        for x, k in spans:
            if _pair2(x.get(k)):
                x[k] = [at(v, lo, hi) for v in x[k]]
        for iv in _l(tr.get("certified")):
            iv["lo"], iv["hi"] = at(iv["lo"], lo, hi), at(iv["hi"], lo, hi)
        for line in [curve.get("envelope"), tr.get("envelope")] + [e.get("points") for e in _l(tr.get("envelopes"))]:
            for p in _l(line):
                p[0] = at(p[0], lo, hi)
    for f in findings:
        if f.get("motion_id") in ends:
            for x in (_d(f.get("at")), _d(f.get("where"))):
                if _num(x.get("value")) is not None:
                    x["value"] = at(x["value"], *ends[f["motion_id"]])


def _same_num(a, b, tol=1e-9):
    a, b = _num(a), _num(b)
    return a is not None and b is not None and abs(a - b) <= tol


def _same_point(a, b, tol=1e-9):
    a, b = _vec3(a), _vec3(b)
    return a is not None and b is not None and all(abs(x - y) <= tol for x, y in zip(a, b))


def _node_records(nodes):
    """Part nodes exactly as a result's parts[].nodes state them: {slot, node_path, selector, solids (a count)}."""
    out = []
    for n in _l(nodes):
        if isinstance(n, dict):
            out.append(_drop_none({"slot": n.get("slot"), "node_path": n.get("node_path"),
                                   "selector": n.get("selector"), "solids": n.get("solids")}))
    return out


def _missing(**fields):
    """'missing: a, b' for the fields whose value is None (motion_unreadable messages)."""
    gone = [k.replace("_", " ") if k == "moving_solids" else k for k, v in fields.items() if v is None]
    return "missing: " + ", ".join(gone) if gone else "unreadable values"


# ============================================================================== solid keys

class _KeyMap:
    """Maps the engine's pair names (a leaf path without a slot) to solid keys "@slot:path" seen in the same result.
    A name that matches no key, or several, is returned unchanged."""

    def __init__(self, keys=(), single_slot=None):
        self.by_path = {}
        self.single_slot = single_slot
        for k in keys:
            self.add(k)

    def add(self, k):
        if isinstance(k, str) and k.startswith("@") and ":" in k:
            self.by_path.setdefault(k.split(":", 1)[1], set()).add(k)

    def __call__(self, name):
        if not isinstance(name, str):
            return name
        if name.startswith("@") and ":" in name:
            return name
        hits = self.by_path.get(name)
        if hits and len(hits) == 1:
            return next(iter(hits))
        if not hits and self.single_slot is not None:
            return f"@{self.single_slot}:{name}"
        return name


def _keys_in(obj, out, depth=0):
    """Every string that looks like a solid key ("@N:path" or "@env:name") in obj (bounded walk)."""
    if depth > 12:
        return
    if isinstance(obj, str):
        if obj.startswith("@") and ":" in obj and " | " not in obj and "#" not in obj:
            out.add(obj)
    elif isinstance(obj, dict):
        for v in obj.values():
            _keys_in(v, out, depth + 1)
    elif isinstance(obj, list):
        for v in obj[:2000]:
            _keys_in(v, out, depth + 1)


# ============================================================================== the builder

def _unsupported(p, limit, lo, hi, kernel=bounds.Kernel()):
    """Why the certified bound of one ordinary row of result.pairs does not follow from that row, or None.

    An evaluated pair's bound is the least value of the lower-bound envelope of its own poses over the whole stroke
    (engine.PairSearch; so in all of 777 results looked at). A pair is left out only when the gap of the bounding boxes is
    above what the checker measures, or no face is that near; either is recorded with 4 decimals."""
    if "pruned" in p:
        gap = _num(_d(p["pruned"]).get("bounding_box_lower_bound_mm"))
        if gap is None:
            return "was left out without a bounding-box gap"
        return None if limit is not None and gap > limit - PRUNE_MM - CERT_MM else \
            f"was left out although its bounding boxes are only {bounds.plain(gap)} mm apart"
    bound, raw = _num(p.get("certified_lower_bound_mm")), _l(p.get("profile"))
    poses_ = [(float(r[0]), float(r[1])) for r in raw
              if isinstance(r, list) and len(r) == 2 and _num(r[0]) is not None and _num(r[1]) is not None]
    if bound is None:
        return "states no certified bound"
    if len(poses_) < 2 or len(poses_) != len(raw) or any(b[0] < a[0] for a, b in zip(poses_, poses_[1:])):
        return "has no readable list of evaluated poses"
    if limit is None or lo is None or hi is None:
        return "does not say over which stroke, and how far, it was measured"
    lo, hi = min(lo, hi), max(lo, hi)
    if poses_[0][0] > lo + 2 * ROUND_MM or poses_[-1][0] < hi - 2 * ROUND_MM:
        a, b, lo, hi = map(bounds.plain, (poses_[0][0], poses_[-1][0], lo, hi))
        return f"was evaluated from {a} to {b} mm only, not over the whole stroke ({lo} to {hi} mm)"
    least = min(b for _a, b in lower_bound_envelope(poses_, limit))
    if bound > least + CERT_MM:
        proves = bounds.text(max(bounds.least(least, line_off(limit, kernel)), 0))
        return f"states a certified bound of {bounds.plain(bound)} mm, but its poses prove {proves} mm"
    if not _same_num(_d(p.get("closest")).get("distance_mm"), min(b for _a, b in poses_), CERT_MM):
        return "states a closest approach that is not the closest of its poses"
    return None


class _Certificate:
    """Phase 17 (review rc1, W3): does the record of a check support what it certifies? The checker proves a bound for each
    pair and states the least of them as the margin of all. Everything that takes is in the result, so it is worked out
    again: every pair it selected, once; every pose from end to end; no bound above what its poses prove; the closest record
    that of its own pair. A copy with a pair, a bound or a part of a profile missing kept its certified margin until then.

    This is asked of the results of this Workbench's own runs, as they were written. Of any other file nothing is certified
    (FOREIGN): a copy that was edited in all the places that belong together has no gap to be found.

    `rows`: {index in result.pairs: why its bound is not supported}; `why`: why nothing is certified for all pairs together;
    `margin_mm`: the least margin of all pairs as the checker works it out, when every one of them is PASS and supported;
    `low`, `least_mm`: what is proven, of the distance of each pair (exact decimals) and of the margin of all (bounds.py)."""

    def __init__(self, rows, names, selected, counted):
        """`rows`: the readable ones; `selected`: (moving solids, others) of the checker's own selection, `counted`: how many
        pairs its coverage says it evaluated and left out."""
        self.rows, self.low, self.why, self.margin_mm, self.least_mm = {}, {}, [], None, None
        known = all(isinstance(x, int) and not isinstance(x, bool) for x in (*selected, *counted))
        n, left_out = selected[0] * selected[1] if known else None, sum(1 for p in rows if self._left_out(p))
        if not known:
            self.why.append("the result does not say how many pairs it checked")
        elif len(rows) != n:
            self.why.append(f"the result lists {len(rows)} of the {n} pairs it checked" if len(rows) < n else
                            f"the result lists {len(rows)} pairs, but checked {n}")
        elif (len(rows) - left_out, left_out) != tuple(counted):
            self.why.append(f"the result lists {len(rows) - left_out} evaluated pairs and {left_out} left out, but counts "
                            f"{counted[0]} and {counted[1]}")
        elif len(set(names)) != n or len({a for a, _b in names}) != selected[0]:
            self.why.append("the result lists a pair twice, and so not every pair it checked")

    @staticmethod
    def _left_out(p):
        return "pruned" in p or p.get("pruned_bound_mm") is not None

    def _all(self, margins, passed):
        """`margins`: [(margin as the checker works it out, what is proven of it, exact), ...]; (-inf, None): a pair has none"""
        if not self.why and margins and passed:
            self.margin_mm = round(min(m for m, _p in margins), 6)
            self.least_mm = None if any(p is None for _m, p in margins) else bounds.down(min(p for _m, p in margins))

    def _row(self, i, names, why):
        self.rows[i] = why
        self.why.append(f"{_names(names)} {why}")

    @classmethod
    def moves(cls, res, kernel):
        """Of a straight-line check (check.py): insertion, mating, move, tool approach."""
        raw = _l(res.get("pairs"))
        rows = [p for p in raw if isinstance(p, dict)]
        sel, cov, sk = _d(res.get("selection")), _d(res.get("coverage")), _d(res.get("stroke"))
        req, reach = _d(res.get("requirement")), _num(_d(res.get("settings")).get("margin"))
        c = cls(rows, [(p.get("moving"), p.get("obstacle")) for p in rows], (len(_l(sel.get("moving"))), sel.get("obstacles")),
                (cov.get("pairs_evaluated"), cov.get("pairs_pruned")))
        margins, passed, own = [], True, []
        for i, p in enumerate(raw):
            if not isinstance(p, dict):
                continue
            passed = passed and p.get("status") == "PASS"
            if p.get("allowed_contact"):                       # its own certificate; a declared stop has no margin
                m = _d(p.get("mating"))
                if p["allowed_contact"] == "usb_mating":
                    v = _num(m.get("seat_distance_mm" if m.get("certificate") == "separated" else "lateral_fit_mm"))
                    if v is not None:
                        c.low[i] = bounds.least(v, bounds.SIX, kernel.distance(v))
                    margins.append((float("-inf") if v is None else v, c.low.get(i)))
                continue
            q = _num(p.get("requirement_mm"))
            q = _num(req.get("min_clearance_mm")) if q is None else q
            limit = exact_limit(q, _num(req.get("band_mm")), reach)
            why = _unsupported(p, limit, _num(sk.get("start_travel_mm")), _num(sk.get("end_travel_mm")), kernel)
            if why:
                c._row(i, [p.get("moving"), p.get("obstacle")], why)
            else:
                v = _num(_d(p.get("pruned")).get("bounding_box_lower_bound_mm") if "pruned" in p else p.get("certified_lower_bound_mm"))
                low = bounds.least(v, bounds.FOUR, kernel.box) if "pruned" in p else min(
                    bounds.least(v, bounds.SIX, kernel.distance(limit)), bounds.least(limit, kernel.box))
                c.low[i] = max(low, bounds.dec(0))
                margins.append((v - q, bounds.least(c.low[i], q)))
            if "pruned" not in p:
                own.append(p)
        ca = _d(res.get("closest_approach"))
        near = [_num(_d(p.get("closest")).get("distance_mm")) for p in own]
        if own and None not in near:
            if not _same_num(ca.get("distance_mm"), min(near), CERT_MM):
                c.why.append("the closest approach of the result is not the closest of its pairs")
            elif not any(_same_num(ca.get("certified_lower_bound_mm"), p.get("certified_lower_bound_mm"), CERT_MM) for p in own
                         if (p.get("moving"), p.get("obstacle")) == (ca.get("moving"), ca.get("obstacle"))):
                c.why.append(f"the closest approach states a certified bound of {_num(ca.get('certified_lower_bound_mm'))} mm, "
                             "which is not its pair's own")
        c._all(margins, passed)
        return c

    @classmethod
    def static(cls, res, kernel):
        """Of a static clearance (project.py _static_result): exact distances, so each is its own bound."""
        raw = _l(res.get("pairs"))
        rows = [p for p in raw if isinstance(p, dict)]
        cov, req, names = _d(res.get("coverage")), _d(res.get("requirement")), [(p.get("a"), p.get("b")) for p in rows]
        n = cov.get("pairs") if len({a for a, _b in names}) * len({b for _a, b in names}) == len(rows) else None
        c = cls(rows, names, (len({a for a, _b in names}), len({b for _a, b in names})), (cov.get("evaluated"), cov.get("pruned")))
        if not c.why and n != len(rows):
            c.why.append(f"the result lists {len(rows)} of the {cov.get('pairs')} pairs it checked")
        margins, passed = [], True
        for i, p in enumerate(raw):
            if not isinstance(p, dict):
                continue
            passed = passed and p.get("status") == "PASS"
            q = _num(p.get("requirement_mm"))
            q = _num(req.get("min_clearance_mm")) if q is None else q
            left = p.get("pruned_bound_mm") is not None
            v = _num(p.get("pruned_bound_mm") if left else p.get("distance_mm"))
            if v is None or q is None:
                c._row(i, names[rows.index(p)], "states no distance")
            elif left and v < q + (_num(req.get("band_mm")) or 0.0):
                c._row(i, names[rows.index(p)], f"was left out although its bounding boxes are only {bounds.plain(v)} mm apart")
            else:
                c.low[i] = max(bounds.least(v, bounds.SIX, kernel.box if left else kernel.distance(v)), bounds.dec(0))
                margins.append((v - q, bounds.least(c.low[i], q)))          # 6 decimals, left out or not
        near = [_num(p.get("distance_mm")) for p in rows if p.get("pruned_bound_mm") is None]
        if near and None not in near and not _same_num(_d(res.get("closest")).get("distance_mm"), min(near), CERT_MM):
            c.why.append("the closest approach of the result is not the closest of its pairs")
        c._all(margins, passed)
        return c


def _names_it(x, names):
    """Is one of these names a text anywhere in a record?"""
    if isinstance(x, dict):
        return any(_names_it(v, names) for v in x.values())
    return any(_names_it(v, names) for v in x) if isinstance(x, list) else x in names if isinstance(x, str) else False


class _Builder:
    def __init__(self, obj, path=None, sha256=None, origin=None, proof=None, current=True):
        self.obj = obj
        self.current = current
        self.path = path
        self.sha = sha256
        self.zeros, self.advice = {}, {}                    # of the check at hand (advise): {a sentence of the checker: the one that holds}, and {place of a sentence: what stands for it}
        self.own = origin == "run"                          # is it, byte for byte, what a run of this Workbench wrote?
        self.proof, self.searched, self.kernel = _d(proof), False, bounds.Kernel(proof)
        self.about(None)
        self._certs = {}                                    # id of a raw result -> its _Certificate, or None
        self.findings, self.motions, self.unsupported, self.warnings = [], [], [], []
        self.part_status, self.groups, self.stages = [], [], []
        self.comparison = None
        self.replay = None
        self.verdict = {"overall": "ERROR"}
        self.inputs, self.project, self.tool = [], None, None
        self.kind, self.kind_inferred = None, False
        self._ids = set()
        self._rows = {}                                     # motion id -> (its pair rows, stroke start): locations bind here

    # ---- bookkeeping ------------------------------------------------------------------------
    def unsupported_(self, code, message, json_path):
        self.unsupported.append({"code": code, "message": message, "json_path": json_path})

    def warn(self, text):
        if text not in self.warnings:
            self.warnings.append(text)

    def _uid(self, base):
        i, out = 1, base
        while out in self._ids:
            i += 1
            out = f"{base}#{i}"
        self._ids.add(out)
        return out

    def verdict_of(self, raw, json_path, *, not_run=False, what="verdict"):
        v = map_verdict(raw, not_run=not_run)
        if v == "ERROR":
            self.unsupported_("verdict_unreadable",
                              f"{what}: {json.dumps(raw)} is not PASS, FAIL or INCONCLUSIVE; shown as ERROR",
                              json_path)
        return v

    def add_finding(self, f):
        f["id"] = self._uid(f["id"])
        if not isinstance(f.get("kind"), str):
            f["kind_raw"] = f.get("kind")
            f["kind"] = "unknown"
        if not isinstance(f.get("headline"), str):
            f["headline"] = str(f.get("headline"))
        if not isinstance(f.get("requirement_id"), str):
            f["requirement_id"] = str(f.get("requirement_id"))
        # the checker's own summary and claims repeat its certified values as text: given only where the values are
        if not self.trusted or _d(f.get("margin")).get("proved_withheld"):
            f.pop("lines", None)
            f.pop("claims", None)
            if _SAYS_PROVEN.search(f["headline"]):
                f["headline"] = f"{f['requirement_id']}: {f.get('verdict_raw')}"
        f["headline"] = statements.halves(self.say(f["headline"]))
        for k in ("lines", "claims"):                                        # (a basis is the user's own text)
            if isinstance(f.get(k), list):
                f[k] = [x if isinstance(x, str) and x.startswith("basis: ") else self.say(x) for x in f[k]]
        if f.get("coverage"):                                                # (the same row of the record that the finding's `coverage` is made from)
            f["headline"] = scope.claim(f["headline"], f["coverage"])
            for k in ("lines", "claims"):
                if isinstance(f.get(k), list):
                    f[k] = [scope.claim(x, f["coverage"]) for x in f[k]]
        if self.searched and _num(_d(f.get("margin")).get("value_mm")) is not None:
            f["margin"] = dict(f["margin"], upper_bound=True, searched=True, searched_note=self.why)
        for k in ("reasons", "parts", "faces"):
            f.setdefault(k, [])
        steps = next_steps(f)
        if steps and not f.get("next_steps"):                                # (a single rule's result has a list of its own)
            f["next_steps"] = steps
        f["parts"] = _unique([p for p in f["parts"] if isinstance(p, str)])
        seen, faces = set(), []
        for fc in f["faces"]:
            k = (fc.get("solid"), fc.get("face_index"), fc.get("role"))
            if k not in seen:
                seen.add(k)
                faces.append(fc)
        f["faces"] = faces
        self.findings.append(_drop_none(f))
        return self.findings[-1]

    def add_motion(self, m):
        m["id"] = self._uid(m["id"])
        _mark_overlaps(m)
        if not self.trusted:
            self._certify_nothing(m)
        self.motions.append(_drop_none(m))
        if self.searched:                                      # what the kernel found: the parts may be closer than that
            for x in (*self.motions[-1].get("events", []), self.motions[-1].get("worst"), self.motions[-1].get("limiting")):
                if x and (x.get("distance_mm") is not None or x.get("worst_observed_mm") is not None):
                    x.update(upper_bound=True, searched=True)
        return self.motions[-1]

    def error_finding(self, fid, code, message, json_path, kind="unknown", requirement_id=None, aspect="nominal"):
        self.unsupported_(code, message, json_path)
        return self.add_finding({"id": fid, "requirement_id": requirement_id or fid, "kind": kind, "verdict": "ERROR",
                                 "verdict_raw": None, "aspect": aspect, "headline": message,
                                 "reasons": [{"code": code, "status": "ERROR", "message": message,
                                              "json_path": json_path}],
                                 "json_path": json_path})

    # ---- entry --------------------------------------------------------------------------------
    def run(self):
        o = self.obj
        if not isinstance(o, dict):
            self.kind = None
            self.error_finding("unsupported", "result_kind_unsupported",
                               f"the file holds a JSON {type(o).__name__}, not a result object", "")
            return
        kind = o.get("kind")
        self.kind = kind if isinstance(kind, str) else None
        self.tool = o.get("tool") if isinstance(o.get("tool"), dict) else (
            {"name": o.get("tool"), "version": o.get("version")} if isinstance(o.get("tool"), str) else None)
        if kind == PROJECT_KIND:
            self.project_result()
        elif kind == COMPARISON_KIND:
            self.comparison_doc()
        elif kind == REPLAY_KIND:
            self.replay_doc()
        elif kind is None and "tool" in o and isinstance(o.get("holes"), list) and "verdict" in o:
            self.kind, self.kind_inferred = LEGACY_HOLES_KIND, True
            self.legacy_holes()
        elif kind is None and "tool" in o and isinstance(o.get("rule"), dict) and "verdict" in o:
            self.kind, self.kind_inferred = LEGACY_CHECK_KIND, True
            self.legacy_check()
        else:
            raw_v = o.get("verdict")
            self.verdict = {"overall": "ERROR", "raw": raw_v}
            self.error_finding("unsupported", "result_kind_unsupported",
                               f"result kind {kind!r} is not supported by the Workbench evidence adapter"
                               + (f" (its own verdict field reads {json.dumps(raw_v)[:80]})" if raw_v is not None
                                  else ""), "kind" if "kind" in o else "", kind=str(kind))
        self.scan_stages_and_nonsolid()
        _settle_stations(self.motions, self.findings)
        cases = {f.get("requirement_id"): f for f in self.findings if f.get("aspect") == "tolerance" and _d(f.get("where")).get("scenario")}
        for f in self.findings:                                              # the place of a check that only its tolerances break is that of its tolerance case, with the position on the way
            t, w = cases.get(f.get("requirement_id")), _d(f.get("where"))
            if t and f is not t and w.get("source") == "deciding row" and w.get("scenario") and set(_l(w.get("pair"))) == set(_l(t["where"].get("pair"))):
                f["where"] = dict(t["where"])

    def doc(self):
        src = {"path": self.path, "sha256": self.sha, "kind": self.kind}
        if self.kind_inferred:
            src["kind_inferred"] = True
        out = {"source": src, "tool": self.tool or {}, "verdict": self.verdict, "inputs": self.inputs,
               "findings": self.findings, "motions": self.motions, "unsupported": self.unsupported,
               "warnings": self.warnings, "adapter": ADAPTER, "precision": PRECISION}
        if self.project is not None:
            out["project"] = self.project
        if self.comparison is not None:
            out["comparison"] = self.comparison
        if self.replay is not None:
            out["replay"] = self.replay
        if self.part_status:
            out["part_status"] = self.part_status
        if self.groups:
            out["groups"] = self.groups
        if self.stages:
            out["stages"] = self.stages
        return out

    # ---- shared pieces ------------------------------------------------------------------------
    def reasons(self, rs, path, unit=None):
        out = []
        for i, r in enumerate(_l(rs)):
            rp = P(path, i)
            if isinstance(r, str):              # the holes engine lists codes as text ("H3:offset_violation")
                out.append({"code": r, "status": None, "message": r, "json_path": rp})
                continue
            if not isinstance(r, dict):
                self.unsupported_("reason_unreadable", f"reason is a {type(r).__name__}", rp)
                continue
            if not isinstance(r.get("code"), (str, type(None))) or not isinstance(r.get("message"), (str, type(None))):
                self.unsupported_("reason_unreadable", "the code or the message of this reason is no text", rp)
            e = {"code": _text(r.get("code")), "status": _text(r.get("status")), "message": self.say(statements.reason(r)),
                 "json_path": rp}
            for k in ("next_step", "stage", "pair", "alias", "tolerance", "datum", "rule", "moving", "obstacle"):
                if r.get(k) is not None:
                    e[k] = r[k]
            iv = _pair2(r.get("interval_deg")) or _pair2(r.get("interval_mm")) or _pair2(r.get("interval"))
            if iv is not None:
                e["interval"] = iv
            cr = _d(r.get("candidate_rebind"))
            if cr.get("command"):
                e["candidate_rebind"] = cr.get("command")
            out.append(e)
        return out

    def faces(self, fd, path, label_prefix=""):
        out = []
        if isinstance(fd, list):            # some lift-off records list contacts: [{moving_face, base_face, ...}]
            for i, x in enumerate(fd[:50]):
                out += self.faces(x, P(path, i), label_prefix)
            return out
        for k, v in _d(fd).items():
            if not isinstance(v, dict) or not isinstance(v.get("solid"), str):
                continue
            fi = v.get("face_index")
            if not isinstance(fi, int) or isinstance(fi, bool):
                continue
            role = FACE_ROLES.get(k, "other")
            lab = f"{label_prefix}{role} face {fi}" + (f" (member {v['member']})" if v.get("member") else "")
            out.append({"solid": v["solid"], "face_index": fi, "role": role, "label": lab,
                        "json_path": P(path, k)})
        return out

    def datums(self, dms, path):
        """Datum records (operations[].datums): copied, and their faces as FaceRoles. P11-E1: datums.py numbers faces
        from 0 (measured_on.face_index, candidates[].face_index), every other face reference from 1, so only these
        two get +1, with the raw value kept."""
        recs, faces = [], []
        for i, dm in enumerate(_l(dms)):
            if not isinstance(dm, dict):
                continue
            dp = P(path, i)
            recs.append(_drop_none({k: dm.get(k) for k in ("id", "kind", "role", "source", "status", "point_mm",
                                                           "direction", "normal", "message")} | {"json_path": dp}))
            cands = [(P(dp, "measured_on"), dm.get("measured_on"), "measured")]
            cands += [(P(dp, "candidates", k), c, "candidate") for k, c in enumerate(_l(dm.get("candidates")))]
            for fp, rec, what in cands:
                rec = _d(rec)
                fi = rec.get("face_index")
                if not isinstance(rec.get("solid"), str) or not isinstance(fi, int) or isinstance(fi, bool):
                    continue
                faces.append({"solid": rec["solid"], "face_index": fi + 1, "raw_face_index": fi, "role": "other",
                              "label": f"datum {dm.get('id')} ({dm.get('kind')}, {what})",
                              "index_note": DATUM_INDEX_NOTE, "json_path": P(fp, "face_index")})
        return recs, faces

    def where_from(self, w, path):
        w = _d(w)
        xyz = _vec3(w.get("xyz_mm")) or _vec3(w.get("base_xyz_mm")) or _vec3(w.get("point_on_obstacle")) \
            or _vec3(w.get("obstacle_xyz_mm"))
        if xyz is None:
            return None
        out = {"xyz_mm": xyz, "json_path": path}
        mv = _vec3(w.get("mover_xyz_mm")) or _vec3(w.get("moving_xyz_mm")) or _vec3(w.get("point_on_moving"))
        if mv is not None:
            out["mover_xyz_mm"] = mv
        if isinstance(w.get("plane"), str):
            out["section"] = {"label": w["plane"]}
        elif isinstance(w.get("plane"), dict):
            out["section"] = w["plane"]
        for k in ("at_stroke_mm", "at_s_mm", "at_t_mm", "at_deg", "how", "kind"):
            if w.get(k) is not None:
                out[k] = w[k]
        return out

    # ---- Phase 17 (contract P): which pair, decided once ----------------------------------------------
    @staticmethod
    def _describes(it, p):
        """Is requirement item `it` the one the checker wrote for the evaluated row `p`: the same names, and (for an ordinary
        pair) the same lowest distance at the same stroke position?"""
        parts = it.get("parts")
        if not isinstance(parts, list) or len(parts) != 2 or \
                [_tail(x) for x in parts] != [_tail(p.get("moving")), _tail(p.get("obstacle"))]:
            return False
        c = _d(p.get("closest"))
        if it.get("kind") != "pair" or _num(c.get("distance_mm")) is None:
            return True
        at = _num(_d(it.get("where")).get("at_stroke_mm"))
        return _same_num(it.get("value_mm"), c.get("distance_mm"), 2 * ROUND_MM) and \
            (at is None or _same_num(at, c.get("stroke_mm"), 2 * ROUND_MM))

    STRAIGHT = ("insertion", "usb_mating", "move", "tool_approach")

    def about(self, q):
        """What follows is about this check (None: about none). `trusted`: is what it certifies to be shown? Not in a file that is
        no unchanged run, and not where a second run, with every answer of the kernel proven, has another value: its bounds
        rest on what the kernel found (prove.py; `why`, `why_pair`: what is said instead)."""
        res = _d(_d(q).get("result")) or _d(_d(_d(q).get("requirement")).get("result"))
        # may a proven number in a text of this check rest on a record with 4 decimals? (a static check has none)
        self.coarse = _d(q).get("kind") != "clearance" and (not res or left_out_mm(res) is not None or bool(
            _d(q).get("tolerance") or _d(_d(q).get("requirement")).get("tolerance")))
        mine = () if q is None else (str(q.get("key")), str(q.get("id")))
        here = next((v for k, v in _d(self.proof.get("searched")).items() if k in mine), None)
        self.searched = here is not None
        self.trusted, self.why, self.why_pair = self.own, FOREIGN, FOREIGN_PAIR
        if self.own and self.current is not True:
            self.trusted, self.why, self.why_pair = False, TRIAL if self.current == "revision" else NOT_CURRENT.format(str(self.current or "not current").replace("_", " ")), NOT_CURRENT_PAIR
        elif self.own and self.proof.get("broken"):
            self.trusted, self.why, self.why_pair = False, BROKEN.format(self.proof["broken"]), BROKEN_PAIR
        elif self.own and q is not None and self.proof.get("error"):
            self.trusted, self.why, self.why_pair = False, NOT_KNOWN.format(self.proof["error"]), NOT_KNOWN_PAIR
        elif self.own and self.searched:
            open_ = next((v for k, v in _d(self.proof.get("undecided")).items() if k in mine), None)
            self.trusted, self.why, self.why_pair = (False, UNDECIDED.format(as_proven(open_, ANY_KERNEL)), UNDECIDED_PAIR) if open_ else (
                False, SEARCHED.format(few([k.split(":", 1)[-1] for k in here]) or "its parts"), SEARCHED_PAIR)
            if q.get("overall", q.get("verdict")) == "PASS" and not any(i in mine for i, _ in _l(self.proof.get("unproven"))):
                self.why += "; that the minimum is kept was proven in the second run"

    def certificate(self, res, kind):
        """The _Certificate of a raw result, worked out once; None for a kind whose record does not hold what that takes (a
        lift-off, slide or swing, a hole pattern): its certified values stand on the run record alone, as all of them do."""
        if id(res) not in self._certs:
            self._certs[id(res)] = (_Certificate.moves(res, self.kernel) if kind in self.STRAIGHT else
                                    _Certificate.static(res, self.kernel) if kind == "clearance" else None)
        return self._certs[id(res)]

    def proved(self, value, cert, path, margin=True):
        """(a certified margin, None) when the file is a run's own and its record supports it, else (None, why it is withheld)."""
        if value is None:
            return None, None
        if not self.trusted:
            self.warn(f"no certified value is shown: {self.why}")
            return None, self.why
        if cert is None:
            why = None
        elif cert.why:
            why = "; ".join(cert.why[:3]) + (f" and {len(cert.why) - 3} more" if len(cert.why) > 3 else "")
        else:
            why = None if _same_num(value, cert.margin_mm, CERT_MM) else \
                "it is not the least certified margin of the result's pairs" + (
                    f" ({cert.least_mm:f} mm)" if cert.least_mm is not None else ", not all of which are PASS"
                    if cert.margin_mm is None else ", one of which has none")
        if why:
            self.warn(f"certified margin withheld ({path}): {why}")
        return (None if why else value), why

    def say(self, text):
        """A text of the checker about this check, as_proven; without what it calls proven where nothing of the check is certified."""
        return as_proven(text, self.kernel, self.coarse) if self.trusted else bounds.unsaid(text, "(withheld)")

    def _stage(self, res):
        """([floor, ...], what the kernel may add to a distance, and to the bound of a search that was left out) for a lift-off, slide or
        swing (or one stage of it) and a hole pattern, whose record is no list of pairs. Every distance that such a bound rests on is
        at most its floor + band + 1 mm: 10 mm more than the floor is above that. A swing takes radii from the kernel, too."""
        req = _d(res.get("requirement"))
        floors = [f for f in map(_num, (req.get("min_clearance_mm"), _d(res.get("near_seat")).get("floor_mm"), res.get("floor_mm"),
                                        req.get("min_radial_clearance_mm"), req.get("max_offset_mm"))) if f is not None]
        off = self.kernel.distance(max([0.0, *floors]) + 10) + self.kernel.box
        return floors, off, off if "from_deg" in _d(res.get("path")) else self.kernel.box

    def least_bound(self, x, res):
        """A bound of a swing, a slide or a lift-off: what is proven of it, and of the searches in `res` that were left out."""
        if _num(x) is None:
            return None
        (_floors, off, out), v = self._stage(_d(res)), left_out_mm(res)
        low = bounds.least(x, bounds.SIX, off)
        return bounds.down(max(low if v is None else min(low, bounds.least(v, bounds.FOUR, out)), bounds.dec(0)))

    def least_margin(self, x, res, kind, others=True):
        """What is proven of a certified margin of a whole check (bounds.py): of a move or a static check it is worked out from each pair;
        else from the margin, and from the bounds of searches that were left out: the checker takes them as it wrote them, with
        4 decimals (review rc3, W1). `others`: is the margin about the other solids of the state, too?"""
        x, res = _num(x), _d(res)
        if x is None:
            return None
        cert = self.certificate(res, kind) if res else None
        if cert is not None and cert.least_mm is not None:
            return min(x, cert.least_mm)
        (floors, off, out), v = self._stage(res), left_out_mm(res if others else [w for k, w in res.items() if k != "others"])
        known = floors and (kind != "lift_off" or len(floors) > 1)
        low = bounds.least(x, bounds.SIX, max(map(bounds.again, floors)) if known else bounds.SIX, off)
        if v is not None or not res:
            low = min(low, bounds.least(v, bounds.FOUR, max(floors), out) if floors and v is not None else
                      bounds.least(x, bounds.FOUR, bounds.SIX, off))
        return bounds.down(low)

    def least_in_tolerance(self, x, tol, floor, band, kind):
        """The same of the margin over a whole tolerance range. The checker rounds it, and may have rounded the bound it is made of; a
        margin of more than band + 1 mm can rest on a cell that was left out, with 4 decimals. That of a hole pattern is worked out
        from two radii with 6 decimals and an offset with 5 in each direction, across an axis with 5 decimals."""
        if x is None:
            return None
        off = [bounds.SIX, self.kernel.distance((floor or 0.0) + 100)]
        if kind == "pcb_mounting":
            boxes = [_d(_d(_d(it).get("formula")).get("placement_box_mm")) for it in _l(_d(tol).get("items"))]
            most = max([abs(_num(v) or 0.0) for b in boxes for r in b.values() for v in _l(r)], default=0.0)
            off += [2 * bounds.SIX, "0.0000087", bounds.dec(most) * bounds.dec("0.0000302")]     # sqrt(3) * 5e-6; 2 * 3 * 5e-6 * most
        elif kind != "clearance":
            off += [bounds.SIX, self.kernel.box]
            if band is None or x > band + ENGINE_MARGIN_MM - 1e-3:
                off.append(bounds.FOUR)
        else:
            off.append(self.kernel.box)
        return bounds.down(bounds.least(x, *off))

    def _certify_nothing(self, m):
        """The motion of a file that is not an unchanged run: none of its certificates is repeated. What it measured stays,
        as recorded."""
        why = self.proved(1, None, m["json_path"])[1]
        m["tracks"]["certified"] = [iv for iv in m["tracks"]["certified"] if iv["kind"] != "proved_clear"]
        for k in ("envelopes", "envelope", "envelope_pair"):
            m["tracks"].pop(k, None)
        for x, k in [(m.get("limiting"), "proved_bound_mm"), (m.get("curve"), "bound_mm")] + [
                (e, "proved_bound_mm") for e in _l(m.get("events"))]:
            if _d(x).get(k) is not None:
                x[k], x["bound_withheld" if k == "bound_mm" else "proved_withheld"] = None, why
        m["certificate"] = {"complete": False, "why": [why], "foreign": True}

    def pair_rows(self, res, rp, keymap, items):
        """The rows of result.pairs with their identity, their own requirement and exact limit (module docstring,
        Motion.pairs). Solid keys come from the requirement's items when these describe the evaluated rows one by one (the
        checker writes both lists in one order); otherwise a name maps to the only key that carries it, and stays a bare
        name when several do."""
        req, settings = _d(res.get("requirement")), _d(res.get("settings"))
        floor, band, margin = _num(req.get("min_clearance_mm")), _num(req.get("band_mm")), _num(settings.get("margin"))
        raw = [(i, p) for i, p in enumerate(_l(res.get("pairs"))) if isinstance(p, dict)]
        evaluated = [p for _i, p in raw if "pruned" not in p]
        unsupported = dict(self.certificate(res, "move").rows) if self.trusted else dict.fromkeys(
            (i for i, _p in raw), self.why_pair)
        its = [it for it in _l(items) if isinstance(it, dict)]
        described = len(its) == len(evaluated) and all(self._describes(it, p) for it, p in zip(its, evaluated))
        keys = iter([it["parts"] for it in its] if described else [])
        rows = []
        low = self.certificate(res, "move").low
        for i, p in raw:
            ev = "pruned" not in p
            if p.get("allowed_contact"):                       # it touches at the end: its bound holds for a part of the way only
                unsupported.setdefault(i, BY_CONTACT)
            q = _num(p.get("requirement_mm"))
            q = floor if q is None else q
            prof = [(float(r[0]), float(r[1]), j) for j, r in enumerate(_l(p.get("profile")))
                    if isinstance(r, list) and len(r) == 2 and _num(r[0]) is not None and _num(r[1]) is not None]
            rows.append({"id": f"pairs[{i}]", "raw": p, "names": [p.get("moving"), p.get("obstacle")],
                         "pair": (list(next(keys)) if described and ev else
                                  [keymap(p.get("moving")), keymap(p.get("obstacle"))]),
                         "roles": [], "evaluated": ev, "contact": p.get("allowed_contact"), "status": p.get("status"),
                         "requirement_mm": q, "band_mm": band, "exact_up_to_mm": exact_up_to(q, band, margin, self.kernel),
                         "bound_mm": None if i in unsupported or i not in low else bounds.down(low[i]), "low": low.get(i),
                         "bound_withheld": unsupported.get(i),
                         "profile": prof, "json_path": P(rp, "pairs", i)})
        return rows

    @staticmethod
    def record_row(rows, rec, same, what):
        """(row, None), or (None, {code, message}): the row a top-level record (closest_approach, first_violation) was
        taken from. The ordered names must agree and then the row's own numbers (`same(row)`); a row is never chosen by its
        position or by one of the two names."""
        names = [rec.get("moving"), rec.get("obstacle")]
        named = [r for r in rows if r["names"] == names]
        hit = [r for r in named if same(r)]
        if len(hit) == 1:
            return hit[0], None
        if not named:
            return None, {"code": "pair_not_listed", "message": f"the {what} names the pair {_names(names)}, which this "
                                                                "result's pair table does not list"}
        if not hit:
            return None, {"code": "record_mismatch", "message": f"the {what} of {_names(names)} does not agree with that "
                                                                "pair's own record in this result"}
        return None, {"code": "pair_ambiguous", "message": f"{len(hit)} pairs of this result are named {_names(names)} and "
                      f"carry the numbers of the {what}: the result does not say which of them is meant"}

    @staticmethod
    def coverage_of(rows, cert):
        """How the ordinary pairs are covered (a declared stop or a mating pair may touch and is judged by its own
        certificate), and the least of their proven bounds. It is given only when every ordinary pair has one, evaluated or
        pruned, and the record holds every pair; the margin additionally needs every one of them to be PASS (as
        project._req_margin)."""
        own = [r for r in rows if not r["contact"]]
        ev = sum(r["evaluated"] for r in own)
        out = {"pairs": len(own), "evaluated": ev, "pruned": len(own) - ev, "contact_pairs": len(rows) - len(own),
               "complete": bool(own) and not cert.why and all(r["bound_mm"] is not None for r in own)}
        if out["complete"]:
            out["bound_mm"] = min(r["bound_mm"] for r in own)
            if all(r["status"] == "PASS" and r["requirement_mm"] is not None for r in own):
                out["margin_mm"] = bounds.down(min(bounds.least(r["low"], r["requirement_mm"]) for r in own))
        return out

    def limiting_curve(self, res, rp, rows, row, why, ca, lo, hi):
        """Motion.curve: the bound of the limiting record's own pair, or the reason why there is none."""
        cov = self.coverage_of(rows, self.certificate(res, "move"))
        out = {"role": "limiting", "available": False, "coverage": {"scope": "pair", **{k: cov[k] for k in (
            "pairs", "evaluated", "pruned", "contact_pairs")}}, "json_path": P(rp, "closest_approach")}

        def no(code, message):
            return {**out, "reason": {"code": code, "message": message}}
        if not ca:
            if cov["pairs"] and not cov["evaluated"]:
                least = f" (at least {proven_text(cov['bound_mm'])} mm)" if cov.get("bound_mm") is not None else ""
                return no("all_pairs_pruned", ("every ordinary pair was proven clear by its bounding box" if self.trusted else
                                               "the checker left every ordinary pair out") + least
                          + ": no pose was evaluated, so there is no limiting pair")
            return no("no_limiting_record", "the result records no closest approach"
                      + (": only pairs with declared contact were evaluated" if not cov["pairs"] and rows else ""))
        if row is None:
            return no(why["code"], why["message"])
        limit, prof = row["exact_up_to_mm"], [(a, b) for a, b, _j in row["profile"]]
        out.update(pair=row["pair"], pair_id=row["id"], floor_mm=row["requirement_mm"], band_mm=row["band_mm"],
                   exact_up_to_mm=limit, bound_mm=row["bound_mm"], bound_withheld=row["bound_withheld"],
                   json_path=P(row["json_path"], "profile"))
        if not self.trusted:
            return no("not_certified", self.why)
        if len(prof) < 2:
            return no("no_profile", f"the result records no evaluated profile for the limiting pair {_names(row['names'])}")
        if limit is None:
            return no("search_distance_unknown", "the result does not record how far the checker measured exactly, so no bound "
                                                 "can be drawn from its distances")
        if not any(_same_num(a, ca.get("travel_mm")) and _same_num(b, ca.get("distance_mm")) for a, b in prof):
            return no("record_mismatch", f"the closest approach of {_names(row['names'])} is not a pose of that pair's "
                                         "evaluated profile")
        off = line_off(limit, self.kernel)
        out.update(available=True, envelope=certified_line(prof, limit, self.kernel), covers=[prof[0][0], prof[-1][0]],
                   established=not above(_num(ca.get("distance_mm")), limit), lowered_mm=float(off),
                   note="what this pair's evaluated profile proves (1 mm/mm bound between consecutive poses, distances clipped to "
                        f"{proven_text(limit)} mm, the most the checker measures exactly for this pair), {off:f} mm below the recorded "
                        "values, because these are rounded to 6 decimals; it says nothing about any other pair")
        if not out["established"]:
            out["message"] = (f"every distance the result records is above {proven_text(limit)} mm, the most the checker measures "
                              "exactly: which pair and pose are closest is not established")
        ends, tail = (min(lo, hi), max(lo, hi)), max(prof[0][0] - min(lo, hi), max(lo, hi) - prof[-1][0])
        if tail > 1e-6:
            out.update(partial=True, partial_note="the record of this pair ends there (an evaluation failure ends the search, and "
                                                  "a record can have been cut)")
        elif tail > 1e-9:
            out.update(partial=True, partial_note=f"the checker records stations with 6 decimals, and the stroke is {tail:.2g} mm "
                                                  f"longer ({ends[0]:.10g} to {ends[1]:.10g} mm): the bound says nothing about "
                                                  "that last piece")
        return out

    @staticmethod
    def _recorded_points(row, start):
        """Every location the checker recorded for one pair: (point on the obstacle, point on the mover, motion value,
        source). A suggested dimension names no mover point, and its pose only when it was measured on the overlap."""
        p = row["raw"]
        recs = [(_d(p.get("closest")), "closest")]
        for key in ("violations", "contact_intervals", "allowed_contacts"):
            recs += [(_d(_d(run).get("witness")), key) for run in _l(p.get(key))]
        for w, src in recs:
            yield w.get("point_on_obstacle"), w.get("point_on_moving"), _num(w.get("travel_mm")), src
        dim = _d(p.get("dimension"))
        at = _num(dim.get("measured_at_stroke_mm"))
        yield dim.get("xyz_mm"), None, None if at is None else start + at, "dimension"

    def bind_where(self, w, rows, start, pair=None, prefer=None):
        """A location with the pair and motion value it was recorded at. The checker's item locations can join the
        obstacle point of one pose (its suggested dimension) with the mover point of another; the points are looked up in the
        pair's own records and the mover's is kept only when both come from one of them. `prefer`: the row to take when
        several rows recorded the same obstacle point."""
        if not w or not w.get("xyz_mm"):
            return w
        out = {k: v for k, v in w.items() if k != "mover_xyz_mm"}
        hits = [(r, mv, val, src) for r in rows if pair is None or r["pair"] == list(pair)
                for xyz, mv, val, src in self._recorded_points(r, start) if _same_point(xyz, w["xyz_mm"], 1e-6)]
        at = _num(w.get("at_stroke_mm"))
        hits.sort(key=lambda h: (h[0]["id"] != prefer, not _same_point(h[1], w.get("mover_xyz_mm"), 1e-6),
                                 at is None or not _same_num(h[2], start + at, 1e-6)))
        if hits:
            r, mv, val, src = hits[0]
            out.update(pair=r["pair"], pair_id=r["id"], source=src, value=val)
            if _same_point(mv, w.get("mover_xyz_mm"), 1e-6):
                out["mover_xyz_mm"] = w["mover_xyz_mm"]
        elif pair is not None:
            out.update(pair=list(pair), value=None if at is None else start + at)
            if w.get("mover_xyz_mm") is not None:
                out["mover_xyz_mm"] = w["mover_xyz_mm"]
        elif w.get("mover_xyz_mm") is not None:
            out["mover_xyz_mm"] = w["mover_xyz_mm"]
        return _drop_none(out)

    def items(self, its, path, res=None, kind=None, half="items"):
        out, cert = [], self.certificate(res, kind) if res else None
        for i, it in enumerate(_l(its)):
            if not isinstance(it, dict):
                continue
            ip = P(path, i)
            e = {"key": it.get("key"), "kind": it.get("kind"), "label": it.get("label"), "status": it.get("status"),
                 "parts": [p for p in _l(it.get("parts")) if isinstance(p, str)],
                 "value_mm": it.get("value_mm"), "requirement_mm": it.get("requirement_mm"),
                 "margin_mm": it.get("margin_mm"), "margin_proved_mm": it.get("margin_proved_mm"),
                 "margin_kind": it.get("margin_kind"), "json_path": ip,
                 "correction": enough.shown(self.advice[half, i]) if (half, i) in self.advice else it.get("correction")}
            s = statements.hole({"kind": "pcb_mounting", "result": res, "items": its}, it)[0] if it.get("kind") == "hole" else None
            if s:                                                                          # its three numbers of one row, and which quantity they are
                mm = s["unit"] == "mm" and s["difference"] is not None
                e.update(quantity=s["quantity"], sense=s["sense"], value_mm=s["value"] if mm else None, requirement_mm=s["limit"] if mm else None,
                         margin_mm=s["difference"] * (1 if s["side"] == "spare" else -1) if mm else None)
            if it.get("kind") != "hole" and _num(it.get("value_mm")) is not None:
                e["overlap"] = overlaps.of(_d(res), it.get("parts"), it["value_mm"])
            if e["margin_proved_mm"] is not None:
                why, low = (self.why, None) if not self.trusted else self._item_proof(it, _num(e["margin_proved_mm"]), _d(res), kind, cert)
                e["margin_proved_mm"] = low
                if why:
                    e["margin_proved_withheld"] = why
            if e["margin_kind"] == "at_least" and not self.trusted:
                e["value_mm"] = e["margin_mm"] = None
                e["margin_proved_withheld"] = self.why
            w = self.where_from(statements.place({"result": res}, it)[0], P(ip, "where"))          # (of one row: the depth of an overlap has a station of its own)
            if w:
                e["where"] = w
            if not self.trusted and isinstance(e["label"], str):
                e["label"] = e["label"].replace(", proved clear without evaluation", ", left out by the checker")
            for k in ("offset_mm", "max_offset_mm", "floor_mm", "stage", "member", "base_member", "allowance",
                      "solids", "note", *(["certificate"] if self.trusted else [])):
                if it.get(k) is not None:
                    e[k] = it[k]
            out.append(_drop_none(e, keep=("margin_mm", *(["overlap"] if "overlap" in e else []))))
        return out

    def _item_proof(self, it, x, res, kind, cert):
        """(why the certified margin `x` of one item does not follow from its own pair's row, or None; what is proven of it). A declared
        contact has a certificate of its own, which the item only repeats."""
        if x is None:
            return "it is not a number", None
        if it.get("kind") != "pair":
            if cert is not None:                                                            # a plug in its receptacle: a distance
                return None, bounds.down(bounds.least(x, bounds.SIX, self.kernel.distance(x)))
            if it.get("kind") != "pruned_obstacles":                                        # a seat, a guide, a hinge: its own searches
                return None, self.least_margin(x, res, kind, others=False)
        if cert is None:                                                                    # one search, or those that were left out
            _floors, off, out = self._stage(res)
            step, off = (bounds.FOUR, out) if it.get("kind") != "pair" else (bounds.SIX, off)
            return None, bounds.down(bounds.least(x, step, bounds.again(_num(it.get("requirement_mm"))), off))
        moves = "stroke" in res
        for i, p in enumerate(_l(res.get("pairs"))):
            if not isinstance(p, dict) or cert._left_out(p) or not (self._describes(it, p) if moves else (
                    it.get("parts") == [p.get("a"), p.get("b")])):
                continue
            q = _num(p.get("requirement_mm"))
            bound = _num(p.get("certified_lower_bound_mm" if moves else "distance_mm"))
            if cert.rows.get(i):
                return "its pair " + cert.rows[i], None
            if bound is not None and q is not None and i in cert.low and _same_num(x, bound - q, CERT_MM):
                return None, min(x, bounds.down(bounds.least(cert.low[i], q)))
            return "it is not what its pair's certified bound gives", None
        return "the result does not list its pair", None

    def margin(self, m, items, path, res=None, kind=None):
        """The requirement's margin block. `proved_mm` is the checker's own minimum over every pair (project._req_margin), when
        the file is a run's own and its record supports it; else `proved_withheld` says why not (certificate(), proved()).
        A lift-off's seat item states the local value and floor next to a margin that may be the clear segment's: value,
        requirement and margin are then all given for the stage the margin belongs to (`stage`). `basis` "suggested_change"
        marks a FAIL margin that is the checker's needed change (overlap plus requirement), not value minus requirement."""
        m = _d(m)
        if not m or all(m.get(k) is None for k in ("margin_mm", "margin_proved_mm", "value_mm")):
            return None
        it = _d(next((x for x in _l(items) if isinstance(x, dict) and x.get("key") == m.get("item")), None)
                if m.get("item") is not None else None)
        board, k = statements.hole({"kind": kind, "result": res, "items": items}) if kind == "pcb_mounting" else (None, None)
        if board and k is not None and k < len(_l(items)):
            it = _d(items[k])
            m = {**m, "item": it.get("key"), "label": it.get("label")}
        kind_ = m.get("margin_kind") or it.get("margin_kind")
        value, need, got, stage, basis = m.get("value_mm"), m.get("requirement_mm"), m.get("margin_mm"), None, None
        if board:                                                                  # all three of the row that decides about the board, and which quantity they are
            if board["unit"] != "mm" or board["difference"] is None:
                return None
            value, need, got = board["value"], board["limit"], board["difference"] * (1 if board["side"] == "spare" else -1)
        if it.get("kind") == "seat_pair" and got is not None:
            local, clear, floor = it.get("local_margin_mm"), it.get("clear_segment_margin_mm"), _num(it.get("floor_mm"))
            if _same_num(got, local, 2 * ROUND_MM):
                stage = "near_seat"
            elif _same_num(got, clear, 2 * ROUND_MM) and floor is not None:
                stage, need, value = "clear_segment", floor, round(floor + float(clear), 6)
        elif None not in (_num(value), _num(need), _num(got)) and abs(value - need - got) > 4 * ROUND_MM:
            basis = "suggested_change" if got < 0 else None
        if kind_ == "at_least" and _num(got) is not None:                          # every pair was left out: a bound, no distance
            cert = self.certificate(res, kind) if res else None
            got = min(got, cert.least_mm) if cert is not None and cert.least_mm is not None else bounds.down(bounds.least(
                got, bounds.SIX if kind == "clearance" else bounds.FOUR, bounds.SIX, self.kernel.distance(got), self.kernel.box))
        proved, withheld = self.proved(m.get("margin_proved_mm"), self.certificate(res, kind) if res else None, path)
        proved = self.least_margin(proved, res, kind)
        if kind_ in ("at_least", "not_proven") and not self.trusted:                               # nothing was measured, and the bound is not certified
            value, got, withheld = None, None, withheld or self.why
        pair, over = it.get("parts") if len(_l(it.get("parts"))) == 2 else None, {}
        if pair and _num(value) is not None and it.get("kind") != "hole":
            depth = next((_num(_d(p.get("dimension")).get("overlap_mm")) for p in map(_d, _l(_d(res).get("pairs"))) if overlaps.same_pair(overlaps._pair(p), pair) and _d(p.get("dimension"))), None)
            over = {"overlap": overlaps.of(_d(res), pair, value), **({"overlap_mm": depth} if depth and depth > 0 else {})}
        return _drop_none({"value_mm": value, "requirement_mm": need, "margin_mm": got, **over, **({"quantity": board["quantity"], "sense": board["sense"]} if board else {}),
                           "proved_mm": proved, "proved_withheld": withheld, "kind": kind_, "item": m.get("item"),
                           "label": m.get("label"), "stage": stage, "basis": basis, "json_path": path, "pair": pair}, keep=("overlap",) if over else ())

    def coverage(self, q, state=None, motion=None, result=None):
        """`coverage` of a finding: the solids that the check was made against, and the present ones that it left out (scope.py: from the record of the check, never from the list of what was there)."""
        there = _d(state).get("present")
        c = scope.view(q, there if isinstance(there, list) else None, self.obj if result is None else result)
        if c["against"] is None and _l(_d(motion).get("pairs")):                      # a record without its roles: the pairs that it holds are what was looked at
            c["against"] = _unique([x for p in motion["pairs"] for x in _l(p.get("pair")) if x not in _l(motion.get("moving"))])
        return c

    def said(self, q, kind, param=None):
        """`statements` of a finding (statements.py): the deciding row first, each from one row of the result; nobody puts a value of one row beside a place of another."""
        res = _d(_d(q).get("result"))
        rule, margin = _d(res.get("requirement")), _num(_d(res.get("settings")).get("margin"))
        some = statements.of(q, kind, param, lambda limit: exact_limit(limit, _num(rule.get("band_mm")), margin))
        for s in some:
            if self.searched and s["quantity"] == "gap" and s["value"]:
                s["at_most"] = True                                                  # what the kernel found: the parts may be closer
            if s["at_least_mm"] is not None:                                         # a proven number is given only where the result is certified, and no higher than it is
                s["at_least_mm"] = self.least_bound(s["at_least_mm"], res) if self.trusted else None
            if isinstance(s["scenario"], dict):
                s["scenario"] = self._variation_text(s["scenario"])
        return some

    @staticmethod
    def said_of_cases(q, tol):
        """The same for the worst tolerance case that was checked, with the case in words."""
        return [{**s, "scenario": None if s["scenario"] is None else _d(_tolerance_case(s["scenario"], None)).get("text")} for s in statements.of_tolerance(q, _d(tol))] if tol else []

    def advise(self, q, step=None, rule=False):
        """What the checker's sentences of one check become, each by its own pair (enough.py). Another check can have the same sentence and need another amount."""
        finals = enough._finals(q, opening=step, rule=rule)
        self.zeros = {a: enough.bare(b) for a, b in (enough.fixes(q, opening=step) if not rule else enough.all_of(q["result"])).items() if enough.bare(b) != a}
        self.advice = {x["at"]: x for x in finals}

    def told_lines(self, lines):
        """The checker's lines, with what the record shows where they say "overlap" of a distance of 0."""
        out = [statements.halves(statements.measured(x)) for x in _l(lines) if isinstance(x, str)]
        return [enough.of_the_pair(enough.replaced(x, self.zeros), self.obj) for x in out] or None

    def change_from_items(self, items, path, verdict, named=None, half="items"):
        """The correction of the pair that the finding names (`named`: the key of its margin's item); of another one only when that has none, and `item` says of which."""
        if verdict != "FAIL":
            return None
        for i, it in sorted(enumerate(_l(items)), key=lambda x: not (isinstance(x[1], dict) and named is not None and x[1].get("key") == named)):
            if isinstance(it, dict) and it.get("status") == "FAIL" and isinstance(it.get("correction"), str):
                return {"text": enough.bare(self.advice[half, i]["text"]) if (half, i) in self.advice else it["correction"], "item": it.get("key"), "json_path": P(path, i, "correction")}
        return None

    def add_changes(self, f, path, res=None, motion=None, items=None, half="items"):
        """`changes`: what would help, for every place of the check that fails, in the order of the result, and `changes_note`, how
        they relate (Phase 19, request of the interface: `change` is the first one alone, and who followed it still had the others). How much is
        enough for a PASS says motioncheck/enough.py, for each pair by itself (`advise`). The checker's own amount reaches the minimum, which passes nothing: its
        sentence is `checker_text`, and `text` names the amount that is enough wherever that is known (critic, second look, B)."""
        if f.get("verdict") != "FAIL":
            return
        dims = [_d(p.get("dimension")) for p in map(_d, _l(_d(res).get("pairs"))) if _d(p.get("dimension")).get("text")]
        out, finals = [], {x["key"]: x for x in self.advice.values() if x["at"][0] == half}
        for it in items or f.get("items") or []:
            if it.get("status") != "FAIL":
                continue
            final = finals.get(it.get("key"))
            text, said = (enough.shown(final), final["said"]) if final else (it.get("correction") if isinstance(it.get("correction"), str) else None,) * 2
            parts, e = it.get("parts") or [], _d(final).get("entry") or {}
            c = _correction(said, next((d for d in dims if said == d["text"]), None) if said else None, parts)
            if e:
                c.update(direction=e["direction"], **({} if text == final["fit"] else {"checker_mm": None}))
                text = e["text"]
            elif text and enough.NOT_KNOWN in text:                          # neither an amount nor a direction is known for this pair
                c.update(checker_mm=None, direction=None)
            elif text and enough.DEEPER in text:                             # an amount that may not even reach the minimum: it is no amount to follow, and the sentence says why
                c.update(checker_mm=None)
            out.append({"item": it.get("key"), "label": str(it.get("label") or it.get("key") or "a place"), "pair": parts, "text": text, **c, "included_in": None,
                        "amount_mm": e.get("amount_mm"), "contains": e.get("contains"), "only_if": e.get("only_if"), "direction_vector": e.get("direction_vector"), "checker_text": enough.shown(final) if final else said,
                        "stretches": _stretches(motion, parts, it.get("requirement_mm"), f.get("band_mm")), **{k: it.get(k) for k in ("value_mm", "requirement_mm", "margin_mm", "overlap", "where")},
                        "json_path": it.get("json_path") or path})
        first = _d(_d(motion).get("first_failure"))
        for w in (w for c in out if set(c["pair"]) == set(_l(first.get("pair"))) for w in c["stretches"]):
            if w["from"] == first.get("value"):
                first.update(below_mm=w["below_mm"], about=_d(w["about"]).get("from"))
        if out:
            f["changes_note"] = _related(out)
            said = {c["checker_text"]: c["text"] for c in out if c["checker_text"] and c["text"] != c["checker_text"]}
            f["lines"] = [f"change: {said[x[8:]]}" if x.startswith("change: ") and x[8:] in said else x for x in f.get("lines") or []] or None
            if f.get("change") and f["change"].get("text") in said:
                f["change"]["text"] = said[f["change"]["text"]]
            for c in out:
                c["at"] = {"axis": c["at"][0], "mm": c["at"][1]} if c["at"] else None
            f["changes"] = out

    # ---- top-level metadata ----------------------------------------------------------------------
    def project_meta(self, o):
        pj = _d(o.get("project"))
        self.project = _drop_none({"name": pj.get("name"), "file": pj.get("file"), "sha256": pj.get("sha256"),
                                   "design_revision": o.get("design_revision")}, keep=("name", "file"))
        for i, inp in enumerate(_l(o.get("inputs"))):
            if isinstance(inp, dict):
                self.inputs.append(_drop_none({"slot": inp.get("slot"), "role": inp.get("role"),
                                               "file": inp.get("file"), "sha256": inp.get("sha256"),
                                               "solids": inp.get("solids"),
                                               "placement_check_ok": inp.get("placement_check_ok"),
                                               "json_path": P("inputs", i)}))
                if inp.get("placement_check_ok") is False:
                    self.warn(f"input slot {inp.get('slot')} ({inp.get('file')}): placement cross-check not ok "
                              f"(inputs[{i}].placement_check_ok)")

    def part_problems(self, o):
        for i, pt in enumerate(_l(o.get("parts"))):
            if not isinstance(pt, dict):
                self.unsupported_("part_unreadable", f"parts[{i}] is a {type(pt).__name__}, not an object",
                                  P("parts", i))
                continue
            status, ident = pt.get("status"), pt.get("identity")
            code = PART_PROBLEM.get(status) or IDENTITY_PROBLEM.get(ident)
            solids = _node_records(pt.get("nodes"))
            e = _drop_none({"alias": pt.get("alias"), "status": status, "identity": ident, "code": code,
                            "message": private.runs(pt.get("message")), "next_step": private.runs(pt.get("next_step")),
                            "candidates": pt.get("candidates") or None, "nodes": solids or None,
                            "json_path": P("parts", i)})
            self.part_status.append(e)
            if code:
                self.warn(f"{code}: part {pt.get('alias')}: {pt.get('message') or status} (parts[{i}])")
            elif ident in ("changed", "moved"):
                self.warn(f"part {pt.get('alias')}: identity {ident}: {pt.get('message') or ''} (parts[{i}])".strip())
        for i, g in enumerate(_l(o.get("groups"))):
            if not isinstance(g, dict):
                continue
            e = _drop_none({"group": g.get("group"), "status": g.get("status"), "code": g.get("code"),
                            "identity": g.get("identity"), "solids": g.get("solids"), "message": g.get("message"),
                            "members": [_drop_none({"alias": m.get("alias"), "status": m.get("status"),
                                                    "identity": m.get("identity"), "solids": m.get("solids")})
                                        for m in _l(g.get("members")) if isinstance(m, dict)],
                            "problems": g.get("problems") or None, "json_path": P("groups", i)})
            self.groups.append(e)
            if g.get("status") != "matched" or g.get("code") or g.get("problems"):
                self.warn(f"{g.get('code') or 'group_problem'}: group {g.get('group')}: {g.get('message')} "
                          f"(groups[{i}])")

    def scan_stages_and_nonsolid(self):
        """Stages with status "not_run" and non-solid occurrences anywhere in the result (bounded walk)."""
        seen = 0

        def walk(o, path, depth):
            nonlocal seen
            if depth > 9 or seen > 400:
                return
            if isinstance(o, dict):
                st = o.get("status")
                if isinstance(st, str) and st.strip().lower().replace("-", "_") in ("not_run",) and path:
                    seen += 1
                    self.stages.append({"stage": path.rsplit(".", 1)[-1], "status": st, "json_path": path})
                    self.warn(f"stage not run: {path}")
                ns = o.get("non_solid_occurrences")
                if isinstance(ns, list) and ns:
                    seen += 1
                    self.warn(f"non_solid: {len(ns)} occurrence(s) with faces but no solid: "
                              f"{', '.join(str(x) for x in ns[:5])} ({P(path, 'non_solid_occurrences')})")
                for k, v in o.items():
                    if k in ("profile", "travel_bounds", "search_budget", "witnesses", "scenarios", "definition",
                             "semantic", "binding", "traces"):
                        continue
                    if isinstance(v, (dict, list)):
                        walk(v, P(path, k), depth + 1)
            elif isinstance(o, list):
                for i, v in enumerate(o[:500]):
                    if isinstance(v, (dict, list)):
                        walk(v, P(path, i), depth + 1)
        walk(self.obj, "", 0)

    # ============================================================================== project results
    def project_result(self):
        o = self.obj
        self.project_meta(o)
        self.part_problems(o)
        v = _d(o.get("verdict"))
        if not v:
            self.verdict = {"overall": self.verdict_of(o.get("verdict"), "verdict", what="project verdict")}
        else:
            self.verdict = {"overall": self.verdict_of(v.get("overall"), "verdict.overall", what="verdict.overall"),
                            "raw": v, "json_path": "verdict"}
            for k in ("nominal", "tolerance", "procedures"):
                if v.get(k) is not None:
                    self.verdict[k] = self.verdict_of(v.get(k), P("verdict", k), what=f"verdict.{k}")
        reqs = _l(o.get("requirements"))
        procs = _l(o.get("procedures"))
        for i, q in enumerate(reqs):
            qp = P("requirements", i)
            self.about(_d(q))
            try:
                self.requirement(q, qp)
            except Exception as e:  # noqa: BLE001 - an adapter problem is shown, never hidden as PASS
                self.error_finding(f"requirement:{_d(q).get('id') or i}", "adapter_error",
                                   f"{type(e).__name__}: {e}", qp, kind=str(_d(q).get("kind")))
        for i, pr in enumerate(procs):
            pp = P("procedures", i)
            try:
                self.procedure(pr, pp)
            except Exception as e:  # noqa: BLE001
                self.error_finding(f"procedure:{_d(pr).get('id') or i}", "adapter_error",
                                   f"{type(e).__name__}: {e}", pp, kind="procedure", aspect="procedure")
        if not reqs and not procs:
            ov = v.get("overall") if v else o.get("verdict")
            summ = _d(o.get("summary"))
            self.add_finding({
                "id": "project:setup", "requirement_id": "project", "kind": "project_setup",
                "verdict": map_verdict(ov), "verdict_raw": ov,
                "verdict_path": "verdict.overall" if v else "verdict", "aspect": "nominal",
                "headline": summ.get("headline") or f"project: {ov}",
                "lines": self.told_lines(summ.get("lines")),
                "reasons": self.reasons(o.get("reasons"), "reasons"), "json_path": ""})
        elif _l(o.get("reasons")):
            for r in self.reasons(o.get("reasons"), "reasons"):
                self.warn(f"project reason {r.get('code')} ({r.get('status')}): {r.get('message')}")
        # Phase 19: the bare command line says of its own result what is not proven of it (motioncheck/words.py); no run of the Workbench does
        measured = [str(r.get("id")) for r in map(_d, _l(_d(o.get("not_proven")).get("checks")))]
        if measured:
            self.warn(f"measured, and not proven, says the command line that wrote this result: {', '.join(measured[:6])}"
                      + (f" and {len(measured) - 6} more" if len(measured) > 6 else ""))
        cmp_ = o.get("comparison")
        if isinstance(cmp_, dict):
            if "error" in cmp_ and "requirements" not in cmp_:
                self.unsupported_("comparison_error", f"the comparison block carries an error: {cmp_.get('error')}",
                                  "comparison.error")
            else:
                self.comparison = self.comparison_view(cmp_, "comparison", own=o)

    # ---- one top-level requirement -----------------------------------------------------------------
    def requirement(self, q, qp):
        if not isinstance(q, dict):
            self.error_finding(f"requirement:{qp}", "requirement_unreadable", f"{qp} is not an object", qp)
            return
        rid = q.get("id") if isinstance(q.get("id"), str) else qp
        kind = q.get("kind")
        self.advise(q)
        evaluated = q.get("evaluated")
        res = _d(q.get("result"))
        summ = _d(q.get("summary"))
        items = self.items(q.get("items"), P(qp, "items"), res, kind)
        nominal_v = self.verdict_of(q.get("verdict"), P(qp, "verdict"), not_run=evaluated is False,
                                    what=f"requirement {rid} verdict")
        overall = {"raw": q.get("overall"), "json_path": P(qp, "overall")} if "overall" in q else None
        keymap = _KeyMap()
        ks = set()
        _keys_in(q.get("items"), ks)
        _keys_in(_d(q.get("record")).get("occurrences"), ks)
        for k in ks:
            keymap.add(k)
        motion = None
        if kind in ("insertion", "usb_mating") and res:
            moving = self.record_role_solids(q, ("moving", "plug"))
            if not moving:
                moving = [keymap(m) for m in _l(_d(res.get("motion")).get("moving"))]
            motion = self.engine_motion(res, P(qp, "result"), fid=f"requirement:{rid}:nominal",
                                        mid=f"motion:requirement:{rid}", moving=moving, keymap=keymap,
                                        param="travel", nominal_v=nominal_v, nominal_path=P(qp, "verdict"),
                                        witnesses=q.get("witnesses"), wpath=P(qp, "witnesses"),
                                        state=_whole_scene(), convention=_d(res.get("stroke")).get("note"),
                                        items=q.get("items"))
        f = {"id": f"requirement:{rid}:nominal", "requirement_id": rid, "kind": kind, "verdict": nominal_v,
             "verdict_raw": q.get("verdict"), "verdict_path": P(qp, "verdict"), "aspect": "nominal",
             "headline": summ.get("headline") or f"{rid} ({kind}): {q.get('verdict')}",
             "lines": self.told_lines(statements.lines(q, [x for x in _l(summ.get("lines")) if isinstance(x, str)])),
             "basis": q.get("basis"), "reasons": self.reasons(q.get("reasons"), P(qp, "reasons")),
             "margin": self.margin(q.get("margin"), q.get("items"), P(qp, "margin"), res, kind),
             "items": items or None, "evaluated": evaluated, "overall": overall, "json_path": qp,
             "change": self.change_from_items(q.get("items"), P(qp, "items"), nominal_v,
                                                  _d(_l(q.get("items"))[k]).get("key") if (k := statements.hole(q)[1]) is not None and k < len(_l(q.get("items"))) else _d(q.get("margin")).get("item")),
             "statements": self.said(q, kind, "travel" if motion else None), "coverage": self.coverage(q, None, motion), "band_mm": _band_of(q),
             "floor_mm": _num(_d(_d(q.get("definition")).get("requirement")).get("min_clearance_mm"))}
        if kind in ("insertion", "usb_mating") and res and f.get("change") is None and nominal_v == "FAIL":
            dim = _d(_d(res.get("summary")).get("dimension"))
            if isinstance(dim.get("text"), str):
                f["change"] = {"text": self.zeros.get(dim["text"], dim["text"]), "json_path": P(qp, "result", "summary", "dimension")}
        where = scope.holds(q) if motion else None                            # (a plug, a declared stop: the bound is not one of the parts that are to touch)
        if where and _d(f["margin"]).get("proved_mm") is not None:
            f["margin"]["proved_where"] = where
        self.fill_where_parts(f, q, qp, items, motion)
        if f.get("state") is None:
            f["state"] = _whole_scene()
        self.add_changes(f, qp, res, motion)
        self.add_finding(f)
        tol = q.get("tolerance")
        if isinstance(tol, dict) or q.get("tolerance_skipped"):
            self.tolerance_finding(q, qp, rid, kind, tol, overall, motion)

    def tolerance_finding(self, q, qp, rid, kind, tol, overall, motion):
        tp = P(qp, "tolerance")
        tol = _d(tol)
        skipped = bool(q.get("tolerance_skipped")) and not tol
        raw = tol.get("verdict")
        v = self.verdict_of(raw, P(tp, "verdict"), not_run=skipped, what=f"requirement {rid} tolerance verdict") \
            if (tol or not skipped) else "NOT_RUN"
        we, pr = _d(tol.get("worst_evaluated")), _d(tol.get("proved"))
        said = self.said_of_cases(q, tol)
        fixed = _d(we.get("lower_margin_not_affected_by_tolerances")) if said and said[0]["row"] == statements.FIXED else {}      # the pair that decides in every case has no tolerance of its own
        margin = None
        if we.get("margin_mm") is not None or pr.get("margin_lower_bound_mm") is not None:
            proved, withheld = self.proved(_num(pr.get("margin_lower_bound_mm")), None, P(tp, "proved"))
            req = _d(_d(q.get("result")).get("requirement"))
            proved = self.least_in_tolerance(proved, tol, _num(req.get("min_clearance_mm")), _num(req.get("band_mm")), kind)
            margin = _drop_none({"margin_mm": (fixed or we).get("margin_mm"), "proved_mm": proved, "proved_withheld": withheld,
                                 "kind": "worst_checked_scenario", "item": (fixed or we).get("item"),
                                 "proved_complete": pr.get("complete"), "json_path": P(tp, *(["worst_evaluated"] if not fixed else statements.FIXED.split(".")[1:]))})
        reasons = self.reasons(tol.get("reasons"), P(tp, "reasons"))
        if skipped:
            reasons.append({"code": "tolerance_skipped", "status": None,
                            "message": "the tolerance analysis was switched off (--no-tolerance)",
                            "json_path": P(qp, "tolerance_skipped")})
        f = {"id": f"requirement:{rid}:tolerance", "requirement_id": rid, "kind": kind, "verdict": v,
             "verdict_raw": raw, "verdict_path": P(tp, "verdict") if not skipped else P(qp, "tolerance_skipped"),
             "aspect": "tolerance",
             "headline": f"{rid} ({kind}), with tolerances: {statements.half(raw) if raw is not None else 'not run'}",
             "reasons": reasons, "margin": margin, "overall": overall, "json_path": tp,
             "items": self.items(tol.get("items"), P(tp, "items"), half="cases") or None,
             "change": self.change_from_items(tol.get("items"), P(tp, "items"), v, we.get("item"), "cases"),
             "motion_id": motion["id"] if motion else None,
             "statements": said, "coverage": self.coverage(q, None, motion),
             "scenario": None if fixed else we.get("scenario"), "applied": [a.get("id") for a in _l(tol.get("applied"))
                                                         if isinstance(a, dict)] or None}
        w = None if fixed else self.where_from(we.get("where"), P(tp, "worst_evaluated", "where"))
        it = (fixed or we).get("item")
        pair = [x.strip() for x in it.split(" | ", 1)] if isinstance(it, str) and " | " in it else None
        if pair:
            f["parts"] = list(pair)
        if w:
            # Phase 17: the point belongs to the worst checked scenario, not to the nominal geometry the view shows
            at = _num(we.get("at_stroke_mm"))
            start = self._rows[motion["id"]][1] if motion and motion["id"] in self._rows else None
            f["where"] = _drop_none({**w, "pair": pair, "source": "tolerance scenario",
                                     "scenario": _tolerance_case(we.get("scenario"), P(tp, "worst_evaluated", "scenario")),
                                     "value": start + at if at is not None and start is not None else None})
        self.add_changes(f, tp, half="cases")
        self.add_finding(f)

    def record_role_solids(self, q, roles):
        out = []
        for oc in _l(_d(q.get("record")).get("occurrences")):
            if isinstance(oc, dict) and oc.get("role") in roles:
                out += [s for s in _l(oc.get("solids")) if isinstance(s, str)]
        return _unique(out)

    def place_of(self, f, qp, tol):
        """`where` and `margin` of an operation that fails are of the row that decides: the place had been that of the first violation, of another pair even (C-LO2), and the margin what
        the drawing has to spare when only a tolerance case fails (C-TO3)."""
        s = next(iter(f.get("statements") or []), None)
        if not s or s["status"] != "FAIL" or s["quantity"] != "gap" or not s["between"]:
            return
        at, w = _num(_d(s["at"]).get("value")), _d(f.get("where"))
        same = set(_l(w.get("pair"))) == set(s["between"]) and (at is None or _num(w.get("value")) is not None and abs(w["value"] - at) <= 1e-6) and bool(w.get("scenario")) == bool(s["scenario"])
        if s["point_mm"] and not same:
            two = s["points_mm"] if len(_l(s["points_mm"])) == 2 else None
            f["where"] = _drop_none({"xyz_mm": s["point_mm"], "mover_xyz_mm": two[0] if two else None, "pair": s["between"], "value": at, "scenario": s["scenario"], "source": "deciding row",
                                     "json_path": P(qp, *s["row"].split("."))})
        if s["scenario"] and _num(_d(f.get("margin")).get("margin_mm")) is not None and f["margin"]["margin_mm"] > -(s["difference"] or 0.0) + 1e-9:
            f["margin"] = {"value_mm": s["value"], "requirement_mm": s["limit"], "margin_mm": None if s["difference"] is None else -s["difference"], "overlap": s["overlap"],
                           "kind": "worst_checked_scenario", "item": _d(_d(tol).get("worst_evaluated")).get("item"), "pair": s["between"], "json_path": P(qp, "tolerance", "worst_evaluated")}

    def fill_where_parts(self, f, q, qp, items, motion):
        """where / parts / faces / at from the limiting (or first failing) item and the motion."""
        m = _d(q.get("margin"))
        lim = next((it for it in items if it.get("key") == m.get("item")), None) if m.get("item") else None
        k = statements.hole(q)[1]                                                          # of a board: the hole that decides
        lim = next((it for it in items if it.get("json_path") == P(qp, "items", k)), lim) if k is not None else lim
        fail_items = [it for it in items if it.get("status") in ("FAIL", "INCONCLUSIVE")]
        pick = lim or (fail_items[0] if fail_items else None)
        parts = list(f.get("parts") or [])
        if motion:
            parts += motion.get("moving") or []
        rows, start = self._rows.get(motion["id"], ([], 0.0)) if motion else ([], 0.0)
        if pick:
            parts += pick.get("parts") or []
            if pick.get("where") and "where" not in f:
                f["where"] = self.bind_where(pick["where"], rows, start, pick.get("parts")) if rows else \
                    self._stage_where(pick, motion)
        for it in fail_items:
            parts += it.get("parts") or []
        f["parts"] = parts
        if motion:
            f["motion_id"] = motion["id"]
            f["state"] = motion.get("state")
            ff = motion.get("first_failure")
            if f["verdict"] == "FAIL" and ff:
                f["at"] = _drop_none({"param": motion["param"]["name"], "value": ff["value"],
                                      "unit": motion["param"]["unit"], "bracket": ff.get("bracket"),
                                      "kind": "first_failure", "json_path": ff["json_path"],
                                      "scenario": ff.get("scenario")})
                f["parts"] = list(f["parts"]) + [p for p in ff.get("pair") or [] if isinstance(p, str)]
                f["faces"] = list(f.get("faces") or []) + list(ff.get("faces") or [])
            elif motion.get("first_unproved") and f["verdict"] == "INCONCLUSIVE":
                fu = motion["first_unproved"]
                f["at"] = _drop_none({"param": motion["param"]["name"], "value": fu.get("value"),
                                      "unit": motion["param"]["unit"], "kind": "first_unproved",
                                      "interval": fu.get("interval"), "json_path": fu["json_path"]})
            elif motion.get("limiting") and motion["limiting"].get("value") is not None:
                li = motion["limiting"]
                f["at"] = {"param": motion["param"]["name"], "value": li["value"], "unit": motion["param"]["unit"],
                           "kind": "limiting", "json_path": li["json_path"]}
            if motion.get("limiting"):
                f["faces"] = list(f.get("faces") or []) + list(motion["limiting"].get("faces") or [])

    @staticmethod
    def _stage_where(it, motion):
        """The location of an item of a stage motion (lift_off, slide, swing) or of a static check: its pair and, for a
        motion, the value the checker states with it."""
        w = dict(it["where"])
        if len(it.get("parts") or []) == 2:
            w["pair"] = list(it["parts"])
        return _Builder._at_param(w, motion)

    @staticmethod
    def _at_param(w, motion):
        """`w` with `value`, the motion value its record states (theta, s or t), when it states one."""
        keys = ("at_deg",) if _d(motion).get("kind") == "rotation" else ("at_s_mm", "at_t_mm")
        v = next((_num(w[k]) for k in keys if _num(w.get(k)) is not None), None) if motion else None
        if v is not None:
            w["value"] = v
        return w

    # ============================================================================== procedures
    def procedure(self, pr, pp):
        if not isinstance(pr, dict):
            self.error_finding(f"procedure:{pp}", "procedure_unreadable", f"{pp} is not an object", pp,
                               kind="procedure", aspect="procedure")
            return
        pid = pr.get("id") if isinstance(pr.get("id"), str) else pp
        states = {s.get("id"): (i, s) for i, s in enumerate(_l(pr.get("states"))) if isinstance(s, dict)}
        op_motion = {}
        op_ids = {}
        for j, op in enumerate(_l(pr.get("operations"))):
            opp = P(pp, "operations", j)
            self.about(_d(op))
            try:
                f, m = self.operation(pr, pid, states, op, opp, pp)
                if isinstance(op, dict):
                    op_motion[op.get("id")] = m
                    op_ids[op.get("id")] = f["id"] if f else None
            except Exception as e:  # noqa: BLE001
                self.error_finding(f"operation:{pid}/{_d(op).get('id') or j}", "adapter_error",
                                   f"{type(e).__name__}: {e}", opp, kind=str(_d(op).get("kind")),
                                   requirement_id=f"{pid}/{_d(op).get('id')}", aspect="operation")
        self.coarse = True                                      # its lines can repeat any of its operations
        summ = _d(pr.get("summary"))
        v = self.verdict_of(pr.get("verdict"), P(pp, "verdict"), what=f"procedure {pid} verdict")
        f = {"id": f"procedure:{pid}", "requirement_id": pid, "procedure": pid, "kind": "procedure",
             "verdict": v, "verdict_raw": pr.get("verdict"), "verdict_path": P(pp, "verdict"),
             "aspect": "procedure", "headline": summ.get("headline") or f"procedure {pid}: {pr.get('verdict')}",
             "lines": self.told_lines(summ.get("lines")), "basis": pr.get("basis"),
             "reasons": [], "json_path": pp}
        trans = []
        for i, t in enumerate(_l(pr.get("transitions"))):
            if not isinstance(t, dict):
                continue
            tp = P(pp, "transitions", i)
            trans.append(_drop_none({"key": t.get("key"), "state": t.get("state"), "alias": t.get("alias"),
                                     "change": t.get("change"), "how": t.get("how"), "credit": t.get("credit"),
                                     "codes": t.get("codes"), "chain": t.get("chain"), "pose": t.get("pose"),
                                     "evidence": t.get("evidence"), "message": t.get("message"), "json_path": tp}))
            if t.get("credit") not in ("granted", "assumed"):
                for c in _l(t.get("codes")) or [None]:
                    f["reasons"].append({"code": c, "status": t.get("credit"),
                                         "message": t.get("message") or t.get("evidence") or "", "json_path": tp})
        f["transitions"] = trans or None
        f["assumptions"] = [a.get("text") for a in _l(pr.get("assumptions")) if isinstance(a, dict)
                            and isinstance(a.get("text"), str)] or None
        fb, fu = _d(pr.get("first_blocked")), _d(pr.get("first_unresolved"))
        first = fb or fu
        fpath = P(pp, "first_blocked" if fb else "first_unresolved")
        if first:
            f["first"] = _drop_none({"kind": "first_blocked" if fb else "first_unresolved",
                                     "operation": first.get("operation"), "transition": first.get("transition"),
                                     "dependents": first.get("dependents"), "json_path": fpath})
            for c in _l(first.get("reasons")):
                if isinstance(c, str):
                    f["reasons"].append({"code": c, "status": pr.get("verdict"),
                                         "message": f"{'first blocked' if fb else 'first unresolved'} operation "
                                                    f"{first.get('operation')}: {c}",
                                         "json_path": P(fpath, "reasons")})
            f["parts"] = [p for p in _l(first.get("pair")) if isinstance(p, str)]
            w = self.where_from(first.get("where"), P(fpath, "where"))
            wh = _d(first.get("where"))
            f["faces"] = self.faces(wh.get("faces"), P(fpath, "where", "faces"))
            m = op_motion.get(first.get("operation"))
            pose = _d(first.get("pose"))
            # Phase 17: the first failure of a lift-off height variation is stated here at t_mm, which counts from the varied
            # seat height; the motion's axis is s_mm, the translation from the CAD pose
            varied = _d(_d(m).get("first_failure"))
            varied = varied if fb and varied.get("scenario") is not None else None
            scenario = varied["scenario"] if varied else \
                _tolerance_case(pose.get("tolerance_scenario"), P(fpath, "pose", "tolerance_scenario"))
            if w:
                f["where"] = self._at_param(w, m)
                if len(f["parts"]) == 2:
                    w["pair"] = list(f["parts"])
                if varied:
                    w["value"] = varied["value"]
                if scenario:
                    w["scenario"] = scenario
            if m:
                f["motion_id"] = m["id"]
                f["state"] = m.get("state")
                key = "angle_deg" if m["kind"] == "rotation" else "stroke_mm"
                val = varied["value"] if varied else pose.get(key)
                if _num(val) is not None:
                    at = {"param": m["param"]["name"], "value": float(val), "unit": m["param"]["unit"],
                          "kind": _d(first).get("source") or ("first_blocked" if fb else "first_unresolved"),
                          "json_path": varied["json_path"] if varied else P(fpath, "pose", key)}
                    if scenario:
                        at["scenario"] = scenario
                    br = _pair2(wh.get("bracket_deg")) if m["kind"] == "rotation" else _pair2(wh.get("bracket_mm"))
                    if br:
                        at["bracket"] = br
                    f["at"] = at
            if first.get("margin_mm") is not None:
                # Phase 17: the margin of the first blocked (or unresolved) pair, which need not be the limiting pair. For a
                # failure of the height variation the checker states the pair's margin in the nominal geometry here (it
                # can be positive); the operation's own variation item has the margin of the scenario that failed.
                mg = {"margin_mm": first.get("margin_mm"), "kind": "at_most" if first.get("margin_note") else None,
                      "note": first.get("margin_note"), "json_path": P(fpath, "margin_mm")}
                if varied:
                    mg = self._variation_margin(pr, pp, first.get("operation"), f["parts"], scenario)
                if mg:
                    f["margin"] = _drop_none(dict(mg, pair=list(f["parts"]) if len(f["parts"]) == 2 else None,
                                                  role="first_blocked" if fb else "first_unresolved"))
        f["operations"] = [x for x in op_ids.values() if x] or None
        self.add_finding(f)

    @staticmethod
    def _variation_margin(pr, pp, operation, pair, scenario):
        """The margin record of an operation's height variation for `pair`, or None when it is not stated exactly once."""
        hit = []
        for j, op in enumerate(_l(pr.get("operations"))):
            if _d(op).get("id") != operation:
                continue
            for k, it in enumerate(_l(_d(_d(op).get("requirement")).get("items"))):
                if _d(it).get("kind") == "seat_variation" and _num(it.get("margin_mm")) is not None \
                        and it.get("parts") == pair:
                    hit.append((it, P(pp, "operations", j, "requirement", "items", k)))
        if len(hit) != 1:
            return None
        it, ip = hit[0]
        return {"value_mm": _num(it.get("value_mm")), "requirement_mm": _num(it.get("requirement_mm")),
                "margin_mm": it["margin_mm"], "kind": it.get("margin_kind"), "scenario": scenario,
                "json_path": P(ip, "margin_mm")}

    def state_of(self, pr, states, op, q, opp):
        """Finding.state for an operation: the record's state, cumulative removals along the chain, posed solids."""
        q = _d(q)
        rec = _d(_d(_d(q.get("record")).get("frame")).get("state"))
        rec_path = P(opp, "requirement", "record", "frame", "state")
        sid = op.get("state")
        if not rec and sid in states:
            i, rec = states[sid]
            rec_path = P(opp.rsplit(".operations", 1)[0], "states", i)
        if not rec:
            return None
        ctx = _d(_d(_d(_d(_d(q.get("record")).get("binding")).get("current")).get("context")).get("state"))
        present = ctx.get("present") if isinstance(ctx.get("present"), list) else None
        removed = []
        for s in _l(rec.get("chain")) or [sid]:
            st = states.get(s, (None, {}))[1] if s != rec.get("id") else rec
            for r in _l(_d(st).get("removed")):
                removed += [x for x in _l(_d(r).get("solids")) if isinstance(x, str)]
        removed = _unique(removed)
        if present is not None:
            removed = [x for x in removed if x not in present]
            pres = [x for x in present if isinstance(x, str)]
        else:
            pres = "*"
        posed = []
        for i, pz in enumerate(_l(rec.get("posed"))):
            if not isinstance(pz, dict):
                continue
            ax = _d(pz.get("axis"))
            pt, dr, ang = _vec3(ax.get("point_mm")), _vec3(ax.get("direction")), _num(pz.get("angle_deg"))
            e = {"solids": [x for x in _l(pz.get("solids")) if isinstance(x, str)], "hinge": pz.get("hinge"),
                 "alias": pz.get("alias"), "angle_deg": pz.get("angle_deg"), "status": pz.get("status"),
                 "state": pz.get("state"), "json_path": P(rec_path, "posed", i)}
            if pz.get("status") == "resolved" and pt and dr and ang is not None:
                e["mat4"] = poses.rotation(pt, dr, ang)
                e["axis_point_mm"], e["axis_direction"] = pt, dr
            else:
                e["mat4"] = None
                self.warn(f"state {rec.get('id')}: pose of {pz.get('alias')} is {pz.get('status')} "
                          f"({P(rec_path, 'posed', i)}); it cannot be drawn posed")
            posed.append(_drop_none(e, keep=("mat4",)))
        return _drop_none({"id": rec.get("id") or sid, "present": pres, "removed": removed, "posed": posed,
                           "chain": rec.get("chain"), "actions": rec.get("actions") or None,
                           "unresolved": rec.get("unresolved") or None, "json_path": rec_path})

    @staticmethod
    def conditional_note(pr, op):
        """'conditional: ...' naming the unmet prerequisites, copied from the operation and its procedure; None when
        the operation's result is not conditional."""
        ops = {o.get("id"): o for o in _l(_d(pr).get("operations")) if isinstance(o, dict)}
        trans = {t.get("key"): t for t in _l(_d(pr).get("transitions")) if isinstance(t, dict)}
        notes = []
        for b in _l(op.get("blocked_by")):
            notes.append(f"prerequisite {b} not credited ({_d(ops.get(b)).get('overall')})")
        for k in _l(op.get("blocked_by_transitions")):
            t = _d(trans.get(k))
            notes.append(f"transition {k} not credited ({t.get('credit')}"
                         + (f": {', '.join(t.get('codes'))}" if _l(t.get("codes")) else "") + ")")
        for pq in _l(op.get("prerequisites")):
            pq = _d(pq)
            if pq.get("kind") == "after" and pq.get("overall") != "PASS" and pq.get("operation") not in \
                    _l(op.get("blocked_by")):
                notes.append(f"prerequisite {pq.get('operation')} not credited ({pq.get('overall')})")
        ps = op.get("prerequisite_status")
        if not notes and (op.get("result_conditional") or (ps is not None and ps != "met")):
            notes.append(f"prerequisite_status {ps}")
        return ("conditional: " + "; ".join(notes)) if notes else None

    # ---- one operation -------------------------------------------------------------------------
    def operation(self, pr, pid, states, op, opp, pp):
        if not isinstance(op, dict):
            self.error_finding(f"operation:{pid}/{opp}", "operation_unreadable", f"{opp} is not an object", opp,
                               aspect="operation")
            return None, None
        oid = op.get("id") if isinstance(op.get("id"), str) else opp
        kind = op.get("kind")
        q = _d(op.get("requirement"))
        qp = P(opp, "requirement")
        res = _d(q.get("result"))
        rp = P(qp, "result")
        evaluated = op.get("evaluated") if "evaluated" in op else q.get("evaluated")
        # the operation verdict the procedure uses is `overall`; older results only have `verdict`
        if "overall" in op and op.get("overall") is not None:
            raw, vpath = op.get("overall"), P(opp, "overall")
        elif op.get("verdict") is not None:
            raw, vpath = op.get("verdict"), P(opp, "verdict")
        elif q.get("overall") is not None:
            raw, vpath = q.get("overall"), P(qp, "overall")
        else:
            raw, vpath = q.get("verdict"), P(qp, "verdict")
        v = self.verdict_of(raw, vpath, not_run=evaluated is False, what=f"operation {pid}/{oid} verdict")
        nominal_raw = op.get("verdict") if op.get("verdict") is not None else q.get("verdict")
        nominal_v = map_verdict(nominal_raw, not_run=evaluated is False)
        nominal_path = P(opp, "verdict") if op.get("verdict") is not None else P(qp, "verdict")
        state = self.state_of(pr, states, op, q, opp)
        self.advise(q, kind)
        items = self.items(q.get("items"), P(qp, "items"), res, kind)
        keymap = _KeyMap()
        ks = set()
        _keys_in(q.get("items"), ks)
        _keys_in(_d(q.get("record")).get("occurrences"), ks)
        _keys_in(op.get("mover"), ks)
        for k in ks:
            keymap.add(k)
        fid = f"operation:{pid}/{oid}"
        motion = None
        mid = f"motion:{pid}/{oid}"
        try:
            if kind in ("move", "tool_approach"):
                motion = self.op_engine_motion(op, opp, q, qp, res, rp, fid, mid, keymap, state, nominal_v,
                                               nominal_path)
            elif kind in ("lift_off", "slide", "swing"):
                motion = self.op_stage_motion(op, opp, q, qp, res, rp, fid, mid, state, nominal_v, nominal_path)
        except Exception as e:  # noqa: BLE001
            self.unsupported_("adapter_error", f"motion of {pid}/{oid}: {type(e).__name__}: {e}", opp)
            motion = None
        summ = _d(q.get("summary"))
        tol = _d(q.get("tolerance"))
        f = {"id": fid, "requirement_id": q.get("id") or f"{pid}/{oid}", "procedure": pid, "operation": oid,
             "kind": kind, "verdict": v, "verdict_raw": raw, "verdict_path": vpath, "aspect": "operation",
             "headline": summ.get("headline") or f"{pid}/{oid} ({kind}): {raw}",
             "lines": self.told_lines(summ.get("lines")),
             "basis": op.get("basis") or q.get("basis"),
             "verdicts": _drop_none({"nominal": nominal_raw, "tolerance": tol.get("verdict") if tol else None,
                                     "overall": op.get("overall"), "nominal_path": nominal_path,
                                     "tolerance_skipped": q.get("tolerance_skipped") or None}),
             "reasons": self.reasons(q.get("reasons"), P(qp, "reasons")),
             "margin": self.margin(q.get("margin"), q.get("items"), P(qp, "margin"), res, kind),
             "band_mm": _band_of(q), "floor_mm": _num(_d(op.get("condition")).get("min_clearance_mm")),
             "items": items or None, "evaluated": evaluated, "state": state, "coverage": self.coverage(q, state, motion),
             "change": self.change_from_items(q.get("items"), P(qp, "items"), nominal_v, _d(q.get("margin")).get("item")),
             "statements": statements.together(self.said(q, kind, _d(_d(motion).get("param")).get("name")), self.said_of_cases(q, tol)),
             "claims": op.get("claims") if isinstance(op.get("claims"), list) else res.get("claims"),
             "not_claimed": op.get("not_claimed") if isinstance(op.get("not_claimed"), list)
             else res.get("not_claimed"),
             "required": op.get("required"), "effective_required": op.get("effective_required"),
             "prerequisite_status": op.get("prerequisite_status"),
             "conditional": bool(op.get("result_conditional")),
             "blocked_by": op.get("blocked_by") or None,
             "blocked_by_transitions": op.get("blocked_by_transitions") or None,
             "json_path": opp}
        if kind in ("move", "tool_approach") and f.get("change") is None and nominal_v == "FAIL":
            dim = _d(_d(res.get("summary")).get("dimension"))
            if isinstance(dim.get("text"), str):
                f["change"] = {"text": self.zeros.get(dim["text"], dim["text"]), "json_path": P(rp, "summary", "dimension")}
        where = scope.holds(q)
        if where and _d(f["margin"]).get("proved_mm") is not None:
            f["margin"]["proved_where"] = where
        cond = self.conditional_note(pr, op)
        if cond:
            f["conditional"] = True
            f["conditional_note"] = cond
            if motion is not None:
                motion["conditional"] = True
                motion["conditional_note"] = cond
                for iv in motion["tracks"]["certified"]:
                    if iv["kind"] == "proved_clear":
                        iv["conditional"] = True
                        iv["note"] = f"{cond}. {iv.get('note') or ''}".strip()
        if op.get("result_conditional"):
            self.warn(f"{pid}/{oid}: result conditional on unresolved prerequisites "
                      f"({op.get('prerequisite_status')}; blocked by {', '.join(op.get('blocked_by') or []) or '-'}"
                      f"{'; transitions ' + ', '.join(op.get('blocked_by_transitions')) if op.get('blocked_by_transitions') else ''})")
        if kind in ("lift_off", "slide", "swing"):
            # Phase 17: the finding's faces and location are those of the very failure its motion marks (the nominal one, or
            # the height variation's with its scenario)
            mark = _d(_d(motion).get("first_failure"))
            f["faces"] = list(mark.get("faces") or [])
            if v == "FAIL" and mark.get("near"):
                f["where"] = _drop_none({**mark["near"], "pair": mark.get("pair") or None, "scenario": mark.get("scenario")})
        dsrc, dpath = op.get("datums"), P(opp, "datums")
        if not _l(dsrc):
            dsrc, dpath = _d(_d(q.get("record")).get("frame")).get("datums"), P(qp, "record", "frame", "datums")
        drecs, dfaces = self.datums(dsrc, dpath)
        if drecs:
            f["datums"] = drecs
            f["faces"] = list(f.get("faces") or []) + dfaces
        self.fill_where_parts(f, q, qp, items, motion)
        if v == "FAIL":
            self.place_of(f, qp, tol)
        if motion:
            f["parts"] = list(motion.get("moving") or []) + list(f.get("parts") or [])
        if kind == "clearance":
            f["parts"] = list(f.get("parts") or []) + [s for s in _l(_d(op.get("mover")).get("solids"))
                                                       if isinstance(s, str)]
        if motion is not None:
            motion["finding_id"] = f["id"]
        self.add_changes(f, qp, res, motion)
        added = self.add_finding(f)
        if motion is not None:
            motion["finding_id"] = added["id"]
            if added.get("motion_id") is None:
                added["motion_id"] = motion["id"]
        if tol or q.get("tolerance_skipped"):
            # the operation's tolerance aspect, as for a requirement (its verdict is part of `overall`)
            self.tolerance_finding(q, qp, q.get("id") or f"{pid}/{oid}", kind, tol or None,
                                   {"raw": op.get("overall"), "json_path": P(opp, "overall")}, motion)
            last = self.findings[-1]
            last["procedure"], last["operation"] = pid, oid
        return added, motion

    # ============================================================================== motions
    def _witness_list(self, ws, wpath):
        return [(P(wpath, i), w) for i, w in enumerate(_l(ws)) if isinstance(w, dict)]

    def op_engine_motion(self, op, opp, q, qp, res, rp, fid, mid, keymap, state, nominal_v, nominal_path):
        path = _d(op.get("path"))
        frame = _d(op.get("frame"))
        u = _vec3(path.get("direction")) or _vec3(frame.get("direction")) or _vec3(_d(res.get("motion")).get("direction"))
        lo, hi = _num(path.get("from_mm")), _num(path.get("to_mm"))
        mover = _d(op.get("mover"))
        if op.get("kind") == "tool_approach":
            moving = [mover["key"]] if isinstance(mover.get("key"), str) else []
            env = _drop_none({k: mover.get(k) for k in ("name", "key", "kind", "shape", "diameter_mm", "length_mm",
                                                         "tip_mm", "direction", "basis", "note")})
        else:
            moving = [s for s in _l(mover.get("solids")) if isinstance(s, str)]
            env = None
        if u is None or lo is None or hi is None or not moving:
            self.unsupported_("motion_unreadable", f"operation {op.get('id')}: "
                              + _missing(direction=u, from_mm=lo, to_mm=hi, moving_solids=moving or None)
                              + "; no motion is drawn", P(opp, "path"))
            return None
        conv = [frame.get("origin_note"), "s = position along the direction (the engine's travel_mm; the engine rule "
                "starts at from_mm, so travel_mm = s); stroke_mm = s - from_mm",
                _d(res.get("stroke")).get("note")]
        origin = _vec3(path.get("origin_mm"))
        base = None
        if op.get("kind") == "move" and origin is not None and any(abs(c) > 0 for c in origin):
            base = {k: poses.translation_vector(origin) for k in moving}
        m = self.engine_motion(res, rp, fid=fid, mid=mid, moving=moving, keymap=keymap, param="s",
                               nominal_v=nominal_v, nominal_path=nominal_path, witnesses=q.get("witnesses"),
                               wpath=P(qp, "witnesses"), state=state,
                               convention="; ".join(x for x in conv if isinstance(x, str)),
                               direction=u, lo=lo, hi=hi, json_path=P(opp, "path"), items=q.get("items"))
        if m is None:
            return None
        if env:
            m["envelope"] = env
        if origin is not None:
            m["translation"]["origin_mm"] = origin
        bp = dict(base or {})
        self.state_base_poses(state, moving, bp)
        if bp:
            m["base_poses"] = bp
        if res:
            st = _d(res.get("stroke"))
            s0 = _num(st.get("start_travel_mm"))
            if s0 is not None and abs(s0 - lo) > 1e-9:
                self.unsupported_("param_mismatch", f"operation {op.get('id')}: path.from_mm {lo} differs from the "
                                  f"engine's start_travel_mm {s0}", P(rp, "stroke", "start_travel_mm"))
        return m

    def state_base_poses(self, state, moving, bp):
        for pz in _l(_d(state).get("posed")):
            if pz.get("mat4") is None:
                continue
            for k in pz.get("solids") or []:
                if k in moving:
                    bp[k] = poses.compose(bp[k], pz["mat4"]) if k in bp else list(pz["mat4"])

    def engine_motion(self, res, rp, *, fid, mid, moving, keymap, param, nominal_v, nominal_path, witnesses,
                      wpath, state, convention, direction=None, lo=None, hi=None, json_path=None, legacy=False,
                      items=None):
        """A translation motion over an engine (check.py) result: legacy check, insertion, usb_mating, move and
        tool_approach. Parameter = the engine's travel_mm."""
        mo = _d(res.get("motion"))
        st = _d(res.get("stroke"))
        u = direction or _vec3(mo.get("direction"))
        tr = _pair2(mo.get("travel_mm"))
        if lo is None or hi is None:
            if tr:
                lo, hi = tr
            elif _num(st.get("start_travel_mm")) is not None and _num(st.get("end_travel_mm")) is not None:
                lo, hi = _num(st.get("start_travel_mm")), _num(st.get("end_travel_mm"))
        if u is None or lo is None or hi is None or not moving:
            self.unsupported_("motion_unreadable", "the result states no " + _missing(
                direction=u, travel_from_mm=lo, travel_to_mm=hi, moving_solids=moving or None)[len("missing: "):]
                              + "; no motion is drawn", P(rp, "motion"))
            return None
        try:
            poses.translation(u, 1.0)
        except ValueError:
            self.unsupported_("motion_unreadable", f"direction {u} is not a direction", P(rp, "motion", "direction"))
            return None
        certified, sampled, envs = [], [], []
        start = _num(st.get("start_travel_mm"))
        start = lo if start is None else start
        rows, cert = self.pair_rows(res, rp, keymap, items), self.certificate(res, "move")
        fv, ca = _d(res.get("first_violation")), _d(res.get("closest_approach"))
        lim_row = lim_why = first_row = None
        if _num(ca.get("travel_mm")) is not None:
            def is_closest(r):
                c = _d(r["raw"].get("closest"))
                return (r["evaluated"] and not r["contact"] and _same_num(c.get("travel_mm"), ca.get("travel_mm"))
                        and _same_num(c.get("distance_mm"), ca.get("distance_mm"))
                        and all(ca.get(k) is None or _same_point(c.get(k), ca.get(k))
                                for k in ("point_on_moving", "point_on_obstacle")))
            lim_row, lim_why = self.record_row(rows, ca, is_closest, "closest approach")
        if _num(fv.get("travel_mm")) is not None:
            def has_first(r):
                return any(_same_num(_d(run).get("s_from"), fv.get("travel_mm")) and
                           (fv.get("kind") is None or _d(run).get("kind") == fv.get("kind"))
                           for run in _l(r["raw"].get("violations")))
            first_row, _why = self.record_row(rows, fv, has_first, "first violation")
        for r, role in ((lim_row, "limiting"), (first_row, "first_violation")):
            if r is not None:
                r["roles"].append(role)
        keep_all = sum(len(r["profile"]) for r in rows) <= MAX_SAMPLES_PER_TRACK
        if not keep_all:
            self.warn(f"{mid}: more than {MAX_SAMPLES_PER_TRACK} evaluated poses: only those of the limiting pair and of the "
                      "first violation's pair are listed")
        for r in rows:
            p, pp, pair, limit = r["raw"], r["json_path"], r["pair"], r["exact_up_to_mm"]
            pscope = {"scope": "stage", "stage": "pairs", "pairs": [pair]}      # stated for this one pair
            if keep_all or r["roles"]:
                for a, b, j in r["profile"]:
                    e = {"value": a, "distance_mm": b, "pair": pair, "source": "checker_evaluated",
                         "json_path": P(pp, "profile", j), "pair_id": r["id"]}
                    if above(b, limit):
                        e["upper_bound"] = True
                    sampled.append(e)
            if r["profile"] and limit is not None:
                envs.append({"pair": pair, "pair_id": r["id"], "cap_mm": limit, "json_path": P(pp, "profile"),
                             "points": certified_line([(a, b) for a, b, _j in r["profile"]], limit, self.kernel),
                             "note": "what the evaluated profile proves (1 mm/mm bound between consecutive poses, values "
                                     "clipped to this pair's requirement + band + settings.margin, "
                                     f"{line_off(limit, self.kernel):f} mm below the recorded values, because these are rounded)"})
            pscope["requirement_mm"] = r["requirement_mm"]
            for k, run in enumerate(_l(p.get("violations"))):
                iv = self._run_iv(run)
                if iv:
                    kd = "interference" if _d(run).get("kind") == "interference" else "violation"
                    certified.append({"lo": iv[0], "hi": iv[1], "kind": kd, "pair": pair, **pscope, **_volume(run),
                                      "note": f"{_d(run).get('kind')}", "json_path": P(pp, "violations", k)})
            for k, run in enumerate(_l(p.get("contact_intervals"))):
                iv = self._run_iv(run)
                if not iv:
                    continue
                rk = str(_d(run).get("kind"))
                kd = ("interference" if rk == "interference" else "contact_window" if rk.startswith("contact")
                      else "violation")
                certified.append({"lo": iv[0], "hi": iv[1], "kind": kd, "pair": pair, **pscope, **_volume(run), "note": rk,
                                  "json_path": P(pp, "contact_intervals", k)})
            for k, run in enumerate(_l(p.get("allowed_contacts"))):
                iv = self._run_iv(run)
                if iv:
                    certified.append({"lo": iv[0], "hi": iv[1], "kind": "contact_window", "pair": pair, **pscope, **_volume(run),
                                      "note": f"allowed contact: {_d(run).get('kind')}",
                                      "json_path": P(pp, "allowed_contacts", k)})
            eot = _d(p.get("end_of_travel_window"))
            w = _pair2(eot.get("window_mm"))
            if w:
                certified.append({"lo": w[0], "hi": w[1], "kind": "contact_window", "pair": pair, **pscope,
                                  "note": "end-of-travel window of the declared stop",
                                  "json_path": P(pp, "end_of_travel_window", "window_mm")})
            cov = _d(p.get("coverage"))
            for key, note in (("could_hide_violation_mm", "unproven: could hide a violation"),
                              ("not_proven_above_band_mm", "unproven above the band (near the threshold)")):
                for k, iv in enumerate(_l(cov.get(key))):
                    iv = _pair2(iv)
                    if iv:
                        certified.append({"lo": iv[0], "hi": iv[1], "kind": "unproved", "pair": pair, **pscope,
                                          "note": note, "json_path": P(pp, "coverage", key, k)})
            mt = _d(p.get("mating"))
            sc = _pair2(mt.get("sliding_contact"))
            if sc:
                certified.append({"lo": lo + sc[0], "hi": lo + sc[1], "kind": "contact_window", "pair": pair,
                                  **pscope, "note": "mating sliding contact (stroke values in the JSON; travel = start + "
                                          "stroke)", "json_path": P(pp, "mating", "sliding_contact")})
        for k, r in enumerate(_l(res.get("reasons"))):
            r = _d(r)
            iv = _pair2(r.get("interval"))
            if iv and r.get("status") == "INCONCLUSIVE":
                if r.get("obstacle") is not None or r.get("moving") is not None:
                    rpair = [keymap(r.get("moving")), keymap(r.get("obstacle"))]
                    sc = {"scope": "stage", "stage": "pairs", "pairs": [rpair], "pair": rpair}
                else:
                    sc = {"scope": "operation"}
                certified.append({"lo": iv[0], "hi": iv[1], "kind": "unproved", **sc, "note": f"{r.get('code')}: "
                                  f"{self.say(r.get('message'))}", "json_path": P(rp, "reasons", k)})
        if res.get("verdict") == "PASS" and nominal_v == "PASS" and not cert.why:         # (_certify_nothing takes it away)
            certified.append({"lo": min(lo, hi), "hi": max(lo, hi), "kind": "proved_clear", "scope": "operation",
                              "note": "synthesized from the verdict: the engine result and the nominal verdict are "
                                      f"PASS ({P(rp, 'verdict')}), which states the whole stroke proved; the JSON "
                                      "lists no finer proved intervals. "
                                      f"{_d(res.get('coverage')).get('method') or ''}".strip(),
                              "json_path": nominal_path})
        first_failure = None
        if _num(fv.get("travel_mm")) is not None:
            first_failure = _drop_none({
                "value": float(fv["travel_mm"]), "bracket": _pair2(fv.get("bracket_mm")),
                "pair": first_row["pair"] if first_row else [keymap(fv.get("moving")), keymap(fv.get("obstacle"))],
                "pair_id": first_row["id"] if first_row else None, "faces": [], "kind": fv.get("kind"),
                "near": self._first_near(first_row, fv, P(rp, "first_violation")), "json_path": P(rp, "first_violation")})
        curve = self.limiting_curve(res, rp, rows, lim_row, lim_why, ca if _num(ca.get("travel_mm")) is not None else None,
                                    lo, hi)
        worst = limiting = None
        if _num(ca.get("travel_mm")) is not None:
            lim_pair = lim_row["pair"] if lim_row else [keymap(ca.get("moving")), keymap(ca.get("obstacle"))]
            bound_only = above(_num(ca.get("distance_mm")), lim_row["exact_up_to_mm"] if lim_row else None) or None
            near = self.where_from(ca, P(rp, "closest_approach"))
            if near:
                near["value"] = float(ca["travel_mm"])
            mark = {"value": float(ca["travel_mm"]), "pair": lim_pair, "pair_id": lim_row["id"] if lim_row else None,
                    "faces": [], "upper_bound": bound_only, "near": near, "json_path": P(rp, "closest_approach")}
            worst = {**_drop_none(mark), "distance_mm": ca.get("distance_mm")}
            # the bound of its own pair, or none: this record repeats it, and a repetition proves nothing (review rc1, W3)
            bound = _num(ca.get("certified_lower_bound_mm"))
            bound_why = None if bound is None else lim_why["message"] if lim_row is None else lim_row["bound_withheld"] or (
                None if _same_num(bound, lim_row["raw"].get("certified_lower_bound_mm"), CERT_MM) else
                f"the closest approach states {bounds.plain(bound)} mm, its pair's own record {proven_text(lim_row['bound_mm'])} mm")
            bound = None if bound is None or bound_why else lim_row["bound_mm"]
            limiting = _drop_none({**mark, "proved_bound_mm": bound, "proved_withheld": bound_why,
                                   "worst_observed_mm": ca.get("distance_mm"),
                                   "requirement_mm": lim_row["requirement_mm"] if lim_row else ca.get("requirement_mm")})
        tracks = {"certified": self._sorted_iv(certified), "sampled": sampled}
        if envs:
            tracks["envelopes"] = envs
        if curve["available"]:
            tracks["envelope"], tracks["envelope_pair"] = curve["envelope"], curve["pair"]
        # Phase 14 (rc6 W4): one witness event per displayed dimension. Each event is built from ONE checker record:
        # its pose, member pair, points and distance never mix aggregates. The checker records the first sub-floor
        # pose without points or distance: that event is emitted incomplete (no dimension may be drawn for it; an
        # exact measurement at its pose is the way to obtain one). The limiting (lowest evaluated) event is complete.
        events = []
        if first_failure is not None:
            events.append(_drop_none({
                "event_id": P(rp, "first_violation"), "kind": "first", "complete": False,
                "member_a": first_failure["pair"][0], "member_b": first_failure["pair"][1],
                "pair_id": first_failure.get("pair_id"),
                "pose": {"s_mm": float(fv["travel_mm"])}, "bracket_mm": _pair2(fv.get("bracket_mm")),
                "points": None, "distance_mm": None, "label": fv.get("kind"),
                "note": "the checker's first definite violation (below the floor minus the band, or an interference; "
                        "inside the stated bracket); the checker records no points or "
                        "distance for it: measure at this pose for an exact value",
                "json_path": P(rp, "first_violation")}))
        pm, po = _vec3(ca.get("point_on_moving")), _vec3(ca.get("point_on_obstacle"))
        if worst is not None:
            dist = _num(ca.get("distance_mm"))
            complete = pm is not None and po is not None and dist is not None and dist >= 0
            events.append(_drop_none({
                "event_id": P(rp, "closest_approach"), "kind": "limiting", "complete": complete,
                "member_a": limiting["pair"][0], "member_b": limiting["pair"][1], "pair_id": limiting.get("pair_id"),
                "upper_bound": limiting.get("upper_bound"),
                "exact_up_to_mm": lim_row["exact_up_to_mm"] if lim_row and limiting.get("upper_bound") else None,
                "pose": {"s_mm": float(ca["travel_mm"])}, "points": [pm, po] if complete else None,
                "distance_mm": dist if complete else None, "overlap_mm3": _num(ca.get("overlap_mm3")),
                "proved_bound_mm": bound, "proved_withheld": bound_why,
                "frame": "assembly frame at the event pose (as recorded by the checker)",
                "json_path": P(rp, "closest_approach")}))
        rule_floor = _num(_d(res.get("requirement")).get("min_clearance_mm"))
        if lim_row is not None and lim_row["requirement_mm"] is not None:
            own = _num(lim_row["raw"].get("requirement_mm")) is not None
            floor = {"mm": lim_row["requirement_mm"], "pair": lim_row["pair"], "pair_id": lim_row["id"],
                     "json_path": P(lim_row["json_path"], "requirement_mm") if own else
                     P(rp, "requirement", "min_clearance_mm")}
        elif rule_floor is not None:
            floor = {"mm": rule_floor, "json_path": P(rp, "requirement", "min_clearance_mm")}
        else:
            floor = None
        m = {"id": mid, "finding_id": fid, "kind": "translation", "moving": list(moving),
             "events": events, "curve": curve, "floor": floor,
             "pairs": [_drop_none({k: r[k] for k in ("id", "pair", "roles", "evaluated", "contact", "status", "requirement_mm",
                                                      "exact_up_to_mm", "bound_mm", "bound_withheld", "json_path")})
                       for r in rows],
             "certificate": {"complete": not cert.why, "why": cert.why},
             "translation": {"direction": [float(c) for c in u], "from_mm": float(lo), "to_mm": float(hi)},
             "param": {"name": param, "unit": "mm", "min": float(min(lo, hi)), "max": float(max(lo, hi)),
                       "convention": convention or "travel_mm = offset from the pose drawn in the STEP"},
             "state": state, "tracks": tracks, "first_failure": first_failure, "worst": worst, "limiting": limiting,
             "witness_poses": [], "json_path": json_path or P(rp, "motion")}
        if res.get("verdict") is not None:
            m["engine_verdict"] = {"raw": res.get("verdict"), "json_path": P(rp, "verdict")}
        if legacy:
            m["witness_poses"] = self.legacy_witness_poses(res, rp, moving)
        else:
            m["witness_poses"] = self.witness_poses(witnesses, wpath, "generic", moving)
        grp = _d(res.get("group"))
        if _d(grp.get("moving")).get("members"):
            m["group"] = {"name": grp["moving"].get("group"), "members": grp["moving"]["members"]}
        added = self.add_motion(m)
        self._rows[added["id"]] = (rows, start)
        return added

    @staticmethod
    def _first_near(row, fv, path):
        """Where the first violation begins: the checker's last clear pose before that stretch (its two points about to
        meet), or its first pose. The violating pose itself is recorded without points."""
        for k, run in enumerate(_l(row["raw"].get("violations")) if row else []):
            w = _d(_d(run).get("witness"))
            if _same_num(_d(run).get("s_from"), fv.get("travel_mm")) and _vec3(w.get("point_on_obstacle")):
                return _drop_none({"xyz_mm": _vec3(w["point_on_obstacle"]), "mover_xyz_mm": _vec3(w.get("point_on_moving")),
                                   "value": _num(w.get("travel_mm")), "note": w.get("note"),
                                   "json_path": P(row["json_path"], "violations", k, "witness")})
        return None

    @staticmethod
    def _run_iv(run):
        run = _d(run)
        a, b = _num(run.get("s_from")), _num(run.get("s_to"))
        if a is None or b is None:
            return None
        return [a, b]

    @staticmethod
    def _sorted_iv(ivs):
        out = []
        seen = set()
        for iv in ivs:
            k = (round(iv["lo"], 12), round(iv["hi"], 12), iv["kind"], json.dumps(iv.get("pair")))
            if k in seen:
                continue
            seen.add(k)
            out.append(_drop_none(iv))
        return sorted(out, key=lambda x: (x["lo"], x["hi"]))

    def op_stage_motion(self, op, opp, q, qp, res, rp, fid, mid, state, nominal_v, nominal_path):
        """lift_off, slide (translation, t) and swing (rotation, theta)."""
        kind = op.get("kind")
        path, rpath = _d(op.get("path")), _d(res.get("path"))
        mover = _d(op.get("mover"))
        moving = [s for s in _l(mover.get("solids")) if isinstance(s, str)]
        if not moving:
            moving = [s for s in _l(_d(res.get("solids")).get("moving")) if isinstance(s, str)]
        var = _d(res.get("variation"))
        if kind == "swing":
            pt = _vec3(path.get("axis_point_mm")) or _vec3(rpath.get("axis_point_mm"))
            ax = _vec3(path.get("axis_direction")) or _vec3(rpath.get("axis_direction"))
            a0 = _num(path.get("from_deg")) if _num(path.get("from_deg")) is not None else _num(rpath.get("from_deg"))
            a1 = _num(path.get("to_deg")) if _num(path.get("to_deg")) is not None else _num(rpath.get("to_deg"))
            if pt is None or ax is None or a0 is None or a1 is None or not moving:
                self.unsupported_("motion_unreadable", f"operation {op.get('id')}: "
                                  + _missing(axis_point_mm=pt, axis_direction=ax, from_deg=a0, to_deg=a1,
                                             moving_solids=moving or None)
                                  + "; no motion is drawn", P(opp, "path"))
                return None
            try:
                poses.rotation(pt, ax, 0.0)
            except ValueError:
                self.unsupported_("motion_unreadable", f"axis {ax} is not a direction", P(opp, "path"))
                return None
            if _vec3(rpath.get("axis_point_mm")) and (_vec3(rpath.get("axis_point_mm")) != pt
                                                      or _vec3(rpath.get("axis_direction")) != ax):
                self.unsupported_("param_mismatch", f"operation {op.get('id')}: path axis differs between the "
                                  "operation and its result", P(rp, "path"))
            m = {"id": mid, "finding_id": fid, "kind": "rotation", "moving": moving,
                 "rotation": {"axis_point_mm": pt, "axis_direction": ax, "from_deg": a0, "to_deg": a1},
                 "param": {"name": "theta", "unit": "deg", "min": min(a0, a1), "max": max(a0, a1),
                           "convention": rpath.get("frame") or _d(op.get("frame")).get("origin_note")
                           or "theta = right-hand rotation about the hinge axis from the CAD pose, degrees"},
                 "json_path": P(opp, "path")}
            unit_keys = ("interval_deg",)
            vkey = "angle_deg"
        else:
            u = _vec3(path.get("direction")) or _vec3(rpath.get("direction"))
            lo = _num(path.get("from_mm")) if _num(path.get("from_mm")) is not None else _num(rpath.get("from_mm"))
            hi = _num(path.get("to_mm")) if _num(path.get("to_mm")) is not None else _num(rpath.get("to_mm"))
            if u is None or hi is None or lo is None or not moving:
                self.unsupported_("motion_unreadable", f"operation {op.get('id')}: "
                                  + _missing(direction=u, from_mm=lo, to_mm=hi, moving_solids=moving or None)
                                  + "; no motion is drawn", P(opp, "path"))
                return None
            try:
                poses.translation(u, 1.0)
            except ValueError:
                self.unsupported_("motion_unreadable", f"direction {u} is not a direction", P(opp, "path"))
                return None
            pmin, pmax = min(lo, hi), max(lo, hi)
            conv = rpath.get("frame") or _d(op.get("frame")).get("origin_note")
            symbol = "t"
            if var:
                sr = _pair2(var.get("s_range_mm"))
                if sr:
                    # Phase 17 (P6): the axis is the translation from the CAD pose; with a height variation the checker
                    # calls it s and keeps t for the lift from the varied seat (t = s - s0)
                    pmin, pmax, symbol = min(pmin, sr[0]), max(pmax, sr[1]), "s"
                vf = var.get("frame")
                vf = vf if isinstance(vf, str) else _d(vf).get("note") or _d(vf).get("frame")
                conv = f"{conv}; height variation: {vf}" if isinstance(vf, str) else conv
            m = {"id": mid, "finding_id": fid, "kind": "translation", "moving": moving,
                 "translation": {"direction": u, "from_mm": lo, "to_mm": hi},
                 "param": {"name": symbol, "unit": "mm", "min": pmin, "max": pmax,
                           "convention": conv or ("t = translation along the seat normal from the CAD-seated pose"
                                                  if kind == "lift_off" else
                                                  "t = translation along the declared direction from the CAD pose")},
                 "json_path": P(opp, "path")}
            unit_keys = ("interval_mm", "interval")
            vkey = "t_mm"
        m["state"] = state
        certified, sampled = [], []

        def add_iv(rec, path_, kind_override=None, note=""):
            rec = _d(rec)
            iv = None
            for k in unit_keys:
                iv = _pair2(rec.get(k))
                if iv:
                    break
            if not iv:
                return
            if default_stage == "variation":
                iv = self._in_s(var, rec, iv)
                if rec.get("configuration") is not None:
                    note = f"{note} [{self._variation_text(rec)}]"
            kd = kind_override or ("interference" if rec.get("kind") == "interference" or rec.get("code") ==
                                   "interference" else "violation")
            pair = rec.get("pair") if isinstance(rec.get("pair"), list) else None
            stage = rec.get("stage") if isinstance(rec.get("stage"), str) else (default_stage if pair else None)
            sc = {"scope": "stage", "stage": stage, "pairs": [pair] if pair else None} if stage else \
                {"scope": "operation"}
            certified.append({"lo": min(iv), "hi": max(iv), "kind": kd, "pair": pair, **sc,
                              "note": (note + " " + str(rec.get("kind") or rec.get("code") or "")).strip(),
                              "json_path": path_})

        srcs = [(res, rp, "", "result")]
        if var:
            srcs.append((var, P(rp, "variation"), "height variation (s = translation from the CAD pose):",
                         "variation"))
        for src, sp, note, default_stage in srcs:
            if _d(src.get("first_failure")):
                add_iv(src["first_failure"], P(sp, "first_failure"), note=f"{note} first failure stretch")
            if _d(src.get("first_unproved")):
                add_iv(src["first_unproved"], P(sp, "first_unproved"), "unproved", note=f"{note} first unproved")
            for k, r in enumerate(_l(src.get("reasons"))):
                r = _d(r)
                if r.get("status") == "FAIL":
                    add_iv(r, P(sp, "reasons", k), note=f"{note} {r.get('message') or ''}")
                elif r.get("status") == "INCONCLUSIVE":
                    add_iv(r, P(sp, "reasons", k), "unproved", note=f"{note} {self.say(r.get('message') or '')}")
        stage_ivs = self.lift_off_stages(res, rp, bool(var)) if kind == "lift_off" else []
        certified += stage_ivs
        if res.get("verdict") == "PASS" and nominal_v == "PASS" and not stage_ivs:
            ends = ((m["rotation"]["from_deg"], m["rotation"]["to_deg"]) if kind == "swing" else
                    (m["translation"]["from_mm"], m["translation"]["to_mm"]))
            certified.append({"lo": min(ends), "hi": max(ends), "kind": "proved_clear", "scope": "operation",
                              "note": "synthesized from the verdict: the result and the nominal verdict are PASS "
                                      f"({P(rp, 'verdict')}), which states the whole stroke proved; the JSON lists no "
                                      f"finer proved intervals. {_d(res.get('coverage')).get('method') or ''}".strip(),
                              "json_path": nominal_path})
        # evaluated poses the result reports (closest points of each search, the first failure pose)
        for sk in ("seated", "near_seat", "clear_segment", "others", "start", "non_separated", "separated", "traces"):
            found = []
            self._collect_closest(res.get(sk), P(rp, sk), vkey, found, 0)
            for e in found:
                floor, limit = self._stage_floor(kind, res, sk, e["_search"])
                # exact up to the search's limit, or where that search's own proven bound equals the distance
                if above(e["distance_mm"], limit) and not (e["_bound"] is not None and
                                                           e["_bound"] >= e["distance_mm"] - ROUND_MM):
                    e["upper_bound"] = True
                e.update(stage=sk, pair=_ordered(e.get("pair"), moving))
            sampled += found
        ff, ffp, scenario = _d(res.get("first_failure")), P(rp, "first_failure"), None
        if not ff and _d(var.get("first_failure")):
            ff, ffp = var["first_failure"], P(rp, "variation", "first_failure")
            scenario = {"text": self._variation_text(ff), "values": ff.get("configuration"),
                        "json_path": P(ffp, "configuration")}
        first_failure = None
        # a variation states the same pose twice: s_mm from the CAD pose (this motion's axis) and t_mm from the varied seat
        fval = _num(ff.get("s_mm")) if scenario else _num(ff.get(vkey))
        if ff and fval is not None:
            if kind == "swing":
                br = _pair2(ff.get("bracket_deg"))
                stretch = _pair2(ff.get("stretch_bracket_deg"))
            else:
                br = _pair2(ff.get("start_bracket_mm")) or _pair2(ff.get("bracket_mm"))
                stretch = _pair2(ff.get("bracket_mm")) if ff.get("start_bracket_mm") else None
            iv = _pair2(ff.get("interval_deg")) or _pair2(ff.get("interval_mm"))
            if scenario:
                br, stretch, iv = (self._in_s(var, ff, x) for x in (br, stretch, iv))
            first_failure = _drop_none({"value": fval, "bracket": br, "stretch_bracket": stretch, "interval": iv,
                                        "pair": _ordered(ff["pair"], moving) if isinstance(ff.get("pair"), list) else [],
                                        "faces": self.faces(ff.get("faces"), P(ffp, "faces")),
                                        "kind": ff.get("kind"), "witness_id": ff.get("witness_id"),
                                        "stage": ff.get("stage"), "scenario": scenario, "json_path": ffp})
            near = self.where_from(ff.get("witness"), P(ffp, "witness"))
            if near:
                first_failure["near"] = {**near, "value": fval}
            if _num(ff.get("distance_mm")) is not None:
                sampled.append(_drop_none({"value": fval, "distance_mm": float(ff["distance_mm"]),
                                           "pair": first_failure["pair"] or None, "stage": ff.get("stage"),
                                           "scenario": scenario["text"] if scenario else None,
                                           "source": "checker_evaluated", "json_path": P(ffp, "distance_mm")}))
        fu = _d(res.get("first_unproved")) or _d(var.get("first_unproved"))
        first_unproved = None
        if fu:
            iv = None
            for k in unit_keys:
                iv = _pair2(fu.get(k))
                if iv:
                    break
            if iv:
                iv = iv if _d(res.get("first_unproved")) else self._in_s(var, fu, iv)
                lo_, hi_ = (m["rotation"]["from_deg"], m["rotation"]["to_deg"]) if kind == "swing" else \
                    (m["translation"]["from_mm"], m["translation"]["to_mm"])
                start = iv[0] if hi_ >= lo_ else iv[1]          # procedure.py _pair_and_pose: traversal order
                first_unproved = {"value": start, "interval": iv, "pair": _ordered(fu.get("pair"), moving),
                                  "code": fu.get("code"),
                                  "json_path": P(rp, "first_unproved") if _d(res.get("first_unproved"))
                                  else P(rp, "variation", "first_unproved")}
        lim = _d(res.get("limiting"))
        limiting = worst = None
        lkey = "at_deg" if kind == "swing" else "at_t_mm"
        # the search the limiting record was taken from: the same value, distance and faces
        src = next((e for e in sampled if lim and "_faces" in e and _same_num(e["value"], lim.get(lkey))
                    and _same_num(e["distance_mm"], lim.get("worst_observed_mm"))
                    and e["_faces"] == lim.get("faces")), None)
        stage = src["stage"] if src else "near_seat" if lim.get("criterion") == "near_seat_floor" else None
        floor, limit = self._stage_floor(kind, res, stage, lim.get("search"))
        if lim:
            lv = _num(lim.get(lkey))
            limiting = _drop_none({"value": lv,
                                   "pair": _ordered(lim["pair"], moving) if isinstance(lim.get("pair"), list) else [],
                                   "faces": self.faces(lim.get("faces"), P(rp, "limiting", "faces")),
                                   "proved_bound_mm": self.least_bound(_num(lim.get("proved_bound_mm")), res),
                                   "worst_observed_mm": lim.get("worst_observed_mm"),
                                   "margin_mm": lim.get("margin_mm"), "criterion": lim.get("criterion"),
                                   "stage": stage, "search": lim.get("search"), "requirement_mm": _d(floor).get("mm"),
                                   "upper_bound": src.get("upper_bound") if src else
                                   above(_num(lim.get("worst_observed_mm")), limit) or None,
                                   "near": {**src["_near"], "value": lv} if src and src["_near"] else None,
                                   "json_path": P(rp, "limiting")})
            if lv is not None and _num(lim.get("worst_observed_mm")) is not None:
                worst = _drop_none({"value": lv, "distance_mm": float(lim["worst_observed_mm"]),
                                    "pair": limiting["pair"], "faces": limiting["faces"], "stage": stage,
                                    "upper_bound": limiting.get("upper_bound"), "near": limiting.get("near"),
                                    "json_path": P(rp, "limiting")})
        nominal = [e for e in sampled if not e.get("scenario")]
        if worst is None and nominal:
            e = min(nominal, key=lambda x: x["distance_mm"])
            worst = _drop_none({"value": e["value"], "distance_mm": e["distance_mm"], "pair": e.get("pair") or [],
                                "faces": [], "stage": e.get("stage"), "upper_bound": e.get("upper_bound"),
                                "json_path": e["json_path"]})
        for e in sampled:
            for k in [k for k in e if k.startswith("_")]:
                del e[k]
        # Phase 17 (P6): the checker's limiting record is the nominal geometry's; a height variation is judged apart from it
        scope = "nominal geometry" if var.get("evaluated") else None
        for rec in (limiting, worst):
            if rec and scope:
                rec["scope"] = scope
        if floor:
            m["floor"] = _drop_none({"mm": floor["mm"], "stage": stage, "pair": limiting["pair"] if limiting else None,
                                     "json_path": P(rp, *floor["_path"])})
        m["curve"] = _drop_none({
            "role": "limiting", "available": False, "pair": limiting["pair"] or None if limiting else None,
            "stage": stage, "scope": scope, "floor_mm": _d(floor).get("mm"), "exact_up_to_mm": limit,
            "bound_mm": limiting.get("proved_bound_mm") if limiting else None, "json_path": P(rp, "limiting"),
            "reason": {"code": "not_evaluated", "message": "this operation was not evaluated"} if not res else
            {"code": "not_a_profile", "message": NOT_A_PROFILE.format(kind=str(kind).replace("_", "-"))}})
        # the limit of a stretch is that of the stage which it comes from; a lift-off asks for less near its seat, against its base, than on the way (browser review of rc3, mcux)
        low, all_ = _num(_d(res.get("near_seat")).get("floor_mm")), _num(_d(res.get("requirement")).get("min_clearance_mm"))
        for t in certified:
            if t["kind"] in ("violation", "interference", "unproved"):
                t["requirement_mm"] = low if t.get("stage") == "near_seat" else all_ if t.get("stage") in ("clear_segment", "non_separated", "others") else None
        near_, far_ = _pair2(_d(res.get("near_seat")).get("interval_mm")), _pair2(_d(res.get("clear_segment")).get("interval_mm"))
        if low is not None and near_ and far_:
            m["limits"] = [{"lo": near_[0], "hi": near_[1], "mm": low, "against": "base"}, {"lo": far_[0], "hi": far_[1], "mm": _num(res["clear_segment"].get("floor_mm")) or all_, "against": "base"},
                           {"lo": near_[0], "hi": far_[1], "mm": all_, "against": "others"}]
        m["tracks"] = {"certified": self._sorted_iv(certified), "sampled": sorted(
            _unique([_drop_none(e) for e in sampled]), key=lambda x: x["value"])}
        m["first_failure"] = first_failure
        m["first_unproved"] = first_unproved
        m["worst"] = worst
        m["limiting"] = limiting
        fam = "swing" if kind == "swing" else kind
        m["witness_poses"] = self.witness_poses(q.get("witnesses"), P(qp, "witnesses"), fam, moving)
        if res.get("verdict") is not None:
            m["engine_verdict"] = {"raw": res.get("verdict"), "json_path": P(rp, "verdict")}
        grp = _d(res.get("group"))
        if _d(grp.get("moving")).get("members"):
            m["group"] = {"name": grp["moving"].get("group"), "members": grp["moving"]["members"]}
        bp = {}
        self.state_base_poses(state, moving, bp)
        if bp:
            m["base_poses"] = bp
        if kind == "swing" and not res:
            self.warn(f"{op.get('id')}: swing not evaluated; the motion is drawn from the declared path only")
        return self.add_motion(m)

    def lift_off_stages(self, res, rp, variation):
        """The lift-off stages that state an interval of t (near_seat, clear_segment): a stage whose own status is PASS
        is proved_clear over its interval; any other status leaves the stage interval unproved, and the stage's own
        violations[] / unproved[] stretches are listed as stated."""
        out = []
        for name in ("near_seat", "clear_segment"):
            st = _d(res.get(name))
            iv = _pair2(st.get("interval_mm"))
            if not iv:
                continue
            sp = P(rp, name)
            status = st.get("status")
            floor = st.get("floor_mm")
            pairs = _unique([x.get("pair") for x in _l(st.get("pairs")) if isinstance(_d(x).get("pair"), list)]
                            + [[_l(_d(x.get("pieces")).get("moving"))[0], _l(_d(x.get("pieces")).get("base"))[0]]
                               for x in _l(st.get("credited")) if isinstance(x, dict)
                               and _l(_d(x.get("pieces")).get("moving")) and _l(_d(x.get("pieces")).get("base"))]
                            + [x.get("set") for x in _l(st.get("searches")) if isinstance(_d(x).get("set"), str)])
            sc = {"scope": "stage", "stage": name, "pairs": pairs or None}
            if not pairs:                   # the stage covers the moving part against the base (result.solids)
                sol = _d(res.get("solids"))
                sc["pairs"] = [[m_, b_] for m_ in _l(sol.get("moving")) for b_ in _l(sol.get("base"))] or None
                sc["pairs_note"] = ("moving x base solids from result.solids: the stage lists no finer pair set"
                                    + (f" ({st.get('note')})" if isinstance(st.get("note"), str) else ""))
            extra = (" Nominal configuration; the height-variation proof is result.variation." if variation else "")
            least = self.least_bound(_num(st.get("certified_lower_bound_mm")), st)
            if status == "PASS":
                out.append({"lo": min(iv), "hi": max(iv), "kind": "proved_clear", **sc,
                            "note": f"stage {name} PASS over its interval, for this stage's pairs only: proved "
                                    f">= {floor} mm "
                                    f"(certified lower bound {'not recorded' if least is None else proven_text(least) + ' mm'}); other present "
                                    "solids are proved in stage `others`, the seat contact at t = 0 in stage `seated`."
                                    + extra, "json_path": P(sp, "status")})
            else:
                out.append({"lo": min(iv), "hi": max(iv), "kind": "unproved", **sc,
                            "note": f"stage {name} status {status}: not proved over its interval (floor {floor} mm); "
                                    "finer stretches, where stated, are listed separately." + extra,
                            "json_path": P(sp, "status")})
            for key, kd in (("violations", "violation"), ("unproved", "unproved")):
                for k, v in enumerate(_l(st.get(key))):
                    viv = _pair2(_d(v).get("interval_mm"))
                    if viv:
                        vset = _d(v).get("set")
                        out.append({"lo": min(viv), "hi": max(viv), "kind": kd, "scope": "stage", "stage": name,
                                    "pairs": [vset] if isinstance(vset, str) else sc["pairs"],
                                    "note": f"stage {name} {key[:-1] if key == 'violations' else key}: "
                                            f"{_d(v).get('set') or ''}".strip(),
                                    "json_path": P(sp, key, k)})
        return out

    def _stage_floor(self, kind, res, stage, search):
        """({mm, stage, json_path}, exact limit): the floor a stage's search is judged against and the largest distance it
        measures exactly. Lift-off judges the near-seat stretch against its own floor; a trace search c3 looks for contact
        only (contact_floor_mm). The straight-line searches use the engine's neighbourhood (ENGINE_MARGIN_MM, not recorded
        in these results); a swing skips parts it has proven to keep floor + band (swing.RotSearch), so above that its
        distances are upper bounds."""
        req = _d(res.get("requirement"))
        band = _num(req.get("band_mm"))
        if stage == "near_seat" and _num(_d(res.get("near_seat")).get("floor_mm")) is not None:
            mm, path = _num(res["near_seat"]["floor_mm"]), ("near_seat", "floor_mm")
        elif search == "c3" and _num(req.get("contact_floor_mm")) is not None:
            mm, path = _num(req["contact_floor_mm"]), ("requirement", "contact_floor_mm")
        else:
            mm, path = _num(req.get("min_clearance_mm")), ("requirement", "min_clearance_mm")
        if mm is None:
            return None, None
        exact = stage in ("seated", "start") or band is None         # measured at one pose, not by a search
        return ({"mm": mm, "stage": stage, "_path": path},
                None if exact else exact_up_to(mm, band, 0.0 if kind == "swing" else ENGINE_MARGIN_MM, self.kernel))

    @staticmethod
    def _in_s(var, rec, iv):
        """A stretch of a height variation on the motion's axis s. The checker states the stretches of a support column in
        u, the lift relative to that column (seat_variation: u = s - delta, delta = the shared and the column's own height
        change). delta is the one of the record's configuration, else the range over every configuration."""
        piece = rec.get("piece")
        if iv is None or not isinstance(piece, str) or not piece.startswith("support:"):
            return iv
        name, c = piece.split(":", 1)[1], rec.get("configuration")
        if isinstance(c, dict):
            shared, height = [_num(c.get("shared_mm"))] * 2, [_num(_d(c.get("pairs")).get(name))] * 2
        else:
            shared = _pair2(var.get("shared_mm"))
            height = next((_pair2(x.get("height_mm")) for x in _l(var.get("pairs")) if _d(x).get("name") == name), None)
        return [iv[i] + sum((r or [0.0, 0.0])[i] or 0.0 for r in (shared, height)) for i in (0, 1)]

    @staticmethod
    def _variation_text(ff):
        """"height variation: shared +0.400 mm, pad_b +0.050 mm" for the configuration of a variation's first failure."""
        c = _d(ff.get("configuration"))
        vals = [("shared", c.get("shared_mm"))] + sorted(_d(c.get("pairs")).items())
        shown = [f"{k} {_num(v):+.3f} mm" for k, v in vals if _num(v)]
        return "height variation: " + (", ".join(shown) if shown else "nominal heights")

    def _collect_closest(self, o, path, vkey, out, depth, own=None):
        """The closest evaluated point of every search of one stage. The pair is the solids its two faces belong to (for a
        group these are the limiting members), else the pair the search names. Keys that start with "_" are for the caller:
        the search's name and proven bound, its faces and its two points."""
        if depth > 4 or o is None:
            return
        if isinstance(o, list):         # every entry: a stage lists all pairs, the evaluated ones may come last
            for i, x in enumerate(o[:MAX_SAMPLES_PER_TRACK]):
                self._collect_closest(x, P(path, i), vkey, out, depth + 1)
            return
        if not isinstance(o, dict):
            return
        if _num(o.get(vkey)) is not None and _num(o.get("distance_mm")) is not None and \
                (o.get("moving_xyz_mm") is not None or o.get("base_xyz_mm") is not None):
            fc = _d(o.get("faces")) or {"moving": o.get("moving_face"), "base": o.get("base_face")}
            ends = [_d(fc.get("moving")).get("solid"), _d(fc.get("base") or fc.get("obstacle")).get("solid")]
            rec = own or {}
            named = rec.get("pair") if isinstance(rec.get("pair"), list) else (
                [rec["moving"], rec["obstacle"]] if isinstance(rec.get("moving"), str)
                and isinstance(rec.get("obstacle"), str) else None)
            out.append({**_drop_none({"value": float(o[vkey]), "distance_mm": float(o["distance_mm"]),
                                      "pair": ends if all(isinstance(x, str) for x in ends) else named,
                                      "source": "checker_evaluated", "json_path": path}),
                        "_search": rec.get("search"), "_bound": _num(rec.get("certified_lower_bound_mm")),
                        "_faces": o.get("faces"), "_near": self.where_from(o, path)})
        for k in ("closest", "limiting_local_pair"):
            if isinstance(o.get(k), dict):
                self._collect_closest(o[k], P(path, k), vkey, out, depth + 1, o)
        for i, x in enumerate(_l(o.get("pairs"))[:MAX_SAMPLES_PER_TRACK]):
            if isinstance(x, dict) and isinstance(x.get("closest"), dict):
                self._collect_closest(x["closest"], P(path, "pairs", i, "closest"), vkey, out, depth + 1, x)

    # ---- witness poses --------------------------------------------------------------------------
    def witness_poses(self, ws, wpath, family, moving):
        out = []
        for path_, w in self._witness_list(ws, wpath):
            if w.get("error"):
                self.warn(f"witness {w.get('id')} carries an error: {w.get('error')} ({path_})")
                continue
            pose = _d(w.get("pose"))
            if not pose:
                continue
            fam = w.get("family") or "generic"
            mv = _d(w.get("mover"))
            key = mv.get("key") if isinstance(mv.get("key"), str) else None
            if key is None:
                sol = [s for s in _l(mv.get("solids")) if isinstance(s, str)]
                if not sol:
                    sol = [x.get("solid") for x in _l(mv.get("parts")) if isinstance(x, dict)
                           and isinstance(x.get("solid"), str)]
                key = sol[0] if sol else None
            if key is None:
                self.unsupported_("witness_pose_unreadable", f"witness {w.get('id')} names no moving solid", path_)
                continue
            try:
                e = self._witness_pose(w, pose, fam, key, path_)
            except (ValueError, TypeError, KeyError) as ex:
                self.unsupported_("witness_pose_unreadable", f"witness {w.get('id')}: {type(ex).__name__}: {ex}",
                                  P(path_, "pose"))
                continue
            if e is None:
                continue
            if moving and key not in moving and not key.startswith("@env:"):
                e["note"] = f"witness mover {key} is not among the motion's moving solids"
            out.append(e)
        return out

    def _witness_pose(self, w, pose, fam, key, path_):
        rots = [r for r in _l(pose.get("rotations")) if isinstance(r, dict)]

        def rot_mat(r):
            return poses.rotation(_vec3(r["point_mm"]), _vec3(r["axis"]), float(r["angle_deg"]))
        base = list(poses.IDENTITY)
        parts = []
        if fam == "swing":
            for r in rots:                                   # replay.state_posed: state rotations first
                if r.get("pose") == "state" and key in _l(r.get("solids")) and _num(r.get("angle_deg")):
                    base = poses.compose(rot_mat(r), base)
                    parts.append(f"state rotation {r.get('angle_deg')} deg")
            sw = next((r for r in rots if r.get("pose") == "swing"), None)
            if sw is None:
                self.unsupported_("witness_pose_unreadable", f"witness {w.get('id')}: no rotation with pose "
                                  "'swing' (replay applies none to the mover)", P(path_, "pose", "rotations"))
                return None
            value = float(sw["angle_deg"])
            motion_m = rot_mat(sw) if value else list(poses.IDENTITY)
            mat = poses.compose(motion_m, base)
            e = {"witness_id": w.get("id"), "kind": w.get("kind"), "value": value, "mat4": mat, "solid": key,
                 "json_path": P(path_, "pose"), "source": "witness"}
            if _num(pose.get("angle_deg")) is not None:
                e["value_reported"] = float(pose["angle_deg"])
        elif fam in ("lift_off", "slide"):
            for r in rots:
                if r.get("pose") == "state" and key in _l(r.get("solids")) and _num(r.get("angle_deg")):
                    base = poses.compose(rot_mat(r), base)
                    parts.append(f"state rotation {r.get('angle_deg')} deg")
            mt = _vec3(pose.get("mover_translation_mm")) or [0.0, 0.0, 0.0]
            if isinstance(w.get("variation"), dict) and _num(pose.get("s_mm")) is not None:
                value = float(pose["s_mm"])                  # variation: s = translation from the CAD pose
            elif _num(pose.get("t_mm")) is not None:
                value = float(pose["t_mm"])
            else:
                self.unsupported_("witness_pose_unreadable", f"witness {w.get('id')}: no t_mm", P(path_, "pose"))
                return None
            mat = poses.compose(poses.translation_vector(mt), base)
            e = {"witness_id": w.get("id"), "kind": w.get("kind"), "value": value, "mat4": mat, "solid": key,
                 "json_path": P(path_, "pose"), "source": "witness"}
            if pose.get("obstacle_translation_mm") is not None:
                e["obstacle_translation_mm"] = pose.get("obstacle_translation_mm")
        else:                                                # witnesses.pose_trsf (insertion family)
            for r in rots:
                if key in _l(r.get("solids")) and _num(r.get("angle_deg")):
                    base = poses.compose(rot_mat(r), base)
                    parts.append(f"{'tolerance ' + str(r.get('tolerance')) if r.get('tolerance') else r.get('pose') or 'rotation'}"
                                 f" {r.get('angle_deg')} deg")
            off = _vec3(_d(pose.get("solid_offsets_mm")).get(key))
            if off and any(off):
                base = poses.compose(poses.translation_vector(off), base)
                parts.append(f"solid offset {off}")
            mt = _vec3(pose.get("mover_translation_mm")) or [0.0, 0.0, 0.0]
            if _num(pose.get("travel_mm")) is None:
                if pose.get("travel_mm") is None and not any(mt):
                    return None                              # a static witness (clearance): no motion pose
                self.unsupported_("witness_pose_unreadable", f"witness {w.get('id')}: no travel_mm",
                                  P(path_, "pose"))
                return None
            value = float(pose["travel_mm"])
            mat = poses.compose(poses.translation_vector(mt), base)
            e = {"witness_id": w.get("id"), "kind": w.get("kind"), "value": value, "mat4": mat, "solid": key,
                 "json_path": P(path_, "pose"), "source": "witness"}
            if pose.get("scenario"):
                e["scenario"] = pose.get("scenario")
        if not poses.is_identity(base, 0.0):
            e["base"] = base
            e["base_parts"] = parts
        return e

    def legacy_witness_poses(self, res, rp, moving):
        """Evaluated poses of a legacy check result that carry translation_mm (rounded to 1e-6 by check.py)."""
        out = []
        key = moving[0] if moving else None

        def add(rec, path_, wid):
            rec = _d(rec)
            tr, tv = _vec3(rec.get("translation_mm")), _num(rec.get("travel_mm"))
            if tr is None or tv is None:
                return
            out.append({"witness_id": wid, "kind": "evaluated_pose", "value": tv,
                        "mat4": poses.translation_vector(tr), "solid": key, "json_path": path_,
                        "precision_mm": LEGACY_PRECISION_MM, "source": "legacy_check"})
        add(res.get("first_violation"), P(rp, "first_violation"), "first_violation")
        add(res.get("closest_approach"), P(rp, "closest_approach"), "closest_approach")
        for i, p in enumerate(_l(res.get("pairs"))):
            p = _d(p)
            pp = P(rp, "pairs", i)
            add(p.get("closest"), P(pp, "closest"), f"pairs[{i}].closest")
            for key2 in ("violations", "contact_intervals", "allowed_contacts"):
                for k, run in enumerate(_l(p.get(key2))):
                    add(_d(run).get("witness"), P(pp, key2, k, "witness"), f"pairs[{i}].{key2}[{k}].witness")
            for k, pr in enumerate(_l(p.get("probes"))):
                add(pr, P(pp, "probes", k), f"pairs[{i}].probes[{k}]")
        return out

    # ============================================================================== legacy check / holes
    def legacy_inputs(self, asm):
        asm = _d(asm)
        files = _l(asm.get("files"))
        if files:
            for i, f in enumerate(files):
                f = _d(f)
                self.inputs.append(_drop_none({"slot": f.get("slot") or i + 1, "file": f.get("file") or f.get("source"),
                                               "sha256": f.get("sha256"), "json_path": P("assembly", "files", i)}))
        elif asm.get("file") or asm.get("source"):
            self.inputs.append(_drop_none({"slot": 1, "file": asm.get("file") or asm.get("source"),
                                           "sha256": asm.get("sha256"), "solids": asm.get("solids"),
                                           "json_path": "assembly"}))
        return 1 if len(self.inputs) <= 1 else None

    def legacy_check(self):
        o = self.obj
        rule = _d(o.get("rule"))
        name = rule.get("name") or rule.get("file") or "rule"
        single = self.legacy_inputs(o.get("assembly"))
        self.project = {"name": rule.get("name"), "file": rule.get("file")}
        v = self.verdict_of(o.get("verdict"), "verdict", what="rule verdict")
        self.verdict = {"overall": v, "raw": o.get("verdict"), "json_path": "verdict"}
        sel = _d(o.get("selection"))
        keymap = _KeyMap(single_slot=single)
        moving = []
        for x in _l(sel.get("moving")):
            x = _d(x)
            if x.get("path") is not None and x.get("slot") is not None:
                moving.append(f"@{x['slot']}:{x['path']}")
                keymap.add(moving[-1])
        for k in ("stops", "receptacle"):
            for x in _l(sel.get(k)):
                x = _d(x)
                if x.get("path") is not None and x.get("slot") is not None:
                    keymap.add(f"@{x['slot']}:{x['path']}")
        if not moving:
            moving = [keymap(m) for m in _l(_d(o.get("motion")).get("moving"))]
        self.advise(enough.as_check(o), rule=True)
        self.advice = {k: {**x, "key": f"{keymap(o['pairs'][k[1]].get('moving'))} | {keymap(o['pairs'][k[1]].get('obstacle'))}"} for k, x in self.advice.items()}
        summ = _d(o.get("summary"))
        fid = f"rule:{name}"
        motion = None
        if o.get("motion") or o.get("stroke"):
            motion = self.engine_motion(o, "", fid=fid, mid=f"motion:{name}", moving=moving, keymap=keymap,
                                        param="travel", nominal_v=v, nominal_path="verdict", witnesses=None,
                                        wpath=None, state=_whole_scene(), convention=_d(o.get("stroke")).get("note"),
                                        json_path="motion", legacy=True)
        f = {"id": fid, "requirement_id": name, "kind": "usb_mating" if o.get("mode") == "usb" else "check",
             "verdict": v, "verdict_raw": o.get("verdict"), "verdict_path": "verdict", "aspect": "nominal",
             "headline": summ.get("headline") or f"{name}: {o.get('verdict')}",
             "lines": self.told_lines(summ.get("lines")),
             "basis": _d(o.get("requirement")).get("basis"), "reasons": self.reasons(o.get("reasons"), "reasons"),
             "json_path": ""}
        ca = _d(o.get("closest_approach"))
        req = _d(o.get("requirement"))
        rows, start = self._rows.get(motion["id"], ([], 0.0)) if motion else ([], 0.0)
        lim = _d(_d(motion).get("limiting"))
        if _num(ca.get("distance_mm")) is not None:
            T = _num(ca.get("requirement_mm")) if _num(ca.get("requirement_mm")) is not None else \
                _num(req.get("min_clearance_mm"))
            # Phase 17 (P4): proven_lower_bound_after_band_mm is a distance and holds for the closest pair alone, so it is
            # given as that pair's bound. A margin is certified only as the minimum over every ordinary pair.
            cert = self.certificate(o, "move")
            cov = self.coverage_of(rows, cert)
            proved = cov.get("margin_mm") if v == "PASS" else None
            after = _num(ca.get("proven_lower_bound_after_band_mm"))
            if lim.get("proved_bound_mm") is None or _num(req.get("band_mm")) is None or \
                    not _same_num(after, max(_num(ca.get("certified_lower_bound_mm")) - req["band_mm"], 0.0), CERT_MM):
                after = None
            else:
                after = bounds.down(max(bounds.least(lim["proved_bound_mm"], req["band_mm"]), 0))
            f["margin"] = _drop_none({
                "value_mm": ca.get("distance_mm"), "requirement_mm": T, "proved_mm": proved,
                "overlap": overlaps.of(o, [ca.get("moving"), ca.get("obstacle")], _num(ca.get("distance_mm"))),
                "proved_withheld": None if v != "PASS" else self.proved(1, None, "closest_approach")[1] or
                "; ".join(cert.why[:3]) or None,
                "proved_scope": {k: cov[k] for k in ("pairs", "evaluated", "pruned", "contact_pairs")}
                if proved is not None else None,
                "kind": "lowest_evaluated", "json_path": "closest_approach", "note": ca.get("value_kind"),
                "pair": lim.get("pair"), "label": _names([ca.get("moving"), ca.get("obstacle")]),
                "upper_bound": lim.get("upper_bound"),
                "pair_bound": {"distance_mm": after, "pair": lim.get("pair"),
                               "json_path": "closest_approach.proven_lower_bound_after_band_mm"}
                if after is not None else None})
        dim = _d(summ.get("dimension"))
        if v == "FAIL" and isinstance(dim.get("text"), str):
            f["change"] = {"text": self.zeros.get(dim["text"], dim["text"]), **{k: dim[k] for k in ("kind", "axis", "overlap_mm", "change_mm",
                                                                       "direction") if k in dim},
                           "json_path": "summary.dimension"}
        ins = _d(summ.get("inspect"))
        w = self.where_from(ins, "summary.inspect")
        if w:
            # the checker takes this point from the first row with the same obstacle, whichever solid moves in it
            mark = _d(_d(motion).get("first_failure")) if v == "FAIL" else lim
            f["where"] = self.bind_where(w, rows, start, prefer=mark.get("pair_id"))
        bl = _d(summ.get("blocking_or_limiting"))
        f["parts"] = list(moving) + [keymap(bl.get("moving")), keymap(bl.get("obstacle"))]
        if summ.get("next_steps"):
            f["next_steps"] = [x for x in _l(summ.get("next_steps")) if isinstance(x, str)]
        f["state"] = _whole_scene()
        if motion:
            f["motion_id"] = motion["id"]
            ff = motion.get("first_failure")
            if v == "FAIL" and ff:
                f["at"] = _drop_none({"param": "travel", "value": ff["value"], "unit": "mm",
                                      "bracket": ff.get("bracket"), "kind": "first_failure",
                                      "json_path": ff["json_path"]})
            elif motion.get("worst"):
                f["at"] = {"param": "travel", "value": motion["worst"]["value"], "unit": "mm", "kind": "worst",
                           "json_path": motion["worst"]["json_path"]}
        f["coverage"] = self.coverage(o, None, motion)
        f["statements"] = self.said({"result": o, "items": [{"parts": [keymap(p.get("moving")), keymap(p.get("obstacle"))]} for p in map(_d, _l(o.get("pairs")))],
                                     "margin": {"item": f"{keymap(_d(o.get('closest_approach')).get('moving'))} | {keymap(_d(o.get('closest_approach')).get('obstacle'))}"}}, "move", "travel")
        self.add_changes(f, "pairs", o, motion, [
            {"key": f"{keymap(p.get('moving'))} | {keymap(p.get('obstacle'))}", "label": _names([p.get("moving"), p.get("obstacle")]), "status": "FAIL",
             "parts": [keymap(p.get("moving")), keymap(p.get("obstacle"))], "correction": _d(p.get("dimension")).get("text"), "json_path": P("pairs", k),
             "value_mm": _num(_d(p.get("closest")).get("distance_mm")), "requirement_mm": _num(p.get("requirement_mm"))}
            for k, p in enumerate(map(_d, _l(o.get("pairs")))) if p.get("status") == "FAIL"])
        self.add_finding(f)

    def legacy_holes(self):
        o = self.obj
        rule = _d(o.get("rule"))
        name = rule.get("name") or rule.get("path") or "holes"
        single = self.legacy_inputs(o.get("assembly"))
        self.project = {"name": rule.get("name"), "file": rule.get("path") or rule.get("file")}
        v = self.verdict_of(o.get("verdict"), "verdict", what="holes verdict")
        self.verdict = {"overall": v, "raw": o.get("verdict"), "json_path": "verdict"}
        summ = _d(o.get("summary"))
        items, parts = [], []
        for i, h in enumerate(_l(o.get("holes"))):
            h = _d(h)
            hp = P("holes", i)
            bp = h.get("board_part")
            ps = [f"@{single}:{x}" if single and isinstance(x, str) else x
                  for x in [bp] + _l(_d(h.get("partner")).get("parts")) if isinstance(x, str)]
            xyz = _vec3(h.get("center_seat_xyz")) or _vec3((_l(h.get("opening_centers_xyz")) or [None])[0])
            adv = _d(h.get("advice"))
            it = _drop_none({"key": h.get("name") or h.get("id"), "kind": "hole", "label": h.get("name") or h.get("id"),
                             "status": h.get("status"), "parts": ps, "value_mm": h.get("clearance_mm"),
                             "offset_mm": h.get("offset_mm"), "reasons": h.get("reasons") or None,
                             "correction": adv.get("change") if h.get("status") == "FAIL" else None,
                             "json_path": hp})
            if xyz:
                it["where"] = {"xyz_mm": xyz, "json_path": P(hp, "center_seat_xyz")}
            items.append(it)
            if h.get("status") != "PASS":
                parts += ps
        f = {"id": f"rule:{name}", "requirement_id": name, "kind": "pcb_mounting", "verdict": v,
             "verdict_raw": o.get("verdict"), "verdict_path": "verdict", "aspect": "nominal",
             "headline": summ.get("headline") or f"{name}: {o.get('verdict')}",
             "lines": self.told_lines(summ.get("lines")),
             "reasons": self.reasons(o.get("reasons"), "reasons"), "items": items or None,
             "parts": parts, "json_path": ""}
        bad = next((it for it in items if it.get("status") == "FAIL" and it.get("correction")), None)
        if bad:
            f["change"] = {"text": bad["correction"], "item": bad["key"], "json_path": bad["json_path"]}
        w = next((it.get("where") for it in items if it.get("status") != "PASS" and it.get("where")), None)
        if w:
            f["where"] = w
        f["coverage"] = {"against": _unique([x for it in items for x in _l(it.get("parts"))[1:]]), "left_out": None}
        f["statements"] = self.said({"result": o, "items": [{"key": f"hole:{it.get('key')}", "parts": it.get("parts")} for it in items]}, "pcb_mounting")
        self.add_changes(f, "holes")
        self.add_finding(f)

    # ============================================================================== replay reports
    def replay_doc(self):
        o = self.obj
        summ = _d(o.get("summary"))
        self.verdict = {"overall": "NOT_RUN", "raw": None,
                        "note": "a replay report re-measures a result's witnesses; it carries no design verdict"}
        ws = []
        for i, w in enumerate(_l(o.get("witnesses"))):
            w = _d(w)
            ws.append(_drop_none({"id": w.get("id"), "kind": w.get("kind"), "family": w.get("family"),
                                  "rule": w.get("rule"), "item": w.get("item"), "status": w.get("status"),
                                  "message": w.get("message"), "differences": w.get("differences"),
                                  "result_path": w.get("path"), "json_path": P("witnesses", i)}))
            if w.get("status") != "agree":
                self.warn(f"replay witness {w.get('id')}: {w.get('status')}"
                          + (f": {w.get('message')}" if w.get("message") else ""))
        self.replay = {"result": o.get("result"), "summary": summ or None, "exit": o.get("exit"),
                       "tolerances": o.get("tolerances"), "witnesses": ws}

    # ============================================================================== comparisons
    def comparison_doc(self):
        o = self.obj
        self.comparison = self.comparison_view(o, "")
        ov = _d(_d(o.get("verdict")).get("overall"))
        after = ov.get("after")
        self.verdict = {"overall": self.verdict_of(after, "verdict.overall.after", what="comparison AFTER verdict"),
                        "raw": o.get("verdict"), "json_path": "verdict.overall.after",
                        "note": "the AFTER result's overall verdict, as the comparison copies it"}
        if ov.get("before") is not None:
            self.verdict["before"] = map_verdict(ov.get("before"))
        a = _d(o.get("after"))
        self.project = {"name": a.get("project"), "file": a.get("project_file")}
        for i, inp in enumerate(_l(a.get("inputs"))):
            inp = _d(inp)
            self.inputs.append(_drop_none({"slot": inp.get("slot"), "role": inp.get("role"), "file": inp.get("file"),
                                           "sha256": inp.get("sha256"), "json_path": P("after", "inputs", i)}))

    def side_bindings(self, side, name, own=None):
        """{alias: [node records]} for one side of a comparison, and a record of where it came from: this result's
        own parts[] (the AFTER side of a --baseline run) or the result file the comparison names, used only when it
        exists, parses, is a project result and its input sha256s are the ones the comparison recorded."""
        def table(res):
            return {pt.get("alias"): _node_records(pt.get("nodes")) for pt in _l(_d(res).get("parts"))
                    if isinstance(pt, dict) and isinstance(pt.get("alias"), str)}
        if own is not None:
            self.sides[name] = own
            return table(own), {"side": name, "status": "ok", "source": "this result's parts[]", "json_path": "parts"}
        side = _d(side)
        f = side.get("file")
        rec = {"side": name, "file": f}
        if not isinstance(f, str) or not f:
            return {}, {**rec, "status": "no_file", "note": f"the comparison names no {name} result file"}
        fp = os.path.expanduser(f)
        if not os.path.isabs(fp) and self.path:
            fp = os.path.join(os.path.dirname(os.path.abspath(self.path)), fp)
        # Phase 15 (portability): a comparison copied to another root still names the before/after result files by
        # their absolute paths on the machine that wrote it. The file of that name beside this result moved with it
        # and is preferred; the recorded location is read only when no such file is here. The input check below
        # decides either way, and binding sources never decide whether anything is current.
        if self.path and os.path.isabs(fp):
            here = os.path.join(os.path.dirname(os.path.abspath(self.path)), os.path.basename(fp))
            if os.path.normpath(here) != os.path.normpath(fp) and os.path.isfile(here):
                rec["recorded_path"] = fp
                fp = here
        rec["path"] = fp
        try:
            with open(fp, "rb") as fh:
                res = json.loads(fh.read().decode("utf-8"))
        except OSError as e:
            return {}, {**rec, "status": "missing", "note": f"{name} result file not readable ({e.strerror or e}); "
                        "its part bindings are not shown"}
        except (UnicodeDecodeError, ValueError) as e:
            return {}, {**rec, "status": "unreadable", "note": f"{name} result file is not JSON ({e})"}
        if not isinstance(res, dict) or res.get("kind") != PROJECT_KIND:
            return {}, {**rec, "status": "not_a_project_result",
                        "note": f"{name} file is not a motioncheck.project_result"}
        want = sorted((i.get("slot"), i.get("sha256")) for i in _l(side.get("inputs")) if isinstance(i, dict))
        got = sorted((i.get("slot"), i.get("sha256")) for i in _l(res.get("inputs")) if isinstance(i, dict))
        if want and want != got:
            return {}, {**rec, "status": "changed", "note": f"{name} result file now has other inputs than the "
                        "comparison recorded (it was rerun or replaced); its part bindings are not shown"}
        self.sides[name] = res
        return table(res), {**rec, "status": "ok", "source": f"{name} result file parts[]"}

    def pairs_of(self, r):
        """(pairs, limiting_changed, note) of one row of a comparison: every pair that failed before or fails now, and the limiting one of each side, with its
        own values before and after. The margin of the check is the limiting pair's: when that is another pair now, the difference of the two says
        nothing about either (Phase 19, cold user)."""
        def checks(side):
            doc = _d(self.sides.get(side))
            return [q for q in _l(doc.get("requirements")) if _d(q).get("id") == r.get("id")] or [
                _d(o).get("requirement") for p in _l(doc.get("procedures")) for o in _l(_d(p).get("operations")) if f"{_d(p).get('id')}/{_d(o).get('id')}" == r.get("id")]

        def items(side):
            return {it.get("key"): it for q in checks(side) for it in _l(_d(q).get("items")) if isinstance(it, dict)}
        lim, raw = _d(_d(r.get("margin")).get("nominal")), {k: items(k) for k in ("before", "after")}
        limiting, out = {"before": lim.get("item_before"), "after": lim.get("item_after")}, []
        for x in map(_d, _l(r.get("items"))):
            if x.get("aspect") != "nominal":
                continue
            key, row, roles = x.get("key"), {}, []
            needs = {k: _num(_d(raw[k].get(key)).get("requirement_mm")) for k in ("before", "after")}      # the two results can ask for different gaps: each side has its own
            if r.get("definition_changed") is False:                                                        # the comparison records that both ask for the same: then one side's limit is the other's
                needs = {"before": needs["before"] if needs["before"] is not None else needs["after"], "after": needs["after"] if needs["after"] is not None else needs["before"]}
            need = needs["after"] if key in raw["after"] else needs["before"]
            for k, fail in (("before", "failed_before"), ("after", "fails_now")):
                o, it = _d(x.get(k)), _d(raw[k].get(key))
                margin, value = _num(o.get("margin_mm")), _num(it.get("value_mm"))
                if value is None and margin is not None and needs[k] is not None:
                    value = max(round(margin + needs[k], 6), 0.0)                             # (touching or overlapping: 0, and the margin is the change asked for)
                row[k] = None if margin is None or o.get("margin_kind") == "at_least" else {"value_mm": value, "margin_mm": margin, "status": o.get("status"),
                                                                                                              "overlap": overlaps.of([_d(q).get("result") for q in checks(k)], x.get("parts"), value)}
                where = it.get("where") or (x.get("where") if x.get("where_from") == k else None)
                row["at_" + k] = {n: v for n, v in _d(where).items() if n in ("xyz_mm", "at_stroke_mm", "at_deg", "at_t_mm") and v is not None} or None
                roles += [fail] if o.get("status") == "FAIL" else []
                roles += ["limiting_" + k] if key is not None and key == limiting[k] else []
            if roles:
                out.append({"item": key, "label": x.get("label"), "pair": [p for p in _l(x.get("parts")) if isinstance(p, str)], "requirement_mm": need, "requirement_before_mm": needs["before"],
                            "requirement_after_mm": needs["after"], **row, "roles": roles})
        changed = None not in limiting.values() and limiting["before"] != limiting["after"]
        some = {k: next((s for q in checks(k) for s in statements.together(self.said(q, _d(q).get("kind")), self.said_of_cases(q, _d(q).get("tolerance")))), None) for k in ("before", "after")}      # the deciding statement of each side, with its own limit
        for k, s in some.items():
            open_ = _d(_d(self.sides.get(k)).get("not_proven"))                                        # a side with curved parts that nothing proved: its gap is what was found
            if s and s["quantity"] == "gap" and s["value"] and r.get("id") in [_d(x).get("id") for y in ([open_] if "checks" in open_ else open_.values()) for x in _l(_d(y).get("checks"))]:
                s["at_most"] = True
        recorded = _d(r.get("coverage"))                                                                # (a comparison of an earlier version has none: then from the two results)
        cover = {k: recorded.get(k) or next((self.coverage(q, result=_d(self.sides.get(k))) for q in checks(k)), None) for k in ("before", "after")}
        return out, changed, _pairs_note(out, changed, some), some, cover

    def comparison_view(self, c, base, own=None):
        # A comparison states what was recorded before and after, and what is not established (transitions.py). A file that credits a fix, of an earlier version or an edited one,
        # is read without its credit, and that is said: an answer of this Workbench holds none.
        summ = _d(c.get("summary"))
        granted = sorted({str(x) for x in _l(summ.get("verified_fix_rows"))} | {str(r.get("id")) for r in map(_d, _l(c.get("requirements")))
                                                                               if _d(r.get("fix")).get("credited") or _d(r.get("fix")).get("status") == "verified_fix"})
        if granted or summ.get("verified_fixes"):
            self.warn(f"the file credits a fix ({', '.join(granted[:4]) or summ.get('verified_fixes')}): this version verifies none, and shows what was recorded before and after")
        c = transitions.plain(c)
        summ = _d(c.get("summary"))

        def side(s, k):
            s = _d(s)
            return _drop_none({"file": s.get("file"), "project": s.get("project"), "inputs": s.get("inputs"),
                               "verdict": s.get("verdict"), "json_path": P(base, k)}, keep=("file",))

        self.sides = {}
        nb, src_b = self.side_bindings(c.get("before"), "before")
        na, src_a = self.side_bindings(c.get("after"), "after", own=own)
        rows = []
        for i, r in enumerate(_l(c.get("requirements"))):
            if not isinstance(r, dict):
                self.unsupported_("comparison_row_unreadable", f"requirements[{i}] is not an object",
                                  P(base, "requirements", i))
                continue
            rp = P(base, "requirements", i)
            rid = r["id"] if isinstance(r.get("id"), str) else f"requirements[{i}] (no name)"
            moved = _d(r.get("transition"))
            overall = _d(r.get("overall"))
            resolution = moved.get("status") or overall.get("change")
            nom, tol = _d(r.get("nominal")), _d(r.get("tolerance"))
            mg = _d(_d(r.get("margin")).get("nominal"))
            parts = [p for p in _l(nom.get("parts")) if isinstance(p, str)]
            if not parts:
                for it in _l(r.get("items")):
                    if isinstance(it, dict) and it.get("change") not in ("unchanged", None):
                        parts += [p for p in _l(it.get("parts")) if isinstance(p, str) and p.startswith("@")]
            where = None
            for rec, key in ((nom, "nominal"), (tol, "tolerance")):
                where = self.where_from(rec.get("where"), P(rp, key, "where"))
                if where:
                    # Phase 17 (P6): the location is one result's, at its own pose; for a resolved failure the before result's
                    if rec.get("where_from") in ("before", "after"):
                        where["side"] = rec["where_from"]
                    break
            row = {"id": rid, "kind": r.get("kind"), "presence": r.get("presence"),
                   "nominal": _drop_none({k: nom.get(k) for k in ("before", "after", "change", "before_state",
                                                                  "after_state", "item", "label", "why")},
                                         keep=("before", "after", "change")),
                   "tolerance": _drop_none({k: tol.get(k) for k in ("before", "after", "change", "before_state",
                                                                    "after_state", "item", "label", "why")},
                                           keep=("before", "after", "change")),
                   "overall": overall or None, "resolution": resolution,
                   # a comparison is shown as recorded: what its two results certify is theirs to show, not repeated here
                   "margin_delta_mm": mg.get("delta"), "parts": _unique(parts),
                   "margin": {k: v for k, v in _d(r.get("margin")).items() if not k.endswith("_proved")} or None,
                   "where": where, "transition": moved or None, "operation": r.get("operation"),
                   "definition_changed": r.get("definition_changed"), "matched_by": r.get("matched_by"),
                   "binding_changes": r.get("binding_changes") or None, "notes": r.get("notes") or None,
                   "json_path": rp}
            row["pairs"], row["limiting_changed"], row["pairs_note"], row["statements"], row["coverage"] = self.pairs_of(r)
            rows.append(_drop_none(row, keep=("resolution", "pairs_note", "statements", "coverage")))
        for src in (src_b, src_a):
            if src["status"] != "ok":
                self.warn(f"comparison {src['side']} part bindings: {src.get('note')}")
        parts = []
        for i, p in enumerate(_l(c.get("parts"))):
            p = _d(p)
            deltas = [d for d in _l(p.get("deltas")) if isinstance(d, dict)]
            ss = [d.get("same_shape") for d in deltas]
            sp = [d.get("same_place") for d in deltas]
            a = p.get("alias")
            box = [next((_d(_d(q).get("fingerprint")).get("bbox_mm") for q in _l(_d(self.sides.get(k)).get("parts")) if _d(q).get("alias") == a), None)
                   for k in ("before", "after")]
            moved, what = _box_change(*box)
            nodes_b, nodes_a = list(nb.get(a) or []), list(na.get(a) or [])
            parts.append(_drop_none({
                "alias": a, "change": p.get("change"), "moved_mm": p.get("moved_mm"),
                # did the part stay the same? Only the bytes of its file show that (compare.py `_same_file`); a comparison of an earlier version does not say, and then nobody knows
                "same_geometry": p.get("same_geometry") if isinstance(p.get("same_geometry"), bool) else None,
                "same_shape": (all(ss) if ss and all(isinstance(x, bool) for x in ss) else None),
                "same_place": (all(sp) if sp and all(isinstance(x, bool) for x in sp) else None),
                # solid keys are not guessed from node paths (a node may hold several solids): the UI resolves the
                # selectors through the model tree (TreeNode.selector -> solids)
                "solids_before": [], "solids_after": [],
                "selectors_before": [n["selector"] for n in nodes_b if isinstance(n.get("selector"), str)],
                "selectors_after": [n["selector"] for n in nodes_a if isinstance(n.get("selector"), str)],
                "nodes_before": nodes_b, "nodes_after": nodes_a, "box_delta_mm": moved, "what": what if p.get("change") != "unchanged" else None,
                "deltas": deltas or None, "notes": p.get("notes") or None,
                "used_by": p.get("used_by") or None, "json_path": P(base, "parts", i)},
                keep=("moved_mm", "same_shape", "same_place", "same_geometry")))
        procs = [_drop_none({**_d(x), "json_path": P(base, "procedures", i)})
                 for i, x in enumerate(_l(c.get("procedures"))) if isinstance(x, dict)]
        ov = _d(_d(c.get("verdict")).get("overall"))
        return _drop_none({
            "before": side(c.get("before"), "before"), "after": side(c.get("after"), "after"),
            "verdict": ov or None, "headline": summ.get("headline"), "counts": summ.get("counts"),
            "lines": [re.sub(r"; proved >= [^;]* mm", "", x) for x in _l(summ.get("lines")) if isinstance(x, str)] or None,
            "not_compared": summ.get("not_compared"), "settings": c.get("settings"),
            "rows": rows, "parts": parts, "procedures": procs, "verified_fixes": [], "fail_to_pass": _l(summ.get("fail_to_pass")),
            "same_project": c.get("same_project"), "same_requirements": c.get("same_requirements"), "note": transitions.NOTE if c.get("same_project") is True else f"{transitions.NOTE} {transitions.ONE}",
            "new_failures": summ.get("new_failures"), "fail_before_pass_after_count": summ.get("fail_before_pass_after_count"),
            "reduced_margins": summ.get("reduced_margins"), "inputs": c.get("inputs"),
            "binding_sources": {"before": src_b, "after": src_a}, "json_path": base},
            keep=("verified_fixes", "fail_to_pass", "same_project", "same_requirements", "headline"))


# ============================================================================== public API

_WORDS_OF_A_MACHINE = {"path", "file", "sha256", "code", "id", "kind", "resolution", "json_path", "verdict", "overall", "status", "key",
                       "verified_fixes", "fail_to_pass", "requirement", "operation", "slot", "role", "aspect", "schema", "motion_id", "finding_id"}


def as_recorded_fixes(text):
    """A text of an earlier version without the credit that it gives a fix (transitions.said). What denies one ("no verified fix") is left as it is."""
    return transitions.said(text) if isinstance(text, str) else text


_OF_THE_USER = {"basis", "label", "name", "confirmed_by", "project"}


def _nothing_certified(v, key=None):
    """Of a result that is not a current run of this Workbench: whatever text is left in the document, without the numbers that it calls
    proven. The texts of the user stay as they are."""
    if isinstance(v, str):
        return v if key in _WORDS_OF_A_MACHINE or key in _OF_THE_USER else bounds.unsaid(v, "(withheld)")
    if isinstance(v, list):
        return [_nothing_certified(x, key) for x in v]
    return {k: _nothing_certified(x, k) for k, x in v.items()} if isinstance(v, dict) else v


def _no_fix_credit(doc):
    """While verified-fix claims are off, the document grants none: not in a field (comparison_view), and in no text that an earlier version wrote."""
    def walk(v, key=None):
        if isinstance(v, str):
            return v if key in _WORDS_OF_A_MACHINE else as_recorded_fixes(v)
        if isinstance(v, list):
            return v if key in _WORDS_OF_A_MACHINE else [walk(x) for x in v]
        return {k: walk(x, k) for k, x in v.items()} if isinstance(v, dict) else v
    return walk(doc)


def build_evidence(obj, path=None, *, sha256=None, origin=None, proof=None, current=True):
    """EvidenceDoc (phase11/SPEC.md 3.4) from a parsed result. Never raises for odd content: an adapter problem is
    an `unsupported` entry `adapter_error` and the overall verdict is then ERROR. `origin`: what the ownership claim says of
    these bytes ("run": exactly what a run of this Workbench wrote); None: nobody was asked. What the checker certifies is
    shown for such a run alone, and where its record can be worked out again only when that supports it. `proof`: what the
    run's record says of the second run, with every answer of the kernel proven (prove.py; ownership.claim gives it). `current`: True
    when the claim says that the result is the project's current verification, else its status: nothing is certified then (Phase
    18: a run that is unchanged itself says nothing certain any more about files that changed, or about another project)."""
    b = _Builder(obj, path, sha256, origin, proof, current)
    try:
        b.run()
    except Exception as e:  # noqa: BLE001 - never an empty PASS
        b.unsupported_("adapter_error", f"{type(e).__name__}: {e}", "")
        b.verdict = {"overall": "ERROR", "raw": _d(obj).get("verdict") if isinstance(obj, dict) else None}
    if any(u["code"] == "adapter_error" and u["json_path"] == "" for u in b.unsupported):
        b.verdict["overall"] = "ERROR"
    from .ownership import VERIFIED_FIX_PREVIEW
    doc = b.doc() if origin == "run" and current is True else _nothing_certified(b.doc())
    return doc if VERIFIED_FIX_PREVIEW else _no_fix_credit(doc)


def load_evidence(path, origin=None):
    """EvidenceDoc of a result file (`origin`: see build_evidence). Raises OSError when the file cannot be read, and ValueError (naming the file and
    the problem) when it is empty, not JSON, or not a JSON object: such a file is not a result (lead ruling on lane R
    K5e/K5e2; the server answers 400). Parseable JSON of an unknown kind still gives a fail-closed EvidenceDoc
    (unsupported `result_kind_unsupported`, verdict ERROR)."""
    with open(path, "rb") as fh:
        data = fh.read()
    return load_evidence_bytes(path, data, origin)


def load_evidence_bytes(path, data, origin=None, proof=None, current=True):
    """EvidenceDoc of exactly `data`, the bytes the caller read once from `path` (Phase 14 P1: the document shown and
    the ownership claim judged are the same snapshot). `origin`, `proof`, `current`: see build_evidence."""
    sha = hashlib.sha256(data).hexdigest()
    if not data.strip():
        raise ValueError(f"{path}: the file is empty; it is not a result JSON")
    try:
        obj = json.loads(data.decode("utf-8"))
    except UnicodeDecodeError as e:
        raise ValueError(f"{path}: not UTF-8 text ({e}); it is not a result JSON") from None
    except ValueError as e:
        raise ValueError(f"{path}: not valid JSON ({e}); it is not a result JSON") from None
    if not isinstance(obj, dict):
        raise ValueError(f"{path}: the JSON is {custody.kind_of(obj)}, not an object; it is not a result JSON")
    return build_evidence(obj, path, sha256=sha, origin=origin, proof=proof, current=current)
