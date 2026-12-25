"""Run the analytic controls and the sensor-cartridge example through bin/mccore and grade them against the sealed
answers (answers.json, sealed in SEAL.txt before the first product run; never edited to match the engine).

usage: <any python3> tests/analytic/run_analytic.py OUT_DIR [CASE ...]
  MCCORE_PYTHON must name the qualified interpreter (it also runs make_analytic.py and make_cartridge.py).
  Writes OUT_DIR/fixtures (generated cases), OUT_DIR/runs (results, stdout/stderr, replays), OUT_DIR/results.json and
  OUT_DIR/results.md. Exit 0 when nothing is graded MISMATCH (TIE, CONSERVATIVE and ERRATUM grades are listed;
  ERRATUM = a documented correction of an over-specified reason expectation, ERRATA.md / errata.json).
  Phase 15 lead adjudications (adjudications.json / ADJUDICATIONS.md, sealed in SEAL_LEAD.txt; W3's sealed files are
  not edited): ADJUDICATED = graded under a stated product definition (D-L11 first-event level) or reason change;
  LIMITATION = a documented engine limitation (L2). Neither is ever reported as MATCH.
"""
from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
MCCORE = ROOT / "bin" / "mccore"
EXAMPLE = ROOT / "examples" / "cartridge"
TOL = 1e-6
EXIT_OF = {"PASS": 0, "FAIL": 1, "UNDECIDED": 3}


def now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def leaf(name):
    return str(name or "").split(":", 1)[-1].rsplit("/", 1)[-1]


def run(args, out, name):
    t = now()
    r = subprocess.run([str(MCCORE), *map(str, args)], capture_output=True, text=True, timeout=1800)
    (out / f"{name}.stdout.txt").write_text(r.stdout)
    (out / f"{name}.stderr.txt").write_text(r.stderr)
    return r, t


def close(a, b, tol=TOL):
    return isinstance(a, (int, float)) and isinstance(b, (int, float)) and abs(a - b) <= tol


class Grade:
    def __init__(self, cid):
        self.cid, self.rows, self.kind = cid, [], None

    def row(self, what, ok, got, exp=None, soft=False):
        self.rows.append({"what": what, "ok": bool(ok), "got": got, "expected": exp, "soft": soft})
        return ok


def grade_check(g, cid, exp, got, stdout):
    """Grade one check of an evaluated result. Returns the decision category for this check."""
    dec = got.get("decision")
    cat = "MATCH" if dec == exp["decision"] else (
        "TIE" if dec == exp.get("tie_alternative") else
        "CONSERVATIVE" if dec == exp.get("conservative_alternative") else "MISMATCH")
    g.row(f"{cid}: decision {exp['decision']}", cat == "MATCH", dec, exp["decision"], soft=cat in ("TIE", "CONSERVATIVE"))
    m = got.get("measured_mm")
    if exp.get("measured_mm") is not None:
        g.row(f"{cid}: measured {exp['measured_mm']}", close(m, exp["measured_mm"]), m, exp["measured_mm"])
    lb = got.get("lower_bound_mm")
    if "lower_bound_mm" in exp and exp["lower_bound_mm"] is not None and exp["decision"] != "FAIL":
        g.row(f"{cid}: lower bound {exp['lower_bound_mm']}", close(lb, exp["lower_bound_mm"]), lb, exp["lower_bound_mm"])
    if exp.get("lower_bound_max_mm") is not None and lb is not None:
        g.row(f"{cid}: lower bound sound (<= {exp['lower_bound_max_mm']} + 1e-6)", lb <= exp["lower_bound_max_mm"] + TOL,
              lb, exp["lower_bound_max_mm"])
    if exp.get("lower_bound_min_mm") is not None:
        g.row(f"{cid}: lower bound >= {exp['lower_bound_min_mm']}", isinstance(lb, (int, float)) and
              lb >= exp["lower_bound_min_mm"], lb, exp["lower_bound_min_mm"])
    codes = [r.get("code") for r in got.get("reasons") or []]
    if exp.get("reasons_any") and dec == exp["decision"]:
        g.row(f"{cid}: reason in {exp['reasons_any']}", any(c in exp["reasons_any"] for c in codes), codes,
              exp["reasons_any"])
    fe, le = got.get("first_event"), got.get("limiting_event")
    efe = exp.get("first_event", "absent") if "first_event" in exp else "n/a"
    if isinstance(efe, dict):
        s = ((fe or {}).get("pose") or {}).get("s_mm")
        br = ((fe or {}).get("pose") or {}).get("bracket_mm") or []
        if fe is None and exp.get("first_event_optional"):
            g.row(f"{cid}: first event (optional) not reported", True, None, "optional")
        else:
            pair = [leaf((fe or {}).get("member_a")), leaf((fe or {}).get("member_b"))]
            g.row(f"{cid}: first event pair {efe['pair']}", pair == efe["pair"], pair, efe["pair"])
            lo, hi = efe["s_star_mm"] - TOL, efe["s_star_mm"] + efe["window_mm"] + TOL
            g.row(f"{cid}: first event s in [{efe['s_star_mm']:.6f}, +0.002]", isinstance(s, (int, float)) and
                  lo <= s <= hi, s, [round(lo, 7), round(hi, 7)])
            g.row(f"{cid}: first event bracket contains s*", len(br) == 2 and br[0] - TOL <= efe["s_star_mm"] <= br[1] + TOL,
                  br, efe["s_star_mm"])
            if efe.get("adjudication") == "D-L14":
                fl = got.get("floor_mm", 0) - got.get("band_mm", 0) - got.get("guard_mm", 0)
                dd = (fe or {}).get("distance_mm")
                g.row(f"{cid}: first event distance below the FAIL line (D-L14)",
                      isinstance(dd, (int, float)) and dd < fl + 1e-12, dd, round(fl, 9))
            else:
                g.row(f"{cid}: first event carries no distance", (fe or {}).get("distance_mm") is None,
                      (fe or {}).get("distance_mm"), None)
    elif efe is None:
        g.row(f"{cid}: no first event", fe is None, fe, None)
    el = exp.get("limiting")
    if el:
        pair = [leaf((le or {}).get("member_a")), leaf((le or {}).get("member_b"))]
        g.row(f"{cid}: limiting pair {el['pair']}", pair == el["pair"], pair, el["pair"])
        g.row(f"{cid}: limiting distance {el['distance_mm']}", close((le or {}).get("distance_mm"), el["distance_mm"]),
              (le or {}).get("distance_mm"), el["distance_mm"])
        pose = (le or {}).get("pose")
        s = pose.get("s_mm") if isinstance(pose, dict) else None
        lo, hi = el["s_range_mm"]
        g.row(f"{cid}: limiting pose s in [{lo}, {hi}]", isinstance(s, (int, float)) and lo - TOL <= s <= hi + TOL, s,
              el["s_range_mm"])
    if isinstance(efe, dict) and el and fe is not None:
        g.row(f"{cid}: first event and limiting case printed separately",
              "first event:" in stdout and "limiting case:" in stdout, None, None)
    return cat


def grade_case(cid, exp, out, fixtures_dir):
    g = Grade(cid)
    inp = fixtures_dir / cid / f"{cid}.core.toml"
    res_p = out / f"{cid}.json"
    r, t = run(["check", inp, "--json", res_p, "--quiet"], out, cid)
    g.started = t
    g.exit = r.returncode
    cats = []
    if exp["exit"] == 2:
        rf = exp["refusal"]
        first_line = (r.stderr.strip().splitlines() or [""])[0]
        g.row("exit 2 (refused)", r.returncode == 2, r.returncode, 2)
        g.row(f"refusal code {rf['code']}", first_line.startswith(rf["code"] + ":"), first_line[:120], rf["code"])
        g.row(f"message contains {rf['message_contains']!r}", rf["message_contains"] in r.stderr, None,
              rf["message_contains"])
        g.row("no result written", not res_p.exists(), res_p.exists(), False)
        cats.append("MATCH" if all(x["ok"] for x in g.rows) else "MISMATCH")
        g.kind = cats[0]
        return g, None
    if not res_p.exists():
        g.row("result written", False, r.stderr[-400:], True)
        g.kind = "MISMATCH"
        return g, None
    res = json.loads(res_p.read_text())
    got = {c["id"]: c for c in res.get("checks") or []}
    for k, e in exp["checks"].items():
        c = got.get(k)
        if c is None:
            g.row(f"{k}: present", False, None, k)
            cats.append("MISMATCH")
            continue
        cats.append(grade_check(g, k, e, c, r.stdout))
        g.row(f"{k}: domain inside = {e['domain_inside']}", res["domain"]["inside"] == e["domain_inside"],
              res["domain"]["inside"], e["domain_inside"], soft=cats[-1] in ("TIE", "CONSERVATIVE"))
    alt_exits = {exp["exit"]}
    for e in exp["checks"].values():
        for k in ("tie_alternative", "conservative_alternative"):
            if e.get(k) and len(exp["checks"]) == 1:
                alt_exits.add(EXIT_OF[e[k]])
    g.row(f"exit {exp['exit']}", r.returncode == exp["exit"], r.returncode, exp["exit"],
          soft=r.returncode in alt_exits and r.returncode != exp["exit"])
    hard_bad = [x for x in g.rows if not x["ok"] and not x["soft"]]
    if hard_bad or "MISMATCH" in cats:
        g.kind = "MISMATCH"
    elif "CONSERVATIVE" in cats:
        g.kind = "CONSERVATIVE"
    elif "TIE" in cats:
        g.kind = "TIE"
    else:
        g.kind = "MATCH"
    return g, res


def replay(out, cid):
    rp = out / f"{cid}.replay.json"
    r, t = run(["replay", out / f"{cid}.json", "--json", rp], out, f"{cid}.replay")
    rep = json.loads(rp.read_text()) if rp.exists() else {}
    s = rep.get("summary") or {}
    return {"exit": r.returncode, "witnesses": s.get("witnesses"), "agree": s.get("agree"),
            "disagree": s.get("disagree"), "not_replayable": s.get("not_replayable"), "started": t}


def engine_hashes():
    """Identity of the engine that was graded (source tree or built distribution layout)."""
    pkg = next((p for p in (ROOT / "mccore", ROOT / "src" / "mccore") if p.is_dir()), None)
    vend = next((p for p in (ROOT / "vendor" / "motioncheck", ROOT / "src" / "vendor" / "motioncheck",
                             Path(os.environ.get("MCCORE_CHECKER_ROOT", "/nonexistent")) / "motioncheck") if p.is_dir()),
                None)
    files = ([MCCORE] + (sorted(pkg.glob("*.py")) + sorted(pkg.glob("*.json")) if pkg else []) +
             (sorted(vend.glob("*.py")) if vend else []))
    h = hashlib.sha256()
    for f in files:
        h.update(f.name.encode() + b"\0" + f.read_bytes())
    return {"files": len(files), "sha256": h.hexdigest(), "package": str(pkg), "checker": str(vend),
            "mccore": {f.name: sha(f) for f in sorted(pkg.glob("*.py"))} if pkg else {}}


def apply_definitions(ans, adj):
    """D-L11: the first event of a move is the first pose definitely below the FAIL line. Where the sealed expectation
    gives both crossings (s_star_mm at floor - band, s_fail_line_mm at the FAIL line), the expected station is
    s_fail + (s_fail - s_star) * (u + 1e-9) / guard; where s_fail_line_mm is null, a first event must be absent.
    Returns (adjudicated answers, set of case ids / cartridge entries whose expectations changed)."""
    ans = copy.deepcopy(ans)
    changed = set()
    defs = {d.get("id"): d for d in (adj or {}).get("definition", [])}
    if "D-L14" in defs:
        # Phase 15 rc3 (review rc2 C-D): the expected station is the sealed crossing of the FAIL line itself, and the
        # event carries its exact distance (graded as "below the FAIL line")
        def walk14(x, owner):
            if isinstance(x, dict):
                fe = x.get("first_event")
                if isinstance(fe, dict) and "s_star_mm" in fe and "s_fail_line_mm" in fe:
                    if fe["s_fail_line_mm"] is None:
                        x["first_event"] = None
                        x.pop("first_event_optional", None)
                    else:
                        fe["s_star_mm_sealed"] = fe["s_star_mm"]
                        fe["s_star_mm"] = fe["s_fail_line_mm"]
                        fe["adjudication"] = "D-L14"
                    changed.add(owner)
                for v in x.values():
                    walk14(v, owner)
            elif isinstance(x, list):
                for v in x:
                    walk14(v, owner)
        for cid, exp in ans.get("cases", {}).items():
            walk14(exp, cid)
        for name, exp in (ans.get("cartridge", {}).get("core") or {}).items():
            walk14(exp, "cartridge:" + name)
        return ans, changed
    for d in (adj or {}).get("definition", []):
        if d.get("id") != "D-L11":
            continue
        u, g = d["u_mm"], d["guard_mm"]

        def walk(x, owner):
            if isinstance(x, dict):
                fe = x.get("first_event")
                if isinstance(fe, dict) and "s_star_mm" in fe and "s_fail_line_mm" in fe:
                    if fe["s_fail_line_mm"] is None:
                        x["first_event"] = None              # graded as "no first event"
                        x.pop("first_event_optional", None)
                    else:
                        ss, sf = fe["s_star_mm"], fe["s_fail_line_mm"]
                        fe["s_star_mm_sealed"] = ss
                        fe["s_star_mm"] = sf + (sf - ss) * (u + 1e-9) / g
                        fe["adjudication"] = "D-L11"
                    changed.add(owner)
                for k, v in x.items():
                    walk(v, owner)
            elif isinstance(x, list):
                for v in x:
                    walk(v, owner)
        for cid, exp in ans.get("cases", {}).items():
            walk(exp, cid)
        for name, exp in (ans.get("cartridge", {}).get("core") or {}).items():
            walk(exp, "cartridge:" + name)
    return ans, changed


def apply_adjudications(gr, adj, changed):
    """Reason (L*) and limitation entries of adjudications.json; relabel cases graded under D-L11."""
    used, lim = [], []
    for e in (adj or {}).get("reason", []):
        if e["case"] != gr.cid:
            continue
        for r in gr.rows:
            got = r["got"] if isinstance(r["got"], list) else [r["got"]]
            if not r["ok"] and r["what"].startswith(e["row"]) and any(x in e["accept_any"] for x in got):
                r["ok"], r["adjudication"] = True, e["id"]
                used.append(e["id"])
    for e in (adj or {}).get("limitation", []):
        if e["case"] != gr.cid:
            continue
        for r in gr.rows:
            got = r["got"] if isinstance(r["got"], list) else [r["got"]]
            if not r["ok"] and any(r["what"].startswith(w) for w in e["rows"]) and \
                    any(x in e["accept_any"] for x in got):
                r["ok"], r["adjudication"] = True, e["id"]
                lim.append(e["id"])
    open_ = [r for r in gr.rows if not r["ok"] and not r["soft"]]
    if lim and not open_:
        gr.kind = "LIMITATION"
    elif (used or gr.cid in changed) and not open_ and gr.kind in ("MATCH", "MISMATCH", "ERRATUM"):
        gr.kind = "ADJUDICATED" if (used or gr.kind != "ERRATUM") else gr.kind
    return used + lim


def apply_errata(gr, errata):
    """Documented corrections (ERRATA.md) to over-specified reason expectations only; the case is graded ERRATUM."""
    used = []
    for e in errata:
        if e["case"] != gr.cid:
            continue
        for r in gr.rows:
            got = r["got"] if isinstance(r["got"], list) else [r["got"]]
            if not r["ok"] and r["what"].startswith(e["row"]) and any(x in e["accept_any"] for x in got):
                r["ok"], r["erratum"] = True, e["id"]
                used.append(e["id"])
    if used and not [r for r in gr.rows if not r["ok"] and not r["soft"]]:
        gr.kind = "ERRATUM"
    return used


def main(argv):
    out = Path(argv[1]).resolve()
    only = set(argv[2:])
    py = os.environ.get("MCCORE_PYTHON")
    if not py:
        sys.exit("set MCCORE_PYTHON to the qualified interpreter")
    out.mkdir(parents=True, exist_ok=False)
    ans = json.loads((HERE / "answers.json").read_text())
    seal = (HERE / "SEAL.txt").read_text().split()
    seal_ok = {n: sha(HERE / n) == h for h, n in zip(seal[0:4:2], seal[1:4:2])}
    if (HERE / "SEAL_LEAD.txt").exists():
        ls = (HERE / "SEAL_LEAD.txt").read_text().split()
        seal_ok.update({n: sha(HERE / n) == h for h, n in zip(ls[0:4:2], ls[1:4:2])})
    errata = json.loads((HERE / "errata.json").read_text())["errata"] if (HERE / "errata.json").exists() else []
    adj = json.loads((HERE / "adjudications.json").read_text()) if (HERE / "adjudications.json").exists() else {}
    ans, adj_changed = apply_definitions(ans, adj)
    started = now()
    fx = out / "fixtures"
    g = subprocess.run([py, "-B", str(HERE / "make_analytic.py"), str(fx), *sorted(only)], capture_output=True, text=True)
    if g.returncode:
        sys.exit("fixture generation failed:\n" + g.stderr[-2000:])
    fixtures = json.loads((fx / "FIXTURES.json").read_text())
    runs = out / "runs"
    runs.mkdir()
    results, table = {}, []

    def same_dims(a, b):
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            return abs(a - b) <= 1e-9
        if isinstance(a, list) and isinstance(b, list):
            return len(a) == len(b) and all(same_dims(x, y) for x, y in zip(a, b))
        if isinstance(a, dict) and isinstance(b, dict):
            return set(a) == set(b) and all(same_dims(a[k], b[k]) for k in a)
        return a == b

    for cid, exp in ans["cases"].items():
        if only and cid not in only:
            continue
        gr, res = grade_case(cid, exp, runs, fx)
        gr.row("generator dims equal the sealed dims", same_dims(fixtures[cid]["dims"], exp["dims"]),
               fixtures[cid]["dims"], exp["dims"])
        if not gr.rows[-1]["ok"]:
            gr.kind = "MISMATCH"
        else:
            apply_errata(gr, errata)
            apply_adjudications(gr, adj, adj_changed)
        rep = replay(runs, cid) if res is not None else None
        results[cid] = {"grade": gr.kind, "exit": gr.exit, "started": gr.started, "rows": gr.rows, "replay": rep,
                        "observed": None if res is None else {
                            c["id"]: {k: c.get(k) for k in ("decision", "measured_mm", "lower_bound_mm", "first_event",
                                                            "limiting_event")} | {
                                "reasons": [x.get("code") for x in c.get("reasons") or []]}
                            for c in res.get("checks") or []}}
        for k, e in (exp["checks"] or {"-": None}).items():
            o = ((results[cid]["observed"] or {}).get(k) or {})
            table.append([cid, k, (e or {}).get("decision", "refused") if e else "refused (exit 2)",
                          o.get("decision", "refused" if gr.exit == 2 else "-"), exp["exit"], gr.exit,
                          o.get("measured_mm"), o.get("lower_bound_mm"), gr.kind])
        bad = [x for x in gr.rows if not x["ok"]]
        print(f"{gr.kind:<12} {cid:<22} exit {gr.exit} (expected {exp['exit']})" +
              (f"   [{'; '.join(x['what'] + ' -> ' + str(x['got'])[:80] for x in bad[:3])}]" if bad else ""), flush=True)
    # ---- metamorphic: decisions invariant under rigid relocation/rotation (none of these values is on a line)
    meta = []

    def decs(cid):
        o = (results.get(cid) or {}).get("observed") or {}
        return {k: v["decision"] for k, v in o.items()}
    groups = [("line4 relocation/rotation", ["origin4", "shift4", "rot4", "rot90_4", "rotshift4"]),
              ("interior collision (shift, rotation, far, x10)", ["mv_interior", "mv_shift", "mv_rot", "ood_move_fail",
                                                                  "mv_scale10"]),
              ("thin plate 0.0101 rotated", ["thin_0101", "thin_rot_0101"]),
              ("thin plate 0.0099 rotated", ["thin_0099", "thin_rot_0099"])]
    for name, ids in groups:
        if all(i in results for i in ids):
            ref = decs(ids[0])
            ok = all(set(decs(i).values()) == set(ref.values()) if i == "mv_scale10" else decs(i) == ref for i in ids)
            meta.append({"group": name, "cases": ids, "decisions": {i: decs(i) for i in ids}, "invariant": ok})
    if all(i in results for i in ("origin4", "pl_above", "pl_below", "fl_below", "fl_above")):
        single = [decs(i)["gap"] for i in ("pl_above", "pl_below", "fl_below", "fl_above")]
        meta.append({"group": "line4 single-case inputs equal origin4 checks", "invariant":
                     single == [decs("origin4")[f"g{j}"] for j in range(4)], "decisions": single})
    if all(i in results for i in ("mv_interior", "mv_shift", "mv_rot", "ood_move_fail")):
        ss = {i: ((results[i]["observed"]["move"].get("first_event") or {}).get("pose") or {}).get("s_mm")
              for i in ("mv_interior", "mv_shift", "mv_rot", "ood_move_fail")}
        vals = [v for v in ss.values() if isinstance(v, (int, float))]
        meta.append({"group": "interior first-event station invariant (within the 0.002 bracket)", "first_event_s": ss,
                     "invariant": len(vals) == 4 and max(vals) - min(vals) <= 0.002 + TOL})
    for m in meta:
        print(f"{'ok  ' if m['invariant'] else 'BAD '} metamorphic: {m['group']}")
    # ---- the sensor-cartridge example through bin/mccore (core side)
    cart = {}
    if not only:
        before = {p.name: sha(p) for p in sorted(EXAMPLE.glob("*")) if p.is_file()}
        cex = ans["cartridge"]["core"]
        cdir = out / "cartridge"
        cdir.mkdir()
        for name, inp in (("revA", "cartridge_revA.core.toml"), ("revB", "cartridge_revB.core.toml"),
                          ("borderline", "cartridge_borderline.core.toml")):
            e = cex[name]
            gr = Grade(name)
            r, t = run(["check", EXAMPLE / inp, "--json", cdir / f"{name}.json", "--quiet"], cdir, name)
            res = json.loads((cdir / f"{name}.json").read_text()) if (cdir / f"{name}.json").exists() else {}
            gr.row(f"exit {e['exit']}", r.returncode == e["exit"], r.returncode, e["exit"])
            gr.row(f"overall {e['overall']}", res.get("overall") == e["overall"], res.get("overall"), e["overall"])
            got = {c["id"]: c for c in res.get("checks") or []}
            for k, ce in e["checks"].items():
                ce = {"domain_inside": True, **ce}
                grade_check(gr, k, ce, got.get(k) or {}, r.stdout)
                if ce.get("pair"):
                    le = (got.get(k) or {}).get("limiting_event") or {}
                    pair = [leaf(le.get("member_a")), leaf(le.get("member_b"))]
                    gr.row(f"{k}: limiting pair {ce['pair']}", pair == ce["pair"], pair, ce["pair"])
            rep = replay(cdir, name) if res else {}
            gr.row("replay exit 0, every witness agrees", rep.get("exit") == 0 and rep.get("witnesses") and
                   rep.get("agree") == rep.get("witnesses"), rep, e["replay"])
            bad = [x for x in gr.rows if not x["ok"]]
            grade = "MISMATCH" if bad else ("ADJUDICATED" if "cartridge:" + name in adj_changed else "MATCH")
            cart[name] = {"grade": grade, "started": t, "exit": r.returncode, "rows": gr.rows, "replay": rep}
            print(f"{cart[name]['grade']:<12} cartridge {name:<12} exit {r.returncode}" +
                  (f"   [{'; '.join(x['what'] + ' -> ' + str(x['got'])[:80] for x in bad[:4])}]" if bad else ""))
        after = {p.name: sha(p) for p in sorted(EXAMPLE.glob("*")) if p.is_file()}
        cart["inputs_unchanged"] = before == after
        regen = out / "cartridge_regen"
        rg = subprocess.run([py, "-B", str(EXAMPLE / "make_cartridge.py"), "--out", str(regen)], capture_output=True,
                            text=True)
        cart["step_reproducible"] = rg.returncode == 0 and all(
            sha(regen / n) == sha(EXAMPLE / n) for n in ("cartridge_revA.step", "cartridge_revB.step"))
        cart["inputs_reproducible"] = rg.returncode == 0 and all(
            sha(regen / n) == sha(EXAMPLE / n) for n in ("cartridge_revA.core.toml", "cartridge_revB.core.toml",
                                                         "cartridge_borderline.core.toml"))
        print(f"cartridge: inputs unchanged {cart['inputs_unchanged']}, STEP bytes reproducible "
              f"{cart['step_reproducible']}, core inputs reproducible {cart['inputs_reproducible']}")
    counts = {}
    for v in results.values():
        counts[v["grade"]] = counts.get(v["grade"], 0) + 1
    summary = {"started": started, "finished": now(), "seal_verified": seal_ok, "engine": engine_hashes(),
               "cases": len(results), "grades": counts, "metamorphic": meta,
               "cartridge": {k: (v if not isinstance(v, dict) else {"grade": v["grade"], "exit": v["exit"],
                                                                     "replay": v["replay"]}) for k, v in cart.items()}}
    (out / "results.json").write_text(json.dumps({"summary": summary, "cases": results, "cartridge": cart}, indent=1,
                                                 default=str) + "\n")

    def f(x):
        return "-" if x is None else (f"{x:.6f}" if isinstance(x, float) else str(x))
    md = ["| case | check | expected | observed | exit exp/obs | measured | lower bound | grade |", "|---|---|---|---|---|---|---|---|"]
    md += [f"| {a} | {b} | {c} | {d} | {e}/{g_} | {f(h)} | {f(i)} | {j} |" for a, b, c, d, e, g_, h, i, j in table]
    (out / "results.md").write_text("\n".join(md) + "\n")
    print(json.dumps({"grades": counts, "metamorphic_ok": all(m["invariant"] for m in meta),
                      "cartridge": {k: v["grade"] for k, v in cart.items() if isinstance(v, dict)},
                      "seal_verified": seal_ok}))
    bad = counts.get("MISMATCH", 0) + sum(1 for v in cart.values() if isinstance(v, dict) and
                                          v["grade"] not in ("MATCH", "ADJUDICATED"))
    return 0 if not bad and all(m["invariant"] for m in meta) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
