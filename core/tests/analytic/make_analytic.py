"""Analytic controls for motioncheck-core (Phase 15): the generator. It writes STEP files and motioncheck.core/1 inputs
into an output folder at test time; nothing here is an expected answer. The expected answers were derived by hand from
the dimensions below and sealed BEFORE any product run in answers.json / ANSWERS.md (SEAL.txt); run_analytic.py checks
that the dimensions recorded there still match FIXTURES.json written by this generator.

usage: <qualified python> make_analytic.py OUT_DIR     (refuses an existing OUT_DIR)

Conventions: every length in mm; a box is (x0, y0, z0, x1, y1, z1); unless a case says otherwise the floor is 0.5 mm,
the band 0.005 mm and a static pair is a = box(0,0,0, 2,3,3), b = box(2+G,0,0, 4+G,3,3) (distance G along X); a mover is
m = box(0,0,0, 2,2,2) translated along +X. A transform (rotation about the global X, then Y, then Z axis through the
origin, then a shift) is applied rigidly to every solid of a case and to its move directions; a scale k multiplies
every coordinate, stroke and floor (never the band). The generator asserts that every transformed solid's centre of
mass equals the analytically transformed centre (construction check only; no distance is measured here).
"""
from __future__ import annotations

import hashlib
import json
import math
import sys
from pathlib import Path

TIMESTAMP = "2026-12-20T00:00:00"
CONFIRMED = "generated analytic control (tests/analytic/make_analytic.py); label matches the generator's case table"
R1 = (10.0, 20.0, 30.0)               # general rotation: Rx 10 deg, then Ry 20 deg, then Rz 30 deg (global axes)
SHIFT = (1500.0, -1500.0, 0.0)        # shifted frame


def box(x0, y0, z0, x1, y1, z1):
    return ("box", (x0, y0, z0, x1, y1, z1))


def pair(G, *, x0=0.0, y0=0.0, k=1.0, sfx=""):
    """Two 2x3x3 boxes, distance G along X (scaled by k)."""
    return [(f"a{sfx}", box(k * x0, k * y0, 0.0, k * (x0 + 2), k * (y0 + 3), k * 3)),
            (f"b{sfx}", box(k * (x0 + 2 + G), k * y0, 0.0, k * (x0 + 4 + G), k * (y0 + 3), k * 3))]


def clr(cid, a, b, F=0.5, band=0.005):
    return {"type": "clearance", "id": cid, "parts": [a], "against": [b], "floor": F, "band": band}


def mv(cid, m, obstacles, to, *, fr=0.0, d=(1.0, 0.0, 0.0), F=0.5, band=0.005, excluded=None):
    return {"type": "move", "id": cid, "moving": m, "obstacles": list(obstacles), "from": fr, "to": to, "dir": d,
            "floor": F, "band": band, "excluded": excluded or {}}


def static_case(G, F=0.5, band=0.005, **kw):
    return {"solids": pair(G, **kw), "checks": [clr("gap", "a", "b", F, band)], "dims": {"G": G, "F": F, "band": band}}


def four(G4=(0.506011, 0.506009, 0.493999, 0.494001)):
    sol, chk = [], []
    for j, G in enumerate(G4):
        sol += pair(G, y0=9.0 * j, sfx=str(j))
        chk.append(clr(f"g{j}", f"a{j}", f"b{j}"))
    return {"solids": sol, "checks": chk, "dims": {"G": list(G4)}}


def scale_case(k, F):
    sol, chk = [], []
    for j, G in enumerate((0.40, 0.50, 0.52, 0.60)):
        sol += pair(G, y0=9.0 * j, k=k, sfx=str(j))
        chk.append(clr(f"g{j}", f"a{j}", f"b{j}", F))
    return {"solids": sol, "checks": chk, "dims": {"k": k, "G": [0.40 * k, 0.50 * k, 0.52 * k, 0.60 * k], "F": F}}


M = ("m", box(0, 0, 0, 2, 2, 2))
INTERIOR = {"solids": [M, ("o", box(20, 1, 0, 22, 5, 2))], "checks": [mv("move", "m", ["o"], 40.0)],
            "dims": {"contact_s": 18.0, "stroke": [0, 40]}}


def beside(gap, *, length=(10, 30), to=40.0):
    return {"solids": [M, ("o", box(length[0], 2 + gap, 0, length[1], 4 + gap, 2))],
            "checks": [mv("move", "m", ["o"], to)], "dims": {"gap": gap, "stroke": [0, to]}}


def thin(t, rot=None):
    c = {"solids": [("plate", box(0, 0, 0, 4, 4, t)), ("block", box(0, 0, t + 1.0, 4, 4, t + 2.0))],
         "checks": [clr("gap", "plate", "block")], "dims": {"t": t, "G": 1.0}}
    if rot:
        c["rot"] = rot
    return c


def dom_end(to):
    return {"solids": [("m", box(1900, 0, 0, 1950, 10, 10)), ("o", box(1960, 11, 0, 1980, 21, 10))],
            "checks": [mv("move", "m", ["o"], to)], "dims": {"end_max_x": 1950 + to, "gap": 1.0}}


def dom_start(fr):
    return {"solids": [("m", box(1950, 0, 0, 1999, 10, 10)), ("o", box(1920, 11, 0, 1940, 21, 10))],
            "checks": [mv("move", "m", ["o"], 40.0, fr=fr, d=(-1.0, 0.0, 0.0))],
            "dims": {"start_max_x": 1999 - fr, "gap": 1.0}}


def stroke(to):
    return {"solids": [M, ("o", box(100, 4, 0, 110, 6, 2))], "checks": [mv("move", "m", ["o"], to)],
            "dims": {"stroke": to, "gap": 2.0}}


def tiny(cube, y0, z0):
    return {"solids": [M, ("cube", box(25, y0, z0, 25 + cube, y0 + cube, z0 + cube))],
            "checks": [mv("move", "m", ["cube"], 50.0)], "dims": {"cube": cube, "y0": y0}}


CASES = {
    # ---- the PASS line (F + b + g + u = 0.50601) and the FAIL line (F - b - g = 0.494), static pairs at the origin
    "pl_at": static_case(0.50601), "pl_above": static_case(0.506011), "pl_below": static_case(0.506009),
    "fl_at": static_case(0.494), "fl_below": static_case(0.493999), "fl_above": static_case(0.494001),
    "guard_zone_static": static_case(0.4945), "band_mid": static_case(0.5),
    "touch_static": static_case(0.0), "interf_static": static_case(-0.2),
    "contain": {"solids": [("outer", box(0, 0, 0, 4, 4, 4)), ("inner", box(1.5, 1.5, 1.5, 2.5, 2.5, 2.5))],
                "checks": [clr("inside", "inner", "outer")], "dims": {"wall": 1.5}},
    "near_1e4": static_case(1e-4), "near_2e4": static_case(2e-4), "near_tinyfloor": static_case(8e-5, F=0.00605),
    # ---- band and floor limits
    "band_0005": static_case(0.6), "band_00049": static_case(0.6, band=0.0049),
    "band_wide_und": static_case(0.55, band=0.05), "band_wide_pass": static_case(0.5511, band=0.05),
    "floor_50": static_case(51.0, F=50.0), "floor_50001": static_case(51.0, F=50.001),
    # ---- coordinate domain (static, negative side) and out-of-domain geometry
    "dom_neg_in": static_case(0.6, x0=-1999.99), "dom_neg_out": static_case(0.6, x0=-2000.01),
    "ood_pass_geom": static_case(0.6, x0=2500.0), "ood_fail": static_case(0.3, x0=2500.0),
    "ood_interf": static_case(-0.2, x0=2500.0),
    # ---- thickness (estimate min(box extent, 2V/A))
    "thin_0100": thin(0.0100), "thin_0099": thin(0.0099), "thin_0101": thin(0.0101),
    "thin_rot_0101": thin(0.0101, rot=(30.0, 40.0, 0.0)), "thin_rot_0099": thin(0.0099, rot=(30.0, 40.0, 0.0)),
    "tiny_static_002": {"solids": [("cube", box(0, 0, 0, 0.02, 0.02, 0.02)), ("block", box(1.02, -1, -1, 3.02, 1, 1))],
                        "checks": [clr("gap", "cube", "block")], "dims": {"cube": 0.02, "G": 1.0}},
    # ---- uniform scale (band and guard are absolute: they do not scale)
    "scale_x1": scale_case(1.0, 0.5), "scale_x10": scale_case(10.0, 5.0), "scale_x01": scale_case(0.1, 0.05),
    # ---- rigid relocation and rotation of four line cases (metamorphic; reference = pl_above, pl_below, fl_below,
    #      fl_above at the origin)
    "origin4": four(), "shift4": {**four(), "shift": SHIFT}, "rot4": {**four(), "rot": R1},
    "rot90_4": {**four(), "rot": (0.0, 0.0, 90.0)}, "rotshift4": {**four(), "rot": R1, "shift": (-1200.0, 900.0, 700.0)},
    # ---- moves
    "mv_interior": INTERIOR,
    "mv_endpoint_end": {"solids": INTERIOR["solids"], "checks": [mv("move", "m", ["o"], 18.0)],
                        "dims": {"contact_s": 18.0, "stroke": [0, 18]}},
    "mv_endpoint_start": {"solids": [("m", box(18, 0, 0, 20, 2, 2)), ("o", box(20, 1, 0, 22, 5, 2))],
                          "checks": [mv("move", "m", ["o"], 18.0, d=(-1.0, 0.0, 0.0))],
                          "dims": {"contact_s": 0.0, "stroke": [0, 18]}},
    "mv_clear_pass": beside(1.0), "mv_band": beside(0.5), "mv_guard_zone": beside(0.4945),
    "mv_fail_noncontact": beside(0.3),
    "mv_proof_gap": {"solids": [M, ("o", box(-1, 3.0055, 0, 67, 4.0055, 2))], "checks": [mv("move", "m", ["o"], 64.0)],
                     "dims": {"gap": 1.0055, "stroke": [0, 64]}},
    "mv_pruned_round": {"solids": [M, ("o", box(10, 3.50506, 0, 30, 5.5, 2))], "checks": [mv("move", "m", ["o"], 40.0)],
                        "dims": {"gap": 1.50506, "stroke": [0, 40]}},
    "mv_rot": {**INTERIOR, "rot": R1}, "mv_shift": {**INTERIOR, "shift": SHIFT},
    "mv_scale10": {"solids": [("m", box(0, 0, 0, 20, 20, 20)), ("o", box(200, 10, 0, 220, 50, 20))],
                   "checks": [mv("move", "m", ["o"], 400.0, F=5.0)], "dims": {"contact_s": 180.0, "F": 5.0}},
    "ood_move_fail": {**INTERIOR, "shift": (2500.0, 0.0, 0.0)},
    # ---- domain limits for moves: coordinate at both stroke ends, stroke length
    "dom_end_in": dom_end(49.99), "dom_end_at": dom_end(50.0), "dom_end_out": dom_end(50.01),
    "dom_start_in": dom_start(-0.99), "dom_start_out": dom_start(-1.01),
    "stroke_500": stroke(500.0), "stroke_500001": stroke(500.001),
    # ---- tiny solids
    "tiny_cross_002": tiny(0.02, 0.99, 0.99), "tiny_beside_031": tiny(0.031, 2.7, 0.99),
    "tiny_beside_002": tiny(0.02, 2.7, 0.99),
    # ---- refusals (exit 2) and units
    "ref_units": {**static_case(0.6), "mutate": {"units": "inch"}},
    "ref_ambiguous": {"solids": [("block", box(0, 0, 0, 2, 3, 3)), ("block", box(0, 10, 0, 2, 13, 3)),
                                 ("plate", box(3, 0, 0, 5, 3, 3))],
                      "checks": [clr("gap", "block", "plate")], "parts": {"block": "block", "plate": "plate"}},
    "ref_missing_part": {**static_case(0.6), "parts": {"a": "a", "ghost": "ghost"}, "ignore": {"b": "not used"},
                         "checks": [clr("gap", "a", "ghost")]},
    "ref_unaccounted": {"solids": pair(0.6) + [("c", box(10, 0, 0, 12, 3, 3))], "checks": [clr("gap", "a", "b")],
                        "parts": {"a": "a", "b": "b"}},
    "ref_omitted_obstacle": {"solids": [M, ("o1", box(10, 3, 0, 30, 5, 2)), ("o2", box(10, -5, 0, 30, -3, 2))],
                             "checks": [mv("move", "m", ["o1"], 40.0), clr("side", "m", "o2")]},
    "ref_missing_step": {**static_case(0.6), "mutate": {"file": "absent.step", "sha256": "0" * 64}},
    "ref_hash": {**static_case(0.6), "mutate": {"sha256": "f" * 64}},
    "ref_nonunit": {**beside(1.0), "checks": [mv("move", "m", ["o"], 40.0, d=(1.0, 0.1, 0.0))]},
    "ref_unordered": {**beside(1.0), "checks": [mv("move", "m", ["o"], 0.0, fr=10.0)]},
    "ref_units_cm": {**static_case(0.6), "mutate": {"units": "cm"}},
}


def rot_matrix(r):
    rx, ry, rz = (math.radians(a) for a in r)
    X = [[1, 0, 0], [0, math.cos(rx), -math.sin(rx)], [0, math.sin(rx), math.cos(rx)]]
    Y = [[math.cos(ry), 0, math.sin(ry)], [0, 1, 0], [-math.sin(ry), 0, math.cos(ry)]]
    Z = [[math.cos(rz), -math.sin(rz), 0], [math.sin(rz), math.cos(rz), 0], [0, 0, 1]]

    def mul(A, B):
        return [[sum(A[i][k] * B[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    return mul(Z, mul(Y, X))


def apply(Mx, v, t=(0.0, 0.0, 0.0)):
    return tuple(sum(Mx[i][j] * v[j] for j in range(3)) + t[i] for i in range(3))


def shapes(case):
    import build123d as bd
    rot, shift = case.get("rot"), case.get("shift")
    Mx = rot_matrix(rot) if rot else [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
    t = shift or (0.0, 0.0, 0.0)
    out = []
    for label, (_, (x0, y0, z0, x1, y1, z1)) in case["solids"]:
        s = bd.Box(x1 - x0, y1 - y0, z1 - z0, align=(bd.Align.MIN,) * 3).moved(bd.Location((x0, y0, z0)))
        if rot:
            s = s.rotate(bd.Axis.X, rot[0]).rotate(bd.Axis.Y, rot[1]).rotate(bd.Axis.Z, rot[2])
        if shift:
            s = s.moved(bd.Location(tuple(shift)))
        s = s if isinstance(s, bd.Solid) else bd.Solid(s.solids()[0].wrapped)
        want = apply(Mx, ((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2), t)
        got = s.center()
        assert max(abs(got.X - want[0]), abs(got.Y - want[1]), abs(got.Z - want[2])) < 1e-9, (label, got, want)
        s.label = label
        out.append(s)
    return out, Mx


def toml_text(cid, case, step_name, sha, Mx):
    mut = case.get("mutate", {})
    L = ['schema = "motioncheck.core/1"', "", "[project]", f'name = "analytic {cid}"',
         f'units = "{mut.get("units", "mm")}"', "", "[inputs.a]", f'file = "{mut.get("file", step_name)}"',
         f'sha256 = "{mut.get("sha256", sha)}"', ""]
    parts = case.get("parts") or {lab: lab for lab, _ in case["solids"]}
    for alias, sel in parts.items():
        L += [f"[parts.{alias}]", 'input = "a"', f'select = "{sel}"', f'confirmed_by = "{CONFIRMED}"', ""]
    if case.get("ignore"):
        L += ["[ignore]"] + [f'{k} = "{v}"' for k, v in case["ignore"].items()] + [""]
    for c in case["checks"]:
        if c["type"] == "clearance":
            L += ["[[clearance]]", f'id = "{c["id"]}"', f"parts = {json.dumps(c['parts'])}",
                  f"against = {json.dumps(c['against'])}", f"min_clearance_mm = {c['floor']!r}",
                  f"band_mm = {c['band']!r}", 'basis = "analytic control"', ""]
        else:
            d = apply(Mx, c["dir"])
            L += ["[[move]]", f'id = "{c["id"]}"', f'moving = "{c["moving"]}"',
                  f"direction = [{d[0]!r}, {d[1]!r}, {d[2]!r}]", f"from_mm = {c['from']!r}", f"to_mm = {c['to']!r}",
                  f"min_clearance_mm = {c['floor']!r}", f"band_mm = {c['band']!r}",
                  f"obstacles = {json.dumps(c['obstacles'])}", 'basis = "analytic control"', ""]
    return "\n".join(L)


def main(argv):
    out = Path(argv[1]).resolve()
    if out.exists():
        sys.exit(f"{out} exists")
    out.mkdir(parents=True)
    import build123d as bd
    man = {}
    only = set(argv[2:])
    for cid, case in CASES.items():
        if only and cid not in only:
            continue
        d = out / cid
        d.mkdir()
        sol, Mx = shapes(case)
        root = bd.Compound(children=sol)
        root.label = cid
        p = d / f"{cid}.step"
        assert bd.export_step(root, str(p), timestamp=TIMESTAMP), p
        sha = hashlib.sha256(p.read_bytes()).hexdigest()
        (d / f"{cid}.core.toml").write_text(toml_text(cid, case, p.name, sha, Mx))
        man[cid] = {"step": f"{cid}/{p.name}", "sha256": sha, "input": f"{cid}/{cid}.core.toml",
                    "dims": case.get("dims"), "rot": case.get("rot"), "shift": case.get("shift"),
                    "solids": [lab for lab, _ in case["solids"]], "checks": [c["id"] for c in case["checks"]]}
    (out / "FIXTURES.json").write_text(json.dumps(man, indent=1, sort_keys=True) + "\n")
    print(f"{len(man)} cases written to {out}")


if __name__ == "__main__":
    main(sys.argv)
