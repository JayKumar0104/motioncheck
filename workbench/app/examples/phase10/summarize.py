"""A one-screen summary of examples/phase10/run_demo.sh results (verdicts as reported).
usage: bin/py examples/phase10/summarize.py OUT_DIR
"""
import json
import os
import sys

OUT = sys.argv[1]
E = os.path.join(OUT, "enclosure")
CASES = [("source", "1 source"), ("door_closed", "1 control: door closed"), ("interior", "2 interior lug (TEST)"),
         ("repaired", "3 repaired"), ("short_swing", "4 shortened swing (60 deg)"),
         ("no_interface", "5a interface omitted"), ("axis_off", "5b declared axis 1 mm off")]


def load(p):
    try:
        with open(p) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def faces(ff):
    f = (ff or {}).get("faces") or {}
    m, b = f.get("moving") or {}, f.get("base") or {}
    return f"{(m.get('solid') or '?').split(':')[-1]} f{m.get('face_index')} / " \
           f"{(b.get('member') or (b.get('solid') or '?').split(':')[-1])} f{b.get('face_index')}"


for stem, label in CASES:
    d = load(os.path.join(E, f"enclosure_{stem}.json"))
    if d is None:
        print(f"  {label:30s} no result")
        continue
    p = (d.get("procedures") or [{}])[0]
    print(f"  {label:30s} procedure {p.get('verdict')}")
    for o in p.get("operations") or []:
        r = ((o.get("requirement") or {}).get("result")) or {}
        line = f"      {o.get('id'):18s} {o.get('overall'):12s} prerequisite {o.get('prerequisite_status')}"
        if o.get("kind") == "swing":
            ff, lim = r.get("first_failure"), r.get("limiting")
            codes = sorted({x.get("code") for x in r.get("reasons") or [] if isinstance(x, dict) and x.get("code")})
            if ff:
                line += f"; {ff.get('kind')} at {ff.get('angle_deg')} deg, {faces(ff)}"
            elif lim:
                line += f"; limiting {lim.get('worst_observed_mm')} mm at {lim.get('at_deg')} deg, {faces(lim)}"
            if codes:
                line += f"; codes {', '.join(codes)}"
        elif r.get("first_violation"):
            fv = r["first_violation"]
            line += f"; first violation vs {fv.get('obstacle')} at s {fv.get('travel_mm')}"
        elif r.get("closest_approach"):
            ca = r["closest_approach"]
            line += f"; closest {ca.get('distance_mm')} mm to {ca.get('obstacle')} at s {ca.get('travel_mm')}"
        print(line)
    for t in p.get("transitions") or []:
        print(f"      pose {t.get('key')}: {t.get('credit')}" + (f" ({', '.join(t.get('codes'))})" if t.get("codes") else ""))
cm = load(os.path.join(E, "enclosure_interior_to_repaired.json"))
if cm:
    sm = cm.get("summary") or {}
    print(f"  compare interior -> repaired: {len(sm.get('fail_to_pass') or [])} FAIL before and PASS after ({', '.join(sm.get('fail_to_pass') or [])}); "
          f"{sm.get('new_failures')} new failure(s)")
