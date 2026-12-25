"""Run the Phase 17 analytic controls through bin/mccore and grade them against the sealed answers: answers17.json (SEAL17.txt)
and the addendum on solids inside each other, answers17b.json (SEAL17B.txt). Expected values come only from the sealed files;
distances at reported stations are recomputed with the exact fractions of derive17.py. This grader never imports mccore. The
keys are listed in ANSWERS17.md and ANSWERS17B.md.

usage: <any python3> tests/analytic17/run_analytic17.py OUT_DIR [SHEET ...] [--core DIR]
  MCCORE_PYTHON must name the qualified interpreter; JOBS (default 2) sheets run side by side.
  --core DIR grades another core folder (e.g. an earlier release) with the same sealed answers.
Writes OUT_DIR/fixtures0 and fixtures1, OUT_DIR/runs, OUT_DIR/results.json and OUT_DIR/results.md. Exit 0 when every check of
every sheet holds every key. Dated errata (errata17.json, ERRATA17.md) correct over-specified keys; each use is printed.
"""
from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from fractions import Fraction as Q
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True          # nothing is written into the tree under test (python -I ignores the environment)
sys.path.insert(0, str(HERE))
import cases17  # noqa: E402
import cases17b  # noqa: E402
import derive17 as X  # noqa: E402

SHEETS = {**cases17.SHEETS, **cases17b.SHEETS}
SUITES = ((cases17.SHEETS, "answers17.json", "make_analytic17.py", "SEAL17.txt"),
          (cases17b.SHEETS, "answers17b.json", "make_analytic17b.py", "SEAL17B.txt"))

NUM = r"-?\d+(?:\.\d+)?(?:e[-+]?\d+)?"
EXIT = {"PASS": 0, "FAIL": 1, "UNDECIDED": 3}
STATION = {"s_mm", "first_interpenetrating_s_mm", "no_resolved_interpenetration_before_mm", "separated_to_mm",
           "analyzed_to_mm", "contact_s_mm", "witness_s_mm", "above_fail_line_to_mm", "below_fail_line_s_mm",
           "sub_cutoff_station_s_mm"}
SPAN = {"bracket_mm", "entry_bracket_mm", "searched_range_mm", "range_mm", "violation_interval_mm", "station_range_mm",
        "stroke_mm"}


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def q(x):
    """A number as the exact fraction of its shortest representation (as a reader of the record sees it)."""
    return Q(repr(float(x))) if not isinstance(x, str) else Q(x)


def unc(d):
    return X.U_NEAR if d < X.NEAR else X.U_FAR


def below(d, line):
    return q(d) + unc(q(d)) < line


ERRATA = {(e["sheet"], e["check"]): e for e in json.loads((HERE / "errata17.json").read_text())["errata"]}


class Grade:
    def __init__(self):
        self.bad = []
        self.rows = 0
        self.errata = []

    def row(self, what, ok, got=None):
        self.rows += 1
        if not ok:
            self.bad.append(f"{what} -> {str(got)[:160]}")
        return ok


def stations(x, path=""):
    """(path, value, kind) of every station and range in a record (the checker's own rounded values are named so)."""
    if isinstance(x, dict):
        for k, v in x.items():
            if k in STATION:
                yield f"{path}.{k}", v, "s"
            elif k in SPAN:
                yield f"{path}.{k}", v, "r"
            else:
                yield from stations(v, f"{path}.{k}")
    elif isinstance(x, list):
        for n, v in enumerate(x):
            yield from stations(v, f"{path}[{n}]")


def in_stroke(g, record, block, s0, s1, name):
    a, b = Q(s0), Q(s1)
    for p, v, kind in stations(record):
        if v is None:
            continue
        vs = v if kind == "r" else [v]
        ok = isinstance(vs, list) and all(isinstance(t, (int, float)) and not isinstance(t, bool) and a <= q(t) <= b
                                          for t in vs) and (kind == "s" or (len(vs) == 2 and vs[0] <= vs[1]))
        if not ok:
            g.row(f"{name}{p} in the stroke [{s0}, {s1}]", False, v)
        else:
            g.rows += 1
    text = []
    for m in re.finditer(rf"\bs(?: =)? ({NUM})\.\.({NUM})|\bs = ({NUM}) mm|bracket \[({NUM}), ({NUM})\]|"
                         rf"before ({NUM}) mm|excluded by distance \(({NUM})\)", block):
        text += [t for t in m.groups() if t is not None]
    out = [t for t in text if not a <= Q(t) <= b]
    g.row(f"{name} printed stations in the stroke", not out, out)


def printed(g, block, L, N, name):
    """Every relation the text states holds for the numbers it prints; every printed volume names its source."""
    R = rf"(?:within contact resolution \(kernel distance ({NUM}) mm[^)]*\)|({NUM}) mm)(?: \(\+/- ({NUM}) mm\))?,?"

    def val(m, i=1):
        return Q(m.group(i) or m.group(i + 1))
    for m in re.finditer(rf"(?:lowest measured|measured clearance,) {R} lies inside the protected band \[({NUM}), ({NUM})\)", block):
        g.row(f"{name} printed: inside the band", Q(m.group(4)) <= val(m) < Q(m.group(5)), m.group(0)[-120:])
    for m in re.finditer(rf"(?:measured|measured clearance,) {R} is below the FAIL line ({NUM}) mm by (no more|less) than", block):
        x, u = val(m), Q(m.group(3) or "1e-8")
        ok = x < Q(m.group(4)) and (x + u >= Q(m.group(4)) if m.group(5) == "no more" else x + u > Q(m.group(4)))
        g.row(f"{name} printed: below the FAIL line within the uncertainty", ok, m.group(0)[-120:])
    for m in re.finditer(rf"{R} measured against a ({NUM}) mm minimum \(a definite violation is below ({NUM}) mm", block):
        x = val(m)
        g.row(f"{name} printed: a definite violation", x + unc(x) < Q(m.group(5)), m.group(0)[-120:])
    for m in re.finditer(rf"lower bound ({NUM}) mm is below the ({NUM}) mm a PASS needs", block):
        g.row(f"{name} printed: bound below the PASS line", Q(m.group(1)) < Q(m.group(2)), m.group(0))
    for m in re.finditer(rf"lower bound ({NUM}) mm >= ({NUM}) mm", block):
        g.row(f"{name} printed: bound at or above the PASS line", Q(m.group(1)) >= Q(m.group(2)) >= N, m.group(0))
    for m in re.finditer(rf"({NUM}) mm3(?! cutoff)", block):
        near = block[max(0, m.start() - 34):m.start()]
        g.row(f"{name} printed volume names its source", re.search(
            r"(kernel common volume|common volume at least|checker-recorded common volume)( of)?( up to)? $", near), near + m.group(0))


def pairs_named(e, strip):
    out = {(strip(e.get("member_a")), strip(e.get("member_b")))}
    return out | {(strip(t.get("member_a")), strip(t.get("member_b"))) for t in e.get("tied_pairs") or []}


def pose(e):
    p = (e or {}).get("pose")
    return p if isinstance(p, dict) else {}


def grade_event(g, name, want, e, s0, s1):
    """One event of a move against the first true crossing."""
    lo, hi = (Q(v) for v in want["crossing"])
    s, br = pose(e).get("s_mm"), pose(e).get("bracket_mm") or [None, None]
    if not g.row(f"{name} has a station and a bracket", all(isinstance(v, (int, float)) for v in [s] + br), pose(e)):
        return
    if want.get("at_start"):
        g.row(f"{name} at the stroke's own start", s == float(s0) and br == [float(s0)] * 2, [s, br])
    else:
        g.row(f"{name} station not before the true crossing {want['crossing'][0][:24]}", q(s) >= lo, s)
        g.row(f"{name} bracket starts at or before the true crossing", q(br[0]) <= hi, br)
    if want.get("established"):
        g.row(f"{name} established", e.get("established") is True, e.get("established"))
    if e.get("established"):
        g.row(f"{name} established bracket holds the crossing and is at most 1e-5 wide",
              q(br[0]) <= hi and lo <= q(br[1]) and q(br[1]) - q(br[0]) <= Q("1e-5"), br)


def grade_move(g, cid, a, c, k, probe, block, erratum=None):
    name = cid
    strip = lambda x: str(x)[len(cid) + 1:] if str(x).startswith(cid + "_") else str(x)      # noqa: E731
    s0, s1 = c["s"]
    L, N = Q(a["fail_line"]), Q(a["need"])
    u = tuple(Q(x) for x in c["dir"])
    model = {(m, o): X.Pair((m, o), c["solids"][m], c["solids"][o], u) for m in c["movers"] for o in c["obstacles"]}
    dec, ev, lim = k.get("decision"), k.get("events") or {}, k.get("limiting_event")
    g.row(f"{name} decision {'/'.join(a['accept'])}", dec in a["accept"], dec)
    th, vo, ct = ev.get("distance_threshold"), ev.get("volume"), ev.get("contact")
    if a["threshold"] is None:
        g.row(f"{name} no threshold event", th is None, th)
    elif dec == "FAIL" or len(a["accept"]) == 1:
        if g.row(f"{name} threshold event", th is not None, th):
            named, want = pairs_named(th, strip), {tuple(p) for p in a["threshold"]["pairs"]}
            g.row(f"{name} threshold pair {sorted(want)}", want <= named or (
                len(want) == 1 and (strip(th["member_a"]), strip(th["member_b"])) in want), sorted(named))
            grade_event(g, f"{name} threshold event", a["threshold"], th, s0, s1)
    if a["volume"] is None:
        g.row(f"{name} no volume event", vo is None, vo)
        g.row(f"{name} no interference", not k.get("interference_events"), k.get("interference_events"))
    elif g.row(f"{name} volume event", vo is not None, vo):
        want = {tuple(p) for p in a["volume"]["pairs"]}
        g.row(f"{name} volume pair {sorted(want)}", want <= pairs_named(vo, strip), sorted(pairs_named(vo, strip)))
        grade_event(g, f"{name} volume event", a["volume"], vo, s0, s1)
    g.row(f"{name} contact event {a['contact']}", a["contact"] == "optional" or (ct is not None) == (a["contact"] == "present"),
          ct)
    if ct is not None and a["contact_not_before"]:
        g.row(f"{name} contact not before {a['contact_not_before'][0]}", q(pose(ct)["s_mm"]) >= Q(a["contact_not_before"][0]),
              pose(ct))
        if ct.get("established") and a.get("contact_low_end_at_most"):
            g.row(f"{name} established contact bracket low end", q(pose(ct)["bracket_mm"][0]) <=
                  Q(a["contact_low_end_at_most"][1]), pose(ct))
    # first event
    fe, ee = k.get("first_event"), k.get("earliest_event")
    if dec != "FAIL":
        g.row(f"{name} no first event", fe is None and ee is None, fe or ee)
    else:
        kind = {"threshold": "first_below_fail_line", "volume": "first_interference"}[a["first"]]
        g.row(f"{name} earliest event is the {a['first']} event", (ee or {}).get("kind") == kind, ee)
        if (a["threshold"] or {}).get("established") and a["first"] == "threshold":
            g.row(f"{name} first entry reported", (fe or {}).get("kind") == kind, k.get("first_event_note"))
    # the smallest distance, and what the record may say about it
    lo, hi = (Q(v) for v in a["min_distance"])
    if g.row(f"{name} a distance was measured", isinstance(k.get("measured_mm"), (int, float)) and lim is not None):
        m = q(k["measured_mm"])
        tol = 2 * unc(hi)
        g.row(f"{name} no distance below the true minimum {a['min_distance'][0][:20]}", m >= lo - tol, k["measured_mm"])
        if a["closest"]["at_end"]:
            g.row(f"{name} the minimum at the stroke end is measured", abs(m - hi) <= tol, k["measured_mm"])
            at = any(pose(lim).get("s_mm") == float(x) for x, _ in a["closest"]["stations"])
            if not at and erratum and erratum["row"] == "limiting case at":
                pr = (strip(lim.get("member_a")), strip(lim.get("member_b")))
                at = X.root(model[pr].d2(q(pose(lim)["s_mm"])))[1] <= Q(erratum["station_with_true_distance_at_most"])
                g.errata.append(erratum["id"])
            g.row(f"{name} limiting case at {a['closest']['stations']}", at, pose(lim))
        g.row(f"{name} closest pose established: {not a['above_search_distance']}",
              lim.get("closest_pose_established") is (not a["above_search_distance"]), lim.get("closest_pose_established"))
        if a["above_search_distance"]:
            g.row(f"{name} text: closest pose not established", "closest pose" in block and "not established" in block)
        g.row(f"{name} never an exact minimum of a move", "exact minimum" not in block + str(k.get("measured_basis")))
    # in stroke: check record, the core's probe record, text
    in_stroke(g, k, block, s0, s1, name)
    in_stroke(g, probe or {}, "", s0, s1, f"{name} probe")
    # every distance belongs to its station
    seen = [(lim, pose(lim).get("s_mm"))] + [(e, pose(e).get("s_mm")) for e in (th, ct, fe, ee)] + \
        [((probe or {}).get("limiting"), ((probe or {}).get("limiting") or {}).get("s_mm"))]
    if isinstance((probe or {}).get("consistency"), list):
        seen += [(r, r.get("s_mm")) for r in probe["consistency"]]
    for e, s in seen:
        if not e or e.get("distance_mm") is None or s is None:
            continue
        pr = (strip(e.get("member_a")), strip(e.get("member_b")))
        d0, d1 = X.root(model[pr].d2(q(s)))
        d = q(e["distance_mm"])
        t = 2 * unc(d1) if d1 >= X.NEAR else X.U_NEAR
        g.row(f"{name} {e.get('kind', 'reading')} {pr} at {s}: its own distance", d0 - t <= d <= d1 + t,
              [e["distance_mm"], X.dec(d0, 12)])
    for e in [vo] + list(k.get("interference_events") or []):
        s = pose(e).get("s_mm") if e is vo else (e or {}).get("first_interpenetrating_s_mm")
        if e and s is not None:
            pr = (strip(e.get("member_a")), strip(e.get("member_b")))
            v, tv = q(e["common_volume_mm3"]), model[pr].volume(q(s))[0]
            g.row(f"{name} volume at {s} above the cutoff and never above the true one", X.CUT < v <= tv * Q("1.005") +
                  Q("1e-12"), [e["common_volume_mm3"], X.dec(tv, 12)])
    readings = [e["distance_mm"] for e, _ in seen if e and e.get("distance_mm") is not None]
    agree(g, name, readings, th, dec, bool(k.get("interference_events")), L)
    printed(g, block, L, N, name)
    if a.get("pairs"):
        cover(g, name, a, k, model, strip)


def cover(g, name, a, k, model, strip):
    """The addendum's keys: what the record says of every pair's cover, the bound, and a witness's volume."""
    rows = {(strip(p["member_a"]), strip(p["member_b"])): p for p in ((k.get("coverage") or {}).get("core_probe") or {}).get(
        "pairs") or []}
    if g.row(f"{name} a record of every pair", sorted(rows) == sorted(tuple(n.split("|")) for n in a["pairs"]), sorted(rows)):
        for n, want in a["pairs"].items():
            p = rows[tuple(n.split("|"))]
            for f, key in (("separated_to_mm", "contact"), ("above_fail_line_to_mm", "below")):
                if want[key] is not None and p.get(f) is not None:
                    g.row(f"{name} {n} {f} not after the true {want[key][0][:14]}", q(p[f]) <= Q(want[key][1]), p[f])
    lb = k.get("lower_bound_mm")
    g.row(f"{name} lower bound not above the true minimum", lb is None or q(lb) <= Q(a["min_distance"][1]), lb)
    for e in k.get("interference_events") or []:
        s, v = e.get("first_interpenetrating_s_mm"), e.get("common_volume_mm3")
        if s is not None and v is not None and e.get("volume_source") == "kernel":
            tv = model[(strip(e["member_a"]), strip(e["member_b"]))].volume(q(s))[0]
            g.row(f"{name} the kernel volume at {s} is the true one", abs(q(v) - tv) <= tv * Q("0.005"), [v, X.dec(tv, 12)])


def agree(g, name, readings, th, dec, inter, L):
    g.row(f"{name} threshold event exactly when a reading is definitely below the FAIL line",
          (th is not None) == any(below(d, L) for d in readings), [th and th.get("distance_mm"), readings[:4]])
    g.row(f"{name} a FAIL without interference has a threshold event", dec != "FAIL" or inter or th is not None, dec)
    g.row(f"{name} a threshold event is a FAIL", th is None or dec == "FAIL", dec)
    if L <= 0:
        g.row(f"{name} no threshold event at a FAIL line of zero or less", th is None, th)


def grade_static(g, cid, a, c, k, block, addendum=False, erratum=None):
    name = cid
    strip = lambda x: str(x)[len(cid) + 1:] if str(x).startswith(cid + "_") else str(x)      # noqa: E731
    L, N = Q(a["fail_line"]), Q(a["need"])
    F, b = Q(c["F"]), Q(c["b"])
    assert (F - b - X.G, F + b + X.G + X.U) == (L, N)
    dec, th = k.get("decision"), (k.get("events") or {}).get("distance_threshold")
    got = {(strip(p["a"]), strip(p["b"])): p for p in k.get("pairs") or []}
    want = {tuple(n.split("|")): r for n, r in a["pairs"].items()}
    if not g.row(f"{name} exactly the required pairs", sorted(got) == sorted(want), sorted(got)):
        return
    for n, r in want.items():
        d = q(got[n]["distance_mm"])
        lo, hi = (Q(v) for v in r["distance"])
        t = Q("1e-9") if hi >= X.NEAR else X.U_NEAR
        g.row(f"{name} {n} measures {r['distance'][0][:20]}", lo - t <= d <= hi + t, got[n]["distance_mm"])
    readings = {n: q(p["distance_mm"]) for n, p in got.items()}
    inter = sorted([strip(e["member_a"]), strip(e["member_b"])] for e in k.get("interference_events") or []
                   if e.get("kind") == "interference")
    g.row(f"{name} interference pairs {a['interference_pairs']}", inter == a["interference_pairs"], inter)
    # the rule on the recorded readings, in fractions
    definite = sorted((d if d > X.RES else Q(0), n) for n, d in readings.items() if below(got[n]["distance_mm"], L))
    rule = "FAIL" if definite or inter else "PASS" if min(readings.values()) >= N else "UNDECIDED"
    g.row(f"{name} decision by the rule on its own readings: {rule}", dec == rule, dec)
    exact = not a.get("by_reading") and not a.get("exact_reading") or min(readings.values()) == Q(a.get("exact_reading", "-1"))
    if exact:
        g.row(f"{name} sealed decision {a['decision']}", dec == a["decision"], dec)
        if a["threshold_pairs"]:
            g.row(f"{name} threshold pair {a['threshold_pairs']}", th is not None and [strip(th["member_a"]), strip(
                th["member_b"])] in a["threshold_pairs"], th)
    if definite and th is not None:
        g.row(f"{name} the threshold event is the lowest definite reading", (strip(th["member_a"]), strip(th["member_b"]))
              == definite[0][1] and q(th["distance_mm"]) == readings[definite[0][1]], [th.get("member_b"), th["distance_mm"]])
    agree(g, name, [p["distance_mm"] for p in got.values()], th, dec, bool(k.get("interference_events")), L)
    printed(g, block, L, N, name)
    if addendum:
        lb, low = k.get("lower_bound_mm"), min(Q(r["distance"][1]) for r in want.values())
        if lb is not None and q(lb) > low and erratum:
            low += Q(erratum["above_by_at_most"])
            g.errata.append(erratum["id"])
        g.row(f"{name} lower bound not above the true minimum", lb is None or q(lb) <= low, lb)
        for n, r in want.items():
            v = got[n].get("overlap_mm3")
            if Q(r["volume"]) > 0 and got[n].get("overlap_source", "kernel") == "kernel":
                g.row(f"{name} {n} common volume {r['volume']}", v is not None and abs(q(v) - Q(r["volume"])) <=
                      Q(r["volume"]) * Q("0.005"), v)
    return exact


def normal(k):
    """What must not depend on the order of the input: decision, bounds, stations, brackets, distances, pairs."""
    keep = {f: k.get(f) for f in ("decision", "lower_bound_mm", "measured_mm", "first_event", "first_event_note",
                                  "earliest_event", "events", "unresolved_intervals", "limiting_event",
                                  "interference_events", "action")}
    keep["reasons"] = [r.get("message") for r in k.get("reasons") or []]
    if k.get("pairs"):
        keep["pairs"] = sorted(k["pairs"], key=lambda p: (p["a"], p["b"]))
    probe = (k.get("coverage") or {}).get("core_probe") or {}
    keep["probe"] = {f: probe.get(f) for f in ("status", "evaluations", "searched", "pairs")}
    return keep


def main(argv):
    args, core = list(argv[1:]), HERE.parents[1]
    if "--core" in args:
        i = args.index("--core")
        core = Path(args[i + 1]).resolve()
        del args[i:i + 2]
    if not args or args[0].startswith("-"):
        sys.exit(__doc__)
    out, only = Path(args[0]).resolve(), set(args[1:])
    py = os.environ.get("MCCORE_PYTHON")
    if not py:
        sys.exit("set MCCORE_PYTHON to the qualified interpreter")
    out.mkdir(parents=True, exist_ok=False)
    seal, ans, fixtures = {}, {}, {}
    unknown = only - set(SHEETS)
    if unknown:
        sys.exit(f"no such sheet: {', '.join(sorted(unknown))}; sheets: {', '.join(SHEETS)}")
    for n, (sheets, answers, maker, sealed) in enumerate(SUITES):
        for line in (HERE / sealed).read_text().splitlines():
            w = line.split()
            if len(w) == 2 and len(w[0]) == 64:
                seal[w[1]] = sha(HERE / w[1]) == w[0]
        ans.update(json.loads((HERE / answers).read_text())["sheets"])
        want = [s for s in sheets if not only or s in only]
        if want:
            fx = out / f"fixtures{n}"
            r = subprocess.run([py, "-B", str(HERE / maker), str(fx), *want], capture_output=True, text=True)
            if r.returncode:
                sys.exit("fixture generation failed:\n" + r.stderr[-2000:])
            fixtures.update({s: dict(f, folder=fx) for s, f in json.loads((fx / "FIXTURES.json").read_text()).items()})
    runs = out / "runs"
    runs.mkdir()

    def one(job):
        sheet, v = job
        n, t = f"{sheet}_{v}", time.time()

        def call(tag, *a):
            p = subprocess.run([str(core / "bin" / "mccore"), *map(str, a)], capture_output=True, text=True, timeout=3600)
            (runs / f"{n}.{tag}.txt").write_text(p.stdout + "\n--- stderr\n" + p.stderr)
            return p.returncode, p.stdout, p.stderr
        rc, text, err = call("check", "check", fixtures[sheet]["folder"] / sheet / f"{n}.core.toml", "--json",
                             runs / f"{n}.json", "--quiet")
        plain = recheck = None
        if (runs / f"{n}.json").exists():
            plain = call("replay", "replay", runs / f"{n}.json")[0]
            recheck = call("recheck", "replay", runs / f"{n}.json", "--recheck")[0]
        return job, rc, text, err, plain, recheck, round(time.time() - t, 1)
    jobs = [(s, v) for s, f in fixtures.items() for v in f["variants"]]
    with concurrent.futures.ThreadPoolExecutor(int(os.environ.get("JOBS", "2"))) as pool:
        done = {r[0]: r[1:] for r in pool.map(one, jobs)}
    table, results, exercised, used = [], {}, 0, []
    ref = {}
    for sheet, v in jobs:
        rc, text, err, plain, recheck, secs = done[(sheet, v)]
        p = runs / f"{sheet}_{v}.json"
        if not p.exists():                  # refused, or the process ended (a negative exit is a signal: -11 a crash)
            results[f"{sheet}_{v}"] = {"(sheet)": [f"no result, exit {rc}: {err[-400:]}"]}
            table += [[f"{sheet} {v}", cid, "/".join(a.get("accept") or [a["decision"]]), None, "NO RESULT", ""]
                      for cid, a in ans[sheet].items()]
            print(f"BAD  {sheet} {v}: NO RESULT for {len(ans[sheet])} checks, exit {rc}, {secs}s: {err[-300:].strip()}", flush=True)
            continue
        js = json.loads(p.read_text())
        checks = {k["id"]: k for k in js["checks"]}
        sheet_bad = {}
        for cid, a in ans[sheet].items():
            c, k, g = SHEETS[sheet]["checks"][cid], checks.get(cid) or {}, Grade()
            block = text.split(f"\n{cid}  [", 1)[-1].split("\n\n", 1)[0]
            block = "\n".join(x for x in block.splitlines() if not x.strip().startswith("excluded:"))
            try:
                if a["type"] == "move":
                    grade_move(g, cid, a, c, k, js["checker"]["exact"].get(cid), block, ERRATA.get((sheet, cid)))
                elif grade_static(g, cid, a, c, k, block, sheet in cases17b.SHEETS, ERRATA.get((sheet, "*"))) and (
                        c.get("equality") or c.get("by_reading")):
                    exercised += 1
                n = normal(k)
                if v == "v0":
                    ref[(sheet, cid)] = n
                elif (sheet, cid) in ref:
                    base = ref[(sheet, cid)]
                    g.row(f"{cid} {v} equals the declared order", n == base, [f for f in n if n[f] != base[f]])
            except Exception as e:  # noqa: BLE001 - a record the grader cannot read is a failure, with its reason
                g.row(f"{cid} graded", False, f"{type(e).__name__}: {e}")
            table.append([f"{sheet} {v}", cid, "/".join(a.get("accept") or [a["decision"]]), k.get("decision"),
                          "ok" if not g.bad else f"{len(g.bad)} of {g.rows}", " ".join(g.errata)])
            used += [f"{g_} {sheet}/{cid}" for g_ in g.errata]
            if g.bad:
                sheet_bad[cid] = g.bad
        g = Grade()
        got = [k["decision"] for k in js["checks"]]
        want = 1 if "FAIL" in got else 0 if set(got) == {"PASS"} else 3
        g.row(f"exit {want}", rc == want, rc)
        g.row("replay exit 0", plain == 0, plain)
        g.row("replay --recheck exit 0", recheck == 0, recheck)
        if g.bad:
            sheet_bad["(sheet)"] = g.bad
        results[f"{sheet}_{v}"] = sheet_bad
        n = len(ans[sheet])
        failed = len([x for x in sheet_bad if x != "(sheet)"])
        print(f"{'ok  ' if not sheet_bad else 'BAD '} {sheet} {v}: {n - failed}/{n} checks hold every key, exit {rc}, replay "
              f"{plain}, recheck {recheck}, {secs}s", flush=True)
        for cid, bad in sheet_bad.items():
            print(f"      {cid}: {len(bad)}: {bad[0]}" + (f" | {bad[1]}" if len(bad) > 1 else ""))
    total = len([t for t in table if t[1]])
    good = len([t for t in table if t[4] == "ok"])
    summary = {"checks": total, "hold": good, "sheets": len(jobs), "seal_verified": seal,
               "equality_checks_with_the_exact_reading": exercised, "errata_applied": used, "core": {
                   f.name: sha(f) for f in sorted((core / "mccore").glob("*.py"))}}
    (out / "results.json").write_text(json.dumps({"summary": summary, "problems": results}, indent=1) + "\n")
    (out / "results.md").write_text("\n".join(["| sheet | check | sealed | observed | keys | erratum |", "|---|---|---|---|---|---|"] + [
        "| " + " | ".join(str(x) for x in row) + " |" for row in table]) + "\n")
    print(json.dumps({"checks": total, "hold": good, "equality_exercised": exercised, "errata_applied": used,
                      "seal": all(seal.values()) and len(seal) == 10}))
    return 0 if good == total and not any(results.values()) and seal and all(seal.values()) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
