"""Run the Phase 16 analytic controls (C2 continuous contact, C3 resolution) through bin/mccore and grade them against
the sealed answers (answers16.json; SEAL16.txt). The acceptance keys come only from answers16.json; this runner
contains none. Every case is also replayed with --recheck (same kernel: reproducibility, not validation).

usage: <any python3> tests/analytic16/run_analytic16.py OUT_DIR [CASE ...]
  MCCORE_PYTHON must name the qualified interpreter (it runs make_analytic16.py and budget16.py).
Writes OUT_DIR/fixtures, OUT_DIR/runs, OUT_DIR/results.json and OUT_DIR/results.md. Exit 0 when nothing is graded
MISMATCH. Grades: MATCH (the sealed decision and every key), ALTERNATIVE (a decision the sealed answer lists as an
accepted alternative, with every key), MISMATCH.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
MCCORE = ROOT / "bin" / "mccore"
sys.path.insert(0, str(HERE))
import cases16 as C  # noqa: E402


def now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def run(args, out, name):
    t = time.time()
    r = subprocess.run([str(MCCORE), *map(str, args)], capture_output=True, text=True, timeout=3600)
    (out / f"{name}.stdout.txt").write_text(r.stdout)
    (out / f"{name}.stderr.txt").write_text(r.stderr)
    return r, round(time.time() - t, 2)


class G:
    def __init__(self, cid):
        self.cid, self.rows = cid, []

    def row(self, what, ok, got=None, exp=None):
        self.rows.append({"what": what, "ok": bool(ok), "got": got, "expected": exp})
        return ok


def to_local(fix, p):
    """global point -> the case's local frame (inverse of global = M local + shift)."""
    M, t = fix["matrix"], fix["shift"]
    q = [p[i] - t[i] for i in range(3)]
    return [sum(M[k][i] * q[k] for k in range(3)) for i in range(3)]


def true_volume(case, ans, member, obstacle, s):
    vm = ans.get("volume_model") or {"kind": "boxes"}
    if vm["kind"] == "cylinder_segment":
        h = s - vm["s_entry"]
        r = vm["r"]
        if h <= 0:
            return 0.0
        h = min(h, 2 * r)
        return (r * r * math.acos((r - h) / r) - (r - h) * math.sqrt(max(0.0, 2 * r * h - h * h))) * vm["height"]
    return C.true_volume(case, member, obstacle, s)


def grade_static(g, a, c, js, rc):
    dec = c.get("decision")
    g.row(f"decision in {a['accept']}", dec in a["accept"], dec, a["accept"])
    g.row(f"exit in {a['accept_exit']}", rc in a["accept_exit"], rc, a["accept_exit"])
    codes = [r.get("code") for r in c.get("reasons") or []]
    if dec == "UNDECIDED" and a.get("undecided_reasons_any"):
        g.row(f"UNDECIDED states {a['undecided_reasons_any']}", any(x in codes for x in a["undecided_reasons_any"]),
              codes)
    if a.get("reasons_any") and dec == a["decision"]:
        g.row(f"reason in {a['reasons_any']}", any(x in codes for x in a["reasons_any"]), codes)
    m = c.get("measured_mm")
    if a.get("measured_within_mm"):
        lo, hi = a["measured_within_mm"]
        g.row(f"measured within [{lo!r}, {hi!r}]", isinstance(m, (int, float)) and lo <= m <= hi, m)
    if a.get("measured_at_most_mm") is not None:
        g.row(f"measured <= {a['measured_at_most_mm']}", isinstance(m, (int, float)) and m <= a["measured_at_most_mm"], m)
    if a.get("volume_rel_tol") and dec == "FAIL":
        v = max([e.get("overlap_mm3") or 0.0 for e in c.get("interference_events") or []] or [0.0])
        tv = a["true_common_volume_mm3"]
        g.row(f"common volume within {a['volume_rel_tol']} of {tv:.3g}", abs(v - tv) <= a["volume_rel_tol"] * tv, v, tv)
    return "MATCH" if dec == a["decision"] else ("ALTERNATIVE" if dec in a["accept"] else "MISMATCH")


def in_open(x, iv, eps=0.0):
    return isinstance(x, (int, float)) and iv[0] + eps < x < iv[1] - eps


def grade_move(g, cid, a, case, fix, c, js, rc):
    dec = c.get("decision")
    g.row(f"decision in {a['accept']}", dec in a["accept"], dec, a["accept"])
    g.row(f"exit in {a['accept_exit']}", rc in a["accept_exit"], rc, a["accept_exit"])
    g.row(f"never {a.get('never')}", dec not in (a.get("never") or []), dec)
    ev = c.get("events") or {}
    fe, ee = c.get("first_event"), c.get("earliest_event")
    vol = ev.get("volume")
    codes = [r.get("code") for r in c.get("reasons") or []]
    if a.get("reasons_any"):
        g.row(f"reason in {a['reasons_any']}", any(x in codes for x in a["reasons_any"]), codes)
    # earliest resolved interpenetration
    e = a.get("earliest")
    if e:
        s = ((vol or {}).get("pose") or {}).get("s_mm")
        pair = [(vol or {}).get("member_a"), (vol or {}).get("member_b")]
        g.row(f"volume event pair {e['pair']}", pair == e["pair"], pair)
        g.row(f"volume event witnessed inside ({e['open_interval_mm'][0]:.9g}, {e['open_interval_mm'][1]:.9g})",
              in_open(s, e["open_interval_mm"]), s)
        # rc2 (QA C2-04): the boundary is reported under its own name, no longer as a bracket end
        rb = ([(vol or {}).get("no_resolved_interpenetration_before_mm")]
              if (vol or {}).get("no_resolved_interpenetration_before_mm") is not None
              else (vol or {}).get("resolved_bracket_mm") or [None])
        g.row(f"no resolved-interpenetration exclusion claimed past {e['resolved_lower_end_at_most_mm']:.9g}",
              isinstance(rb[0], (int, float)) and rb[0] <= e["resolved_lower_end_at_most_mm"], rb)
        v = (vol or {}).get("common_volume_mm3")
        if isinstance(s, (int, float)):
            tv = true_volume(case, a, e["pair"][0], e["pair"][1], s)
            g.row("witness volume above the cutoff and never above the true volume (+0.5%)",
                  isinstance(v, (int, float)) and v > C.VCUT and v <= tv * (1 + 5e-3) + 1e-12, v, tv)
        loc = (vol or {}).get("location_mm")
        if loc and e.get("rib_box_local"):
            ll, bx = to_local(fix, loc), e["rib_box_local"]
            d = case["move"]["dir"]
            # the location is the centroid of the common volume at the witness pose, inside the obstacle feature
            g.row("witness location inside the first feature", all(bx[i] - 1e-6 <= ll[i] <= bx[i + 3] + 1e-6
                                                                    for i in range(3)), [round(x, 7) for x in ll], bx)
        if a.get("first") is None:
            g.row("earliest event = the volume event", isinstance(ee, dict) and
                  abs((ee.get("pose") or {}).get("s_mm", 1e9) - (s if isinstance(s, (int, float)) else -1e9)) < 1e-12,
                  (ee or {}).get("pose"))
        for iv in a.get("later_intervals") or []:
            for name, x in (("first", fe), ("earliest", ee)):
                xs = ((x or {}).get("pose") or {}).get("s_mm")
                g.row(f"{name} event not in the later feature {iv}", not in_open(xs, iv), xs)
    f = a.get("first")
    if f is None and a["decision"] == "FAIL" and a["type"] == "move" and dec == "FAIL":
        g.row("first entry NOT reported", fe is None, fe)
        g.row("note: first entry not established", "first entry not established" in str(c.get("first_event_note")),
              str(c.get("first_event_note"))[:160])
    elif isinstance(f, dict):
        g.row(f"first event {f['kind']}", isinstance(fe, dict) and fe.get("kind") == f["kind"], (fe or {}).get("kind"))
        br = ((fe or {}).get("pose") or {}).get("bracket_mm") or [None, None]
        ok = all(isinstance(x, (int, float)) for x in br) and br[0] <= min(f["contains_mm"]) + 1e-12 and \
            br[1] >= max(f["contains_mm"]) - 1e-12
        g.row(f"bracket contains {f['contains_mm']}", ok, br)
        g.row(f"bracket no wider than {f['max_width_mm']}", ok and br[1] - br[0] <= f["max_width_mm"], br)
        g.row("first entry established", (fe or {}).get("established") is True, (fe or {}).get("established"))
        if f.get("pair"):
            g.row(f"first event pair {f['pair']}", [(fe or {}).get("member_a"), (fe or {}).get("member_b")] == f["pair"])
        if f["kind"] == "first_interference" and isinstance(fe, dict):
            s = fe["pose"]["s_mm"]
            tv = true_volume(case, a, "a", "b", s)
            v = fe.get("common_volume_mm3")
            g.row("first-entry witness volume above the cutoff, never above the true volume (+0.5%)",
                  isinstance(v, (int, float)) and C.VCUT < v <= tv * (1 + 5e-3) + 1e-12, v, tv)
    for pair, s in a.get("unresolved_contains") or []:
        us = [u for u in c.get("unresolved_intervals") or [] if [u.get("member_a"), u.get("member_b")] == pair]
        g.row(f"unresolved interval of {pair} contains {s:.9g}", any(u["range_mm"][0] <= s <= u["range_mm"][1]
                                                                    for u in us),
              [u["range_mm"] for u in us][:4])
    ct = a.get("contact")
    if ct:
        ce = ev.get("contact") or {}
        br = (ce.get("pose") or {}).get("bracket_mm") or [None, None]
        st = (ce.get("pose") or {}).get("s_mm")
        g.row("contact event lower end not after the true contact", isinstance(br[0], (int, float)) and
              br[0] <= ct["s_contact_mm"] + 1e-9, br)
        w = ct["station_window_mm"]
        g.row(f"contact event station within [{w[0]:.9g}, {w[1]:.9g}]", isinstance(st, (int, float)) and
              w[0] <= st <= w[1], st)
        g.row("contact event established", ce.get("established") is True and
              isinstance(br[1], (int, float)) and br[1] - br[0] <= ct["max_width_mm"], ce.get("established"))
    if a.get("unresolved_why_any"):
        whys = {u.get("why") for u in c.get("unresolved_intervals") or []}
        g.row(f"unresolved reason in {a['unresolved_why_any']}", bool(whys & set(a["unresolved_why_any"])), sorted(whys))
    if a.get("earliest_if_fail") and dec == "FAIL":
        e = a["earliest_if_fail"]
        s = ((ee or {}).get("pose") or {}).get("s_mm")
        g.row(f"earliest inside {e['open_interval_mm']}", in_open(s, e["open_interval_mm"]), s)
        g.row("first entry NOT reported", fe is None, fe)
    return "MATCH" if dec == a["decision"] else ("ALTERNATIVE" if dec in a["accept"] else "MISMATCH")


def main(argv):
    out = Path(argv[1]).resolve()
    only = set(argv[2:])
    py = os.environ.get("MCCORE_PYTHON")
    if not py:
        sys.exit("set MCCORE_PYTHON to the qualified interpreter")
    out.mkdir(parents=True, exist_ok=False)
    seal = {}
    for line in (HERE / "SEAL16.txt").read_text().splitlines():
        parts = line.split()
        if len(parts) == 2 and len(parts[0]) == 64:
            seal[parts[1]] = sha(HERE / parts[1]) == parts[0]
    ans = json.loads((HERE / "answers16.json").read_text())
    started = now()
    fx = out / "fixtures"
    g = subprocess.run([py, "-B", str(HERE / "make_analytic16.py"), str(fx), *sorted(only)], capture_output=True,
                       text=True)
    if g.returncode:
        sys.exit("fixture generation failed:\n" + g.stderr[-2000:])
    fixtures = json.loads((fx / "FIXTURES.json").read_text())
    runs = out / "runs"
    runs.mkdir()
    results, table = {}, []
    for cid, a in ans["cases"].items():
        if only and cid not in only:
            continue
        case = C.CASES[cid]
        gr = G(cid)
        res_p = runs / f"{cid}.json"
        r, secs = run(["check", fx / cid / f"{cid}.core.toml", "--json", res_p, "--quiet"], runs, cid)
        if not res_p.exists():
            gr.row("result written", False, r.stderr[-400:])
            kind, c, js = "MISMATCH", {}, {}
        else:
            js = json.loads(res_p.read_text())
            c = js["checks"][0]
            kind = (grade_static(gr, a, c, js, r.returncode) if a["type"] == "static" else
                    grade_move(gr, cid, a, case, fixtures[cid], c, js, r.returncode))
        rp = runs / f"{cid}.replay.json"
        rr, rsecs = run(["replay", res_p, "--recheck", "--json", rp], runs, f"{cid}.replay") if res_p.exists() else \
            (None, 0.0)
        rep = json.loads(rp.read_text()) if rp.exists() else {}
        gr.row("replay --recheck exit 0 (same kernel: reproducibility)", rr is not None and rr.returncode == 0,
               None if rr is None else rr.returncode)
        if any(not x["ok"] for x in gr.rows):
            kind = "MISMATCH"
        probe = ((c.get("coverage") or {}).get("core_probe") or {})
        results[cid] = {"grade": kind, "exit": r.returncode, "decision": c.get("decision"), "seconds": secs,
                        "replay_seconds": rsecs, "replay_exit": None if rr is None else rr.returncode,
                        "evaluations": probe.get("evaluations"), "probe_status": probe.get("status"),
                        "recheck": (rep.get("recheck") or {}).get("status"), "rows": gr.rows,
                        "observed": {k: c.get(k) for k in ("decision", "measured_mm", "first_event", "earliest_event",
                                                           "events", "unresolved_intervals", "first_event_note")} |
                        {"reasons": [x.get("code") for x in c.get("reasons") or []]}}
        bad = [x for x in gr.rows if not x["ok"]]
        table.append([cid, a["decision"], ",".join(a["accept"]), c.get("decision"), r.returncode, kind, secs,
                      json.dumps(probe.get("evaluations"))])
        print(f"{kind:<12} {cid:<16} {c.get('decision')!s:<10} exit {r.returncode} {secs:6.1f}s evals "
              f"{probe.get('evaluations')}" + (f"   [{'; '.join(x['what'] + ' -> ' + str(x['got'])[:70] for x in bad[:3])}]"
                                               if bad else ""), flush=True)
    budget = {}
    for bid, b in ans["budget_controls"].items():
        if only and b["case"] not in only and bid not in only:
            continue
        if not (fx / b["case"]).exists():
            continue
        gr = G(bid)
        t0 = time.time()
        p = subprocess.run([py, "-B", str(HERE / "budget16.py"), str(ROOT), str(fx / b["case"] / f"{b['case']}.core.toml"),
                            json.dumps(b["budgets"])], capture_output=True, text=True,
                           env=dict(os.environ, MCCORE_CHECKER_ROOT=os.environ.get("MCCORE_CHECKER_ROOT",
                                                                                   str(ROOT / "vendor"))))
        try:
            o = json.loads(p.stdout.strip().splitlines()[-1])
        except Exception:  # noqa: BLE001
            o = {}
            gr.row("helper ran", False, p.stderr[-400:])
        gr.row("status budget", o.get("status") == b["status"], o.get("status"))
        gr.row("never PASS", o.get("decision") not in b["never"], o.get("decision"))
        gr.row("unresolved reported", bool(o.get("unresolved")) == b["unresolved_nonempty"], len(o.get("unresolved") or []))
        gr.row("no established first entry", o.get("first_event") is None, o.get("first_event"))
        kind = "MATCH" if all(x["ok"] for x in gr.rows) else "MISMATCH"
        budget[bid] = {"grade": kind, "seconds": round(time.time() - t0, 2), "rows": gr.rows, "observed": o}
        print(f"{kind:<12} {bid:<16} {o.get('decision')!s:<10} status {o.get('status')} evals {o.get('evaluations')}")
    # metamorphic: the rail0 family must agree on the decision; the witnessed stations are reported with their spread
    fam = ["rail0", "rail_shift", "rail_nx", "rail_py", "rail_pz", "rail_rz30", "rail_r2"]
    meta = {}
    if all(x in results for x in fam):
        ss = {x: (((results[x]["observed"]["events"] or {}).get("volume") or {}).get("pose") or {}).get("s_mm")
              for x in fam}
        vals = [v for v in ss.values() if isinstance(v, (int, float))]
        meta = {"cases": fam, "decisions": {x: results[x]["decision"] for x in fam}, "volume_event_s": ss,
                "spread_mm": (max(vals) - min(vals)) if vals else None,
                "same_decision": len({results[x]["decision"] for x in fam}) == 1}
        print(f"metamorphic rail0 family: same decision {meta['same_decision']}, witness spread {meta['spread_mm']}")
    counts = {}
    for v in list(results.values()) + list(budget.values()):
        counts[v["grade"]] = counts.get(v["grade"], 0) + 1
    summary = {"started": started, "finished": now(), "seal_verified": seal, "cases": len(results),
               "budget_controls": len(budget), "grades": counts, "metamorphic": meta,
               "engine": {"mccore": {f.name: sha(f) for f in sorted((ROOT / "mccore").glob("*.py"))}}}
    (out / "results.json").write_text(json.dumps({"summary": summary, "cases": results, "budget": budget}, indent=1,
                                                 default=str) + "\n")
    md = ["| case | sealed | accepted | observed | exit | grade | seconds | evaluations |",
          "|---|---|---|---|---|---|---|---|"]
    md += [f"| {a} | {b} | {c_} | {d} | {e} | {f_} | {g_} | {h} |" for a, b, c_, d, e, f_, g_, h in table]
    (out / "results.md").write_text("\n".join(md) + "\n")
    print(json.dumps({"grades": counts, "seal_verified": seal}))
    return 0 if not counts.get("MISMATCH") and all(seal.values()) and meta.get("same_decision", True) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
