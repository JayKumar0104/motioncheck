"""Phase 16 analytic fixtures for motioncheck-core: the generator. Writes STEP files and motioncheck.core/1 inputs from
the case table in cases16.py into a new folder. Nothing here is an expected answer (see derive16.py / answers16.json,
sealed before any run of the Phase 16 implementation).

usage: <qualified python> -B make_analytic16.py OUT_DIR [CASE ...]     (refuses an existing OUT_DIR)

Frames: `perm` frames are exact proper rotations by multiples of 90 degrees (box corners are mapped with +-1 entries, so
every coordinate stays the exact decimal of the table); `rot` frames rotate each solid about the global X, then Y,
then Z axis through the origin with build123d and then shift it (as the Phase 15 generator); a construction check
compares every solid's centre of mass with the analytically transformed centre (1e-9 mm).
"""
from __future__ import annotations

import hashlib
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import cases16 as C  # noqa: E402

TIMESTAMP = "2026-12-21T00:00:00"
CONFIRMED = "generated analytic control (tests/analytic16/make_analytic16.py); label matches the case table"
PERM = {"px": [[1, 0, 0], [0, 1, 0], [0, 0, 1]], "nx": [[-1, 0, 0], [0, -1, 0], [0, 0, 1]],
        "py": [[0, -1, 0], [1, 0, 0], [0, 0, 1]], "pz": [[0, 0, -1], [0, 1, 0], [1, 0, 0]]}


def rot_matrix(r):
    rx, ry, rz = (math.radians(a) for a in r)
    X = [[1, 0, 0], [0, math.cos(rx), -math.sin(rx)], [0, math.sin(rx), math.cos(rx)]]
    Y = [[math.cos(ry), 0, math.sin(ry)], [0, 1, 0], [-math.sin(ry), 0, math.cos(ry)]]
    Z = [[math.cos(rz), -math.sin(rz), 0], [math.sin(rz), math.cos(rz), 0], [0, 0, 1]]

    def mul(A, B):
        return [[sum(A[i][k] * B[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    return mul(Z, mul(Y, X))


def apply(M, v, t=(0.0, 0.0, 0.0)):
    return tuple(sum(M[i][j] * v[j] for j in range(3)) + t[i] for i in range(3))


def frame_of(case):
    fr = case.get("frame") or {}
    shift = tuple(fr.get("shift") or (0.0, 0.0, 0.0))
    if fr.get("rot"):
        return rot_matrix(fr["rot"]), shift, fr["rot"], None
    return PERM[fr.get("perm", "px")], shift, None, fr.get("perm", "px")


def perm_box(M, b, shift):
    corners = [(x, y, z) for x in (b[0], b[3]) for y in (b[1], b[4]) for z in (b[2], b[5])]
    g = [apply(M, c) for c in corners]
    lo = [min(p[i] for p in g) + shift[i] for i in range(3)]
    hi = [max(p[i] for p in g) + shift[i] for i in range(3)]
    return tuple(lo + hi)


def build_solid(bd, label, parts, M, shift, rot, perm):
    shapes, mass, centre = [], 0.0, [0.0, 0.0, 0.0]
    for p in parts:
        if p[0] == "cyl":
            _, cx, cy, r, z0, h = p
            s = bd.Cylinder(r, h, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)).moved(bd.Location((cx, cy, z0)))
            v, c = math.pi * r * r * h, (cx, cy, z0 + h / 2)
            if perm is not None and perm != "px":
                raise ValueError("cylinders are placed in the px frame only")
        else:
            b = p if (rot or perm == "px") else perm_box(M, p, (0.0, 0.0, 0.0))
            s = bd.Box(b[3] - b[0], b[4] - b[1], b[5] - b[2], align=(bd.Align.MIN,) * 3).moved(
                bd.Location((b[0], b[1], b[2])))
            v = (p[3] - p[0]) * (p[4] - p[1]) * (p[5] - p[2])
            c = ((p[0] + p[3]) / 2, (p[1] + p[4]) / 2, (p[2] + p[5]) / 2)
        shapes.append(s)
        mass += v
        centre = [centre[i] + v * c[i] for i in range(3)]
    solid = shapes[0]
    for s in shapes[1:]:
        solid = solid + s
    sols = solid.solids() if hasattr(solid, "solids") else [solid]
    assert len(sols) == 1, (label, len(sols))
    solid = bd.Solid(sols[0].wrapped)
    if rot:
        solid = solid.rotate(bd.Axis.X, rot[0]).rotate(bd.Axis.Y, rot[1]).rotate(bd.Axis.Z, rot[2])
        solid = bd.Solid(solid.wrapped) if not isinstance(solid, bd.Solid) else solid
    if any(shift):
        solid = solid.moved(bd.Location(tuple(shift)))
        solid = bd.Solid(solid.wrapped) if not isinstance(solid, bd.Solid) else solid
    want = apply(M, tuple(x / mass for x in centre), shift)
    got = solid.center()
    assert max(abs(got.X - want[0]), abs(got.Y - want[1]), abs(got.Z - want[2])) < 1e-9, (label, got, want)
    solid.label = label
    return solid


def toml_text(cid, case, step_name, sha, M):
    L = ['schema = "motioncheck.core/1"', "", "[project]", f'name = "analytic16 {cid}"', 'units = "mm"', "",
         "[inputs.a]", f'file = "{step_name}"', f'sha256 = "{sha}"', ""]
    for alias in case["solids"]:
        L += [f"[parts.{alias}]", 'input = "a"', f'select = "{alias}"', f'confirmed_by = "{CONFIRMED}"', ""]
    for g, mem in (case.get("groups") or {}).items():
        L += [f"[groups.{g}]", f"members = {json.dumps(mem)}", f'confirmed_by = "{CONFIRMED}"', ""]
    if "clearance" in case:
        c = case["clearance"]
        L += ["[[clearance]]", 'id = "gap"', f"parts = {json.dumps(c['parts'])}", f"against = {json.dumps(c['against'])}",
              f"min_clearance_mm = {c['F']!r}", f"band_mm = {c['band']!r}", 'basis = "analytic control"', ""]
    else:
        m = case["move"]
        d = apply(M, m["dir"])
        d = tuple(0.0 if x == 0 else x for x in d)          # never write -0.0
        L += ["[[move]]", 'id = "move"', f'moving = "{m["moving"]}"', f"direction = [{d[0]!r}, {d[1]!r}, {d[2]!r}]",
              f"from_mm = {m['from']!r}", f"to_mm = {m['to']!r}", f"min_clearance_mm = {m['F']!r}",
              f"band_mm = {m['band']!r}", f"obstacles = {json.dumps(m['obstacles'])}", 'basis = "analytic control"', ""]
    return "\n".join(L)


def main(argv):
    out = Path(argv[1]).resolve()
    if out.exists():
        sys.exit(f"{out} exists")
    out.mkdir(parents=True)
    import build123d as bd
    only = set(argv[2:])
    man = {}
    for cid, case in C.CASES.items():
        if only and cid not in only:
            continue
        M, shift, rot, perm = frame_of(case)
        sol = [build_solid(bd, alias, parts, M, shift, rot, perm) for alias, parts in case["solids"].items()]
        d = out / cid
        d.mkdir()
        root = bd.Compound(children=sol)
        root.label = cid
        p = d / f"{cid}.step"
        assert bd.export_step(root, str(p), timestamp=TIMESTAMP), p
        sha = hashlib.sha256(p.read_bytes()).hexdigest()
        (d / f"{cid}.core.toml").write_text(toml_text(cid, case, p.name, sha, M))
        man[cid] = {"step": f"{cid}/{p.name}", "sha256": sha, "input": f"{cid}/{cid}.core.toml",
                    "frame": case.get("frame"), "matrix": M, "shift": list(shift), "solids": list(case["solids"])}
    (out / "FIXTURES.json").write_text(json.dumps(man, indent=1, sort_keys=True) + "\n")
    print(f"{len(man)} cases written to {out}")


if __name__ == "__main__":
    main(sys.argv)
