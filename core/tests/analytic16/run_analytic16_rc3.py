"""Run rc3 addendum (cases16_rc3.py, answers16_rc3.json, sealed in SEAL16_RC3.txt; review rc2 C2, C3, C4 and the plain-
replay boundary). The acceptance keys come only from the answers; see derive16_rc3.py for their meaning.
usage: <any python3> tests/analytic16/run_analytic16_rc3.py OUT_DIR [CASE ...]   (MCCORE_PYTHON: qualified interpreter)
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_analytic16 as R16  # noqa: E402

NUM = r"-?\d+(?:\.\d+)?(?:e[-+]?\d+)?"
DEPTH = ("mm deep", "overlapping by less than", "penetration resolution deep")


def walk(x, path=""):
    if isinstance(x, dict):
        for k, v in x.items():
            yield from walk(v, f"{path}.{k}")
    elif isinstance(x, list):
        for i, v in enumerate(x):
            yield from walk(v, f"{path}[{i}]")
    else:
        yield path, x


def main(argv):
    out = Path(argv[1]).resolve()
    only = set(argv[2:])
    py = os.environ.get("MCCORE_PYTHON")
    if not py:
        sys.exit("set MCCORE_PYTHON to the qualified interpreter")
    out.mkdir(parents=True, exist_ok=False)
    seal = {}
    for line in (HERE / "SEAL16_RC3.txt").read_text().splitlines():
        p = line.split()
        if len(p) == 2 and len(p[0]) == 64:
            seal[p[1]] = R16.sha(HERE / p[1]) == p[0]
    ans = json.loads((HERE / "answers16_rc3.json").read_text())
    fx = out / "fixtures"
    gen = subprocess.run([py, "-B", str(HERE / "make_analytic16_rc3.py"), str(fx), *sorted(only)], capture_output=True,
                         text=True)
    if gen.returncode:
        sys.exit("fixture generation failed:\n" + gen.stderr[-2000:])
    runs = out / "runs"
    runs.mkdir()
    results = {}
    for cid, a in ans["cases"].items():
        if only and cid not in only:
            continue
        g = R16.G(cid)
        res_p = runs / f"{cid}.json"
        r, secs = R16.run(["check", fx / cid / f"{cid}.core.toml", "--json", res_p], runs, cid)
        js = json.loads(res_p.read_text()) if res_p.exists() else {}
        c = (js.get("checks") or [{}])[0]
        g.row("result written", res_p.exists())
        block = r.stdout.split(f"{c.get('id')}  [", 1)[-1].split("\n\n", 1)[0]
        lines = [x.strip() for x in block.splitlines()]
        g.row(f"decision {a['decision']} (accepted {a['accept']})", c.get("decision") in a["accept"], c.get("decision"))
        g.row(f"exit in {a['accept_exit']}", r.returncode in a["accept_exit"], r.returncode)
        if c.get("decision") == "UNDECIDED" and a.get("undecided_reasons_any"):
            codes = {x.get("code") for x in c.get("reasons") or [] if isinstance(x, dict)}
            g.row(f"UNDECIDED with a reason in {a['undecided_reasons_any']}", codes & set(a["undecided_reasons_any"]),
                  sorted(c for c in codes if c))
        if a.get("no_depth_claim"):
            txt = json.dumps(c) + "\n" + block
            bad = [d for d in DEPTH if d in txt]
            g.row("no depth claim for an overlap (text and record)", not bad, bad)
        if a.get("sub_cutoff_mm3") is not None:
            v = a["sub_cutoff_mm3"]
            vol = (c.get("events") or {}).get("volume") or {}
            if str(c.get("route")) == "motion.clearance":
                ok = (vol.get("counts_as_interference") is False and
                      abs((vol.get("common_volume_mm3") or 0) - v) <= 0.005 * v)
                g.row(f"static: sub-cutoff volume {v!r} disclosed, not counted", ok, vol.get("common_volume_mm3"))
            else:
                hits = [x for p, x in walk(c) if "sub_cutoff" in p.rsplit(".", 1)[-1] and "mm3" in p and
                        isinstance(x, (int, float)) and 0 < x <= v * 1.005]
                g.row(f"move: sub-cutoff volume in (0, {v!r}] disclosed", bool(hits), hits[:3])
        if a.get("volume_mm3") is not None:
            v = a["volume_mm3"]
            vols = [e.get("overlap_mm3") for e in c.get("interference_events") or []] + \
                [((c.get("events") or {}).get("volume") or {}).get("common_volume_mm3")]
            ok = any(isinstance(x, (int, float)) and abs(x - v) <= 0.005 * v for x in vols)
            g.row(f"FAIL with a volume within 0.5% of {v!r}", ok and c.get("decision") == "FAIL", vols)
        for key in ("contact", "contact_optional"):
            if key in a:
                k = a[key]
                ev = (c.get("events") or {}).get("contact")
                if key == "contact":
                    g.row("contact event reported", bool(ev), ev)
                    g.row("contact event line printed", any(x.startswith("contact event:") for x in lines))
                if ev:
                    pz = ev.get("pose") if isinstance(ev.get("pose"), dict) else {}
                    s = pz.get("s_mm")
                    lo, hi = k["witness_range_mm"]
                    g.row(f"contact witness in [{lo}, {hi}]", isinstance(s, (int, float)) and lo <= s <= hi, s)
                    br = pz.get("bracket_mm") or [None, None]
                    if ev.get("established"):
                        g.row(f"established contact bracket lower end <= {k['lower_end_at_most_mm']!r}",
                              isinstance(br[0], (int, float)) and br[0] <= k["lower_end_at_most_mm"] + 1e-12, br)
                        g.row("established contact bracket encloses the witness",
                              isinstance(br[0], (int, float)) and br[0] <= s <= br[1], br)
        if a.get("witness_open_mm"):
            lo, hi = a["witness_open_mm"]
            pz = ((c.get("events") or {}).get("volume") or {}).get("pose")
            ws = [pz.get("s_mm") if isinstance(pz, dict) else None] + \
                [e.get("first_interpenetrating_s_mm") for e in c.get("interference_events") or []
                 if e.get("first_interpenetrating_s_mm") is not None]
            ws = [x for x in ws if isinstance(x, (int, float))]
            g.row(f"volume witness in ({lo}, {hi})", bool(ws) and all(lo < x < hi for x in ws), ws)
        if a.get("witness_above_cutoff_printed"):
            got = []
            for x in lines:
                if x.startswith(("first event:", "earliest event:", "volume event:", "interference:",
                                 "- positive-volume interference")):
                    got += [float(m.group(2)) for m in
                            re.finditer(r"common volume (at least )?(" + NUM + r") mm3", x)]
            g.row("every printed witness volume reads back above 1e-9", bool(got) and all(v > 1e-9 for v in got), got)
        if a.get("source_consistent"):
            views = [((c.get("events") or {}).get("volume") or {})] + list(c.get("interference_events") or []) + \
                [c.get("earliest_event") or {}, c.get("first_event") or {}]
            bases = {str(v.get("volume_basis") or "kernel").startswith("kernel") for v in views
                     if v.get("common_volume_mm3") is not None or v.get("overlap_mm3") is not None}
            g.row("one witness source across the record's views", len(bases) <= 1, bases)
            if bases == {False}:
                kl = [x for x in lines if "kernel common volume" in x]
                g.row("a translated-copy witness is never printed as a kernel reading", not kl, kl[:2])
        if a.get("action_digits"):
            act = c.get("action") or ""
            long_ = [m.group(0) for m in re.finditer(r"\d+\.(\d+)", act) if len(m.group(1)) > 9]
            g.row("action line without more than 9 decimals", not long_, long_)
        if a.get("plain_replay_volume") and not res_p.exists():
            g.row("plain replay of a coherent static-volume edit disagrees (exit 1)", False, "no result")
        elif a.get("plain_replay_volume"):
            rr, _ = R16.run(["replay", res_p], runs, f"{cid}.plain")
            g.row("plain replay of the unedited record exit 0", rr.returncode == 0, rr.returncode)
            t = res_p.read_text()
            v = js["checker"]["exact"][c["id"]]["a|b"]["common_volume_mm3"]
            mut = t.replace(repr(v), "2e-10").replace("7.29e-10 mm3", "2e-10 mm3")
            mp = runs / f"{cid}.volume_edit.json"
            mp.write_text(mut)
            rr, _ = R16.run(["replay", mp], runs, f"{cid}.volume_edit")
            g.row("plain replay of a coherent static-volume edit disagrees (exit 1)", rr.returncode == 1 and mut != t,
                  rr.returncode)
        rp = runs / f"{cid}.replay.json"
        rr, _ = R16.run(["replay", res_p, "--recheck", "--json", rp], runs, f"{cid}.replay")
        g.row("replay --recheck exit 0", rr.returncode == 0, rr.returncode)
        kind = "MATCH" if all(x["ok"] for x in g.rows) else "MISMATCH"
        results[cid] = {"grade": kind, "exit": r.returncode, "decision": c.get("decision"), "seconds": secs, "rows": g.rows}
        bad = [x for x in g.rows if not x["ok"]]
        print(f"{kind:<10} {cid:<16} {c.get('decision')!s:<10} exit {r.returncode} {secs:5.1f}s" +
              (f"   [{'; '.join(x['what'] + ' -> ' + str(x['got'])[:80] for x in bad[:3])}]" if bad else ""), flush=True)
    counts = {}
    for v in results.values():
        counts[v["grade"]] = counts.get(v["grade"], 0) + 1
    (out / "results.json").write_text(json.dumps({"summary": {"grades": counts, "seal_verified": seal},
                                                  "cases": results}, indent=1, default=str) + "\n")
    print(json.dumps({"grades": counts, "seal_verified": seal}))
    return 0 if not counts.get("MISMATCH") and seal and all(seal.values()) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
