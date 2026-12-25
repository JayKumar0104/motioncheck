"""mccore: command line of motioncheck-core 0.1.4 (experimental).

  mccore version                     version, build identity and the exact command set
  mccore selftest                    qualify the runtime and run the numerical preflight (no input files)
  mccore inventory FILE.step [--json OUT]
                                     read-only STEP inventory: solids, labels, bounding boxes, SHA-256
  mccore check INPUT.toml [--json OUT] [--quiet]
                                     motion.clearance and motion.move checks of a motioncheck.core/1 input
  mccore replay RESULT.json [--recheck] [--json OUT]
                                     motion.replay: re-measure every recorded witness from the STEP files and
                                     re-derive every recorded value; --recheck also re-runs the frozen problem
  mccore convert PROJECT.toml        draft a motioncheck.core/1 input from a checker project (identities unconfirmed)
  mccore help                        this text

Exit status: 0 PASS (every check proven), 1 FAIL (a violation demonstrated), 3 UNDECIDED (no violation, not
everything proven; replay: a witness not replayable), 2 input refused before evaluation (including an unsafe --json
destination: an existing file or link, or a missing or unwritable folder), 5 runtime refused, 4 internal error.
Replay: 0 every witness agrees (and, with --recheck, the re-run agrees), 1 a disagreement, 3 not replayable.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

from . import VERSION, allowlist, policy
from .errors import EXIT, CoreError, InputRefused

COMMANDS = ["version", "selftest", "inventory", "check", "replay", "convert", "help"]
STATUS_LINE = "EXPERIMENTAL - MIT license"


_VERDICT = re.compile(r"\b(PASS|FAIL|UNDECIDED|INCONCLUSIVE|CONDITIONAL)\b,?\s*")
_LOWEST = re.compile(r"\blowest [^(]*|\bno distance\b|[<>=~ ]*-?\d[\d.]*(e-?\d+)? ?(mm|deg)\b")


def progress_text(s):
    """Checker progress without the checker's own verdict words (recheck A15), and without its measurements (review rc1 of
    Phase 17, C2: it prints them with four decimals, at a travel from the start that can round to beyond the end): the
    decision of every check follows the core rule, and is printed only in the result, with every distance and its place."""
    return _VERDICT.sub("", _LOWEST.sub("", str(s))).replace(": ,", ":").strip().rstrip(":,") + \
        " (measuring; decisions follow the core rule)"


def dest_check(out):
    """Refuse an unsafe --json destination BEFORE anything is evaluated (exit 2, nothing created): an existing path or
    any link (even a dangling one) at the destination, a missing folder, a folder that is not a directory, or one that
    is not writable. The folder itself may be reached through a link (on macOS /tmp is one); the file never is."""
    if not out:
        return None
    p = Path(out)
    if os.path.lexists(p):
        kind = "a link" if os.path.islink(p) else "exists"
        raise InputRefused(f"{p} {'is ' + kind if kind == 'a link' else kind}; mccore never overwrites a file or "
                           "writes through a link (nothing was evaluated)", code="exists")
    parent = p.parent
    if not parent.is_dir():
        raise InputRefused(f"the folder {parent} does not exist or is not a folder: create it first (nothing was "
                           "evaluated)", code="destination_folder_missing")
    if not os.access(parent, os.W_OK | os.X_OK):
        raise InputRefused(f"the folder {parent} is not writable (nothing was evaluated)",
                           code="destination_not_writable")
    return p


def _emit_json(obj, out):
    """Write the record exclusively: O_CREAT|O_EXCL|O_NOFOLLOW never overwrites and never follows a link. A
    destination that appeared while mccore ran (after `dest_check`) is refused with exit 2 and nothing is written."""
    text = json.dumps(obj, indent=1, sort_keys=False, allow_nan=False) + "\n"
    if out:
        p = Path(out)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(p, flags, 0o644)
        except FileExistsError:
            raise InputRefused(f"{p} appeared while mccore ran; nothing was written and nothing was overwritten (the "
                               "report above is not saved)", code="exists")
        except OSError as e:
            raise InputRefused(f"cannot create {p}: {e.strerror}; nothing was written (the report above is not saved)",
                               code="destination_refused")
        with os.fdopen(fd, "w") as f:
            f.write(text)
    return text


def _fmt(x, nd=6):
    """Distances: six decimals, more where six would print two different values the same (policy._mm)."""
    return "n/a" if x is None else policy._mm(x, nd)


def text_report(r):
    L = [f"motioncheck-core {r['tool'].get('version') or VERSION} build {r['tool'].get('build_id')}",
         f"  {r['tool']['status']}",
         f"runtime: CPython {r['runtime']['observed']['python']} {r['runtime']['observed']['system']} "
         f"{r['runtime']['observed']['machine']}, build123d {r['runtime']['observed']['packages'].get('build123d')}, "
         f"cadquery-ocp-novtk {r['runtime']['observed']['packages'].get('cadquery-ocp-novtk')} (pinned; preflight max "
         f"error {r['runtime']['preflight']['max_abs_error_mm']:.1e} mm; no child processes)",
         f"input: {r['input']['file']} (sha256 {r['input']['sha256'][:16]}...)",
         f"rule: PASS needs lower bound - u >= floor + band + guard (u {policy.UNCERTAINTY_MM} mm, guard "
         f"{policy.GUARD_MM} mm); FAIL needs a measured distance below floor - band - guard by more than its uncertainty, "
         f"interference or containment; otherwise UNDECIDED"]
    for x in r.get("ignored") or []:                    # Phase 17 (QA): what the checks do not see is said where they are read
        L.append(f"ignored, in no check: {x['solid']} ({x['reason']})")
    if not r["domain"]["inside"]:
        L.append("domain: OUTSIDE the validated numerical domain (" + "; ".join(r["domain"]["reasons"][:4]) +
                 "): no PASS is possible; violations stand")
    for c in r["checks"]:
        L.append("")
        L.append(f"{c['id']}  [{c['route']}]  {c['decision']}")
        L.append(f"  floor {policy._mm(c['floor_mm'], 3)} mm, band {policy._mm(c['band_mm'], 3)} mm, guard "
                 f"{policy._mm(c['guard_mm'], 3)} mm")
        # Phase 17 M9: the source of a reading is a field of its own; every reading, bound and range is printed so that the
        # digits keep each relation the text states (policy.dist_text, bound_text, bracket_text)
        ln = policy.Lines(c["floor_mm"], c["band_mm"])
        stroke = c.get("stroke_mm")
        lb, meas = c.get("lower_bound_mm"), c.get("measured_mm")
        L.append(f"  proven lower bound: {policy.bound_text(lb, ln) + ' mm (' + str(c.get('lower_bound_basis')) + ')' if lb is not None else 'none (no positive claim)'}")
        core = c.get("measured_source") != "checker"
        unc = (policy.unc_text(meas) + "; ") if (meas is not None and core and meas > policy.DIST_RES_MM) else ""
        L.append(f"  lowest measured:    {policy.dist_text(meas, exact=core, lines=ln) + ' (' + unc + str(c.get('measured_basis')) + ')' if meas is not None else 'none (' + (c.get('measured_basis') or 'no distance was measured for this check') + ')'}")
        fe, le = c.get("first_event"), c.get("limiting_event")
        st = policy.st_text

        def _tied(e):
            """Every other pair that cannot be ordered against this one (M7)."""
            rows = [f"{t['member_a']} / {t['member_b']}" for t in e.get("tied_pairs") or []]
            return f" (tied with {', '.join(rows[:6])}{' and more' if len(rows) > 6 else ''})" if rows else ""

        def _evline(e):
            # Phase 16 rc2 (review rc1 C3): "first ..." only for an established first entry, witnessed language otherwise;
            # the witness station exactly as recorded, the bracket rounded outward (it never excludes a crossing the
            # recorded bracket contains) but never beyond the stroke
            first = bool(e.get("established"))
            if e.get("kind") == "first_interference" or e.get("common_volume_mm3") is not None:
                # Phase 16 rc3 (review rc2 C4): the witness's source in every line: the kernel's reading, or a proven
                # lower bound from a translated copy (the kernel's Boolean reading 0 at that pose)
                source = e.get("volume_source") or "kernel"
                kern = source == "kernel"
                src = ("kernel common volume above the cutoff" if kern else
                       "common volume above the cutoff proven from a translated copy; the kernel's Boolean reads 0 "
                       "at this pose")
                vol = e.get("common_volume_mm3") or 0.0
                what = ((f"first interpenetrate ({'resolved: ' if kern else 'witness: '}{src}) at s = " if first else
                         f"interpenetration witnessed ({src}) at s = ") +
                        f"{st(e['pose']['s_mm'])} mm (recorded station), {policy.volume_text(vol, source)} there, "
                        f"{policy.vol_relation(vol)}")
            else:
                what = (("first station definitely below the FAIL line at s = " if first else
                         "station definitely below the FAIL line witnessed at s = ") +
                        f"{st(e['pose']['s_mm'])} mm (recorded station), {policy.dist_text(e.get('distance_mm'), lines=ln)}")
            br = e["pose"].get("bracket_mm") or []
            return (f"{e['member_a']} / {e['member_b']}{_tied(e)} {what} (bracket {policy.bracket_text(br, stroke)} mm, "
                    "rounded outward)")
        if fe:
            L.append(f"  first event:    {_evline(fe)}; first entry established (every station before the bracket "
                     "is excluded)")
        elif c.get("first_event_note"):
            L.append(f"  first event:    {c['first_event_note']}")
            if c.get("earliest_event"):
                L.append(f"  earliest event: {_evline(c['earliest_event'])}")
        evs = c.get("events") or {}
        for key, label in (("distance_threshold", "distance-threshold event"), ("contact", "contact event"),
                           ("volume", "volume event")):
            e = evs.get(key)
            if not e:
                continue
            at = e.get("pose")
            if at == "CAD":
                pose = "at the CAD pose"
            elif at.get("s_mm") is None:
                from .engine import _where
                pose = _where(at, stroke).strip()
            else:
                pose = (("at s = " if e.get("established") else "witnessed at s = ") +
                        f"{st(at['s_mm'])} mm (bracket {policy.bracket_text(at.get('bracket_mm'), stroke)} mm rounded "
                        f"outward, {'established' if e.get('established') else 'not established'})")
            if key == "volume":
                vol = e.get("common_volume_mm3") or 0.0
                val = f"{policy.volume_text(vol, e.get('volume_source') or 'kernel')}, {policy.vol_relation(vol)}"
            else:
                val = policy.dist_text(e.get("distance_mm"), exact=e.get("source") != "checker", lines=ln)
            L.append(f"  {label + ':':<26}{e.get('member_a')} / {e.get('member_b')}{_tied(e)} {pose}: {val}")
        for u in (c.get("unresolved_intervals") or [])[:6]:
            sub = [f"kernel common volume {policy.vol_text(u[k])} {'at a station' if 'station' in k else 'in the swept solid'}"
                   for k in ("sub_cutoff_station_volume_mm3", "sub_cutoff_swept_volume_mm3") if u.get(k)]
            L.append(f"  unresolved:     {u.get('member_a')} / {u.get('member_b')} s = "
                     f"{policy.range_text(*u['range_mm'], stroke)} "
                     f"mm ({u.get('why')}" + (f"; measured, not above the cutoff: {', '.join(sub)}; "
                                              "disclosed, not counted" if sub else "") +
                     (f"; {policy.volume_text(u['checker_volume_mm3'], 'checker')}" if u.get("checker_volume_mm3") else "") +
                     ")")
        if len(c.get("unresolved_intervals") or []) > 6:
            L.append(f"  unresolved:     ... {len(c['unresolved_intervals']) - 6} more (see the JSON record)")
        for ev in c.get("interference_events") or []:
            if ev.get("pose") != "CAD":
                from .engine import _inter_text
                L.append(f"  interference:   {_inter_text(ev, stroke)}")
            else:
                L.append(f"  interference:   {ev['member_a']} / {ev['member_b']}"
                         + (" (one inside the other)" if ev.get("kind") == "containment" else "")
                         + ((f", {policy.volume_text(ev['overlap_mm3'], ev.get('volume_source') or 'kernel')}, "
                             + policy.vol_relation(ev["overlap_mm3"])) if ev.get("overlap_mm3") is not None else "")
                         + " at the CAD pose")
        if le:
            at = le.get("pose")
            pose = "at the CAD pose" if not isinstance(at, dict) else None
            if pose is None:
                from .engine import _where
                pose = _where(at, stroke).strip()
            L.append(f"  limiting case:  {le['member_a']} / {le['member_b']}{_tied(le)} "
                     f"{policy.dist_text(le.get('distance_mm'), exact=le.get('source') != 'checker', lines=ln)} {pose}"
                     + (f" ({le['note']})" if le.get("note") else ""))
        for ex in c.get("excluded") or []:
            L.append(f"  excluded:       {ex.get('part')} ({ex.get('reason')})")
        for why in c.get("reasons") or []:
            L.append(f"  - {why['message']}")
        if c.get("checker_note"):
            L.append(f"  checker: {c['checker_note']}")
        L.append(f"  action: {c['action']}")
    L.append("")
    L.append(f"overall: {r['overall']} (exit {EXIT[r['overall']]})")
    L.append("not claimed: " + "; ".join(r["not_claimed"]))
    return "\n".join(L) + "\n"


def cmd_check(a, build):
    from . import engine, schema
    dest_check(a.json)                              # an unsafe destination is refused input (2) before evaluation
    core = schema.parse(a.input)
    r = engine.evaluate(core, build=build, progress=(lambda s: None) if a.quiet else
                        (lambda s: print(f"  ... {progress_text(s)}", file=sys.stderr)))
    sys.stdout.write(text_report(r))
    sys.stdout.flush()
    if a.json:
        try:
            _emit_json(r, a.json)                   # exclusive create; never overwrites, never follows a link
        except InputRefused as e:
            # the destination appeared (or became unwritable) while the check ran: nothing is written. A FAIL is
            # never hidden by this later refusal (exit 1); any other result is not claimed without its record (2)
            print(f"{e.code}: {e.message}", file=sys.stderr)
            code = EXIT["FAIL"] if r["overall"] == "FAIL" else EXIT["INPUT_REFUSED"]
            # QA F15: the report above ends with the result's own exit; say plainly what this process returns
            print(f"exit {code}: the JSON record was NOT written" + (
                  "; the FAIL above stands" if code == EXIT["FAIL"] else
                  f"; the {r['overall']} above is not claimed without its record (refused destination)"),
                  file=sys.stderr)
            return code
    return EXIT[r["overall"]]


REPLAY_SCOPE = ("scope: witness re-measurement plus re-derivation of every public value from the embedded checker "
                "record; this is not an independent proof of the result (same kernel: reproducibility, not validation). That "
                "record is held to its form and to the bounds it states, not measured again and not compared: only --recheck compares all of "
                "it")
RECHECK_SCOPE = ("recheck: the exact frozen problem (same input file and STEP bytes, this build and runtime) was run "
                 "again; every public value and the checker's whole record, but for the excepted places, were "
                 "compared (same kernel: reproducibility, not validation)")


def pose_text(at):
    """What replay says about the pose of a witness that agrees: the station the checker recorded and the translation that is
    measured again are two things, and each is said to be in the stroke or not by itself (Phase 17 M11, Phase 18)."""
    out = ""
    if not at.get("in_stroke", True):
        out = (f"; RECORDED STATION NOT A POSE OF THE CHECK: rounded, s = {policy.st_text(at['recorded_station_mm'])} mm lies "
               f"outside the stroke [{', '.join(map(policy.st_text, at['stroke_mm']))}] mm (the core measured its own station "
               "instead)")
    where, s = at.get("replayed_pose_in_stroke", "inside"), at.get("replayed_station_mm")
    if where == "inside":
        return out and f"{out}; the replayed pose, s = {policy.st_text(s)} mm, is inside"
    by, beside = at.get("replayed_beyond_mm"), at.get("replayed_off_line_mm")
    how = "that is recorded cannot be read" if s is None else f"measured again projects to s = {policy.st_text(s)} mm" + (
        f", {by:.3g} mm beyond the stroke" if by else "") + (f", {beside:.3g} mm beside the line of motion" if beside else "")
    if where == "outside":
        out += f"; REPLAYED POSE OUTSIDE THE STROKE: the translation {how}"
    else:
        out += (f"; REPLAYED POSE NOT DECIDED: the translation {how}; whether it is one of the stroke cannot be distinguished at "
                "its 9 recorded decimals")
    return out + "; not claimed to be a pose of the check"


def comparison_text(c):
    """What a recheck compared, and what it did not: identity, numbers and exceptions apart, every excepted place named (an index
    or the name of a check is written *, with the count of such places; the record of `--json` lists each)."""
    i, n, x = c["identity"], c["numbers"], c["excepted"]
    places = {}
    for p in x["places"]:
        kind = places.setdefault(p["rule"], {})
        name = re.sub(r"\[\d+\]", "[*]", re.sub(r"^checker\.exact\.[^.]+", "checker.exact.*", p["place"]))
        kind[name] = kind.get(name, 0) + 1
    return [f"re-run, identity (names, texts, files, hashes, flags, fields): {i['compared']} compared, {i['differ']} differ",
            f"re-run, numbers: {n['compared']} compared, {n['differ']} differ",
            f"re-run, excepted, of each run's own: {x['count']} values, not compared, each held to the rule of its place"] + [
            f"  {rule}: " + ", ".join(p + (f" ({k})" if k > 1 else "") for p, k in kind.items()) for rule, kind in places.items()]


def cmd_replay(a, build):
    from . import replay
    dest_check(a.json)
    rep = replay.replay(a.result, build=build, recheck=a.recheck)
    for w in rep["witnesses"]:
        e, g = w.get("expected") or {}, w.get("replayed") or {}
        if w["status"] == "agree":
            print(f"agree          {w['id']}: distance {g.get('distance_mm')} mm (expected {e.get('distance_mm')})"
                  + pose_text(w.get("station") or {}))
        else:
            print(f"{w['status']:<14} {w['id']}: {w.get('message')}")
    for prob in rep.get("problems") or []:
        print(f"{'disagree' if rep.get('exit') == 1 else 'not replayable'}: {prob}")
    for note in rep.get("notes") or []:
        print(f"note: {note}")
    if rep["witnesses"]:
        # QA F13, Phase 17 M8: witness names are the checker's own; its `first_violation` pose is not the core's first event
        # and its `limiting` pose is the closest one it sampled, not the core's limiting case
        print("note: witness names and poses are the checker's, re-measured here: a `first_violation` witness is not the "
              "core's first event and a `limiting` witness is not the core's limiting case; the check record reports both, "
              "each with what the core measured at its own station")
    s = rep["summary"]
    print(f"{s['witnesses']} witness(es): {s['agree']} agree, {s['disagree']} disagree, {s['not_replayable']} cannot "
          "be replayed" + (f", {s['not_compared']} not compared (the recorded values did not re-derive)"
                           if s.get("not_compared") else ""))
    p = rep.get("poses") or {}
    if any(v for k, v in p.items() if k != "static"):
        print(f"replayed poses against their strokes: {p['inside']} inside, {p['outside']} outside, {p['cannot be distinguished']} "
              f"cannot be distinguished at the recorded precision (no claim); {p['static']} static")
    rc = rep.get("recheck") or {}
    if a.recheck:
        if rc.get("status") == "not run":
            print(f"recheck: not run ({rc.get('note') or '; '.join(rc.get('problems') or [])})")
        else:
            if rc.get("comparison"):
                print("\n".join(comparison_text(rc["comparison"])))
            print(f"{RECHECK_SCOPE}: {rc.get('status')}" + (f" ({'; '.join(rc.get('problems')[:6])})"
                                                            if rc.get("problems") else ""))
    else:
        print(REPLAY_SCOPE + "; run `mccore replay --recheck` to re-run the frozen problem")
    sys.stdout.flush()
    code = int(rep["exit"]) if rep["exit"] in (0, 1, 3) else 3
    if a.json:
        try:
            _emit_json(rep, a.json)
        except InputRefused as e:
            print(f"{e.code}: {e.message}", file=sys.stderr)
            return 1 if code == 1 else EXIT["INPUT_REFUSED"]  # a disagreement is never hidden by a later refusal
    return code


def cmd_inventory(a, build):
    from . import contents, runtime
    from .engine import inventory
    dest_check(a.json)
    runtime.qualify()
    p = Path(a.step).resolve()
    try:
        data = p.read_bytes()
    except OSError as e:
        raise InputRefused(f"cannot read {a.step}: {e.strerror or e}", code="missing_step")
    import tempfile
    from .engine import step_units
    # review rc1 C5: the geometry listed is parsed from exactly the bytes that were hashed (a private read-only copy),
    # never from a second read of a path that may have been replaced in between
    with tempfile.TemporaryDirectory(prefix="mccore-") as td:
        copy = Path(td) / ("input" + p.suffix.lower())
        copy.write_bytes(data)
        copy.chmod(0o400)
        with runtime.NoChildren():
            with runtime.NativeStdoutToStderr():             # Phase 17 C14: what the loader does not mention
                reader, model = contents.parse(copy)
                missing = contents.survey(reader, model, copy) if model is not None else contents.Contents()
            from motioncheck.step_loader import load_steps
            asm = None
            try:
                if not missing.damaged:                      # else the parts may not be where they are listed
                    with runtime.NativeStdoutToStderr():
                        asm = load_steps(str(copy))
            except (Exception, SystemExit) as e:  # noqa: BLE001 - QA F4: refused input (2), never a verdict code
                raise InputRefused(f"{p.name} cannot be read as a STEP assembly: {str(e).replace(str(copy), p.name)}",
                                   code="unreadable_step")
        inv = inventory(asm) if asm is not None else []
        # review rc2 C-A: the parsed model, never a text search; nothing is known about one that could not be read
        units, unit_problems = step_units(copy, model) if not missing.damaged else ([], [])
    lost = [f"{p.name} {what}" for _, what in missing.left_over()]
    out = {"schema": "motioncheck.core.inventory/1", "file": str(p), "sha256": hashlib.sha256(data).hexdigest(),
           "length_units": units, "unit_problems": unit_problems, "solids": inv,
           "non_solid": list(getattr(asm, "non_solid", []) or []), "without_geometry": missing.empty,
           "not_accounted_for": lost}
    print(f"{p.name}  sha256 {out['sha256']}")
    print(f"  length unit of each representation context: {', '.join(units) or 'none'}")
    if unit_problems:
        print(f"  REFUSED FOR CHECKING: {'; '.join(unit_problems)} (the importer converts the geometry below to mm; "
              "re-export in millimetres)")
    for what in lost:
        print(f"  REFUSED FOR CHECKING: {what}")
    for s in inv:
        bb = s["bbox"]
        th = s.get("thickness_mm")
        print(f"  {s['path']:<40} label {s['label']:<20} slot {s.get('slot')}  bbox {bb or 'none: ' + str(s.get('no_bbox'))}"
              + (f"  thin-wall estimate 2V/A {th:.4g} mm" if th is not None else ""))
    for n in out["non_solid"]:
        print(f"  {n:<40} (surface body, no solid: list it in [ignore] with a reason)")
    for n in out["without_geometry"]:
        print(f"  {n:<40} (component without a body: list it in [ignore] with a reason)")
    sys.stdout.flush()
    if a.json:
        _emit_json(out, a.json)
    if unit_problems:
        print(f"step_units: {p.name}: {'; '.join(unit_problems)}; check refuses this file (exit 2)", file=sys.stderr)
        return EXIT["INPUT_REFUSED"]
    if lost:
        print(f"{missing.left_over()[0][0]}: {'; '.join(lost)}; check refuses this file (exit 2)", file=sys.stderr)
        return EXIT["INPUT_REFUSED"]
    return 0


# what a draft takes from the tables of a checker project; `convert` names everything else, whatever it is (lane reh, F5)
CONVERTED = {"parts": {"input", "select"}, "groups": {"members", "basis"}, "procedure": {"id", "basis", "operation"},
             "requirement": {"id", "kind", "parts", "against", "min_clearance_mm", "band_mm", "basis"},
             "operation": {"id", "kind", "state", "moving", "direction", "from_mm", "to_mm", "min_clearance_mm", "band_mm",
                           "obstacles", "exclude", "basis"}}


def left_out(d):
    """[what] a draft does not carry over from a checker project beside the checks of another kind, which `cmd_convert` names."""
    def rows(v):
        if isinstance(v, dict):
            return [(n, t if isinstance(t, dict) else {}) for n, t in v.items()]
        return [(t.get("id", "?") if isinstance(t, dict) else "?", t if isinstance(t, dict) else {}) for t in v] if \
            isinstance(v, list) else [("", {})]
    out, plain = [], set()
    for sid, t in rows(d.get("state") or {}):
        if t.get("present") == "*" and not set(t) - {"id", "present", "basis", "note"}:
            plain.add(sid)                                       # everything at its CAD pose: what a draft means, too
        else:
            out.append(f"state {sid}")
    for k, v in d.items():
        if k not in ("project", "inputs", "state", "requirement", *CONVERTED):
            out += [" ".join(x for x in (k, str(n), f"({t['kind']})" if t.get("kind") else "") if x) for n, t in rows(v)]
    for k in ("parts", "groups", "requirement", "procedure"):
        for n, t in rows(d.get(k) or {}):
            if k == "requirement" and t.get("kind") != "clearance":
                continue
            out += [f"{k.removesuffix('s')} {n}: {x}" for x in sorted(set(t) - CONVERTED[k])]
            for i, o in rows(t.get("operation") or []) if k == "procedure" else ():
                if o.get("kind") == "move":
                    out += [f"operation {i}: {x}" for x in sorted(set(o) - CONVERTED["operation"])]
                    out += [f"operation {i}: its state {o['state']}"] if o.get("state") not in plain | {None} else []
    return out


def cmd_convert(a, build):
    """Draft only: every confirmation is left as TODO, which the core refuses until a person fills it."""
    import tomllib
    src = Path(a.project).resolve()
    try:
        d = tomllib.loads(src.read_text())
    except OSError as e:
        raise InputRefused(f"cannot read {a.project}: {e.strerror or e}", code="unreadable_project")
    except (tomllib.TOMLDecodeError, UnicodeDecodeError, RecursionError) as e:
        raise InputRefused(f"{src.name} is not valid TOML ({type(e).__name__})", code="unreadable_project")
    if d.get("schema") == "motioncheck.core/1":
        raise InputRefused(f"{src.name} is already a motioncheck.core/1 input; convert drafts one from a checker "
                           "project", code="already_core_input")
    ins, parts = d.get("inputs", {}), d.get("parts", {})
    if not isinstance(ins, dict) or not isinstance(parts, dict) or \
            not all(isinstance(v, str) for v in ins.values()) or not all(isinstance(v, dict) for v in parts.values()):
        raise InputRefused(f"{src.name} is not a MotionCheck checker project ([inputs] role = \"file.step\", "
                           "[parts.NAME] tables)", code="not_checker_project")
    L = ['schema = "motioncheck.core/1"', "", "[project]", f"name = {json.dumps((d.get('project') or {}).get('name', src.stem))}",
         'units = "mm"', ""]
    for role, f in (d.get("inputs") or {}).items():
        fp = (src.parent / f).resolve()
        h = hashlib.sha256(fp.read_bytes()).hexdigest() if fp.is_file() else "MISSING"
        L += [f"[inputs.{role}]", f"file = {json.dumps(str(f))}", f"sha256 = {json.dumps(h)}", ""]
    for alias, p in (d.get("parts") or {}).items():
        sel = p.get("select")
        L += [f"[parts.{alias}]", f"input = {json.dumps(p.get('input'))}", f"select = {json.dumps(sel)}",
              'confirmed_by = "TODO"', ""]
    for g, t in (d.get("groups") or {}).items():
        L += [f"[groups.{g}]", f"members = {json.dumps(t.get('members'))}", 'confirmed_by = "TODO"', ""]
    skipped = []
    for r in d.get("requirement") or []:
        if r.get("kind") != "clearance":
            skipped.append(f"requirement {r.get('id')} ({r.get('kind')})")
            continue
        L += ["[[clearance]]", f"id = {json.dumps(r['id'])}", f"parts = {json.dumps(r.get('parts'))}",
              f"against = {json.dumps(r.get('against'))}", f"min_clearance_mm = {r.get('min_clearance_mm')}",
              f"band_mm = {r.get('band_mm', 0.005)}", f"basis = {json.dumps(r.get('basis') or 'TODO')}", ""]
    for pr in d.get("procedure") or []:
        for o in pr.get("operation") or []:
            if o.get("kind") != "move":
                skipped.append(f"operation {o.get('id')} ({o.get('kind')})")
                continue
            obs = o.get("obstacles")
            # review rc2 C-E: a wildcard is expanded to every declared part that is neither moving nor excluded, and
            # each exclusion is carried with a reason to confirm (TODO, which check refuses until a person fills it)
            moving = o.get("moving")
            groups = d.get("groups") or {}
            movers = set((groups.get(moving) or {}).get("members") or [moving]) if isinstance(groups, dict) else {moving}
            ex = o.get("exclude") or []
            ex = list(ex) if isinstance(ex, list) else list(ex) if isinstance(ex, dict) else [ex]
            if obs == "*":
                obs = [n for n in parts if n not in movers and n not in ex]
            elif not isinstance(obs, list):
                obs = []
            L += ["[[move]]", f"id = {json.dumps(o['id'])}", f"moving = {json.dumps(moving)}",
                  f"direction = {json.dumps(o.get('direction'))}", f"from_mm = {o.get('from_mm')}",
                  f"to_mm = {o.get('to_mm')}", f"min_clearance_mm = {o.get('min_clearance_mm')}",
                  f"band_mm = {o.get('band_mm', 0.005)}",
                  f"obstacles = {json.dumps(obs)}"]
            if ex:
                L.append("excluded = { " + ", ".join(f'{n} = "TODO: why {n} is not an obstacle"' for n in ex) + " }")
            L += [f"basis = {json.dumps(o.get('basis') or 'TODO')}", ""]
    skipped += left_out(d)
    if skipped:
        L.insert(0, "# NOT CONVERTED (the draft checks nothing of it): " + "; ".join(skipped))
    L.insert(0, "# DRAFT from " + src.name + ": confirm every part identity against the drawing (confirmed_by), list "
                "every obstacle or exclusion, and check every value before use.")
    sys.stdout.write("\n".join(L) + "\n")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="mccore", description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("version")
    sub.add_parser("selftest")
    s = sub.add_parser("inventory")
    s.add_argument("step")
    s.add_argument("--json")
    s = sub.add_parser("check")
    s.add_argument("input")
    s.add_argument("--json")
    s.add_argument("--quiet", action="store_true")
    s = sub.add_parser("replay")
    s.add_argument("result")
    s.add_argument("--json")
    s.add_argument("--recheck", action="store_true",
                   help="also re-run the exact frozen problem and compare every public value and the checker's whole record")
    s = sub.add_parser("convert")
    s.add_argument("project")
    sub.add_parser("help")
    # Phase 16 C4: the build manifest is verified before the arguments are read, so every entry point (any command,
    # `help`, `--help`/`-h`, no arguments, a usage error, `python -m mccore`) refuses a malformed or inconsistent folder
    # with exit 5, one line and no traceback. Development trees (MCCORE_CHECKER_ROOT, no manifest) pass through.
    try:
        from . import bootstrap
        bootstrap.verify_manifest()
    except CoreError as e:
        print(f"{e.code}: {e.message}", file=sys.stderr)
        return e.exit
    except Exception as e:  # noqa: BLE001 - never a traceback before the folder is known to be this build
        print(f"runtime_refused: the build manifest could not be verified ({type(e).__name__})", file=sys.stderr)
        return EXIT["RUNTIME_REFUSED"]
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return EXIT["INPUT_REFUSED"] if e.code else 0
    if a.cmd == "help":                    # static text: the file check ran above, the runtime is not needed
        ap.print_help()
        return 0
    try:
        from . import bootstrap
        build = bootstrap.install(alone=True)
        from . import runtime as _rt
        _rt.qualify()          # audit A14: every command, version and convert included, runs on a qualified runtime
        if a.cmd == "version":
            print(f"motioncheck-core {VERSION} build {build['build_id']} ({STATUS_LINE})")
            print("commands: " + ", ".join(COMMANDS))
            print("routes: " + ", ".join(sorted(allowlist.ROUTES)) + " (default deny)")
            return 0
        if a.cmd == "selftest":
            from . import runtime
            rt = runtime.qualify()
            pre = runtime.numerical_preflight()
            print(f"runtime qualified: CPython {rt['python']} {rt['system']} {rt['machine']}; "
                  f"{', '.join(f'{k} {v}' for k, v in rt['packages'].items() if v)}")
            print(f"native artifacts pinned: {len(rt['native'])}; numerical preflight {pre['checks']} known answers, "
                  f"max error {pre['max_abs_error_mm']:.2e} mm")
            return 0
        return {"inventory": cmd_inventory, "check": cmd_check, "replay": cmd_replay,
                "convert": cmd_convert}[a.cmd](a, {"version": VERSION, **build})
    except CoreError as e:
        print(f"{e.code}: {e.message}", file=sys.stderr)
        for r in e.reasons[:40]:
            print(f"  - {r.get('path', '') + ': ' if isinstance(r, dict) and r.get('path') else ''}"
                  f"{r.get('message') if isinstance(r, dict) else r}", file=sys.stderr)
        return e.exit
    except (Exception, SystemExit) as e:  # noqa: BLE001 - an internal error, or an exit of the checker's own, is never a verdict
        import traceback
        traceback.print_exc()
        print(f"internal_error: {type(e).__name__}: {e}", file=sys.stderr)
        return EXIT["INTERNAL_ERROR"]
