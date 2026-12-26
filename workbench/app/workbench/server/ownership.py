"""Result ownership contract (Phase 14 P1; contracts/RESULT_OWNERSHIP.md, rc6 W1-W3). Lead-owned.

One function, `claim()`, decides for ONE exact byte snapshot of a result file whether it may be shown as the selected
project's current verification (`current`) and whether its revision comparison may earn fix credit (`credit`). Every
surface asks this function: the UI load, focus refreshes, the status shim, the report bundle, served HTML and exports.
Nothing else in the server computes "current" or "verified".

Rules (fail closed):
- the file is read once; `sha256` is the digest of those bytes and the returned document is parsed from them;
- Phase 17: every file a claim rests on (result, run record, project, inputs, baseline and its record) is observed
  through ONE custody.Snapshot, keyed by the path as declared: each path is resolved once and each file read once. A
  caller that prints or publishes something passes its own snapshot, so the claim and the page cannot have seen
  different files;
- the run record is read once and verified against those same bytes (provenance.check_bytes); a malformed, foreign or
  unverifiable record makes the bytes `altered`; no record makes them `imported`;
- a result is current only for the project it names, its run record names and the caller requested (all three equal),
  when the project file, every input and the declared input map are unchanged, and when it was computed by the
  checker version and kernel the server runs now;
- Phase 17: and only when every file of the run was watched and stayed what it was while the checker read it, when nothing
  in its STEP files was passed over without a word, and the project's lock file is still the one of that run (`held()`);
- Phase 17: and only while the checker's own files are the ones that computed it (its version alone does not say that), and
  this Workbench is the one of its release and the one that was started (checker.py);
- credit additionally needs a basis (baseline) that was an owned run when the run started and still is (same bytes,
  same place), of the SAME project file, with no requirement definition changed between the two runs; a stale,
  imported, altered or unbound result never earns credit;
- Phase 17 (contract R3): a result that contradicts itself is never current, whoever signed it: an input role, check or
  verdict that is missing, repeated or not what the checks give (`contradictions()`), or a revision comparison that is
  not the one of this result with its baseline (`_comparison_contradictions()`);
- a caller that names the digest it displays (`expect_sha256`) learns `changed_on_disk` when the file is now other bytes,
  and also when the value it sent is not a SHA-256 (a supplied empty or non-string digest is never "no digest").
Every unexpected condition is a reason, never an exception: the function returns a claim for any file content.
"""
from __future__ import annotations

import json
import math
import os
import re
import time
from pathlib import Path

from . import bounds, evidence
from .custody import Changed, Snapshot, absolute, kind_of

SCHEMA = "motioncheck.workbench-claim/1"
MAX_RESULT_BYTES = 64 * 1024 * 1024
# Phase 19: a claim is about the files as they were when it was judged. How long a page may go on calling something current on the strength of
# it, counted from `judged_at` (seconds since 1970, taken before the first file is read) and not from the arrival of an answer that was late
FRESH_FOR_S = 15
# precedence: the first status in this list that applies is reported (all reasons are listed)
ORDER = ("unavailable", "malformed", "changed_on_disk", "altered", "imported", "foreign_project", "unbound",
         "revision", "stale", "current")
# No repair is verified in this version: `credit` is False in every answer, and a comparison states what was recorded before and after, and what is not
# established (motioncheck/transitions.py).
VERIFIED_FIX_PREVIEW = False


def _is_sha(x):
    return isinstance(x, str) and len(x) == 64 and all(ch in "0123456789abcdef" for ch in x)


def _abs(p):
    return absolute(os.path.expanduser(str(p)))


def _label(p):
    """parent/name: unambiguous when two copies share a file name (visual review F14)."""
    if not p:
        return "?"
    q = Path(str(p))
    return f"{q.parent.name}/{q.name}" if q.parent.name else q.name


def read_snapshot(path, snapshot=None):
    """(bytes, None) or (None, reason): the single read of a result file (in `snapshot` when the caller has one)."""
    f = (snapshot if snapshot is not None else Snapshot()).file(_abs(path), True, MAX_RESULT_BYTES)
    if f.state == "file":
        return f.data, None
    name = os.path.basename(str(path))
    if f.state == "too_large":
        return None, {"code": "too_large", "message": f"{name} is larger than {MAX_RESULT_BYTES // (1024 * 1024)} MB"}
    if f.state == "missing":
        return None, {"code": "missing", "message": f"{name} no longer exists"}
    return None, {"code": "unreadable", "message": f"{name} cannot be read: {f.error}"}


def _loads(data):
    """(object, keys some object of it repeats). JSON lets a key appear twice and readers keep the last one: such a file
    says two things at once. Raises ValueError."""
    repeated = []

    def pairs(items):
        d = dict(items)
        if len(d) != len(items):
            seen = set()
            repeated.extend(k for k, _ in items if k in seen or seen.add(k))
        return d
    return json.loads(data.decode("utf-8"), object_pairs_hook=pairs), repeated


def parse(data):
    """(dict, None) or (None, reason)."""
    return _parse(data)[:2]


def _parse(data):
    if not data.strip():
        return None, {"code": "empty", "message": "the file is empty; it is not a result"}, []
    try:
        obj, repeated = _loads(data)
    except UnicodeDecodeError:
        return None, {"code": "not_utf8", "message": "the file is not UTF-8 text; it is not a result"}, []
    except (ValueError, RecursionError) as e:
        return None, {"code": "not_json", "message": f"the file is not valid JSON ({e})"}, []
    if not isinstance(obj, dict):
        return None, {"code": "not_object", "message": f"the JSON is {kind_of(obj)}, not a result object"}, []
    return obj, None, repeated


def _runtime_of(doc):
    t = doc.get("tool") if isinstance(doc.get("tool"), dict) else {}
    return {"version": t.get("version"), "kernel": t.get("kernel")}


def _str(x):
    return x if isinstance(x, str) else None


#: what each reason means for a reader who knows no result file, in the past tense: a page that is saved cannot know what is so later (Phase 16). The one place that says it (review of
#: rc2, W3; found again by the interface lane): the exported report repeats `then` of the claim's reasons and has no table of its own. Of the origin the run record decides: its code.
THEN = {
    "project_changed": "the project file was changed after this run", "project_missing": "the project file was gone or could not be read",
    "project_unrecorded": "the result did not say which version of the project file it had checked",
    "input_changed": "the STEP file was changed after this run", "input_missing": "the STEP file that was checked was gone or could not be read",
    "input_unrecorded": "the result did not say which version of the STEP file it had checked", "no_inputs": "the result named no STEP file",
    "input_redeclared": "the project had another STEP file by then", "declared_input_missing": "the STEP file of the project was gone or could not be read",
    "revision_input": "this was a trial with another STEP file than the project's own", "tolerance_skipped": "the tolerances of the project were left out in this run",
    "runtime_changed": "it was made with another version of the checker", "interpreter_changed": "it was made with another version of the checker",
    "runtime_unknown": "the version of the checker could not be told",
    "foreign_project": "it belonged to another project", "record_project_mismatch": "it belonged to another project",
    "project_moved": "it was calculated when the project file was in another place", "no_project": "it was not tied to a project",
    "no_run_record": "it had no record of a run of this Workbench, so nobody could say how it came about",
    "copied_run": "it was an authentic result of a run, copied from where its run wrote it",
    "record_without_path": "the record of its run was of an earlier kind, which does not say where the result was written",
    "result_changed": "the result file was changed after the run that wrote it", "run_record_other_file": "the record of a run beside it belonged to another result file",
    "changed_on_disk": "the result file was not the one that was on the screen", "displayed_digest_invalid": "the result file could not be confirmed as the one on the screen",
    "run_not_watched": "it was not known whether its files had stayed the same during the run", "lock_changed": "the confirmed parts of the project were changed after this run",
    "checker_changed": "it was made with other files of the checker", "installation_altered": "the Workbench was not as it had been released", "restart_needed": "the Workbench had to be started again",
    "geometry_unseen": "it was not known whether the check had seen everything in the STEP file", "not_proven": "a second calculation had not confirmed it",
    "comparison_not_verification": "it was a comparison of two results, and no check of the design",
    "changed_while_read": "one of its files was changed while it was read", "claim_error": "whether it was current could not be told",
}
THEN_OF = {"altered": "the result file did not fit the record of its run", "malformed": "the result file contradicted itself or could not be read completely",
           "unavailable": "the result file could not be read", "stale": "something it rested on had changed or could not be confirmed"}


def _then(code, status):
    return THEN.get(code) or THEN_OF.get(status) or THEN_OF["stale"]


def whose(doc, project, snap):
    """Is the result one of this project? One project is one project file (transitions.ONE): "here": the result names this very file; "moved": it names another place, and
    this file has the bytes that it checked, which is what a moved, renamed or copied folder leaves; None: neither, or nobody can tell."""
    pj = doc.get("project") if isinstance(doc.get("project"), dict) else {}
    f, sha = _str(pj.get("file")), _str(pj.get("sha256"))
    at = snap.resolve(_abs(project)) if project else None
    if not at or not f:
        return "moved" if at and _is_sha(sha) and snap.digest(at) == sha else None
    if snap.resolve(f) == at:
        return "here"
    return "moved" if _is_sha(sha) and snap.digest(at) == sha else None


def is_trial(out):
    """A run of this Workbench with another STEP file in the place of the project's own, and nothing else is against it: a complete, fresh calculation, of another file. It is no
    old result, and no verdict about the project either."""
    return out.get("origin") == "run" and {r["code"] for r in out["reasons"]} == {"revision_input"}


def claim(path, *, project=None, expect_sha256=None, generation=None, with_document=False, runtime=None,
          snapshot=None, _data=None, _depth=0):
    """The claim of the bytes at `path` (see module docstring). `runtime` is the server's own checker identity
    {"version", "kernel", "python"}; None withholds current. `snapshot` (custody.Snapshot): the caller's observations;
    every file this claim rests on is then observed there and nowhere else. `_data`: bytes the caller has already read
    from `path`. Total: never raises for any file content (audit A04)."""
    judged = {"judged_at": min(time.time(), getattr(snapshot, "began", math.inf)), "fresh_for_s": FRESH_FOR_S}
    try:
        return {**_claim(path, project=project, expect_sha256=expect_sha256, generation=generation,
                         with_document=with_document, runtime=runtime, snap=snapshot if snapshot is not None else
                         Snapshot(), _data=_data, _depth=_depth), **judged}
    except Exception as e:  # noqa: BLE001 - a status lookup never fails; it withholds current and credit
        code, what = (("changed_while_read", f"{e}: not current") if isinstance(e, Changed) else
                      ("claim_error", f"the result could not be judged ({type(e).__name__}): not current"))
        return {"schema": SCHEMA, "path": str(path), "sha256": None, "size": None, "generation": generation,
                "kind": None, "origin": "unreadable", "status": "unavailable", "current": False, "credit": False,
                "reasons": [{"code": code, "status": "unavailable", "message": what, "then": _then(code, "unavailable")}], "origin_code": None, "trial": False,
                "run": None, "project": None, "inputs": [], "lock": None, "scope": None, "runtime": None,
                "comparison": None, "verified_fix_preview": VERIFIED_FIX_PREVIEW, **judged}


def _claim(path, *, project, expect_sha256, generation, with_document, runtime, snap, _data, _depth):
    from . import provenance
    src = _abs(path)
    reasons = []
    statuses = set()
    out = {"schema": SCHEMA, "path": str(path), "sha256": None, "size": None, "generation": generation, "kind": None,
           "origin": "unreadable", "status": None, "current": False, "credit": False, "reasons": reasons,
           "run": None, "project": None, "inputs": [], "lock": None, "scope": None, "runtime": None,
           "comparison": None, "verified_fix_preview": VERIFIED_FIX_PREVIEW, "origin_code": None, "trial": False}

    def why(status, code, message, then=None):
        """`message`: as it is now; `then`: the same for a page that is saved."""
        statuses.add(status)
        reasons.append({"code": code, "status": status, "message": message, "then": _then(then or code, status)})

    if _data is not None:
        snap.adopt(src, _data)
    data, err = read_snapshot(src, snap)
    if err:
        why("unavailable", err["code"], err["message"])
        return _finish(out, statuses)
    out["sha256"] = snap.digest(src)
    out["size"] = len(data)
    if expect_sha256 is not None and not _is_sha(expect_sha256):
        # recheck N04: a supplied displayed digest that is not a SHA-256 ("", 0, false, [], {}) is never "no digest"
        why("changed_on_disk", "displayed_digest_invalid", "the digest of the version on screen sent with this request "
                                                           "is not a SHA-256: the displayed bytes cannot be confirmed")
    elif expect_sha256 and expect_sha256 != out["sha256"]:
        why("changed_on_disk", "changed_on_disk", "the file on disk is not the version on screen (it was changed, "
                                                  "replaced or restored since it was opened): reopen it")
    doc, perr, repeated = _parse(data)
    if perr:
        why("malformed", perr["code"], perr["message"])
        return _finish(out, statuses)
    if repeated:
        why("malformed", "repeated_key", f"{os.path.basename(src)} states the same thing twice (repeated key"
                                         f"{'s' if len(set(repeated)) > 1 else ''} "
                                         f"{', '.join(sorted(set(repeated))[:4])}): it can be read in two ways")
    if with_document:
        out["document"] = doc
    kind = doc.get("kind")
    out["kind"] = kind if isinstance(kind, str) else None

    # ---- provenance of these exact bytes
    pv = provenance.check_bytes(src, data, snap)
    out["origin"], out["origin_code"] = pv["status"], pv.get("code")
    rec = pv.get("record") or {}
    if pv["status"] == "run":
        out["proof"] = _get(rec.get("held"), "proof") or {"error": "its run record does not say"}
        out["run"] = {"job_id": rec.get("job_id"), "finished_at": rec.get("finished_at"), "argv": rec.get("argv"),
                      "python": rec.get("python"), "project": rec.get("project")}
    elif pv["status"] == "altered":
        why("altered", pv.get("code") or "altered", pv.get("why") or "the run record does not verify")
    else:
        why("imported", "imported", pv.get("why") or "not produced by a run of this Workbench", then=pv.get("code") or "no_run_record")

    if out["kind"] == "motioncheck.comparison":
        return _comparison_claim(out, rec, pv, project, why, statuses, runtime, _depth, snap)
    if out["kind"] != "motioncheck.project_result":
        why("malformed", "not_a_project_result",
            f"a {out['kind'] or 'file of unknown kind'} is not a project verification result")
        return _finish(out, statuses)

    # ---- ownership: requested project, result's project and the run record's project must be one file
    pj = doc.get("project") if isinstance(doc.get("project"), dict) else {}
    res_proj, rec_proj = _str(pj.get("file")), _str(rec.get("project")) if pv["status"] == "run" else None
    req = snap.resolve(_abs(project)) if project else None
    out["project"] = {"requested": project, "result": res_proj, "record": rec_proj,
                      "recorded_sha256": _str(pj.get("sha256")), "now_sha256": None, "match": False, "place": whose(doc, project, snap)}
    if not req:
        why("unbound", "no_project", "no project was named for this result: it is shown as recorded, never as a "
                                     "project's current verification")
    elif out["project"]["place"] == "moved":
        why("foreign_project", "project_moved", f"this result checked the same project file, byte for byte, when it was in another place ({_label(res_proj)}): the selected one is "
                                                f"{_label(project)}. Run the check here")
    elif not res_proj or snap.resolve(res_proj) != req:
        why("foreign_project", "foreign_project",
            f"this result checked {_label(res_proj)}, not the selected project {_label(project)}")
    elif pv["status"] == "run" and (not rec_proj or snap.resolve(rec_proj) != req):
        why("foreign_project", "record_project_mismatch",
            "the run record that vouches for these bytes names another project")
    else:
        out["project"]["match"] = True

    # ---- freshness of the project file and every input (visual review F14: a foreign result is judged against its
    # own project file, so its reasons describe it and not the selected project). Phase 17: every path below is asked of
    # the one snapshot, so the digest judged here is the digest any row of a report prints for that path
    stale_any = False
    want = out["project"]["recorded_sha256"]
    anchor = req if out["project"]["match"] or not res_proj else snap.resolve(res_proj)
    pdata = snap.read(anchor) if anchor else None
    if anchor:
        now = snap.digest(anchor)
        out["project"]["now_sha256"] = now
        if now is None:
            stale_any = True
            why("stale", "project_missing", f"the project file {os.path.basename(anchor)} is gone or unreadable")
        elif not _is_sha(want):
            stale_any = True
            why("stale", "project_unrecorded", f"the result records no SHA-256 for its project file "
                                               f"{os.path.basename(anchor)}: what it checked cannot be confirmed")
        elif now != want:
            stale_any = True
            why("stale", "project_changed", f"the project file {os.path.basename(anchor)} changed since this result "
                                            "was written (requirements, scope or inputs may differ): re-run the check")
    declared = declared_inputs_from(anchor, pdata) if pdata is not None else {}
    ins = doc.get("inputs") if isinstance(doc.get("inputs"), list) else []
    if not ins:
        stale_any = True
        why("stale", "no_inputs", "the result records no input files")
    for i in ins:
        if not isinstance(i, dict):
            why("malformed", "bad_input_record", "an input record is not an object")
            continue
        f, rsha, role = _str(i.get("file")), _str(i.get("sha256")), _str(i.get("role"))
        nsha = snap.digest(f)
        dec = declared.get(role) if role else None
        out["inputs"].append({"role": role, "file": f, "recorded": rsha, "now": nsha, "declared": dec})
        if not f or not _is_sha(rsha):
            stale_any = True
            why("stale", "input_unrecorded", f"input {role or '?'}: the result records no "
                                             f"{'SHA-256 for ' + os.path.basename(f) if f else 'file'}")
        elif nsha is None:
            stale_any = True
            why("stale", "input_missing", f"input {role} {os.path.basename(f)} is gone or unreadable")
        elif nsha != rsha:
            stale_any = True
            why("stale", "input_changed", f"input {role} {os.path.basename(f)} changed since this result was written")
        dsha = snap.digest(dec)
        if dec is not None and dsha is None:
            # visual review F13: a missing declared input is stale, not a revision
            stale_any = True
            why("stale", "declared_input_missing", f"the project's declared input {role} ({_label(dec)}) is missing "
                                                   "or unreadable")
        elif dec is not None and f and snap.resolve(f) != snap.resolve(dec):
            # audit A03: another file with identical bytes is still not the project's declared input. Phase 19 (E2): the declared
            # file with other bytes than then is no revision, it changed (above); nor is a file that the project declared then
            if given_instead(rec.get("argv"), role, out["project"]["now_sha256"] == want):
                why("revision", "revision_input",
                    f"input {role}: this result checked {_label(f)}, not the project's declared {_label(dec)} "
                    "(a revision run): adopt the revision or re-run")
            else:
                stale_any = True
                why("stale", "input_redeclared", f"input {role}: the project declares {_label(dec)} now, and this result checked "
                                                 f"{_label(f)}: re-run the check")
    nominal = sorted(_without_tolerance(doc))
    if nominal:                                                # Phase 17 (lane reh): a run may leave it out, a project may not
        from . import contents
        stale_any = True
        why("stale", "tolerance_skipped", f"this run was nominal only: it left out the tolerances that the project declares for "
                                          f"{contents.few(nominal)}. Run the check with them")
    if pv["status"] == "run":
        v = doc.get("verdict") if isinstance(doc.get("verdict"), dict) else {}
        out["lock"], doubts = held(rec, os.path.basename(src), snap)
        for code, message in doubts:
            stale_any = True
            why("stale", code, message)
    out["scope"] = {"match": not stale_any and out["project"]["match"],
                    "project_changed": any(r["code"] == "project_changed" for r in reasons)}

    # ---- runtime: the server's checker now
    rt = _runtime_of(doc)
    if runtime is None:
        out["runtime"] = {"match": None, "recorded": rt, "now": None}
        why("stale", "runtime_unknown", "the server's checker identity is unknown, so this result cannot be current")
    else:
        m = rt.get("version") == runtime.get("version") and rt.get("kernel") == runtime.get("kernel")
        rpy = (rec or {}).get("python") if pv["status"] == "run" else None
        if runtime.get("python") is not None and pv["status"] == "run" and rpy != runtime.get("python"):
            m = False
            why("stale", "interpreter_changed", f"run on interpreter {rpy or 'unknown'}, not the interpreter this "
                                                f"Workbench runs now ({runtime.get('python')})")
        rt = dict(rt, python=rpy)
        out["runtime"] = {"match": m, "recorded": rt, "now": dict(runtime)}
        if not m and not any(r["code"] == "interpreter_changed" for r in reasons):
            why("stale", "runtime_changed", f"computed by checker {rt.get('version')} ({rt.get('kernel')}), not by "
                                            f"the checker this Workbench runs now ({runtime.get('version')}, "
                                            f"{runtime.get('kernel')})")

    # ---- the run record must agree with the bytes it vouches for
    v = doc.get("verdict") if isinstance(doc.get("verdict"), dict) else {}
    if pv["status"] == "run" and rec.get("verdict") != v.get("overall"):
        why("altered", "record_verdict_mismatch", f"the run record of {os.path.basename(src)} states " +
            ("another verdict than the result" if rec.get("verdict") else "no verdict"))

    # ---- Phase 17 (contract R3): signed or not, a result that contradicts itself or its project is not current. Asked
    # last and only of a result everything else calls current: its project file is then exactly the one that was checked
    # and its checker the one this server runs, so the rules of that checker apply
    if not statuses:
        for code, message in contradictions(doc, _toml(pdata), declared):
            why("malformed", code, f"{os.path.basename(src)} contradicts itself: {message}")
    elif not {"altered", "malformed", "unavailable"} & set(statuses):      # of an imported one, or one that is out of date: what it says about itself (an altered one is called that)
        for code, message in [*verdicts_disagree(doc, complete=False), *not_whole(doc)]:
            why("malformed", code, f"{os.path.basename(src)} contradicts itself: {message}")

    # ---- embedded revision comparison: credit only from owned, unchanged parents
    cmpd = doc.get("comparison")
    if cmpd:
        out["comparison"], baseline = _credit_from_basis(pv, rec, req, snap)
        if not statuses:
            for message in _comparison_contradictions(cmpd, doc, baseline, rec, snap):
                why("malformed", "comparison_inconsistent", f"{os.path.basename(src)} contradicts itself: {message}")
        if _get(cmpd, "error") and out["comparison"]["credit"] == "verified":
            out["comparison"].update(credit="as_recorded", why="the checker could not compare the two results")
        changed = _changed_definitions(cmpd)
        if changed and out["comparison"]["credit"] == "verified":
            out["comparison"]["credit"] = "as_recorded"
            out["comparison"]["why"] = ("requirement definitions differ between the compared runs (" +
                                        ", ".join(changed[:6]) + "): the comparison is shown as recorded")
            out["comparison"]["then"] = f"requirement definitions differed between the compared runs ({', '.join(changed[:6])})"
    return _finish(out, statuses)


def given_instead(argv, role, project_unchanged):
    """Was the file of this input given to the run in the place of the declared one (`--input ROLE=FILE`, "Load revision")? The command
    of its run record says it; without a record it was, when the project file is still the one of the run and declares another."""
    if isinstance(argv, list):
        return any(a == "--input" and str(b).startswith(f"{role}=") for a, b in zip(argv, argv[1:]))
    return bool(project_unchanged)


def _without_tolerance(x, name="a requirement"):
    """The names of what a result checked without the tolerance that is declared for it (its `tolerance_skipped`)."""
    if isinstance(x, dict):
        name = str(x.get("id") or x.get("name") or name)
        return {n for v in x.values() for n in _without_tolerance(v, name)} | ({name} if x.get("tolerance_skipped") is True else
                                                                              set())
    return {n for v in x for n in _without_tolerance(v, name)} if isinstance(x, list) else set()


_SO_FAR = re.compile(r" \(proven >= [^()]*\)")                               # how far the second run got with what it could not decide


def _unproven(proof, name):
    """Why a result does not stand: between curved parts the checker's kernel only looks for the closest place, and a second run with
    a referee (prove.py) has another verdict. One PASS in it that is not proven is enough, also when another check fails: a
    result is current as a whole. (`again`: only a run of this Workbench or a later one was measured again as a whole.)"""
    if not isinstance(proof, dict) or "error" in proof or not isinstance(proof.get("unproven"), list) or "again" not in proof:
        said = proof.get("error") if isinstance(proof, dict) else None
        return [f"what the checker's kernel said in {name} was not measured again{f' ({said})' if said else ''}: run the check again"]
    if proof.get("broken"):
        return [f"a solid that was measured is not valid as the importer hands it over: {proof['broken']}. Nothing that is measured on it "
                "means anything, be it a PASS or a FAIL: repair it in the CAD system, or export it in another form (the profile of a turned face "
                "that ends on its axis as a spline; a face on a ball or a ring closed by a seam), and run the check again"]
    # `why` can be the checker's words, with a bound: such a result is not current, so nothing of it is certified (Phase 18)
    plain = lambda why: bounds.unsaid(_SO_FAR.sub("", str(why)), "(withheld)")                                                              # noqa: E731
    return [f"the FAIL of {item} is none: {plain(why)}" for item, why in (proof.get("refuted") or [])[:6]] + [
        f"the PASS of {item} is not proven: {plain(why)}" for item, why in proof["unproven"][:6]]


def held(rec, name, snap):
    """Phase 17: what a run record says about the files of its run: ({"file", "recorded", "now"} of the project's lock
    file or None, [(code, message)] why the result `name` is not current). The digests in a result cannot show that
    another file stood at a path while the checker read it; only a run whose files were watched (watch.py) can."""
    h = rec.get("held") if isinstance(rec.get("held"), dict) else None
    if h is None:
        return None, [("run_not_watched", f"the run record of {name} does not say that the files stayed the same while "
                                          "the check ran (an earlier Workbench wrote it): run the check again")]
    if h.get("unchanged") is not True:
        return None, [("run_not_watched", f"it is not known whether the files of {name} stayed the same while the "
                                          f"check ran: {h.get('why') or 'its record does not say'}")]
    from .contents import RULES
    if h.get("unseen") is None and h.get("rules") != RULES:
        return None, [("geometry_unseen", f"it is not known whether the check behind {name} saw everything in its files: an "
                                          "earlier Workbench looked, by rules that passed over more: run the check again")]
    if h.get("unseen", "its record does not say whether it did") is not None:
        return None, [("geometry_unseen", f"the check behind {name} did not see everything in its files: "
                                          f"{h.get('unseen') or 'its record does not say whether it did'}")]
    lock = h.get("lock") if isinstance(h.get("lock"), dict) else {}
    f, was = _str(lock.get("file")), _str(lock.get("sha256"))
    if not f:
        return None, [("run_not_watched", f"the run record of {name} does not name the project's lock file: run the "
                                          "check again")]
    now = snap.file(f)
    doubts = [("not_proven", why) for why in _unproven(h.get("proof"), name)]
    from . import checker, contents
    if _str(h.get("checker")) is None or h["checker"] != checker.identity(snap):
        doubts.append(("checker_changed", f"the files of the checker in this Workbench are not the ones that computed {name} "
                                          "(or cannot be read): run the check again"))
    other = checker.altered(snap)
    if other:
        doubts.append(("installation_altered", f"this Workbench is not the one of its release ({contents.few(other)}): nothing "
                                               "in it is current; install the release again"))
    elif checker.moved(snap):
        doubts.append(("restart_needed", "files of this Workbench changed since it was started: restart it"))
    if (now.state == "missing") != (was is None) or now.sha256 != was:
        what = "was added" if was is None else "was removed" if now.state == "missing" else "changed"
        doubts.append(("lock_changed", f"the lock file {os.path.basename(f)} {what} since this result was written: run "
                                       "the check again"))
    return {"file": f, "recorded": was, "now": now.sha256}, doubts


def _toml(data):
    """The parsed project file, or {} (the checker reports what is wrong with it). Never raises."""
    import tomllib
    try:
        return tomllib.loads(data.decode("utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def declared_inputs_from(project, data):
    """role -> resolved STEP path of a MotionCheck project's [inputs], parsed from `data` (the project's bytes, read
    once by the caller); the same rules as jobs.project_inputs and the checker. Never raises."""
    ins = _toml(data).get("inputs")
    base = os.path.dirname(project)
    out = {}
    for role, p in ins.items() if isinstance(ins, dict) else ():
        if isinstance(p, str):
            q = os.path.expanduser(p)
            out[role] = q if os.path.isabs(q) else os.path.normpath(os.path.join(base, q))
    return out


_ORDER = {"PASS": 0, "INCONCLUSIVE": 1, "FAIL": 2}                 # motioncheck/project_types.py VERDICT_ORDER


def _worst(*verdicts):
    """motioncheck/project_types.py worst(): the verdict of several checks together (None: nothing was evaluated)."""
    vs = [v for v in verdicts if v is not None]
    return max(vs, key=_ORDER.__getitem__) if vs else None


def _objects(x):
    return [i for i in x if isinstance(i, dict)] if isinstance(x, list) else []


def _tolerance_verdict(entry):
    t = entry.get("tolerance")
    return t.get("verdict") if isinstance(t, dict) else None


def _all_pass(part, margin):
    """False when an item under a PASS failed or stayed open, when a margin measured under it is negative (by more than the checker's last printed digit), a value of it below its
    limit, or the checker's own answer to the question another one."""
    def low(x):
        m, v, need = (x.get(k) if isinstance(x.get(k), (int, float)) else None for k in ("margin_mm", "value_mm", "requirement_mm"))
        return m is not None and m < -1e-5 or None not in (v, need) and v < need - 1e-5
    items, own = _objects(part.get("items")), part.get("result")
    if any(i.get("status") in ("FAIL", "INCONCLUSIVE") or low(i) for i in items) or isinstance(margin, dict) and low(margin):
        return False
    if isinstance(own, dict) and own.get("verdict") in ("FAIL", "INCONCLUSIVE"):                 # (a verdict is only ever lowered after that)
        return False
    return not any(s["status"] == "FAIL" or s["side"] == "missing" and s["difference"] > 1e-5 for s in evidence.statements.of(part)) if isinstance(own, dict) else True


_LINE_OF = re.compile(r"\s*([^\s:()]+) \([a-z_]+(?:, state [^)]*)?\): ")


_PROCEDURE_LINE = re.compile(r"\s*procedure ([^\s:]+): ")


def not_whole(doc):
    """[(code, message)]: a check that stands twice in a result, or that the result's own summary names and does not hold (known issue of rc6: an imported file with either was called imported, and no
    more). Told from the file alone: whoever imports it need not have its project."""
    out = []

    def one(rows, sm, what):
        ids = [str(x.get("id")) for x in rows if isinstance(x, dict)] if isinstance(rows, list) else []
        for i in dict.fromkeys(i for i in ids if ids.count(i) > 1):
            out.append(("check_twice", f"{what}{i} stands in it {ids.count(i)} times"))
        lines = sm.get("lines") if isinstance(sm, dict) and isinstance(sm.get("lines"), list) else []
        return ids, [m[1] for x in lines if isinstance(x, str) and (m := _LINE_OF.match(x))]
    ids, named = one(doc.get("requirements"), doc.get("summary"), "the check ")
    steps, procs = set(), _objects(doc.get("procedures"))
    said = doc["summary"]["lines"] if isinstance(doc.get("summary"), dict) and isinstance(doc["summary"].get("lines"), list) else []
    mine = [str(p.get("id")) for p in procs]
    out += [("check_twice", f"the procedure {i} stands in it {mine.count(i)} times") for i in dict.fromkeys(mine) if mine.count(i) > 1]
    lines = [_PROCEDURE_LINE.match(x) for x in said if isinstance(x, str)]
    out += [("check_missing", f"its summary names the procedure {i}, and the procedure is not in it") for i in dict.fromkeys(m[1] for m in lines if m) if i not in mine]
    every = [f"{p.get('id')}/{o.get('id')}" for p in procs for o in _objects(p.get("operations"))] + ids          # (a step is found by its whole name, on every surface: one of another list hides it too)
    out += [("check_twice", f"the step {i} stands in it {every.count(i)} times") for i in dict.fromkeys(every) if every.count(i) > 1 and i not in ids and mine.count(i.split("/", 1)[0]) > 1]
    out += [("check_twice", f"{i} is a check and a step of it") for i in dict.fromkeys(ids) if every.count(i) > ids.count(i)]
    for p in doc.get("procedures") if isinstance(doc.get("procedures"), list) else []:
        if isinstance(p, dict):
            mine, theirs = one(p.get("operations"), p.get("summary"), f"the step {p.get('id')}/")
            steps |= {*mine, *theirs}
            out += [("check_missing", f"its summary names the step {p.get('id')}/{i}, and the step is not in it") for i in dict.fromkeys(theirs) if i not in mine]
    out += [("check_missing", f"its summary names the check {i}, and the check is not in it") for i in dict.fromkeys(named) if i not in ids and i not in steps]
    return out


def contradictions(doc, project, declared):
    """What a result written by the checker cannot say: [(code, message)], [] when it is consistent. `project`: the
    parsed project file the result checked; `declared`: its [inputs] (role -> path).

    - every input role the project declares is recorded exactly once, and no other;
    - every requirement, procedure and operation the project declares is answered exactly once, and no other;
    - every verdict is one of the checker's words, and each combined verdict is the one its parts give (the rules of
      motioncheck/project.py `_run_project` and procedure.py `_procedure_result`);
    - nothing under a PASS says otherwise: no item of it failed or stayed open, no measured margin is negative, no value beyond its limit (the
      checker lowers a verdict for other reasons, project.py `_gate`; it never raises one).
    The order of entries is free: every entry is identified by its id, never by its position."""
    bad = []

    def compare(code, what, got, want):
        got, want = [[x if isinstance(x, str) else repr(x) for x in xs] for xs in (got, want)]
        for x in dict.fromkeys(got):
            if got.count(x) > 1:
                bad.append((f"{code}_repeated", f"{what} {x} is recorded {got.count(x)} times"))
            if x not in want:
                bad.append((f"{code}_undeclared", f"{what} {x} is not in the project"))
        bad.extend((f"{code}_missing", f"{what} {x} of the project is not in it") for x in dict.fromkeys(want)
                   if x not in got)

    reqs, procs = _objects(doc.get("requirements")), _objects(doc.get("procedures"))
    ops = [(p, o) for p in procs for o in _objects(p.get("operations"))]
    compare("input_role", "input", [i.get("role") for i in _objects(doc.get("inputs"))], list(declared))
    compare("requirement", "requirement", [r.get("id") for r in reqs],
            [r.get("id") for r in _objects(project.get("requirement"))])
    compare("procedure", "procedure", [p.get("id") for p in procs],
            [p.get("id") for p in _objects(project.get("procedure"))])
    compare("operation", "operation", [f"{p.get('id')}/{o.get('id')}" for p, o in ops],
            [f"{p.get('id')}/{o.get('id')}" for p in _objects(project.get("procedure"))
             for o in _objects(p.get("operation"))])
    return bad or verdicts_disagree(doc)


def verdicts_disagree(doc, complete=True):
    """[(code, message)] of the verdicts of a result that are not what its own checks give; this needs no project, so it is asked of every result, also of one that nobody here made
    (browser review of rc3, B11: a FAIL that was changed to PASS by hand read "PASS as recorded"). `complete`: a verdict that is not there counts, too; an older version did not write
    every one of them."""
    bad = []
    reqs, procs = _objects(doc.get("requirements")), _objects(doc.get("procedures"))
    ops = [(p, o) for p in procs for o in _objects(p.get("operations"))]

    # ---- verdicts, from the single checks up
    def word(v):
        return isinstance(v, str) and v in _ORDER

    def check(name, x, entry):
        t = _tolerance_verdict(entry)
        if not word(x.get("verdict")) or not word(x.get("overall")) or not (t is None or word(t)):
            bad.append(("verdict_missing", f"{name} has no readable verdict"))
        elif x["overall"] != _worst(x["verdict"], t) or \
                (entry.get("verdict"), entry.get("overall")) != (x["verdict"], x["overall"]):
            bad.append(("verdict_inconsistent", f"{name} is {x['overall']}, which is not what its own parts give"))
        elif (x["verdict"] == "PASS" and not _all_pass(entry, entry.get("margin"))) or \
                (t == "PASS" and not _all_pass(entry["tolerance"], entry["tolerance"].get("worst_evaluated"))):
            bad.append(("verdict_inconsistent", f"{name} is PASS, but a check under it is not"))
    for r in reqs:
        check(f"requirement {r.get('id')}", r, r)
    for p, o in ops:
        check(f"operation {p.get('id')}/{o.get('id')}", o, o.get("requirement")
              if isinstance(o.get("requirement"), dict) else {})
    bad.extend(("verdict_missing", f"procedure {p.get('id')} has no readable verdict") for p in procs
               if not word(p.get("verdict")))
    if bad:
        return bad if complete else [x for x in bad if x[0] != "verdict_missing"]
    for p in procs:
        # a procedure also answers for operations of other procedures it depends on: a FAIL may be one of those
        needed = [o["overall"] for q, o in ops if q is p and o.get("effective_required") is True]
        if ("FAIL" in needed and p["verdict"] != "FAIL") or \
                (p["verdict"] == "PASS" and any(x != "PASS" for x in needed)) or \
                (p["verdict"] == "FAIL" and not any(o["overall"] == "FAIL" for _, o in ops)):
            bad.append(("verdict_inconsistent", f"procedure {p.get('id')} is {p['verdict']}, which is not what its "
                                                "operations give"))
    want = {"nominal": _worst(*[r["verdict"] for r in reqs]), "tolerance": _worst(*map(_tolerance_verdict, reqs)),
            "procedures": _worst(*[p["verdict"] for p in procs])}
    want["overall"] = _worst(*want.values())
    v = doc.get("verdict") if isinstance(doc.get("verdict"), dict) else {}
    bad.extend(("verdict_inconsistent", f"its {k} verdict is {v.get(k)}, but its checks give {x}")
               for k, x in want.items() if v.get(k) != x)
    return bad


def _changed_definitions(cmpd):
    """Items of the checker's comparison whose definitions changed between the two runs: `definition_changed` or
    `semantic_changed` true, `like_for_like` false, or a fix status naming a changed requirement (audit A01)."""
    out = []
    if not isinstance(cmpd, dict):
        return ["unreadable comparison"]

    def flag(x, path):
        t = next((x[k] for k in ("transition", "fix") if isinstance(x.get(k), dict)), {})
        st = str(t.get("status") or "")
        return (x.get("definition_changed") is True or x.get("semantic_changed") is True
                or x.get("like_for_like") is False or ("changed" in st and "requirement" in st))

    def walk(x, path=""):
        if isinstance(x, dict):
            if ("definition_changed" in x or "transition" in x or "fix" in x) and flag(x, path):
                out.append(str(x.get("id") or x.get("key") or path))
            for k, v in x.items():
                if isinstance(v, (dict, list)):
                    walk(v, f"{path}.{k}" if path else str(k))
        elif isinstance(x, list):
            for i, v in enumerate(x):
                walk(v, f"{path}[{i}]")
    walk({k: cmpd.get(k) for k in ("requirements", "procedures")})
    return sorted(set(out))


def _comparison_contradictions(c, doc, baseline, rec, snap):
    """What the comparison embedded in a result cannot say: [message]. The checker is asked again: its own compare()
    (JSON in, JSON out, no geometry), in the version that wrote the block (a current result was computed by the checker
    this server runs). With the baseline (`baseline`: its document while its bytes are the ones the run record names)
    the answer must be the recorded block. Without it nothing can be credited, and what the block says about this very
    result must be what the result says itself."""
    if not isinstance(c, dict):
        return ["its comparison cannot be read"]
    if c.get("error"):                                          # recorded by the checker instead of a comparison
        return []
    from motioncheck.compare import compare
    own = _as_listed(doc, c)

    def ask(before, before_file=None):
        return json.loads(json.dumps(compare(before, own, before_file=before_file)))
    if baseline is not None:
        named, used = _str(rec["basis"][0].get("file")), _str(_get(c, "before", "file"))
        if used is None or snap.resolve(used) != snap.resolve(named):
            return [f"its comparison names another baseline ({_label(used)}) than its run record ({_label(named)})"]
        return [] if ask(baseline, used) == c else \
            [f"its comparison is not the one of this result with its baseline {_label(named)}"]

    def mine(x, kind):
        return [r for r in _objects(x.get(kind)) if r.get("presence") != "removed"]
    want = ask(own)
    same = c.get("after") == want["after"] and _get(c, "verdict", "overall", "after") == _get(doc, "verdict", "overall")
    for kind in ("requirements", "procedures"):
        rows, known = mine(c, kind), {r["id"]: r for r in mine(want, kind)}
        same = same and sorted(str(r.get("id")) for r in rows) == sorted(known) and all(
            _get(r, *k) == _get(known[r["id"]], *k)
            for r in rows for k in (("after",), ("nominal", "after"), ("overall", "after")) if k[0] in r)
    return [] if same else ["its comparison states other verdicts for this result than the result itself"]


def _as_listed(doc, c):
    """The result without its comparison, its entries in the order the comparison lists them: compare() keeps the order
    of its input, and the order of entries means nothing. For a result as the checker wrote it, nothing moves."""
    def listed(xs, key):
        return [x.get(key) for x in _objects(xs)]

    def order(xs, known, name):
        rank = {k: i for i, k in enumerate(known)}
        return sorted(_objects(xs), key=lambda x: rank.get(name(x), len(rank)))
    checks = listed(c.get("requirements"), "id")                            # requirements, and operations as PROC/OP
    out = dict(doc, comparison=None)
    for k, key, known in (("requirements", "id", checks), ("procedures", "id", listed(c.get("procedures"), "id")),
                          ("inputs", "role", listed(_get(c, "after", "inputs"), "role")),
                          ("parts", "alias", listed(c.get("parts"), "alias"))):
        if isinstance(doc.get(k), list):
            out[k] = order(doc[k], known, lambda x, key=key: x.get(key))
    if isinstance(doc.get("procedures"), list):
        out["procedures"] = [dict(p, operations=order(p.get("operations"), checks,
                                                      lambda o, p=p: f"{p.get('id')}/{o.get('id')}"))
                             for p in out["procedures"]]
    return out


def _get(x, *keys):
    for k in keys:
        x = x.get(k) if isinstance(x, dict) else None
    return x


def _parent(f, snap):
    """What a compared result is now, from its bytes read once and its run record: (origin, SHA-256, document, the sentence of its origin for a saved page). Its own
    project and inputs do not matter here and are not read."""
    data, err = read_snapshot(f, snap)
    doc = None if err else parse(data)[0]
    if doc is None:
        return "unreadable", None if err else snap.digest(f), None, None
    from . import provenance
    pv = provenance.check_bytes(f, data, snap)
    return pv["status"], snap.digest(f), doc, None if pv["status"] == "run" else _then(pv.get("code"), pv["status"])


def _credit_from_basis(pv, rec, req, snap):
    """(credit of the comparison embedded in a revision run, its baseline): from its basis as it is in this snapshot.
    The baseline is the document while its bytes are the ones the run record names, else None."""
    c, baseline = {"credit": "none", "parents": [], "why": None}, None
    if pv["status"] != "run":
        c["credit"], c["why"] = "as_recorded", "this result is not an owned run: its comparison is shown as recorded"
        c["then"] = "this result was not an owned run of this Workbench" if pv.get("code") != "copied_run" else _then("copied_run", "imported").replace("it was", "this result was", 1)
        return c, None
    basis = rec.get("basis")
    if not isinstance(basis, list) or not basis:
        c["credit"], c["why"] = "as_recorded", "the run record names no baseline: the comparison is shown as recorded"
        c["then"] = "the run record of this result named no baseline"
        return c, None
    ok = True
    for b in basis:
        if not isinstance(b, dict):
            ok = False
            continue
        f = _str(b.get("file"))
        par = {"role": b.get("role"), "file": f, "sha256": b.get("sha256"), "origin_at_run": b.get("provenance"),
               "origin_now": None, "unchanged": False, "same_project": False}
        if f:
            origin, sha, parent, par["then"] = _parent(f, snap)
            par["origin_now"] = origin
            par["unchanged"] = sha is not None and sha == b.get("sha256")
            if par["unchanged"] and parent is not None and len(basis) == 1:
                baseline = parent
            pproj = _str(_get(parent, "project", "file")) if _get(parent, "kind") == "motioncheck.project_result" \
                else None
            # contract (audit A01): the baseline is a run of the same project file (an adopted revision); a project
            # in another folder is another project, whatever its text
            par["same_project"] = bool(req) and bool(pproj) and snap.resolve(pproj) == req
        c["parents"].append(par)
        # credit: the baseline was an owned run when this run started, is an owned run now, and is the exact bytes
        # compared. Whether the definitions match is the checker's own per-row decision (requirement_changed rows
        # are never verified fixes); `same_project` is reported for display only.
        if not (b.get("provenance") == "run" and par["origin_now"] == "run" and par["unchanged"]
                and par["same_project"]):
            ok = False
    if ok:
        c["credit"] = "verified"
    else:
        c["credit"], c["why"] = "as_recorded", ("a compared result is not an owned run of the same project as it is "
                                                "now (imported, altered, changed or another project): the comparison is "
                                                "shown as recorded")
        c["then"] = "a compared result was not an owned, unchanged run of this project"
    return c, baseline


def _comparison_claim(out, rec, pv, project, why, statuses, runtime, depth, snap):
    """A standalone comparison is never a current verification; it may earn credit only when both compared results
    are owned, unchanged runs and the `after` result is current for the requested project."""
    why("stale", "comparison_not_verification", "a comparison is not a verification of the current design")
    c = {"credit": "none", "parents": [], "why": None}
    basis = rec.get("basis") if pv["status"] == "run" else None
    ok = isinstance(basis, list) and len(basis) == 2
    for b in basis or []:
        if not isinstance(b, dict):
            ok = False
            continue
        f = _str(b.get("file"))
        origin, sha, current = None, None, False
        if f and depth < 2 and b.get("role") == "after":
            sub = claim(f, project=project, runtime=runtime, snapshot=snap, _depth=depth + 1)
            origin, sha, current = sub.get("origin"), sub.get("sha256"), bool(sub.get("current"))
        elif f and depth < 2:
            origin, sha, *_ = _parent(f, snap)
        par = {"role": b.get("role"), "file": f, "sha256": b.get("sha256"), "origin_now": origin,
               "unchanged": sha is not None and sha == b.get("sha256"), "current": current}
        c["parents"].append(par)
        if not (b.get("provenance") == "run" and par["origin_now"] == "run" and par["unchanged"]):
            ok = False
        if b.get("role") == "after" and not current:
            ok = False
    c["credit"] = "verified" if ok else "as_recorded"
    if not ok:
        c["why"] = "a compared result is not an owned, unchanged run, or the revised result is not current"
    out["comparison"] = c
    return _finish(out, statuses)


def _finish(out, statuses):
    for s in ORDER:
        if s in statuses:
            out["status"] = s
            break
    else:
        out["status"] = "current"
    out["current"] = out["status"] == "current" and out["origin"] == "run"
    cmpc = (out.get("comparison") or {}).get("credit")
    # `comparison_owned`: the result is current, and its comparison is the one of two unchanged runs of this project. It says nothing of a repair. `credit` is what the
    # Workbench grants: nothing, while VERIFIED_FIX_PREVIEW is off, in no field that anybody reads (Phase 18).
    out["trial"] = is_trial(out)
    out["comparison_owned"] = bool(out["current"] and cmpc == "verified")
    out["credit"] = out["comparison_owned"] and VERIFIED_FIX_PREVIEW
    if out.get("comparison") and cmpc == "verified" and not out["credit"]:
        out["comparison"]["credit"] = "as_recorded"
        out["comparison"]["why"] = out["comparison"].get("why") or (
            "this version verifies no repair: the comparison shows what was recorded before and after" if out["comparison_owned"] else
            "the result itself is not current")
    return out


def summary(c):
    """One line for logs and reports."""
    return (f"{c.get('status')} (origin {c.get('origin')}, current {c.get('current')}, credit {c.get('credit')}, "
            f"sha256 {str(c.get('sha256'))[:12]}…)")
