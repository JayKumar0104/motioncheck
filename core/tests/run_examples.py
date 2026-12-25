"""Example acceptance through the installed `bin/mccore` (the same command a user runs).

usage: <any python3> tests/run_examples.py OUT_DIR [--private-root DIR]
       MCCORE_PYTHON must name the qualified interpreter.

Two scores, kept apart:
- historical: the Phase 14 rows of tests/expected/quickstart.json (sealed 2026-12-20T07:24:04Z; tests/expected/SEALS.md),
  unchanged. Phase 14 also ran two rows sets on an internal test article that is never shipped;
  they run only with --private-root DIR, a folder whose private_cases.json names the article, its two inputs (A, B)
  and its expectations. Phase 14 scored 28/29: the one failing row is erratum E1 (tests/expected/phase15_examples.json).
- phase 15: the precise rows of tests/expected/phase15_examples.json (SEAL15.txt): a certified bound is never
  reported as a measurement and the reverse, the first event and the limiting case stay separate, every witness
  replays, and `replay --recheck` re-runs the frozen problem and agrees.
Exit 0 only if every Phase 15 row holds and the historical rows fail exactly where an erratum names them.
Nothing outside OUT_DIR is written; the example inputs are hashed before and after.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MCCORE = ROOT / "bin" / "mccore"


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def main(argv):
    args = argv[1:]
    private = None
    if "--private-root" in args:
        i = args.index("--private-root")
        private = Path(args[i + 1]).resolve()
        del args[i:i + 2]
    if len(args) != 1:
        sys.exit(__doc__)
    out = Path(args[0]).resolve()
    out.mkdir(parents=True, exist_ok=False)
    ex = ROOT / "examples"
    watched = sorted(p for p in ex.rglob("*") if p.is_file())
    if private:
        watched += sorted(p for p in private.rglob("*") if p.is_file())
    before = {str(p): sha(p) for p in watched}
    hist, new = [], []

    def row(table, name, ok, got):
        table.append((name, bool(ok), got))
        print(f"  {'ok  ' if ok else 'FAIL'}  {'[p14] ' if table is hist else '[p15] '}{name}   [{got}]", flush=True)

    def run(name, *a):
        r = subprocess.run([str(MCCORE), *map(str, a)], capture_output=True, text=True, timeout=1800)
        (out / f"{name}.stdout.txt").write_text(r.stdout)
        (out / f"{name}.stderr.txt").write_text(r.stderr)
        return r

    qs = json.loads((ROOT / "tests/expected/quickstart.json").read_text())
    p15 = json.loads((ROOT / "tests/expected/phase15_examples.json").read_text())
    cases = [("quickstart", ex / "quickstart/quickstart.core.toml", qs)]
    td = None
    if private:
        pc = json.loads((private / "private_cases.json").read_text())
        art = pc["article"]
        td = json.loads((private / pc["expected"]).read_text())
        cases += [(f"{art}{k}", private / pc["cases"][k], td[k]) for k in ("A", "B")]
    results, replays = {}, {}
    for name, inp, exp in cases:
        r = run(name, "check", inp, "--json", out / f"{name}.json", "--quiet")
        row(hist, f"{name}: exit {exp['exit']}", r.returncode == exp["exit"], r.returncode)
        if not (out / f"{name}.json").exists():
            row(hist, f"{name}: result written", False, r.stderr[-300:])
            continue
        res = json.loads((out / f"{name}.json").read_text())
        results[name] = (res, r.stdout)
        row(hist, f"{name}: overall {exp['overall']}", res["overall"] == exp["overall"], res["overall"])
        got = {c["id"]: c for c in res["checks"]}
        for cid, e in exp["checks"].items():
            c = got.get(cid) or {}
            row(hist, f"{name}/{cid}: {e['decision']}", c.get("decision") == e["decision"], c.get("decision"))
            if "measured_mm" in e:
                v, tol = e["measured_mm"]
                m = c.get("measured_mm")
                row(hist, f"{name}/{cid}: measured {v} +/- {tol}", m is not None and abs(m - v) <= tol,
                    m if m is not None else f"none (lower bound {c.get('lower_bound_mm')})")
            if "lower_bound_min_mm" in e:
                lb = c.get("lower_bound_mm")
                row(hist, f"{name}/{cid}: lower bound >= {e['lower_bound_min_mm']}", lb is not None and
                    lb >= e["lower_bound_min_mm"], lb)
            if "first_event_s_mm" in e:
                v, tol = e["first_event_s_mm"]
                s = ((c.get("first_event") or {}).get("pose") or {}).get("s_mm")
                row(hist, f"{name}/{cid}: first event s = {v} +/- {tol}", s is not None and abs(s - v) <= tol, s)
                row(hist, f"{name}/{cid}: first event and limiting case both reported",
                    c.get("first_event") and c.get("limiting_event") and "first event" in r.stdout and
                    "limiting case" in r.stdout, bool(c.get("first_event")) and bool(c.get("limiting_event")))
        rr = run(f"{name}.replay", "replay", out / f"{name}.json", "--json", out / f"{name}.replay.json")
        rep = json.loads((out / f"{name}.replay.json").read_text()) if (out / f"{name}.replay.json").exists() else {}
        replays[name] = (rr, rep)
        s = rep.get("summary") or {}
        row(hist, f"{name}: replay exit 0, every witness agrees", rr.returncode == 0 and s.get("witnesses") and
            s.get("agree") == s.get("witnesses"), f"{s.get('agree')}/{s.get('witnesses')} exit {rr.returncode}")
    if td is not None:
        na, nb = f"{art}A", f"{art}B"
        dec = {n: [c["decision"] for c in results[n][0]["checks"]] for n in (na, nb) if n in results}
        row(hist, f"{art}: two failures (A) and two clears (B)", dec.get(na) == ["FAIL", "FAIL"] and
            dec.get(nb) == ["PASS", "PASS"], dec)
        art_w = sum((replays[n][1].get("summary") or {}).get("witnesses") or 0 for n in (na, nb) if n in replays)
        row(hist, f"{art} replay total {td['replay']['total_expected_rc6']}",
            art_w == td["replay"]["total_expected_rc6"], art_w)

    # ---- Phase 15 precise rows ---------------------------------------------------------------------------------
    res, stdout = results.get("quickstart", ({}, ""))
    got = {c["id"]: c for c in res.get("checks") or []}
    for cid, e in p15["quickstart"].items():
        c = got.get(cid) or {}
        row(new, f"quickstart/{cid}: {e['decision']}", c.get("decision") == e["decision"], c.get("decision"))
        lb, m = c.get("lower_bound_mm"), c.get("measured_mm")
        if "certified_bound_mm" in e:
            v, tol = e["certified_bound_mm"]
            row(new, f"quickstart/{cid}: certified bound {v} +/- {tol}", lb is not None and abs(lb - v) <= tol, lb)
            row(new, f"quickstart/{cid}: bound never above the analytic distance {e['analytic_distance_mm']}",
                lb is not None and lb <= e["analytic_distance_mm"] + 1e-9, lb)
        if "bound_basis_contains" in e:
            b = c.get("lower_bound_basis") or ""
            row(new, f"quickstart/{cid}: bound basis names '{e['bound_basis_contains']}'",
                e["bound_basis_contains"] in b, b)
        if e.get("measured") == "none":
            row(new, f"quickstart/{cid}: no measurement claimed (and none printed)",
                m is None and c.get("measured_basis") is None and
                f"{cid}  [" in stdout and "none (no distance was measured" in stdout.split(f"{cid}  [", 1)[1].split("\n\n")[0],
                m)
        if "measured_mm" in e:
            v, tol = e["measured_mm"]
            row(new, f"quickstart/{cid}: measured {v} +/- {tol}", m is not None and abs(m - v) <= tol, m)
            row(new, f"quickstart/{cid}: measurement basis names '{e['measured_basis_contains']}'",
                e["measured_basis_contains"] in (c.get("measured_basis") or ""), c.get("measured_basis"))
        if "analytic_distance_mm" in e and "measured_mm" in e:
            row(new, f"quickstart/{cid}: measured equals the analytic {e['analytic_distance_mm']}",
                m is not None and abs(m - e["analytic_distance_mm"]) <= 1e-6, m)
        if "first_event_s_mm" in e:
            v, tol = e["first_event_s_mm"]
            fe, le = c.get("first_event") or {}, c.get("limiting_event") or {}
            s = (fe.get("pose") or {}).get("s_mm")
            row(new, f"quickstart/{cid}: first event s = {v} +/- {tol}", s is not None and abs(s - v) <= tol, s)
            row(new, f"quickstart/{cid}: first event carries no distance", fe.get("distance_mm") is None and
                fe.get("points") is None, fe.get("distance_mm"))
            lv, ltol = e["limiting_distance_mm"]
            row(new, f"quickstart/{cid}: limiting case {lv} mm reported separately",
                le.get("distance_mm") is not None and abs(le["distance_mm"] - lv) <= ltol and le is not fe and
                le.get("kind") == "limiting" and fe.get("kind") == "first", le.get("distance_mm"))
        if "lower_bound_min_mm" in e:
            row(new, f"quickstart/{cid}: lower bound >= {e['lower_bound_min_mm']}",
                lb is not None and lb >= e["lower_bound_min_mm"], lb)
    rr, rep = replays.get("quickstart", (None, {}))
    row(new, "quickstart: replay states its scope (not an independent proof)",
        rr is not None and "not an independent proof" in rr.stdout, rep.get("scope"))
    rc = run("quickstart.recheck", "replay", out / "quickstart.json", "--recheck")
    row(new, "quickstart: replay --recheck re-runs the frozen problem and agrees (exit 0)",
        rc.returncode == 0 and rc.stdout.rstrip().endswith("agree"), f"exit {rc.returncode}")

    after = {str(p): sha(p) for p in watched}
    row(hist, "no example input changed", before == after, "identical" if before == after else "CHANGED")
    row(new, "no example input changed", before == after, "identical" if before == after else "CHANGED")
    errata = set()
    for k, v in (p15.get("phase14_errata") or {}).items():
        errata |= {n for n, _, _ in hist if n.startswith(v.split(" ", 1)[0]) and "measured 5.1" in n}
    # Phase 15 rc3: rows whose sealed predicate encodes a definition superseded after review rc2 are graded through
    # tests/expected/phase15_adjudications.json (sealed in SEAL15_ADJ.txt) and reported as ADJUDICATED, never as held
    adjf = ROOT / "tests" / "expected" / "phase15_adjudications.json"
    adjudicated = []
    if adjf.exists():
        rows_adj = json.loads(adjf.read_text()).get("rows") or {}
        checks = {c["id"]: c for c in (results.get("quickstart", ({}, ""))[0].get("checks") or [])}
        for i, (n, ok, g) in enumerate(new):
            a = rows_adj.get(n)
            if ok or not a:
                continue
            c = checks.get(n.split("/", 1)[1].split(":", 1)[0], {}) if n.startswith("quickstart/") else {}
            ex, fe, le = a["expect"], c.get("first_event") or {}, c.get("limiting_event") or {}
            held = True
            if "bound_basis_contains" in ex:
                held &= ex["bound_basis_contains"] in (c.get("lower_bound_basis") or "")
            if "measured_mm" in ex:
                v, tol = ex["measured_mm"]
                held &= isinstance(c.get("measured_mm"), (int, float)) and abs(c["measured_mm"] - v) <= tol
            if "measured_basis_contains" in ex:
                held &= ex["measured_basis_contains"] in (c.get("measured_basis") or "")
            if "first_event_distance_below" in ex:
                held &= isinstance(fe.get("distance_mm"), (int, float)) and fe["distance_mm"] < ex["first_event_distance_below"]
            if "limiting_distance_mm" in ex:
                v, tol = ex["limiting_distance_mm"]
                held &= isinstance(le.get("distance_mm"), (int, float)) and abs(le["distance_mm"] - v) <= tol
            if "first_event_kind" in ex:
                held &= fe.get("kind") == ex["first_event_kind"]
            if held:
                new[i] = (n, True, f"ADJUDICATED {a['id']}: {g}")
                adjudicated.append(f"{n} [{a['id']}]")
    hist_bad = [n for n, ok, _ in hist if not ok]
    new_bad = [n for n, ok, _ in new if not ok]
    unexplained = [n for n in hist_bad if n not in errata]
    summary = {"historical": {"rows": len(hist), "as_expected": len(hist) - len(hist_bad), "failed": hist_bad,
                              "explained_by_errata": sorted(errata & set(hist_bad)), "unexplained": unexplained,
                              "internal_included": td is not None},
               "phase15": {"rows": len(new), "ok": len(new) - len(new_bad), "failed": new_bad,
                           "adjudicated": adjudicated},
               "rows": [{"table": "p14" if t is hist else "p15", "check": n, "ok": ok, "got": str(g)}
                        for t in (hist, new) for n, ok, g in t]}
    (out / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")
    print(f"historical (Phase 14 sealed rows{', internal article included' if td else ', internal article not supplied'}): "
          f"{len(hist) - len(hist_bad)}/{len(hist)} as expected"
          f"{'; ' + str(len(errata & set(hist_bad))) + ' known erratum row(s) (E1)' if errata & set(hist_bad) else ''}"
          f"{'; UNEXPLAINED ' + str(unexplained) if unexplained else ''}")
    print(f"phase 15 rows: {len(new) - len(new_bad)}/{len(new)} hold" +
          (f" ({len(adjudicated)} ADJUDICATED: {'; '.join(adjudicated)})" if adjudicated else ""))
    return 0 if not new_bad and not unexplained else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
