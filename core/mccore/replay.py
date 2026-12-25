"""motion.replay (diagnostic ceiling): re-measure every witness the checker recorded for a core result, from the
original STEP files (their SHA-256 must still be the confirmed ones), on the qualified runtime. Replay never fills a
proof gap: a missing or unreplayable witness is reported, and exit 3 follows.

Phase 17 (contract M11): a result with a number that is not finite is refused; a recorded probe that is not sound (a station
or bracket outside the stroke, ill-ordered, of another stroke or direction, a missing or repeated pair) or a checker record
that is not one of the check is a disagreement, never replayed as agreement; and a witness pose that lies outside the
stroke, because the checker rounded its station, is reported as such.

Phase 18 (D23): `--recheck` compares the two records as wholes (record.py), and says apart what was compared for identity, what as
numbers and what was excepted; the pose that is measured again is held against the stroke by itself (`pose_in_stroke`).

Review 0.1.4 rc2 (C2): the checker's record is held to its form, too (form.py): its tables of results as in `check`, and everything around
them that says what was asked, of which solids, and with what word it ended. What plain replay does not judge is a list in
docs/DATA_MODEL.md, section 3."""
from __future__ import annotations

import hashlib
import json
import math
import tempfile
from decimal import Decimal, InvalidOperation, localcontext
from fractions import Fraction
from itertools import zip_longest
from pathlib import Path

from . import runtime
from .errors import InputRefused


def _canon(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"), allow_nan=True)


def _out(result_path, raw, n, problems, exit_code, disagree=False):
    """A replay that stopped before re-measuring witnesses. A re-derivation disagreement (exit 1) is not a witness
    disagreement: the witnesses are then reported as not compared (review rc1 C6)."""
    return {"schema": "motioncheck.core.replay/1",
            "result": {"file": str(Path(result_path).resolve()), "sha256": hashlib.sha256(raw).hexdigest()},
            "summary": {"witnesses": n, "agree": 0, "disagree": 0, "not_replayable": 0 if disagree else n,
                        "not_compared": n if disagree else 0},
            "witnesses": [], "problems": problems, "exit": exit_code}


def _probe_values(mx):
    """Every located value of a move probe, distances and stations rounded to 1e-9 mm, as a set (for comparison between
    record and re-run): the three separated events, the first and the earliest event, the limiting case, every pair, every
    interference witness, every unresolved or searched interval, the checker's stations measured again and the counts."""
    if not isinstance(mx, dict):
        return {("probe", "absent")}

    def f(x):
        return "none" if not isinstance(x, (int, float)) else f"{x:.9f}"

    def g(x):                                             # volumes: ten significant digits
        return "none" if not isinstance(x, (int, float)) else f"{x:.9e}"

    def rng(r):
        return "..".join(f(x) for x in r) if isinstance(r, (list, tuple)) else "none"

    def pair(e):
        return f"{e.get('member_a')}/{e.get('member_b')}"

    def ties(e):
        return ",".join(f"{pair(t)}@{f(t.get('s_mm'))}" for t in e.get("tied_pairs") or [])

    def event(e):
        return (f"{e.get('kind')} {pair(e)} s={f(e.get('s_mm'))} bracket={rng(e.get('bracket_mm'))} "
                f"d={f(e.get('distance_mm'))} v={g(e.get('common_volume_mm3'))} {e.get('volume_source')} "
                f"established={e.get('established')} tied={ties(e)}")
    vals = {("status", str(mx.get("status"))), ("stroke", rng(mx.get("stroke_mm"))),
            ("direction", rng(mx.get("direction"))), ("fail line", str(mx.get("fail_line_exact_mm"))),
            ("checker record", json.dumps(mx.get("checker_record"), sort_keys=True))}
    lim = mx.get("limiting") or {}
    if lim:
        vals.add(("limiting", f"{pair(lim)} s={f(lim.get('s_mm'))} d={f(lim.get('distance_mm'))} "
                              f"closest={lim.get('closest_pose_established')} tied={ties(lim)}"))
    for name in ("first_event", "earliest_event"):
        if mx.get(name):
            vals.add((name, event(mx[name])))
    for k, e in sorted((mx.get("events") or {}).items()):
        if e:
            vals.add(("event_" + k, event(e)))
    for e in mx.get("interference") or []:
        vals.add(("interference", f"{pair(e)} s={f(e.get('first_interpenetrating_s_mm'))} "
                                  f"bracket={rng(e.get('entry_bracket_mm'))} v={g(e.get('common_volume_mm3'))}"))
    for u in mx.get("unresolved") or []:
        vals.add(("unresolved", f"{pair(u)} {rng(u.get('range_mm'))} {u.get('why')} {u.get('analysis')}"))
    for u in mx.get("searched") or []:
        vals.add(("searched", f"{pair(u)} {rng(u.get('range_mm'))} {u.get('found')}"))
    for q in mx.get("pairs") or []:
        vals.add(("pairs", pair(q) + " " + " ".join(f"{k}={f(v)}" if isinstance(v, (int, float)) else f"{k}={v}"
                                                     for k, v in sorted(q.items()) if not k.startswith("member_"))))
    for r in mx.get("consistency") or []:
        vals.add(("checker station", f"{pair(r)} {r.get('field')} {f(r.get('recorded_station_mm'))} s={f(r.get('s_mm'))} "
                                     f"d={f(r.get('distance_mm'))} agrees={r.get('agrees')}"))
    for r in mx.get("curved") or []:
        vals.add(("curved parts", f"{pair(r)} {r.get('faces')} {r.get('edges')} {r.get('cannot_bound')} "
                                  f"proven={f(r.get('proven_mm'))} found={f(r.get('found_mm'))} s={f(r.get('s_mm'))} "
                                  f"complete={r.get('complete')}"))
    if mx.get("evaluations") is not None:
        vals.add(("evaluations", json.dumps(mx.get("evaluations"), sort_keys=True)))
    return vals


def _same(a, b):
    """Two values of a record: numbers within 1e-9, anything else equal and of the same kind."""
    if isinstance(a, dict) and isinstance(b, dict):
        return set(a) == set(b) and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(map(_same, a, b))
    if isinstance(a, bool) or isinstance(b, bool) or not (isinstance(a, (int, float)) and isinstance(b, (int, float))):
        return type(a) is type(b) and a == b
    return abs(a - b) <= 1e-9


def _runtime_problems(rec, now):
    """What in the recorded runtime cannot have been written by this build on this runtime: the interpreter, the pinned files, one thread of
    the kernel, a passed preflight, and for every library that was loaded the name of its file and its SHA-256; of the kernel and of
    numpy a pinned one. (Which other libraries a process had loaded is not known here.)"""
    from . import form, record
    ob, out = rec.get("observed") if isinstance(rec.get("observed"), dict) else {}, []
    here = {k: now[k] for k in ("system", "machine", "implementation", "packages")}
    version = ob.get("python") if isinstance(ob.get("python"), str) else ""
    if not form.same({k: v for k, v in ob.items() if k != "python"}, here) or version.split(".")[:2] != now["python"].split(".")[:2]:
        out.append("runtime.observed is not a runtime of this build")
    if not form.same(rec.get("native_pinned"), now["native"]):
        out.append("runtime.native_pinned is not the list of pinned files of this build")
    if not form.same(rec.get("kernel_threads"), now["kernel_threads"]):
        out.append(f"runtime.kernel_threads is not {now['kernel_threads']}")
    if not form.fits(rec.get("preflight"), {"checks": lambda n: form.count(n) and n > 0, "tolerance_mm": 1e-7, "max_abs_error_mm": lambda x: form.size(x) and x <= 1e-7}):
        out.append("runtime.preflight is not a passed preflight")
    libs, pinned = rec.get("native_loaded"), set(now["native"].values())
    if not isinstance(libs, dict) or not libs:
        out.append("runtime.native_loaded names no library")
    for name, x in libs.items() if isinstance(libs, dict) else ():
        if record.library(x) is None or name.split(".")[0] in ("OCP", "numpy") and x["sha256"] not in pinned:
            out.append(record.printable(f"runtime.native_loaded.{name[:60]} is not a library of a run on this runtime"))
    if set(rec) != {"observed", "native_pinned", "native_loaded", "preflight", "kernel_threads", "children"}:
        out.append("runtime holds other fields than a run writes")
    return out


REPRODUCIBILITY = ("replay and --recheck re-run the same kernel on the same bytes: agreement shows the result is "
                   "reproducible, not that it is right (a wrong answer reproduces too); validation needs independent "
                   "evidence (analytic controls, another method)")


class _AmbiguousResult(ValueError):
    pass


def _unique_keys(pairs):
    """Phase 16 rc3 (review rc2 C5): a JSON object with a repeated key is ambiguous (readers disagree about which value
    counts; json keeps the last): refused at every depth before anything is replayed."""
    out = {}
    for k, v in pairs:
        if k in out:
            raise _AmbiguousResult(k)
        out[k] = v
    return out


class _NotFinite(ValueError):
    pass


class _NotAsWritten(ValueError):
    pass


def _literal(text):
    """Phase 17 M11: NaN, Infinity and a literal beyond the range of a double (1e999) are no measurements. `check` never
    writes one, so a result that carries one is refused before anything is replayed.
    Phase 18: neither is a number that a double cannot hold as it is written (0.100000000000000009, -1e-999). It would be read as
    another number, and compared as that one. `check` writes the shortest text that reads as the same double."""
    x = float(text)
    if not math.isfinite(x):
        raise _NotFinite(text[:40])
    try:
        exact = Decimal(text) == Decimal(repr(x)) and (x != 0 or not text.startswith("-") or text == "-0.0")
    except InvalidOperation:                                        # an exponent beyond those of Decimal: of a zero it says nothing
        exact = x == 0 and not text.startswith("-") and not text.lower().partition("e")[0].strip("0.")
    if not exact:
        raise _NotAsWritten(text[:40])
    return x


def _whole(text):
    """The same for a number without a fraction: -0, and one that no double holds exactly, is refused. (2**1023 is held, and has 308
    digits; one more digit than the largest double has is infinite.)"""
    x = float(text)
    if text == "-0" or not math.isfinite(x) or int(x) != int(text):
        raise _NotAsWritten(text[:40])
    return int(text)


def replay(result_path, build=None, recheck=False):
    rt = runtime.qualify()
    try:
        raw = Path(result_path).read_bytes()
        res = json.loads(raw, object_pairs_hook=_unique_keys, parse_constant=_literal, parse_float=_literal, parse_int=_whole)
    except _NotFinite as e:
        raise InputRefused(f"the result carries a number that is not finite ({e}): it is not a record this tool writes; "
                           "nothing was replayed", code="nonfinite_result")
    except _NotAsWritten as e:
        raise InputRefused(f"the result carries a number that no double holds as it is written ({e}): it is not a record this tool "
                           "writes; nothing was replayed", code="inexact_number")
    except _AmbiguousResult as e:
        raise InputRefused(f"the result is ambiguous: the key {str(e)[:60]!r} appears twice in one object; nothing was "
                           "replayed", code="ambiguous_result")
    except (OSError, ValueError, RecursionError) as e:          # recheck N06: deep nesting is unreadable input
        raise InputRefused(f"cannot read the result: {type(e).__name__ if isinstance(e, RecursionError) else e}",
                           code="unreadable_result")
    if not isinstance(res, dict) or res.get("schema") != "motioncheck.core.result/1":
        raise InputRefused("not a motioncheck-core result (schema motioncheck.core.result/1)", code="not_core_result")
    try:
        out = _replay(result_path, raw, res, rt, build)
    except InputRefused:
        raise
    except Exception as e:  # noqa: BLE001 - recheck A13: a malformed result is not replayable, never an internal error
        return {**_out(result_path, raw, 0, [f"the result is malformed and cannot be replayed ({type(e).__name__})"], 3),
                "recheck": {"status": "not run", "note": "the result is malformed; nothing was run again"}}
    out["scope"] = "witnesses+rederivation"
    out["reproducibility_note"] = REPRODUCIBILITY
    if not recheck:
        out["recheck"] = {"status": "not run", "note": "witness agreement is not an independent proof of the result; "
                                                       "--recheck re-runs the exact frozen problem"}
        return out
    out["scope"] = "witnesses+rederivation+recheck"
    if out.get("exit") != 0 and not (out.get("exit") == 3 and out.get("no_witnesses")):
        out["recheck"] = {"status": "not run", "note": "the witness replay did not agree; nothing to confirm"}
        return out
    if out.get("no_witnesses"):
        out["exit"] = 0                                # decided by the re-run alone (no witness to re-measure)
        out["notes"] = [*out.get("notes", []), *out.pop("problems", [])]
    out["recheck"] = _recheck(res, build)
    if out["recheck"]["status"] == "disagree":
        out["exit"] = 1
        out.setdefault("problems", []).extend("re-run: " + m for m in out["recheck"]["problems"])
    elif out["recheck"]["status"] != "agree":
        out["exit"] = 3                                # the full claim cannot be re-derived: withheld
        out.setdefault("problems", []).append("recheck could not run: " + "; ".join(out["recheck"]["problems"][:3]))
    return out


def _recheck(res, build):
    """Phase 15: re-run the exact frozen problem (the recorded input file and STEP bytes, verified by SHA-256 against
    the result, on this build and qualified runtime) and compare the two records as wholes. A result whose checker record was
    rewritten coherently with its public values (which re-derivation alone accepts) is caught here. Phase 18 (D23): every field
    of both records is compared, literally, but for the exact places of record.EXCEPTED, and the report says what was compared
    for identity, what as numbers, and what was excepted by which rule."""
    from . import engine, record, schema
    try:
        core = schema.parse(res["input"]["file"])
        if core.sha256 != res["input"].get("sha256"):
            return {"status": "not run", "problems": ["the input file changed since the result was written"]}
        fresh = json.loads(json.dumps(engine.evaluate(core, build=build)))
    except InputRefused as e:
        return {"status": "not run", "problems": [f"{e.code}: {e.message}"]}
    except Exception as e:  # noqa: BLE001 - the full claim is withheld, never an internal error
        return {"status": "not run", "problems": [f"{type(e).__name__}: {e}"]}
    roles, names = [i.role for i in core.inputs], [engine.copy_name(i) for i in core.inputs]
    old, now = record.Run(res, roles, names), record.Run(fresh, roles, names)
    found = record.compare(old, now)
    diffs = []
    for path, a, b in found.differ[:8]:
        x, y = record.shown(a, b)
        rule = record.rule_at(path)
        diffs.append(f"{record.place(path)} is {x}, the re-run has {y}" +
                     (f" (an excepted place, but not the {rule} of the recorded run)" if rule else ""))
    if found.differ[8:]:
        diffs.append(f"{len(found.differ) - 8} more values differ from the re-run")
    return {"status": "disagree" if diffs else "agree", "problems": diffs,
            "overall_recorded": res.get("overall"), "overall_rerun": fresh.get("overall"),
            "comparison": found.report(old, now)}


INSIDE, OUTSIDE, UNKNOWN = "inside", "outside", "cannot be distinguished"
#: the checker writes a translation with 9 decimals: a recorded coordinate stands for every one within half a unit of the last
POSE_ROUNDING_MM = Fraction(1, 2 * 10**9)


def pose_in_stroke(direction, lo, hi, translation):
    """Phase 18 (D23): is the replayed pose, a translation as recorded, one of the stroke: the closed interval [lo, hi] of stations
    s on the line s * direction / |direction|? All values are the exact decimals they are written with, and nothing is allowed for:
    - outside: no station of the stroke has a translation that rounds to the recorded one (also when that lies beside the line);
    - inside: the recorded translation is exactly that of a station of the stroke; or it lies beside the line by its rounding
      alone, and its projection and every station of the line whose translation rounds to it lie in the stroke;
    - cannot be distinguished: everything else: stations in the stroke and beyond it round to it. Then nothing is claimed.
    Returns the decision with the numbers behind it (projection on the direction, distance beside the line, the way beyond the
    stroke, the range of the stations that round to it), all in mm."""
    d, t = ([Fraction(str(x)) for x in v] for v in (direction, translation))
    lo, hi, h, n2 = Fraction(str(lo)), Fraction(str(hi)), POSE_ROUNDING_MM, sum(x * x for x in d)

    def side(k, end):
        """Does the pose k * d, whose station is k * |d|, lie before (-1), at (0) or after (1) the station `end`?"""
        x, y = k * abs(k) * n2, end * abs(end)
        return (x > y) - (x < y)
    first = last = None                                                     # the poses k * d that round to t: from first to last
    beside = any(u == 0 and abs(x) > h for x, u in zip(t, d))
    for x, u in zip(t, d):
        if u != 0:
            a, b = sorted(((x - h) / u, (x + h) / u))
            first, last = a if first is None else max(first, a), b if last is None else min(last, b)
    k = sum(x * u for x, u in zip(t, d)) / n2                               # the pose of the line that is nearest to t
    if beside or first > last or side(first, hi) > 0 or side(last, lo) < 0:
        where = OUTSIDE
    elif side(k, lo) >= 0 >= side(k, hi) and (all(x == k * u for x, u in zip(t, d)) or
                                              side(first, lo) >= 0 >= side(last, hi)):
        where = INSIDE
    else:
        where = UNKNOWN
    with localcontext() as ctx:
        ctx.prec = 60

        def root(q):
            return Fraction((Decimal(q.numerator) / Decimal(q.denominator)).sqrt())
        size = root(n2)
        s = k * size
        off = root(sum((x - k * u) ** 2 for x, u in zip(t, d)))
    return where, {"replayed_station_mm": float(s), "replayed_off_line_mm": float(off),
                   "replayed_beyond_mm": float(max(lo - s, s - hi, 0)),
                   "replayed_range_mm": None if beside or first > last else [float(first * size), float(last * size)]}


def _witness_station(core, w):
    """Where a witness of the checker lies in its move's stroke, or None for a static witness. Two things are recorded, and two
    are decided, against the ends as they were declared and with nothing allowed for:
    - the station, which the checker rounds to 6 decimals (Phase 17 M11): `in_stroke`. It can lie up to 5e-7 mm outside; it is then
      not a pose of the check, however small the distance is (review rc3, C2);
    - the translation, 9 decimals, which is the pose that is measured again (Phase 18, D23): `replayed_pose_in_stroke`, one of
      three answers of `pose_in_stroke`. Neither follows from the other."""
    pose = w.get("pose") if isinstance(w.get("pose"), dict) else {}
    c = next((x for x in core.checks if x.id == str(w.get("rule") or "").rsplit("/", 1)[-1] and hasattr(x, "to_mm")), None)
    if c is None:
        return None
    t, s = pose.get("mover_translation_mm"), pose.get("travel_mm")
    known = isinstance(s, (int, float)) and not isinstance(s, bool)
    out = {"recorded_station_mm": s if known else None, "stroke_mm": [c.from_mm, c.to_mm],
           "in_stroke": known and c.from_mm <= s <= c.to_mm, "replayed_pose_in_stroke": UNKNOWN, "replayed_station_mm": None,
           "replayed_off_line_mm": None, "replayed_beyond_mm": None, "replayed_range_mm": None}
    try:
        turned = any(r.get("angle_deg") for r in pose.get("rotations") or []) or \
            any(any(v) for v in (pose.get("solid_offsets_mm") or {}).values())
        if len(t) == 3 and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in t):
            where, numbers = pose_in_stroke(getattr(c, "direction_declared", None) or c.direction, c.from_mm, c.to_mm, t)
            out.update(numbers, replayed_pose_in_stroke=OUTSIDE if turned else where)   # a turned or shifted part is on no stroke
    except (TypeError, ValueError, AttributeError, ArithmeticError):        # a pose that cannot be read is none that is claimed
        pass
    return out


def _pose_counts(stations):
    """How many witnesses are static, and how many replayed poses are proven to be in their stroke, outside, or neither."""
    where = [None if at is None else at["replayed_pose_in_stroke"] for at in stations]
    return {"static": where.count(None), **{k: where.count(k) for k in (INSIDE, OUTSIDE, UNKNOWN)}}


def _replay(result_path, raw, res, rt, build):
    # audit A12: replay belongs to one release: the same build and version that wrote the result
    tool = res.get("tool") if isinstance(res.get("tool"), dict) else {}
    if build is not None and (tool.get("build_id") != build.get("build_id") or tool.get("version") != build.get("version")):
        raise InputRefused(f"the result was written by build {tool.get('build_id')} {tool.get('version')}, not this "
                           f"build {build.get('build_id')} {build.get('version')}: replay requires the same release",
                           code="other_build")
    chk = res.get("checker")
    if not isinstance(chk, dict):                                   # recheck A13: a string or array is no record
        raise InputRefused("the result carries no checker record to replay", code="no_record")
    cres, roles = chk.get("result"), chk.get("slot_roles")
    if not isinstance(cres, dict) or not isinstance(roles, list) or not roles or \
            not all(isinstance(r, str) for r in roles):
        raise InputRefused("the result carries no checker record to replay", code="no_record")
    ins = res.get("inputs")
    if not isinstance(ins, list) or not all(isinstance(i, dict) and isinstance(i.get("role"), str) and
                                            isinstance(i.get("file"), str) and isinstance(i.get("sha256"), str)
                                            for i in ins):
        raise InputRefused("the result's inputs are malformed", code="malformed_result")
    files = {i["role"]: i for i in ins}
    overrides = {}
    for slot, role in enumerate(roles, 1):
        i = files.get(role)
        if not i:
            raise InputRefused(f"no input for slot {slot}", code="no_input")
        try:
            h = hashlib.sha256(Path(i["file"]).read_bytes()).hexdigest()
        except OSError as e:
            raise InputRefused(f"input {role}: {e}", code="missing_step")
        if h != i["sha256"]:
            raise InputRefused(f"input {role} changed since the result was written", code="identity_mismatch")
        overrides[slot] = i["file"]
    rtr = res.get("runtime") if isinstance(res.get("runtime"), dict) else {}
    obs = rtr.get("observed") if isinstance(rtr.get("observed"), dict) else {}
    if obs.get("packages") != rt["packages"]:
        raise InputRefused("the result was computed with other package versions; replay requires the same versions",
                           code="other_versions")
    # the witness set recorded at check time must be exactly the one present now (a removed or added witness is a
    # changed record), and every check decided on a measured distance must have a witness to re-measure
    from motioncheck.replay import collect
    from . import engine, form, record, schema
    wit = collect(cres)
    rec = res.get("witnesses") if isinstance(res.get("witnesses"), dict) else None
    problems = []
    if rec is None:
        problems.append("the result records no expected witness set (written by an older or other tool)")
    else:
        now_paths = [p for p, _ in wit]
        exp = rec.get("expected") if isinstance(rec.get("expected"), list) else []
        if now_paths != exp:
            missing = sorted(set(map(str, exp)) - set(now_paths))
            extra = sorted(set(now_paths) - set(map(str, exp)))
            problems.append("the witness set differs from the one recorded at check time" +
                            (f"; missing {missing[:4]}" if missing else "") + (f"; added {extra[:4]}" if extra else ""))
        if engine.witness_digest(cres) != rec.get("digest"):
            problems.append("the witness records differ from the ones recorded at check time")
    for c in res.get("checks") if isinstance(res.get("checks"), list) else []:
        # a distance measured by the core itself is re-measured by the re-derivation below (review rc2 C-E); only a
        # checker measurement needs a checker witness
        if isinstance(c, dict) and c.get("measured_mm") is not None and c.get("measured_source") != "core" and \
                not any(f"[{c.get('id')}]" in p for p, _ in wit):
            problems.append(f"check {c.get('id')} was decided on a measured distance but has no witness to re-measure")
    if problems:
        return _out(result_path, raw, len(wit), problems, 3)
    # audit A12 / recheck N01: every public value must follow from the embedded checker record. Re-derive ALL of them
    # (scope, parts, policy, domain, coverage, every check field, overall, witnesses, tool) from the same input file,
    # the same solids and that record, exactly as `check` wrote them, and compare; any other field is refused.
    inp = res.get("input") if isinstance(res.get("input"), dict) else {}
    if not isinstance(inp.get("file"), str):
        raise InputRefused("the result names no input file", code="malformed_result")
    try:
        core = schema.parse(inp["file"])
    except InputRefused as e:
        raise InputRefused(f"the result's input file cannot be read back ({e.message})", code="input_unreadable")
    if core.sha256 != inp.get("sha256"):
        raise InputRefused("the result's input file changed since the result was written", code="input_changed")
    mism = []
    own = record.Run(res, roles, [engine.copy_name(i) for i in core.inputs])
    held, whole = 0, {}
    if roles != [i.role for i in core.inputs]:
        mism.append("checker.slot_roles are not the input's roles")
    else:
        with tempfile.TemporaryDirectory(prefix="mccore-") as td:
            copies = {}
            for slot, role in enumerate(roles, 1):
                dst = Path(td) / f"{role}{Path(overrides[slot]).suffix.lower()}"
                dst.write_bytes(Path(overrides[slot]).read_bytes())
                copies[role] = dst
            with runtime.NoChildren():
                asm, others = engine.read_inputs(core, copies, roles)
                inv = engine.inventory(asm)
                chosen, probs = engine.resolve(core, inv, roles, others)
                if probs:
                    mism.append("the input's solids no longer resolve: " + "; ".join(x["message"] for x in probs[:3]))
                else:
                    dom = engine.domain_check(core, chosen, inv, asm)
                    rec_exact = chk.get("exact") if isinstance(chk.get("exact"), dict) else {}
                    want = engine.public_fields(core, chosen, cres, dom, engine.alias_map(core, chosen, roles), build,
                                                rec_exact)
                    text = engine.checker_project(core, chosen, own.files(), roles)      # as the recorded run wrote it
                    # Phase 15 (review rc1 C1): the core's own unrounded static distances are re-measured, like the
                    # checker's witnesses; a recorded value that does not re-measure is a disagreement
                    now_exact = engine.exact_static(core, chosen, asm)
                    for cid, rows in now_exact.items():
                        for k, v in rows.items():
                            got = ((rec_exact.get(cid) or {}).get(k) or {}).get("distance_mm")
                            if (got is not None) if v["distance_mm"] is None else (
                                    not isinstance(got, (int, float)) or abs(got - v["distance_mm"]) > 1e-9):
                                mism.append(f"re-measured static distance {cid} {k}: {v['distance_mm']!r} mm, recorded "
                                            f"{got!r}")
                            # Phase 16 rc3 (review rc2, plain-replay boundary): the re-measured common volume, its
                            # source and its location are compared too (a coherent edit of a static volume is caught)
                            rrow = (rec_exact.get(cid) or {}).get(k) or {}
                            volume = ("common_volume_mm3", "common_volume_source", "common_volume_basis",
                                      "common_volume_location_mm")
                            # Phase 17 (lane reh, fourth look): and everything else that was measured again: the points, and
                            # what is proven of a curved pair, on which its PASS rests
                            for f in sorted({*v, *rrow} - {"distance_mm", *volume}):
                                if (f in v) != (f in rrow) or not _same(v.get(f), rrow.get(f)):
                                    mism.append(f"re-measured static pair {cid} {k}: {f} is {v.get(f)!r}, recorded "
                                                f"{rrow.get(f)!r}")
                            for f in volume:
                                if (f in v) != (f in rrow):
                                    mism.append(f"re-measured static {f} {cid} {k}: {v.get(f)!r}, recorded "
                                                f"{rrow.get(f)!r}")
                                elif f == "common_volume_mm3" and f in v and not (
                                        isinstance(rrow[f], (int, float)) and not isinstance(rrow[f], bool) and
                                        abs(rrow[f] - v[f]) <= 1e-9 * abs(v[f]) + 1e-18):
                                    mism.append(f"re-measured static common volume {cid} {k}: {v[f]!r} mm3, recorded "
                                                f"{rrow[f]!r}")
                                elif f in ("common_volume_source", "common_volume_basis") and f in v and rrow[f] != v[f]:
                                    mism.append(f"re-measured static volume {f.rsplit('_', 1)[1]} {cid} {k} differs from "
                                                "the record")
                                elif f == "common_volume_location_mm" and f in v and not (
                                        isinstance(rrow[f], list) and len(rrow[f]) == len(v[f]) and
                                        all(isinstance(x, (int, float)) and abs(x - y) <= 1e-9
                                            for x, y in zip(rrow[f], v[f]))):
                                    mism.append(f"re-measured static volume location {cid} {k}: {v[f]!r}, recorded "
                                                f"{rrow[f]!r}")
                    rec_static = {k: v for k, v in rec_exact.items()
                                  if not (isinstance(v, dict) and v.get("kind") == "move_probe")}
                    if set(rec_static) != set(now_exact) or any(set(rec_static.get(c) or {}) != set(now_exact[c])
                                                                for c in now_exact):
                        mism.append("the recorded static pairs are not the pairs the input defines")
                    # Phase 15 rc3: the core's exact move probe is re-run and its located values compared
                    now_moves = engine.exact_moves(core, chosen, asm, cres)
                    rec_moves = {k: v for k, v in rec_exact.items() if k not in rec_static}
                    if set(rec_moves) != set(now_moves):
                        mism.append("the recorded move probes are not the moves the input defines")
                    # Phase 17 M1, M4: the recorded evidence itself must be sound, whatever was concluded from it. (Phase 19: the
                    # checker's record of a whole component is not one of the check, and is what a clean run holds. That the result
                    # says so, and uses nothing of it, is compared below with everything else.)
                    whole = engine.whole_components(core, chosen, asm, cres)
                    mism += engine.unsound_records(core, chosen, cres, rec_moves, engine.alias_map(core, chosen, roles), whole)
                    for cid, now in now_moves.items():
                        for what in sorted(_probe_values(rec_moves.get(cid)) ^ _probe_values(now))[:1]:
                            mism.append(f"re-run move probe {cid}: {what[0]} differs ({what[1]})")
                        a, b = ({k: v for k, v in x.items() if k != "probe_seconds"} for x in (rec_moves.get(cid) or {}, json.loads(json.dumps(now))))
                        if not _same(a, b):                          # and whatever else it says
                            which = ", ".join(k for k in sorted({*a, *b}) if k not in a or k not in b or not _same(a[k], b[k]))
                            mism.append(f"re-run move probe {cid}: it differs ({which})")
                    # Review 0.1.4 rc2 (C2): and so must be everything around these tables
                    mism += [f"the checker's record: {x}" for x in form.project_record(core, chosen, asm, cres)[:6]]
        if not mism:
            for k, v in want.items():
                if k == "tool" and build is None:
                    continue
                if k not in res:
                    mism.append(f"{k} is missing")
                elif _canon(res[k]) != _canon(v):
                    # recheck N05: the aggregate disagreement is always kept; the details name what differs,
                    # including a field present on one side only (null and absent are not the same)
                    mism.append(f"{k} differs from its re-derivation")
                    if k == "checks" and isinstance(res[k], list):
                        rows = list(res[k])
                        if [c.get("id") if isinstance(c, dict) else None for c in rows] != [d["id"] for d in v]:
                            mism.append("the result's checks are not the input's checks")
                        for c, d in zip(rows, v):
                            if not isinstance(c, dict):
                                mism.append(f"{d['id']}: not a check record")
                                continue
                            extra, gone = sorted(set(c) - set(d)), sorted(set(d) - set(c))
                            if extra or gone:
                                mism.append(f"{d['id']}: fields no check writes {extra[:4]}, fields missing {gone[:4]}")
                            for f in sorted(set(c) & set(d)):
                                if _canon(c[f]) != _canon(d[f]):
                                    mism.append(f"{d['id']}.{f} differs from its re-derivation")
            mism += [f"{k} is missing" for k in engine.RECORDED_ONLY if k not in res]
            unknown = sorted(set(res) - set(want) - set(engine.RECORDED_ONLY))
            if unknown:
                mism.append(f"fields that no check writes: {unknown[:6]}")
            if sorted(chk) != ["exact", "project_text", "result", "slot_roles"]:
                mism.append("checker holds fields other than its project text, record, slot roles and exact distances")
            # Phase 18 (D23): the folder of the recorded run is known, so its project text is compared as it stands, and
            # every place that names this folder, or the digest of that text, has to name the same one
            if own.folder is None:
                mism.append("checker.result.project.file names no folder of a run of `check`")
            else:
                if chk.get("project_text") != text:
                    mism.append("checker.project_text is not the project the checker was given for this input")
                held, wrong = record.folder_problems(own)
                if wrong:
                    mism.append(f"{len(wrong)} of {held} places do not fit the one folder of the recorded run "
                                f"({record.printable(own.folder)}): {', '.join(wrong[:4])}")
            if rtr.get("children") != "none (refused for the whole run)":
                mism.append("runtime.children differs from the core's fixed policy")
            mism += _runtime_problems(rtr, rt)[:4]
            mism += [f"{record.place(path)} is no {rule} as a run writes it" for path, x in record.walk(res) if (rule := record.rule_at(path)) in
                     ("time", "date", "nonce") and record.EXCEPTED[rule][0](own, x) is None][:4]
    if mism:
        return _out(result_path, raw, len(wit), ["re-derivation: " + record.printable(m) for m in mism], 1, disagree=True)
    try:
        with runtime.NoChildren():
            from motioncheck.replay import replay as mc_replay
            rep = mc_replay(cres, witness_ids=None, overrides=overrides, base_dir=str(Path(result_path).parent))
    except Exception as e:  # noqa: BLE001 - audit A13
        return _out(result_path, raw, len(wit), [f"the witnesses cannot be replayed ({type(e).__name__})"], 3)
    s = rep.get("summary") or {}
    poses = [_witness_station(core, w) for _, w in wit]
    out = {"schema": "motioncheck.core.replay/1", "result": {"file": str(Path(result_path).resolve()),
                                                            "sha256": hashlib.sha256(raw).hexdigest()},
           "summary": {k: s.get(k) for k in ("witnesses", "agree", "disagree", "not_replayable")},
           "witnesses": [{"id": w.get("id"), "status": w.get("status"), "message": w.get("message"),
                          "expected": w.get("expected"), "replayed": w.get("replayed"), "station": at}
                         for w, at in zip_longest(rep.get("witnesses") or [], poses[:len(rep.get("witnesses") or [])])],
           "poses": _pose_counts(poses),
           "provenance": {"run_folder": own.folder, "places": held,
                          "what": "the temporary folder of the recorded run: every place that names it, or the digest of the "
                                  "project text that does, names this one"},
           "exit": rep.get("exit")}
    if not s.get("witnesses"):
        checks = [c for c in res.get("checks") or [] if isinstance(c, dict)]
        core_measured = [c for c in checks if c.get("measured_source") == "core"]
        if core_measured and all(c.get("measured_mm") is None or c in core_measured for c in checks):
            # review rc2 C-E: no checker witness, but every measured value is the core's own, re-measured above
            out["exit"] = 0
            out["notes"] = ["no checker witnesses: every measured value is the core's own exact measurement, which "
                            "this replay re-measured and found unchanged (" + ", ".join(c.get("id") for c in core_measured)
                            + ")"]
        else:
            out["exit"] = 3
            out["no_witnesses"] = True
            out["problems"] = ["this result has no witnesses: every check was decided on bounds without a measured "
                               "distance, so there is nothing to re-measure; `--recheck` re-runs the frozen problem"]
    for what, kind in (("covers all solids of a component, of which the check names one", True), ("leaves out a solid that is not the first of its component", False)):
        some = {cid: {k: v for k, v in names.items() if bool(v) == kind} for cid, names in whole.items() if kind == any(names.values())}
        if some:
            which = ", ".join(f"{cid} ({'; '.join(f'{k}: ' + ', '.join(v) if v else k for k, v in names.items())})" for cid, names in some.items())
            out.setdefault("notes", []).append(record.printable(
                f"the checker's record of {which} {what} (the checker knows a component by its name alone). It was not used, by `check` or here: "
                "what was decided follows from the core's own measurements, which were made again and agree"))
    # review 0.1.4 rc3 (C15): and of every other check without a record that was used, also beside checks that have witnesses
    for c in want["checks"]:
        if c["checker_note"] and c["id"] not in whole:
            out.setdefault("notes", []).append(record.printable(f"{c['id']}: {c['checker_note']}" + (
                ". That measurement was made again and agrees" if c.get("measured_mm") is not None else "")))
    return out
