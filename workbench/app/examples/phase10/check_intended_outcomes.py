"""The intended outcomes of examples/phase10/run_demo.sh.

They follow from the drawing (make_enclosure.py) and were written down before the first run. The tool approach does not itemize
obstacles that it proves far away by their boxes, so the open door's presence is checked in the approach's scene record.
Exit 0 when every intended outcome holds.
usage: bin/py examples/phase10/check_intended_outcomes.py OUT_DIR
"""
import json
import os
import sys

OUT = sys.argv[1]
E = os.path.join(OUT, "enclosure")
BAD = []


def load(stem):
    try:
        with open(os.path.join(E, stem)) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def word(q):
    """The checker's own word for a check, a procedure or a stage; what the command line states can be less (examples/phase10/enclosure/README.md)."""
    return next((q[k] for k in ("checker_overall", "checker_verdict", "checker_status", "overall", "verdict", "status") if q.get(k)), None)


def stated(q):
    return q.get("overall") or q.get("verdict"), word(q)


def not_proven(*some):
    return all(stated(q) == ("INCONCLUSIVE", "PASS") for q in some)


def exitcode(name):
    try:
        return int(open(os.path.join(OUT, "logs", name + ".exit")).read().strip())
    except (OSError, ValueError):
        return None


def check(label, cond, got=""):
    print(f"  {'ok  ' if cond else 'FAIL'}  {label}" + (f"   [{got}]" if got != "" else ""))
    if not cond:
        BAD.append(label)


def proc(r):
    ps = (r or {}).get("procedures") or []
    return ps[0] if ps else {}


def op(p, oid):
    for o in (p or {}).get("operations") or []:
        if o.get("id") == oid:
            return o
    return {}


def trans(p, key="door_open/door"):
    for t in (p or {}).get("transitions") or []:
        if t.get("key") == key:
            return t
    return {}


def res(o):
    return ((o or {}).get("requirement") or {}).get("result") or {}


def codes(o):
    req = (o or {}).get("requirement") or {}
    rr = (res(o).get("reasons") or []) + (req.get("reasons") or []) + ((o or {}).get("reasons") or [])
    return sorted({x.get("code") for x in rr if isinstance(x, dict) and x.get("code")})


def num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def near(v, lo, hi):
    return num(v) and lo <= v <= hi


def close(v, want, tol):
    return near(v, want - tol, want + tol)


def fi(rec, side):
    return (((rec or {}).get("faces") or {}).get(side) or {}).get("face_index")


def solid(rec, side):
    f = ((rec or {}).get("faces") or {}).get(side) or {}
    return f.get("member") or (f.get("solid") or "").split(":")[-1]


def replay_ok(stem):
    rp = load(stem + ".replay.json")
    if rp is None:
        return None
    s = rp.get("summary") or {}
    return (s.get("disagree", 1) == 0 and s.get("not_replayable", 1) == 0 and (s.get("witnesses") or 0) > 0,
            {k: s.get(k) for k in ("witnesses", "agree", "disagree", "not_replayable")})


def hinge_ok(r, contact_window):
    h = r.get("hinge") or {}
    ax = h.get("axis") or {}
    ff = ax.get("from_face") or {}
    itf = (h.get("interfaces") or [{}])[0]
    seps = h.get("separators") or []
    s0 = seps[0] if seps else {}
    return (ax.get("source") == "measured" and "hinge_pin" in (ff.get("solid") or "") and ff.get("face_index") == 1
            and all(close(a, b, 1e-6) for a, b in zip(ax.get("point_mm") or [], (125.0, -2.0, 0.0)))
            and all(close(a, b, 1e-9) for a, b in zip(ax.get("direction") or [], (0.0, 0.0, 1.0)))
            and itf.get("name") == "door_knuckle_on_pin" and itf.get("status") == "seated" and itf.get("exact") is True
            and close(itf.get("gap_mm"), 0.0, 1e-6) and close(itf.get("area_start_mm2"), 376.991118, 1e-3)
            and itf.get("contact_possible_deg") is not None
            and all(close(a, b, 1e-6) for a, b in zip(itf["contact_possible_deg"], contact_window))
            and len(seps) == 1 and s0.get("kind") == "cylinder" and close(s0.get("radius_mm"), 1.5, 1e-6)
            and s0.get("moving_side") == "outside" and s0.get("exact") is True and h.get("allowance") == "granted"), \
        (ax.get("source"), ff.get("face_index"), itf.get("status"), itf.get("exact"), itf.get("contact_possible_deg"),
         len(seps), h.get("allowance"))


def limiting_ok(r, enc_faces):
    lim = r.get("limiting") or {}
    return (close(lim.get("worst_observed_mm"), 0.400, 1e-6) and close(lim.get("at_deg"), 0.0, 1e-6)
            and lim.get("proved_bound_mm") is None                      # (door and enclosure are curved: this command line proves nothing of them, and names no proven bound)
            and lim.get("criterion") == "floor" and solid(lim, "base") == "enclosure"
            and fi(lim, "moving") in {3, 4, 5, 6, 7, 8, 10, 11} and fi(lim, "base") in enc_faces), \
        (lim.get("worst_observed_mm"), lim.get("at_deg"), lim.get("proved_bound_mm"), fi(lim, "moving"), fi(lim, "base"))


def budget_ok(r):
    ss = (r.get("search_budget") or {}).get("searches") or []
    worst = max([s.get("poses") or 0 for s in ss] or [0])
    return worst <= 1200 and "search_limit" not in json.dumps(r.get("reasons")), worst


def approach_scene_ok(o, door_angle):
    """The approach evaluates against all 5 present solids, the posed door named in its scene record."""
    r = res(o)
    cov = r.get("coverage") or {}
    st = (((o.get("requirement") or {}).get("record") or {}).get("frame") or {}).get("state") or {}
    posed = st.get("posed") or []
    pz = [x for x in posed if x.get("alias") == "door" and x.get("hinge") == "door_hinge"
          and close(x.get("angle_deg"), door_angle, 1e-9) and x.get("status") == "resolved"]
    n = (cov.get("pairs_evaluated") or 0) + (cov.get("pairs_pruned") or 0)
    return (n == 5 and st.get("present_solids") == 5 and len(pz) == 1), (n, st.get("present_solids"), len(pz))


ENC_SRC = {2, 3, 5, 6, 7, 8, 10, 11, 12, 17, 18, 20, 23}
ENC_LUG = {2, 3, 5, 6, 7, 8, 10, 11, 12, 22, 23, 25, 28}

print("================ intended outcomes")
print("Hinged enclosure door: swing to the 105 deg service angle, then reach the earth screw (examples/phase10/enclosure)")

# ---- case 1: source
s = load("enclosure_source.json")
p = proc(s)
sw, ap, t = op(p, "swing_door"), op(p, "reach_earth_screw"), trans(p)
r = res(sw)
# the parts are curved, and the command line has no second run that proves what its kernel measured (README.md): it states INCONCLUSIVE, exit 3, and names the checker's own word
check("1 source: the checker's word for swing_door, reach_earth_screw and the procedure is PASS; not proven, so each is INCONCLUSIVE: exit 3",
      not_proven(sw, ap, p) and exitcode("source") == 3, (stated(sw), stated(ap), stated(p), exitcode("source")))
ok, got = hinge_ok(r, (0.0, 105.0))
check("1 source: axis measured from hinge_pin f1 at (125, -2), +Z; door f9 on pin f1 seated, exact, gap 0, "
      "376.991 mm^2, contact window [0, 105]; one exact cylinder separator r 1.5, door outside; allowance granted", ok, got)
ok, got = limiting_ok(r, ENC_SRC)
check("1 source: limiting 0.400 at 0 deg (the reveal), door / enclosure faces in the admissible sets, criterion floor",
      ok, got)
st = r.get("start") or {}
check("1 source: start pose overlap 0; no undeclared or penetrating contact; split verified",
      close(st.get("common_volume_mm3") or 0.0, 0.0, 1e-3)
      and not {c.get("class") for c in st.get("contacts") or []} & {"undeclared", "penetration"}
      and (r.get("split") or {}).get("verified") is True,
      (st.get("common_volume_mm3"), sorted({c.get("class") for c in st.get("contacts") or []})))
ok, got = budget_ok(r)
check("1 source: every search within the 1200-angle budget, no search_limit; reverse (closing) PASS; end pose 105 deg",
      ok and word(r.get("reverse") or {}) == "PASS"
      and close((r.get("end_pose") or {}).get("angle_deg"), 105.0, 1e-9), (got, (r.get("reverse") or {}).get("status")))
check("1 source: pose door_open credited by the checker (granted), change posed, {door_hinge, 105}",
      t.get("checker_credit") == "granted" and t.get("change") == "posed"
      and (t.get("pose") or {}).get("hinge") == "door_hinge" and close((t.get("pose") or {}).get("angle_deg"), 105.0, 1e-9),
      (t.get("credit"), t.get("change"), t.get("pose")))
ok, got = approach_scene_ok(ap, 105.0)
ca = res(ap).get("closest_approach") or {}
check("1 source: the approach runs in the posed scene (5 solids, the door posed at 105 deg) and parks "
      "0.500 from the screw at s -0.5", ok and close(ca.get("distance_mm"), 0.5, 1e-6) and ca.get("obstacle") == "screw"
      and close(ca.get("travel_mm"), -0.5, 1e-6), (got, ca.get("obstacle"), ca.get("distance_mm"), ca.get("travel_mm")))

# ---- case 1 control: door closed
d = load("enclosure_door_closed.json")
p = proc(d)
ap = op(p, "reach_earth_screw")
fv = res(ap).get("first_violation") or {}
check("1 control: the same approach with the door closed FAILs against the door at s in [-46.205, -46.193]; "
      "procedure FAIL, first blocked reach_earth_screw, exit 1",
      ap.get("overall") == "FAIL" and fv.get("obstacle") == "door" and near(fv.get("travel_mm"), -46.205, -46.193)
      and p.get("verdict") == "FAIL" and (p.get("first_blocked") or {}).get("operation") == "reach_earth_screw"
      and exitcode("door-closed") == 1,
      (ap.get("overall"), fv.get("obstacle"), fv.get("travel_mm"), (p.get("first_blocked") or {}).get("operation"),
       exitcode("door-closed")))

# ---- case 2: interior collision
d = load("enclosure_interior.json")
p = proc(d)
sw, ap, t = op(p, "swing_door"), op(p, "reach_earth_screw"), trans(p)
r = res(sw)
ff = r.get("first_failure") or {}
check("2 interior: swing_door FAIL below_minimum at an interior angle in [17.0950, 17.2155] deg, exit 1",
      sw.get("overall") == "FAIL" and ff.get("kind") == "below_minimum" and near(ff.get("angle_deg"), 17.0950, 17.2155)
      and exitcode("interior") == 1, (sw.get("overall"), ff.get("kind"), ff.get("angle_deg"), exitcode("interior")))
br = ff.get("bracket_deg") or []
check("2 interior: the start bracket is <= 0.001 deg wide and inside the window",
      len(br) == 2 and br[1] - br[0] <= 0.001 + 1e-9 and near(br[0], 17.0950, 17.2155) and near(br[1], 17.0950, 17.2155), br)
check("2 interior: offending solids door / enclosure (member of frame); door face in {f2, f7}, enclosure face in "
      "{f17, f19, f21}", solid(ff, "base") == "enclosure" and fi(ff, "moving") in {2, 7} and fi(ff, "base") in {17, 19, 21},
      (solid(ff, "base"), fi(ff, "moving"), fi(ff, "base")))
rot = ((ff.get("pose") or {}).get("rotations") or [{}])[0]
check("2 interior: a replayable pose: the door turned about (125, -2), +Z by the failure angle",
      "door" in json.dumps(rot.get("solids")) and close(rot.get("angle_deg"), ff.get("angle_deg") or -1, 1e-5)
      and all(close(a, b, 1e-6) for a, b in zip(rot.get("point_mm") or [], (125.0, -2.0, 0.0))), rot)
iv = ff.get("interval_deg") or []
check("2 interior: the verified stretch ends in [84.8534, 85.0026] deg (back above the floor before 105); "
      "interference in the reasons", len(iv) == 2 and near(iv[1], 84.8534, 85.0026) and "interference" in codes(sw),
      (iv, codes(sw)))
check("2 interior: pose credit failed (transition_segment_failed); the approach is blocked by swing_door; procedure FAIL",
      t.get("credit") == "failed" and "transition_segment_failed" in (t.get("codes") or [])
      and "swing_door" in json.dumps(ap.get("blocked_by")) and p.get("verdict") == "FAIL"
      and (p.get("first_blocked") or {}).get("operation") == "swing_door",
      (t.get("credit"), ap.get("blocked_by"), p.get("verdict")))

# ---- case 3: repaired, and the comparison
d = load("enclosure_repaired.json")
p = proc(d)
sw, t = op(p, "swing_door"), trans(p)
r = res(sw)
check("3 repaired: the checker's word for swing_door, the approach and the procedure is PASS, its pose granted; not proven, so each is INCONCLUSIVE and the pose unresolved: exit 3",
      not_proven(sw, op(p, "reach_earth_screw"), p) and (t.get("checker_credit"), t.get("credit")) == ("granted", "unresolved") and exitcode("repaired") == 3,
      (stated(sw), t.get("credit"), stated(p), exitcode("repaired")))
ok, got = limiting_ok(r, ENC_LUG)
check("3 repaired: limiting 0.400 at 0 deg, enclosure faces renumbered by the lug", ok, got)
cm = load("enclosure_interior_to_repaired.json")
row = [x for x in (cm or {}).get("requirements") or [] if x.get("id") == "earth_screw_service/swing_door"]
pr = [x for x in (cm or {}).get("procedures") or [] if x.get("id") == "earth_screw_service"]
check("3 compare interior -> repaired: earth_screw_service/swing_door FAIL before and, not proven, INCONCLUSIVE after: nothing is counted; procedure FAIL -> INCONCLUSIVE",
      bool(row) and (cm.get("summary") or {}).get("fail_to_pass") == [] and (cm.get("summary") or {}).get("verified_fixes") == 0 and bool(pr) and pr[0].get("before") == "FAIL"
      and (row[0].get("overall") or {}).get("after") == "INCONCLUSIVE" and pr[0].get("after") == "INCONCLUSIVE" and exitcode("compare") == 3,
      {k: ((cm or {}).get("summary") or {}).get(k) for k in ("new_failures", "fail_before_pass_after_count", "reduced_margins")})

# ---- case 4: shortened swing
d = load("enclosure_short_swing.json")
p = proc(d)
sw, ap, t = op(p, "swing_door"), op(p, "reach_earth_screw"), trans(p)
r = res(sw)
cp = (((r.get("hinge") or {}).get("interfaces") or [{}])[0]).get("contact_possible_deg")
check("4 shortened swing (to 60 deg): the checker's word for the swing as a motion is PASS (limiting 0.400 at 0 deg; contact window [0, 60])",
      not_proven(sw) and limiting_ok(r, ENC_SRC)[0] and cp is not None
      and all(close(a, b, 1e-6) for a, b in zip(cp, (0.0, 60.0))), (sw.get("overall"), cp))
check("4 shortened swing: no pose credit (incomplete, transition_destination_unreached: 60 against 105); the approach's "
      "prerequisite unresolved; procedure INCONCLUSIVE, exit 3",
      t.get("credit") == "incomplete" and "transition_destination_unreached" in (t.get("codes") or [])
      and ap.get("prerequisite_status") == "unresolved" and p.get("verdict") == "INCONCLUSIVE"
      and exitcode("short-swing") == 3,
      (t.get("credit"), t.get("codes"), ap.get("prerequisite_status"), p.get("verdict"), exitcode("short-swing")))

# ---- case 5a: interface omitted
d = load("enclosure_no_interface.json")
p = proc(d)
sw, t = op(p, "swing_door"), trans(p)
r = res(sw)
ff = r.get("first_failure") or {}
h = r.get("hinge") or {}
check("5a interface omitted: FAIL at 0 deg over the whole stroke, below_minimum or interference, door "
      "{f8, f9, f11} on hinge_pin f1; exit 1",
      sw.get("overall") == "FAIL" and ff.get("kind") in ("below_minimum", "interference") and close(ff.get("angle_deg"), 0.0, 1e-9)
      and solid(ff, "base") == "hinge_pin" and fi(ff, "moving") in {8, 9, 11} and fi(ff, "base") == 1
      and exitcode("no-interface") == 1,
      (sw.get("overall"), ff.get("kind"), ff.get("angle_deg"), ff.get("interval_deg"), solid(ff, "base"), fi(ff, "moving")))
check("5a interface omitted: declared axis, no separators, allowance granted (nothing withheld); pose credit failed; "
      "procedure FAIL", (h.get("axis") or {}).get("source") == "declared" and h.get("separators") == []
      and h.get("allowance") == "granted" and t.get("credit") == "failed" and p.get("verdict") == "FAIL",
      ((h.get("axis") or {}).get("source"), h.get("separators"), h.get("allowance"), t.get("credit")))

# ---- case 5b: declared axis off
d = load("enclosure_axis_off.json")
p = proc(d)
sw, ap, t = op(p, "swing_door"), op(p, "reach_earth_screw"), trans(p)
r = res(sw)
h = r.get("hinge") or {}
check("5b axis 1 mm off: INCONCLUSIVE hinge_not_coaxial; axis measured from the pin; allowance withheld; exit 3",
      sw.get("overall") == "INCONCLUSIVE" and "hinge_not_coaxial" in codes(sw) and (h.get("axis") or {}).get("source") == "measured"
      and h.get("allowance") == "withheld" and exitcode("axis-off") == 3,
      (sw.get("overall"), codes(sw), (h.get("axis") or {}).get("source"), h.get("allowance")))
check("5b axis 1 mm off: stages (b)-(d) not run, (e) run about the measured axis (2 other solids)",
      (r.get("split") or {}).get("status") == "not_run" and not r.get("separated") and not r.get("non_separated")
      and len(r.get("others") or []) == 2, ((r.get("split") or {}).get("status"), len(r.get("others") or [])))
check("5b axis 1 mm off: pose credit unresolved; the approach is pose_unresolved and evaluates nothing; procedure "
      "INCONCLUSIVE", t.get("credit") == "unresolved" and "pose_unresolved" in codes(ap) and not ap.get("evaluated")
      and p.get("verdict") == "INCONCLUSIVE", (t.get("credit"), codes(ap), ap.get("evaluated"), p.get("verdict")))

print()
print("witness replays")
for stem in ("source", "door_closed", "interior", "repaired", "short_swing", "no_interface", "axis_off"):
    rr = replay_ok(f"enclosure_{stem}")
    check(f"replay of enclosure_{stem}.json witnesses: all agree", rr is not None and rr[0], rr[1] if rr else None)

print()
print("intended outcomes: " + ("ALL HOLD" if not BAD else f"{len(BAD)} DO NOT HOLD"))
sys.exit(0 if not BAD else 1)
