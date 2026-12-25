"""Checker jobs: run bin/motioncheck in a subprocess and classify what it wrote (phase11/SPEC.md 0.2, 3.7). Lead-owned.

The Workbench never computes a verdict. A job's verdict is read from the result file the checker wrote, and only
after these checks:
- the file exists and was written by this job: its mtime is not before the job started;
- it parses as JSON and its `kind` is the kind the command writes;
- the exit code agrees with the verdict the file states, under that command's own exit-code rule.

Any other outcome is ERROR, whatever the exit code. An unhandled exception in the checker exits 1, the FAIL code, with
no result written (phase10/HANDOFF.md, next step 2), so exit 1 without a fresh result is a crash, never a FAIL.

Exit-code rules per result kind, from the checker's own code:

| kind | verdict read from | rule |
|---|---|---|
| motioncheck.project_result | `verdict.overall` | 0 PASS, 1 FAIL, 3 INCONCLUSIVE (motioncheck/project.py EXIT) |
| motioncheck.comparison | `summary.new_failures` | 1 iff new failures > 0, else 0 (motioncheck compare --help); the job's verdict is the after-revision overall verdict stated in the file |
| motioncheck.replay | the file's own `exit` | 0 all agree, 1 a disagreement, 3 not replayable; must equal the process exit |
| report (HTML) | none | exit 0 and a fresh, non-empty HTML file |

Exit 2 (usage), a signal (exit None or negative) or any other code is always ERROR.

Phase 17: every file a job reads is watched from before the run until after its last digest (watch.py). A file that was
replaced, redirected or written to in between, even if it was put back, ends the job as ERROR; a run whose files could
not be watched keeps its verdict, but its record says so and its result is never current (ownership.py). The same holds
when a STEP file holds something that the checker does not see and does not mention (`unseen`).
"""
from __future__ import annotations

import hashlib
import itertools
import json
import os
import shlex
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import bounds, checker, evidence
from .contents import RULES
from .watch import EVERY_S, UNTOLD, Watch, unseen

#: said beside the files of a run, and at the top of its log (Phase 18)
RAW_NOTE = ("The result file is the checker's own record. What it calls proved or certified is rounded to nearest there and can be a little above what was proven "
            "(about 0.0001 mm; WORKBENCH.md, step 8): source data, not certificates. In this log such a number is rounded down. The Workbench's findings and reports "
            "certify, while the result is current.")

REPO = Path(__file__).resolve().parents[2]
MOTIONCHECK = REPO / "bin" / "motioncheck"
MCDFMA = REPO / "bin" / "mcdfma"
DFMA_EXIT = {"PASS": 0, "FAIL": 1, "INCONCLUSIVE": 3}
RUNS_ROOT = Path(os.environ.get("MOTIONCHECK_APP_HOME", Path.home() / ".motioncheck-app")) / "runs"

# Phase 14 (rc6 W5): every child (checker, DFMA) runs on the interpreter this server itself runs on and validated at
# start (it imports motioncheck and OCP in-process). Exported explicitly to every child, so no wrapper ever falls back to
# a HOME-relative interpreter; shown in every job's details.
CHILD_PYTHON = sys.executable


def runtime_identity():
    return {"python": CHILD_PYTHON, "python_version": sys.version.split()[0]}


PROJECT_EXIT = {"PASS": 0, "FAIL": 1, "INCONCLUSIVE": 3}
VERDICTS = ("PASS", "FAIL", "INCONCLUSIVE")
# mtime resolution and clock skew between the start stamp and the filesystem: a file written within this many seconds
# before the recorded start is still taken as this job's (the start is stamped before the process is spawned).
MTIME_SLACK_S = 0.0


def _err(reason):
    return {"verdict": "ERROR", "reason": reason, "outcome": f"ERROR: {reason}"}


def classify(exit_code, result_path, started_at, expected_kind, data=None):
    """Classify a finished checker run (SPEC 0.2). Returns {"verdict", "reason", "outcome"}.

    exit_code: the process exit code, or None when it was killed or never ran.
    result_path: the file the command was asked to write (JSON, or HTML for kind "report"), or None.
    started_at: epoch seconds stamped before the process was spawned.
    expected_kind: "motioncheck.project_result" | "motioncheck.comparison" | "motioncheck.replay" | "report".
    """
    if exit_code is None:
        return _err("the process did not exit normally (killed or not started)")
    if not isinstance(exit_code, int) or isinstance(exit_code, bool):
        return _err(f"exit code {exit_code!r} is not an integer")
    if exit_code < 0:
        return _err(f"the process was killed by signal {-exit_code}")
    if exit_code == 2:
        return _err("exit 2: the command line was misused or the project was refused (usage / setup error)")
    if exit_code == 4:
        return _err("exit 4: internal error in the engine (a crash; no verdict)")
    if exit_code not in (0, 1, 3):
        return _err(f"exit {exit_code} is not a checker exit code (0, 1, 3)")
    if not result_path:
        return _err(f"exit {exit_code}, and no result file was requested")
    p = Path(result_path)
    try:
        st = p.stat()
    except OSError:
        crash = " (exit 1 without a result is a crash, not a FAIL)" if exit_code == 1 else ""
        return _err(f"exit {exit_code}, and no result file was written{crash}")
    if st.st_mtime + MTIME_SLACK_S < float(started_at):
        return _err("the result file predates this run (stale file); this run did not write it")
    if st.st_size == 0:
        return _err("the result file is empty")

    if expected_kind == "report":
        if exit_code != 0:
            return _err(f"report exited {exit_code}")
        return {"verdict": None, "reason": "report written", "outcome": "report written"}

    try:
        if data is None:
            with open(p, "rb") as fh:
                data = fh.read()
        doc = json.loads(data.decode("utf-8"))      # Phase 15 (review rc1 W1): the snapshot the run record will bind
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        return _err(f"the result file does not parse as JSON ({type(e).__name__})")
    if not isinstance(doc, dict):
        return _err("the result file is not a JSON object")
    kind = doc.get("kind") if expected_kind not in ("mcdfma.result", "mcdfma.advisory") else expected_kind
    if kind != expected_kind:
        return _err(f"the result file's kind is {kind!r}, expected {expected_kind!r}")

    if expected_kind == "motioncheck.project_result":
        v = (doc.get("verdict") or {}).get("overall") if isinstance(doc.get("verdict"), dict) else None
        if v not in VERDICTS:
            return _err(f"the result states no readable overall verdict ({v!r})")
        if PROJECT_EXIT[v] != exit_code:
            return _err(f"exit {exit_code} disagrees with the stated verdict {v} (expects exit {PROJECT_EXIT[v]})")
        return {"verdict": v, "reason": f"verdict.overall {v}, exit {exit_code}", "outcome": v}

    if expected_kind == "motioncheck.comparison":
        s = doc.get("summary") if isinstance(doc.get("summary"), dict) else {}
        n = s.get("new_failures")
        if not isinstance(n, int) or isinstance(n, bool) or n < 0:
            return _err(f"the comparison states no readable new-failure count ({n!r})")
        want = 1 if n > 0 else 0
        if exit_code != want:
            return _err(f"exit {exit_code} disagrees with {n} new failure(s) (expects exit {want})")
        ov = ((doc.get("verdict") or {}).get("overall") or {}) if isinstance(doc.get("verdict"), dict) else {}
        after = ov.get("after") if isinstance(ov, dict) else None
        verdict = after if after in VERDICTS else None
        head = comparison_outcome(s, ov)
        if verdict is None:
            return {"verdict": "ERROR", "reason": f"the comparison states no readable after verdict ({after!r})",
                    "outcome": head}
        return {"verdict": verdict, "reason": f"{n} new failure(s), exit {exit_code}; after-revision overall {verdict}",
                "outcome": head}

    if expected_kind == "motioncheck.replay":
        e = doc.get("exit")
        if e != exit_code:
            return _err(f"exit {exit_code} disagrees with the replay report's own exit {e!r}")
        s = doc.get("summary") if isinstance(doc.get("summary"), dict) else {}
        text = (f"replay: {s.get('agree')} of {s.get('witnesses')} witnesses agree, {s.get('disagree')} disagree, "
                f"{s.get('not_replayable')} not replayable")
        verdict = {0: "PASS", 1: "FAIL", 3: "INCONCLUSIVE"}[exit_code]
        return {"verdict": verdict, "reason": text, "outcome": text}

    if expected_kind == "mcdfma.advisory":
        if exit_code != 0 or doc.get("tool") != "mcdfma":
            return _err(f"the FDM screen exited {exit_code} or wrote no mcdfma result")
        return {"verdict": None, "reason": "advisories written (advisory axis: never a verdict)",
                "outcome": "advisories written"}
    if expected_kind == "mcdfma.result":
        if doc.get("tool") != "mcdfma" or not str(doc.get("schema", "")).startswith("mcdfma.result/"):
            return _err(f"the result file is not an mcdfma result (tool {doc.get('tool')!r}, schema "
                        f"{doc.get('schema')!r})")
        v = doc.get("verdict")
        if v not in VERDICTS:
            return _err(f"the mcdfma result states no readable verdict ({v!r})")
        if DFMA_EXIT[v] != exit_code:
            return _err(f"exit {exit_code} disagrees with the stated verdict {v} (expects exit {DFMA_EXIT[v]})")
        # P12-E4 quarantine: an uncertified DFMA engine issues no job verdict (no PASS, no FAIL); its word is kept as
        # engine_verdict. Only a crash, a missing or malformed result, or an exit/verdict mismatch is a verdict: ERROR.
        return {"verdict": None, "engine_verdict": v,
                "reason": f"uncertified DFMA diagnostic (engine says {v}, exit {exit_code})",
                "outcome": f"DFMA diagnostic written: UNCERTIFIED (engine says {v}); not an engineering verdict"}

    return _err(f"unknown expected kind {expected_kind!r}")


def comparison_outcome(summary, overall=None):
    """A comparison job's outcome line: what was recorded before and after, counted (Phase 16 rc2; independent review of rc2, W1). A count of an earlier version is not repeated
    as one of repairs, and which checks are not the same on both sides the comparison itself says."""
    summary = evidence.transitions.renamed(summary)                                   # (a file of an earlier version has another name for one of the counts)

    def cnt(k):
        v = summary.get(k)
        return v if isinstance(v, int) and not isinstance(v, bool) else "?"
    line = (f"{cnt('new_failures')} new failure(s), {cnt('fail_before_pass_after_count')} FAIL before and PASS after (recorded side by side, "
            f"nothing verified), {cnt('reduced_margins')} reduced margin(s)")
    if isinstance(overall, dict) and overall.get("before") and overall.get("after"):
        line += f"; overall {overall['before']} -> {overall['after']}"
    return line


# ------------------------------------------------------------------------------------------------- the job runner
_ids = itertools.count(1)
_run_seq = itertools.count(1)


def _unique_stamp():
    """UTC stamp with microseconds and a random suffix: two submissions in the same second never share a name."""
    import secrets as _secrets
    t = time.time()
    return time.strftime("%Y%m%dT%H%M%S", time.gmtime(t)) + f"{int((t % 1) * 1e6):06d}Z-{_secrets.token_hex(3)}"


class JobError(ValueError):
    """A job request that cannot be run as written (maps to HTTP 400)."""


class Job:
    def __init__(self, request, argv, cwd, outputs, expected_kind, run_dir):
        import secrets as _secrets
        self.id = f"j{next(_ids):04d}-{int(time.time())}-{_secrets.token_hex(2)}"
        self.request = request
        self.argv = argv
        self.cwd = str(cwd)
        self.outputs = outputs
        self.expected_kind = expected_kind
        self.run_dir = str(run_dir)
        self.state = "queued"
        self.started_at = None
        self.finished_at = None
        self.exit_code = None
        self.verdict = None
        self.error_reason = None
        self.outcome = None
        self.proc = None
        self.cancel_requested = False
        self.committed = False       # Phase 16 rc2 (review W4): past the commit point, a cancel is too late
        self.inputs_sha = {}         # path -> sha256 of every file the run reads, stamped at submission
        self.changed_during_run = []
        self.engine_verdict = None   # a quarantined engine's own word (DFMA), never a verdict
        self.basis = []              # results the output rests on (baseline; compared pair) with provenance (P13-E6)
        self.lock_file = None        # Phase 17: {"file", "sha256" (None: absent)} of the project's lock file
        self.watch = Watch()         # Phase 17: what the kernel says about all these files while the run lasts
        self.checker = None          # Phase 17: checker.identity() of the files that compute the result
        self.doubt = None            # Phase 17: why it is not known that they stayed the same (then never current)
        self.unseen = None           # Phase 17: what is in its STEP files and in no result (then never current)
        self.proof = None            # ... and what a second run said, with every answer of the kernel proven (prove.py)
        self.runtime = runtime_identity()

    def _as_shown(self, text):
        """What the checker printed, as the page shows it: the history of a run, which certifies nothing. The checker prints its bounds
        rounded to nearest and before the second run, and a log does not learn that a file has changed since: a number that it calls
        proven is left out, and the findings show it while the result is current (Phase 18). No fix is credited either."""
        own = ("basis: ", "required: ")                             # the words of the project file: the user's, repeated as they are
        return "".join(line if line.lstrip().startswith(own) else evidence.as_recorded_fixes(bounds.unsaid(line))
                       for line in text.splitlines(True))

    def to_dict(self):
        log = self.outputs.get("log")
        tail = ""
        if log and os.path.exists(log):
            try:
                with open(log, "rb") as fh:
                    fh.seek(0, 2)
                    size = fh.tell()
                    fh.seek(max(0, size - 6000))
                    tail = fh.read().decode("utf-8", "replace")
                if size > 6000:                                 # whole lines: a number without what it is says nothing
                    tail = tail.partition("\n")[2]
            except OSError:
                tail = ""
        tail = self._as_shown(tail)
        progress = ""
        for ln in reversed(tail.splitlines()):
            if ln.strip() and not ln.startswith(("$ ", f"# {RAW_NOTE[:40]}")):
                progress = ln.strip()[:240]
                break
        now = time.time()
        elapsed = None
        if self.started_at:
            elapsed = round((self.finished_at or now) - self.started_at, 1)
        return {"id": self.id, "kind": self.request["kind"], "argv": self.argv, "cwd": self.cwd,
                "command": " ".join(shlex.quote(a) for a in self.argv),
                "started_at": self.started_at, "finished_at": self.finished_at, "state": self.state,
                "exit_code": self.exit_code, "verdict": self.verdict, "error_reason": self.error_reason,
                "outcome": self.outcome, "outputs": dict(self.outputs), "outputs_note": RAW_NOTE, "log_tail": tail, "request": self.request,
                "run_dir": self.run_dir, "progress": progress, "elapsed_s": elapsed,
                "inputs_sha": dict(self.inputs_sha), "changed_during_run": list(self.changed_during_run),
                "engine_verdict": self.engine_verdict,
                "basis": [dict(b) for b in self.basis],
                "runtime": dict(self.runtime),
                "cancellable": self.state == "queued" or (self.state == "running" and not self.committed),
                "cancel_requested": bool(self.cancel_requested),
                "uncertified": self.request.get("kind", "").startswith("dfma_")}


def _existing_file(path, what, exts):
    if not isinstance(path, str) or not path:
        raise JobError(f"{what}: a file path is required")
    p = Path(path).expanduser()
    if not p.is_file():
        raise JobError(f"{what}: no such file: {p}")
    if p.suffix.lower() not in exts:
        raise JobError(f"{what}: expected {'/'.join(exts)}, got {p.name}")
    return str(p.resolve())


def _out_path(req, run_dir, default_name, exts):
    out = req.get("out")
    if out:
        p = Path(out).expanduser()
        if p.suffix.lower() not in exts:
            raise JobError(f"out: expected {'/'.join(exts)}")
        if p.exists():
            raise JobError(f"out: {p} exists; the Workbench never overwrites a file")
        p.parent.mkdir(parents=True, exist_ok=True)
        return str(p.resolve())
    return str(Path(run_dir) / default_name)


def project_inputs(project, overrides=None):
    """Files a project run reads: the TOML and every [inputs] STEP (with --input overrides), resolved as the checker
    resolves them. Never raises: an unreadable project lists only itself."""
    import tomllib
    out = [project]
    try:
        with open(project, "rb") as fh:
            d = tomllib.loads(fh.read().decode())
    except Exception:  # noqa: BLE001 - the checker reports the problem itself
        return out
    base = os.path.dirname(project)
    ins = d.get("inputs") if isinstance(d.get("inputs"), dict) else {}
    if isinstance(d.get("cad"), dict) and isinstance(d["cad"].get("inputs"), list):      # an mcdfma project
        ins = {f"cad{i}": x for i, x in enumerate(d["cad"]["inputs"])}
    for role, p in ins.items():
        if overrides and role in overrides:
            out.append(str(Path(overrides[role]).expanduser().resolve()))
        elif isinstance(p, str):
            q = os.path.expanduser(p)
            out.append(q if os.path.isabs(q) else os.path.normpath(os.path.join(base, q)))
    return out


def sha256_file(path):
    h = hashlib.sha256()
    try:
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
    except OSError:
        return None
    return h.hexdigest()


def build_command(req, run_dir):
    """argv, cwd, outputs and the expected result kind for a JobRequest (SPEC 3.7). Raises JobError."""
    if not isinstance(req, dict):
        raise JobError("the job request must be a JSON object")
    kind = req.get("kind")
    mc = str(MOTIONCHECK)
    if kind == "project_check":
        project = _existing_file(req.get("project"), "project", (".toml",))
        if not req.get("out"):
            # Phase 14 (rc6 W5): one default destination for every Run of a project: its own results/ folder, with a
            # unique name, so the project's listing, claim and report bind it. A read-only project (a shipped example)
            # is refused here: open it as a working copy first.
            from .workspace import read_only_reason
            if read_only_reason(project):
                raise JobError(read_only_reason(project))
            req = dict(req, out=str(Path(project).parent / "results" / f"{_unique_stamp()}-motioncheck.json"))
        out = _out_path(req, run_dir, "result.json", (".json",))
        argv = [mc, "project", "check", project, "--out", out]
        for role, f in sorted((req.get("inputs") or {}).items()):
            if not isinstance(role, str) or not role or "=" in role:
                raise JobError(f"inputs: bad role {role!r}")
            argv += ["--input", f"{role}={_existing_file(f, f'input {role}', ('.step', '.stp'))}"]
        if req.get("baseline"):
            argv += ["--baseline", _existing_file(req["baseline"], "baseline", (".json",))]
        if req.get("no_tolerance"):
            argv.append("--no-tolerance")
        return argv, str(Path(project).parent), {"result": out}, "motioncheck.project_result"
    if kind == "compare":
        before = _existing_file(req.get("before"), "before", (".json",))
        after = _existing_file(req.get("after"), "after", (".json",))
        out = _out_path(req, run_dir, "comparison.json", (".json",))
        argv = [mc, "compare", before, after, "--out", out]
        return argv, str(Path(after).parent), {"result": out}, "motioncheck.comparison"
    if kind == "report":
        # Phase 14 (rc6 W3): the checker's raw HTML page prints fix rows without the Workbench's ownership claim, and
        # a downloaded page loses every warning around it. The Workbench writes only claim-stamped reports.
        raise JobError("raw checker report pages are not produced by the Workbench: use Export report "
                       "(POST /api/report/bundle with the result), which states the result's ownership claim")
    if kind == "replay":
        result = _existing_file(req.get("result"), "result", (".json",))
        out = _out_path(req, run_dir, "replay.json", (".json",))
        argv = [mc, "replay", result, "--out", out]
        return argv, str(Path(result).parent), {"result": out}, "motioncheck.replay"
    if kind == "dfma_fdm":
        # FDM manufacturability screening: advisory axis only (mcdfma exits 0 with ADVISORY_ONLY); never a verdict
        project = _existing_file(req.get("project"), "project", (".toml",))
        out = _out_path(req, run_dir, "fdm_result.json", (".json",))
        argv = [str(MCDFMA), "fdm", project, "--out", out]
        return argv, str(Path(project).parent), {"result": out}, "mcdfma.advisory"
    if kind == "dfma_select":
        from .dfma import blocked
        why = blocked("select")
        if why:
            raise JobError(f"hardware comparison (mcdfma select) is quarantined: {why}")
    if kind in ("dfma_check", "dfma_select"):
        project = _existing_file(req.get("project"), "project", (".toml",))
        out = _out_path(req, run_dir, "dfma_result.json", (".json",))
        if req.get("cad_inputs") and kind == "dfma_check":
            # mcdfma has no --input option: run on a copy whose [cad] inputs name the revised STEP files (kept with
            # the run as evidence; the sidecar itself is unchanged). phase12/SPEC.md 2, documented conversion.
            from .dfma import revision_copy
            ins = [_existing_file(f, "cad input", (".step", ".stp")) for f in req["cad_inputs"]]
            project = revision_copy(project, dict(enumerate(ins)), str(run_dir))
        argv = [str(MCDFMA), "check" if kind == "dfma_check" else "select", project, "--out", out]
        return argv, str(Path(project).parent), {"result": out}, "mcdfma.result"
    raise JobError(f"unknown job kind {kind!r} (project_check, compare, report, replay, dfma_check, dfma_select)")


class JobRunner:
    """Runs jobs one at a time in a worker thread (the checker is CPU-bound; parallel runs only slow each other)."""

    def __init__(self, runs_root=None, max_jobs=200, channel=None):
        self.runs_root = Path(runs_root or RUNS_ROOT)
        self.channel = channel        # Phase 16 (W3): the result channel state (probed before each piped job)
        self.jobs = {}
        self.order = []
        self.lock = threading.Lock()
        self.queue = []
        self.cv = threading.Condition(self.lock)
        self.reserved = {}            # Phase 15: destination path -> id of the queued/running job that will write it
        self.max_jobs = max_jobs
        t = threading.Thread(target=self._worker, name="mc-jobs", daemon=True)
        t.start()

    def submit(self, req):
        run_dir = self.runs_root / f"{_unique_stamp()}-{next(_run_seq):04d}"
        run_dir.mkdir(parents=True, exist_ok=False)
        try:
            argv, cwd, outputs, expected = build_command(req, run_dir)
        except JobError:
            try:
                run_dir.rmdir()
            except OSError:
                pass
            raise
        outputs["log"] = str(run_dir / "log.txt")
        job = Job(dict(req), argv, cwd, outputs, expected, run_dir)
        # Phase 15 (shared output folders, concurrent submissions): the existence test in _out_path cannot see a
        # destination another queued or running job is about to write. Reserve it for this job until the job ends;
        # a second job aimed at the same file is refused instead of both writing it.
        dests = [os.path.realpath(v) for k, v in outputs.items() if k in ("result", "html") and v
                 and not os.path.realpath(v).startswith(os.path.realpath(run_dir) + os.sep)]
        with self.cv:
            taken = [d for d in dests if d in self.reserved]
            if not taken:
                for d in dests:
                    self.reserved[d] = job.id
        if taken:
            try:
                run_dir.rmdir()
            except OSError:
                pass
            raise JobError(f"out: {taken[0]} is the destination of job {self.reserved.get(taken[0])}, which has "
                           "not finished; the Workbench never lets two jobs write one file (choose another file)")
        job.reserved = dests
        try:
            if req.get("kind") in ("project_check", "dfma_check", "dfma_select", "dfma_fdm"):
                files = project_inputs(argv[3] if req.get("kind") == "project_check" else argv[2], req.get("inputs"))
                job.inputs_sha = {f: sha256_file(f) for f in files}
        except BaseException:
            self._release(job)
            raise
        if req.get("kind") in ("project_check", "compare"):
            job.basis = _basis(req.get("kind"), argv)
        with open(run_dir / "job.json", "w") as fh:
            json.dump({"argv": argv, "cwd": cwd, "request": req}, fh, indent=1)
        with self.cv:
            self.jobs[job.id] = job
            self.order.append(job.id)
            self.queue.append(job)
            if len(self.order) > self.max_jobs:
                old = self.order.pop(0)
                self.jobs.pop(old, None)
            self.cv.notify()
        return job

    def cancel(self, job_id):
        """Cancel a queued or running job (SPEC 8). The job ends CANCELLED: no verdict, outputs kept and ignored.

        Phase 16 rc2 (review rc1 W4): atomic with publication. Under the runner's lock a job is either still cancellable
        (the cancel is accepted: it ends CANCELLED, nothing is published or recorded, even if the child already
        exited) or past its commit point (the cancel is refused as too late and changes nothing: the job ends with its
        own result). The answer says which: {"cancel": {"accepted": bool, "code", "message"}}."""
        with self.cv:
            job = self.jobs.get(job_id)
            if job is None:
                return None
            if job.state == "queued":
                self.queue = [j for j in self.queue if j.id != job_id]
                job.cancel_requested = True
                for d in getattr(job, "reserved", ()):
                    if self.reserved.get(d) == job.id:
                        self.reserved.pop(d, None)
                job.state = "cancelled"
                job.verdict = None
                job.outcome = "CANCELLED before it started: no verdict"
                job.finished_at = time.time()
                self._record(job)
                return dict(job.to_dict(), cancel={"accepted": True, "code": "cancelled",
                                                    "message": "cancelled before it started: no verdict"})
            if job.state != "running":
                return dict(job.to_dict(), cancel={"accepted": False, "code": "finished",
                                                    "message": f"the job is already {job.state}: nothing to cancel"})
            if job.committed:
                return dict(job.to_dict(), cancel={
                    "accepted": False, "code": "cancel_too_late",
                    "message": "too late to cancel: the run had already finished and its result is being classified "
                               "and published; the job ends with that result"})
            job.cancel_requested = True
            proc = job.proc
        if proc is not None and proc.returncode is None:    # never signal a group whose leader was already reaped
            _terminate(proc)
        return dict(job.to_dict(), cancel={"accepted": True, "code": "cancelling",
                                            "message": "cancellation accepted: the job ends CANCELLED with no verdict, "
                                                       "no published result and no run record"})

    def _commit(self, job):
        """The commit point (Phase 16 rc2): atomically either the cancellation wins (False) or the job is committed to
        classify and publish its result, after which a cancel is too late (True)."""
        with self.cv:
            if job.cancel_requested:
                return False
            job.committed = True
            return True

    def _release(self, job):
        with self.cv:
            for d in getattr(job, "reserved", ()):
                if self.reserved.get(d) == job.id:
                    self.reserved.pop(d, None)

    @staticmethod
    def _record(job):
        try:
            with open(Path(job.run_dir) / "job.json", "w") as fh:
                json.dump(job.to_dict(), fh, indent=1)
        except OSError:
            pass

    def list(self):
        with self.lock:
            return [self.jobs[i].to_dict() for i in reversed(self.order) if i in self.jobs]

    def get(self, job_id):
        with self.lock:
            j = self.jobs.get(job_id)
        return j.to_dict() if j else None

    def _worker(self):
        while True:
            with self.cv:
                while not self.queue:
                    self.cv.wait()
                job = self.queue.pop(0)
                job.state = "running"           # under the lock: a cancel now sees running, never a stale queued
                job.started_at = time.time()
            try:
                self._run(job)
            finally:
                job.watch.close()               # every descriptor is given back, however the run ends
                self._release(job)

    def _run(self, job):
        job.state = "running"
        job.started_at = job.started_at or time.time()
        env = dict(os.environ)
        env.setdefault("PYTHONDONTWRITEBYTECODE", "1")
        env["MOTIONCHECK_PYTHON"] = CHILD_PYTHON           # rc6 W5: never the wrapper's HOME fallback
        # Phase 15 (review rc2 W-A): a check or comparison writes its result into a pipe this server holds, never into a
        # file another process could edit before the server reads it. The server keeps exactly the child's bytes and
        # publishes them itself (exclusive create); classification, validation and the run record bind those bytes.
        # Phase 16 (review rc3 W3): nothing reopens /dev/fd/N. The pipe's write end is an inherited descriptor of a
        # Workbench-owned wrapper (channel.py) that writes the result bytes to it directly; the channel is probed
        # before the child starts, and a failed probe ends the job ERROR with the probe's reason (no child started).
        dest = job.outputs.get("result")
        piped = job.request["kind"] in ("project_check", "compare") and bool(dest) and "--out" in job.argv
        exec_argv, rfd, wfd, chunks, reader = list(job.argv), None, None, [], None
        if piped:
            from . import channel as channel_mod
            ch = self.channel or channel_mod.default()
            pr = ch.probe()
            if not pr.get("qualified"):
                job.finished_at = time.time()
                if job.cancel_requested:
                    job.state, job.verdict, job.error_reason = "cancelled", None, None
                    job.outcome = "CANCELLED by the user: no verdict (any partial output is kept and ignored)"
                else:
                    job.state, job.verdict = "done", "ERROR"
                    job.error_reason = (f"the result channel failed its probe just before this job started: "
                                        f"{pr.get('reason')}; no checker was started (viewer-only)")
                    job.outcome = f"ERROR: {job.error_reason}"
                self._record(job)
                return
            rfd, wfd = os.pipe()
            exec_argv = channel_mod.child_argv(CHILD_PYTHON, job.argv, wfd, tmp=job.run_dir)
            env = channel_mod.child_env(env)
            env["MOTIONCHECK_PYTHON"] = CHILD_PYTHON
        job.watch = Watch(_rests_on(job)).open()        # Phase 17: from here on, whatever happens to its files is seen
        if piped:                                       # the checker's own files are among them
            for p in checker.places():
                job.watch.add(p)
            job.checker = checker.identity()
        try:
            with open(job.outputs["log"], "wb") as log:
                log.write(("$ " + " ".join(shlex.quote(a) for a in job.argv) + "\n").encode())
                log.write(f"# {RAW_NOTE}\n".encode())
                if piped:
                    mode = "in-process" if "--in-process" in exec_argv else "subprocess"
                    log.write(("# the checker writes its result into a pipe held by the Workbench: an inherited "
                               f"descriptor ({wfd}) of the Workbench's result-channel child ({mode}), written "
                               "directly, never reopened by path; the Workbench publishes exactly those bytes to the "
                               "path above\n").encode())
                log.flush()
                job.proc = subprocess.Popen(exec_argv, cwd=job.cwd, stdout=log, stderr=subprocess.STDOUT,
                                            stdin=subprocess.DEVNULL, env=env, start_new_session=True,
                                            pass_fds=(wfd,) if piped else ())
                if piped:
                    os.close(wfd)
                    wfd = None
                    reader = threading.Thread(target=_drain, args=(rfd, chunks), daemon=True)
                    reader.start()
                if job.cancel_requested:
                    _terminate(job.proc)
                while job.exit_code is None:
                    job.watch.wait(EVERY_S)
                    job.exit_code = job.proc.poll()
        except OSError as e:
            job.exit_code = None
            job.error_reason = f"could not start the checker: {e}"
        finally:
            if wfd is not None:
                os.close(wfd)
        if reader is not None:
            reader.join(30)
            if reader.is_alive():
                job.error_reason = ("the checker's result pipe was still held open after it exited (a leftover "
                                    "process); no result is accepted")
        if rfd is not None and (reader is None or not reader.is_alive()):
            os.close(rfd)
        if piped and job.lock_file and not job.error_reason and None not in chunks and not job.cancel_requested:
            _look_again(job, b"".join(chunks))
        if not self._commit(job):
            job.finished_at = time.time()
            job.state = "cancelled"
            job.verdict = None
            job.error_reason = None
            job.outcome = "CANCELLED by the user: no verdict (any partial output is kept and ignored)"
            self._record(job)
            return
        result = job.outputs.get("html") if job.expected_kind == "report" else job.outputs.get("result")
        # Phase 15 (review rc1 W1): read the output ONCE. Classification, the project/input validation and the run
        # record all bind this one byte snapshot; a file replaced after this read is never endorsed (the record vouches
        # for the snapshot, and the final re-check below refuses the job when the file no longer equals it)
        snap, moved = None, {}
        if piped:
            if any(x is None for x in chunks):
                job.error_reason = job.error_reason or f"the result exceeded {MAX_RESULT_BYTES} bytes; it was not kept"
            data = b"".join(x for x in chunks if x is not None)
            snap = data or None
            if snap is not None and not job.error_reason:
                # Phase 17: the last look at the files of the run comes before its result is published. When they did not
                # stay what they were it can carry the verdict of one file and the digest of another: such a result is
                # not left among the project's results, where it would read like any other one
                moved = _disturbed(job, snap)
                perr = None if moved else _publish(result, snap)
                job.error_reason = perr or job.error_reason
                if moved or perr:
                    try:                                       # kept for diagnosis inside the job's own folder
                        (Path(job.run_dir) / ("unpublished-" + Path(result).name)).write_bytes(snap)
                    except OSError:
                        pass
        elif result and job.expected_kind != "report":
            try:
                with open(result, "rb") as fh:
                    snap = fh.read()
            except OSError:
                snap = None
        c = _err_moved(job, moved) if moved else \
            classify(job.exit_code, result, job.started_at, job.expected_kind, data=snap)
        if job.error_reason:
            c = _err(job.error_reason)
        if job.expected_kind == "motioncheck.project_result" and c["verdict"] not in (None, "ERROR"):
            # review12 D2: the result must be this job's own: its project file and input hashes must be the ones the
            # job was started with (a fresh, well-formed result of another project is not evidence for this one)
            mismatch = _result_mismatch(result, job, data=snap)
            if mismatch:
                c = _err(mismatch)
        if job.request["kind"] == "project_check" and c["verdict"] == "ERROR" and not moved and (
                c["reason"] == STOPPED or (job.exit_code or 0) < 0 or job.exit_code == 4):
            # Phase 17 (QA): the importer ends or gives up on some files, and the checker cannot say why. The survey can
            said = job.unseen or unseen(f for f in job.inputs_sha if f != job.argv[3])
            c = _err(f"{c['reason']} ({said})") if said else c
        if c["verdict"] != "ERROR" and not piped:
            moved = _disturbed(job, snap)
            if moved:
                c = _err_moved(job, moved)
        job.engine_verdict = c.get("engine_verdict")
        if job.request["kind"] == "project_check":
            job.verdict = c["verdict"]
        elif job.request["kind"] in ("dfma_check", "dfma_select", "dfma_fdm"):
            # quarantined engine (P12-E4): ERROR or nothing; the engine's own word is engine_verdict
            job.verdict = "ERROR" if c["verdict"] == "ERROR" else None
        else:
            # compare / report / replay are not verifications of the design: only an ERROR is a job verdict
            job.verdict = "ERROR" if c["verdict"] == "ERROR" else None
        job.error_reason = c["reason"] if c["verdict"] == "ERROR" else None
        job.outcome = c["outcome"]
        if job.watch.why:
            job.doubt = f"its files could not be watched: {job.watch.why}"
        elif piped and job.checker is None:
            job.doubt = "the files of the checker could not be read"
        if (job.doubt or job.unseen) and job.verdict not in (None, "ERROR"):
            job.outcome = f"{job.outcome} (not current: {job.doubt or job.unseen})"
        signable = (job.request["kind"] == "project_check" and job.verdict not in (None, "ERROR")) or \
            (job.request["kind"] == "compare" and c["verdict"] != "ERROR")
        if signable and result and snap is not None:
            # phase 13 (lane Q D1, P13-E6): bind the output's bytes to this run, so a copied or edited result or
            # comparison can never be presented as current verification or verified repair. Phase 15: the bytes bound
            # are the classified snapshot, never a fresh read of the path
            snap_sha = hashlib.sha256(snap).hexdigest()
            try:
                from . import provenance
                provenance.sign(result, job_id=job.id, argv=job.argv, verdict=job.verdict,
                                project=job.request.get("project"), basis=job.basis, python=CHILD_PYTHON,
                                result_sha256=snap_sha, held={"unchanged": job.doubt is None, "why": job.doubt,
                                                              "unseen": job.unseen, "rules": RULES, "lock": job.lock_file,
                                                              "checker": job.checker, "proof": job.proof})
            except OSError as e:
                job.outcome = f"{job.outcome} (run record not written: {e})"
            try:
                now = sha256_file(result)
            except OSError:
                now = None
            if now != snap_sha:
                # the file was replaced or edited between the read and the record: the record vouches only for the
                # classified bytes (the claim reads the file as altered), and the job carries no verdict
                job.verdict = "ERROR"
                job.error_reason = ("the result file changed after the run finished (between its classification and "
                                    "its run record); it is not this run's output")
                job.outcome = job.error_reason
        job.finished_at = time.time()        # Phase 16 rc2: set only when the job is terminal
        job.state = "done"
        try:
            with open(Path(job.run_dir) / "job.json", "w") as fh:
                json.dump(job.to_dict(), fh, indent=1)
        except OSError:
            pass


MAX_RESULT_BYTES = 512 * 1024 * 1024


def _drain(fd, chunks):
    """Read the child's result pipe to its end (None marks an overflow; reading continues so the child never blocks)."""
    total = 0
    while True:
        try:
            b = os.read(fd, 1 << 16)
        except OSError:
            return
        if not b:
            return
        total += len(b)
        if total > MAX_RESULT_BYTES:
            if not chunks or chunks[-1] is not None:
                chunks.append(None)
            continue
        chunks.append(b)


def _publish(dest, data):
    """Write exactly `data` at `dest`, which must not exist (exclusive create, never through a link). None or why not."""
    try:
        os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
        fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
    except FileExistsError:
        return ("a file appeared at the result destination while the check ran: this run's output was not published "
                "there and the file found there is not this run's output")
    except OSError as e:
        return f"the result could not be written to its destination: {e}"
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
    except OSError as e:
        return f"the result could not be written to its destination: {e}"
    return None


_BY_THE_CHECKER = ("motioncheck.project_result", "motioncheck.comparison")        # results that a run record vouches for


def _rests_on(job):
    """The files a job reads, by the paths the checker is given: project, inputs, compared results, and the lock file of
    the project when there is one; and the files of the checker that reads them."""
    lock = lock_path(job.argv[3]) if job.request.get("kind") == "project_check" and len(job.argv) > 3 else None
    if lock:
        job.lock_file = {"file": lock, "sha256": None}
    return [*job.inputs_sha, *(b["file"] for b in job.basis), *([lock] if lock and os.path.exists(lock) else []),
            *(checker.paths() if job.expected_kind in _BY_THE_CHECKER else [])]


def _look_again(job, data):
    """What the checker did not see (job.unseen), and what a second run says, with every answer of its kernel proven (job.proof). While
    the files are still watched, and while the job can be cancelled: it takes a second, now and then a minute or a few."""
    job.unseen = unseen(f for f in job.inputs_sha if f != job.argv[3])
    if job.unseen or job.cancel_requested or job.exit_code not in (0, 1, 3):
        return

    def started(child):
        job.proc = child
        if job.cancel_requested:
            _terminate(child)
    from . import channel
    _note(job, "the checker is done. The same check runs once more, with every distance between curved parts proven; then the result "
               "is published (Cancel works)")
    t0 = time.time()
    try:
        job.proof = channel.prove(data, started=started)
        n = job.proof["again"]
        _note(job, f"second run: {n['measured_again']} of {n['distances']} distances were measured again, {n['another_answer']} answers of the "
                   f"kernel were others, {n['no_answer']} could not be proven or replaced; verdicts that differ: {n['verdicts']} "
                   f"({time.time() - t0:.0f} s)")
    except Exception as e:  # noqa: BLE001 - not knowing is a reason, too
        job.proof = {"error": f"{type(e).__name__}: {e}"}
        _note(job, f"the second run gave no answer: {e}")


def _note(job, text):
    """A line of the Workbench's own in the log of a job, which its page shows while it runs."""
    try:
        with open(job.outputs["log"], "ab") as log:
            log.write(f"# {text}\n".encode())
    except (OSError, KeyError):
        pass


def _disturbed(job, data):
    """{file: what happened to it} for each file of the job that was not one file with one content, reached by its path,
    from before the run until now. By digest first (what was submitted against what is there); then, as the last look,
    by what the kernel has reported in between: a file replaced only while the checker loaded it leaves every digest as
    it was (watch.py)."""
    want = {**job.inputs_sha, **{b["file"]: b["sha256"] for b in job.basis}}
    out = {f: "its content is another" for f, h in want.items() if sha256_file(f) != h}
    if job.lock_file:                                          # a project check
        lock = job.lock_file["file"]
        job.lock_file["sha256"] = sha256_file(lock)
        before, now = lock in job.watch.files, job.lock_file["sha256"] is not None
        if before != now:
            out[lock] = "it appeared" if now else "it was deleted"
        elif not now and _reads_a_lock(data):
            out[lock] = "it was there only while the checker read it"
    if job.checker is not None and checker.identity() != job.checker:
        out[os.path.join(checker.APP, checker.PACKAGE)] = "a file of it is another"
    for f, what in job.watch.changes().items():
        out.setdefault(f, what)
    return out


def _err_moved(job, moved):
    """The outcome of a run whose files did not stay what they were, or may not have (`_disturbed`)."""
    if list(moved.values()) == [UNTOLD]:
        return _err(f"{UNTOLD}. The result is no evidence and was not published. Run the check again")
    basis, own = {b["file"] for b in job.basis}, [*job.inputs_sha, *([job.lock_file["file"]] if job.lock_file else [])]
    job.changed_during_run = [f for f in moved if f in own]
    folders = {p: f"something was written into the folder {os.path.basename(os.path.dirname(p))} of this Workbench (a look at "
                  "it in Finder does that, too)" for p in checker.places()}
    return _err(("input files" if job.changed_during_run else "results this job compares" if basis & set(moved) else
                 "files of the checker itself") + " changed while the check ran (" +
                "; ".join(folders.get(f) or f"{os.path.basename(f)}: {what}" for f, what in moved.items()) + "); the "
                "result is not evidence "
                "for either version and was not published. Run the check again")


def lock_path(project):
    """The lock file the checker looks for beside a project (motioncheck/project.py load_project)."""
    return os.path.splitext(os.path.abspath(project))[0] + ".lock.json"


def _reads_a_lock(data):
    try:
        return json.loads(data.decode("utf-8"))["lock"]["present"] is True
    except (AttributeError, KeyError, TypeError, ValueError):
        return False


GAVE_UP = "the checker gave up before it checked anything"
STOPPED = "the checker gave up while it read its input files; there is no result"


def _result_mismatch(result_path, job, data=None):
    """None when the project result names the job's project and the input hashes the job recorded; else why not.
    `data`: the snapshot classified for this job (Phase 15, review rc1 W1); never a second read when given."""
    try:
        if data is None:
            with open(result_path, "rb") as fh:
                data = fh.read()
        doc = json.loads(data.decode("utf-8"))
    except (OSError, ValueError):
        return "the result could not be re-read"
    project = job.argv[3] if len(job.argv) > 3 else None
    pj = (doc.get("project") or {}).get("file")
    if not pj or not project or os.path.realpath(pj) != os.path.realpath(project):
        return f"the result names project {pj!r}, not this job's {project!r}: it is not this run's output"
    # lane H recheck (D2): the result's recorded STEP inputs must be exactly the job's (same files, same hashes), and
    # its project hash the one the job started with; a result of the same project for another STEP is not this run's
    recorded = {os.path.realpath(i.get("file", "")): i.get("sha256") for i in doc.get("inputs") or []}
    started = {os.path.realpath(f): h for f, h in (job.inputs_sha or {}).items()
               if os.path.realpath(f) != os.path.realpath(project)}
    if started and not recorded:                      # a set-up error: the checker says what is wrong in its own words
        said = [r.get("message") for r in doc.get("reasons") or [] if isinstance(r, dict) and r.get("message")]
        return f"{GAVE_UP}: {'; '.join(map(str, said[:3]))}" if said else STOPPED
    if recorded != started:
        names = sorted(os.path.basename(f) for f in set(recorded) ^ set(started)) or \
            sorted(os.path.basename(f) for f in recorded if recorded[f] != started.get(f))
        return ("the result's recorded inputs differ from the files this job was started with "
                f"({', '.join(names) or 'hashes'}): it is not this run's output")
    want = (job.inputs_sha or {}).get(project)
    got = (doc.get("project") or {}).get("sha256")
    if want and got and want != got:
        return "the result's project hash differs from the project file this job was started with"
    return None


def _terminate(proc, grace=3.0):
    """SIGTERM the job's process group, then SIGKILL after `grace` seconds."""
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        return
    t0 = time.time()
    while time.time() - t0 < grace:
        if proc.poll() is not None:
            return
        time.sleep(0.05)
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def _basis(kind, argv):
    """P13-E6: the results an output rests on, each with its SHA-256 and run provenance at submission (Phase 17: both of
    one read of the file, never the digest of one version beside the provenance of another)."""
    from . import provenance
    from .custody import Snapshot
    picks = []
    if kind == "project_check" and "--baseline" in argv:
        picks.append(("baseline", argv[argv.index("--baseline") + 1]))
    elif kind == "compare":
        picks += [("before", argv[2]), ("after", argv[3])]
    out = []
    for role, f in picks:
        snap = Snapshot()
        status = provenance.check(f, snap)["status"]
        out.append({"role": role, "file": f, "sha256": snap.digest(f), "provenance": status})
    return out


def staleness(result_path, project=None, snapshot=None):
    """Is a result still evidence for the files on disk (SPEC 1 I3)? Compares the SHA-256 the engine recorded for its
    project and inputs with the files now. With `project` (a MotionCheck project path), also whether the result checked
    the project's *declared* inputs: a result made with an input override (a revision) is not the project's current
    verdict (review12 D1). Phase 17: every file is observed once, in the caller's custody.Snapshot when it has one.
    Returns {"stale": bool|None, "reasons": [...], "checked": [...], "revision": bool}."""
    from . import provenance
    from .custody import Snapshot, absolute
    from .ownership import declared_inputs_from, given_instead, held
    snap = snapshot if snapshot is not None else Snapshot()
    src = snap.file(absolute(result_path), True)
    try:
        if src.data is None:
            raise ValueError(src.error or src.state)
        doc = json.loads(src.data.decode("utf-8"))
        if not isinstance(doc, dict):
            raise ValueError("not a JSON object")
    except ValueError as e:
        return {"stale": None, "reasons": [f"the result cannot be read: {e}"], "checked": []}
    pairs = []
    if doc.get("kind") == "motioncheck.project_result":
        pj = doc.get("project") or {}
        if pj.get("file") and pj.get("sha256"):
            pairs.append((pj["file"], pj["sha256"], "project"))
        for i in doc.get("inputs") or []:
            if i.get("file") and i.get("sha256"):
                pairs.append((i["file"], i["sha256"], f"input {i.get('role')}"))
    elif doc.get("tool") == "mcdfma":
        ip = doc.get("input") or {}
        if ip.get("path") and ip.get("sha256"):
            pairs.append((ip["path"], ip["sha256"], "DFMA project"))
        for f in ((doc.get("cad") or {}).get("files") or []):
            if f.get("path") and f.get("sha256"):
                pairs.append((f["path"], f["sha256"], "CAD input"))
    elif doc.get("kind") == "motioncheck.comparison":
        # P13-E6: a comparison is not checked against the files, but whether this Workbench computed it (from its own
        # runs) is said beside it
        return {"stale": None, "reasons": [], "checked": [], "revision": False,
                "provenance": provenance.check(result_path, snap)}
    else:
        return {"stale": None, "reasons": ["not a verification result (replays are not checked)"], "checked": []}
    reasons, checked = [], []
    for f, want, what in pairs:
        got = snap.digest(f)
        checked.append({"file": f, "what": what, "recorded": want, "now": got})
        if got is None:
            reasons.append(f"{what} {os.path.basename(f)} is gone or unreadable")
        elif got != want:
            reasons.append(f"{what} {os.path.basename(f)} changed since this result was written")
    revision = False
    rec = None
    if doc.get("kind") == "motioncheck.project_result":
        rec = provenance.check_bytes(absolute(result_path), src.data, snap)["record"]
        own = (doc.get("project") or {}).get("file")
        anchor = absolute(project) if project else own
        if project and own and snap.resolve(own) != snap.resolve(anchor):
            reasons.append(f"this result belongs to another project file ({os.path.basename(own)})")
        pdata = snap.read(anchor) if anchor else None
        declared = declared_inputs_from(anchor, pdata) if pdata is not None else {}
        for i in doc.get("inputs") or []:
            want = declared.get(i.get("role"))
            if want is None:
                continue
            if snap.digest(want) != i.get("sha256") and snap.resolve(want) != snap.resolve(i.get("file") or "?") and given_instead(
                    (rec or {}).get("argv"), i.get("role"), pj.get("sha256") == snap.digest(own)):    # (else it changed: above)
                revision = True
                reasons.append(f"input {i.get('role')}: this result checked {os.path.basename(i.get('file') or '?')}, "
                               f"not the project's declared {os.path.basename(want)} (a revision run): it is not the "
                               "project's current verdict; adopt the revision or re-run")
    prov = None
    if doc.get("kind") == "motioncheck.project_result":
        prov = provenance.check(result_path, snap)
        if rec:                                                # Phase 17: the files during the run, and the lock file
            reasons += [message for _, message in held(rec, os.path.basename(str(result_path)), snap)[1]]
    return {"stale": bool(reasons) if pairs else None, "reasons": reasons, "checked": checked, "revision": revision,
            "provenance": prov}


def python_info():
    return f"{sys.version.split()[0]}"
