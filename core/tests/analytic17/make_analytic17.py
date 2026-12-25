"""Phase 17 analytic fixtures: one STEP file per sheet and one motioncheck.core/1 input per variant (cases17.py). Nothing
here is an expected answer and nothing imports mccore.

usage: <qualified python> -B make_analytic17.py OUT_DIR [SHEET ...]     (refuses an existing OUT_DIR)

Checks of a sheet are stacked along z (perpendicular to every motion and to every gap that decides an equality case), then
the whole sheet is rotated about the global X, Y and Z axes and shifted. A construction check compares every solid's centre
of mass and volume with the drawing (1e-9 mm, relative 1e-9).
Variants: v0 as declared; v1 obstacles / against reversed; v2 members / parts reversed; v3 both, with the [parts] and
[groups] tables reversed as well.
"""
from __future__ import annotations

import hashlib
import json
import math
import sys
from decimal import Decimal as D
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import cases17 as C  # noqa: E402

TIMESTAMP = "2026-12-21T00:00:00"
CONFIRMED = "generated analytic control (tests/analytic17/make_analytic17.py): the label names the drawing row"


def matrix(rot):
    rx, ry, rz = (math.radians(float(a)) for a in rot)
    X = [[1, 0, 0], [0, math.cos(rx), -math.sin(rx)], [0, math.sin(rx), math.cos(rx)]]
    Y = [[math.cos(ry), 0, math.sin(ry)], [0, 1, 0], [-math.sin(ry), 0, math.cos(ry)]]
    Z = [[math.cos(rz), -math.sin(rz), 0], [math.sin(rz), math.cos(rz), 0], [0, 0, 1]]

    def mul(A, B):
        return [[sum(A[i][k] * B[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    return mul(Z, mul(Y, X))


def apply(M, v):
    return [sum(M[i][j] * v[j] for j in range(3)) for i in range(3)]


def union_measure(boxes):
    """Volume and centroid of a union of boxes by inclusion on the grid of all faces (exact decimals)."""
    g = [sorted({D(b[k]) for b in boxes} | {D(b[k + 3]) for b in boxes}) for k in range(3)]
    vol, mom = D(0), [D(0)] * 3
    for x0, x1 in zip(g[0], g[0][1:]):
        for y0, y1 in zip(g[1], g[1][1:]):
            for z0, z1 in zip(g[2], g[2][1:]):
                m = ((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2)
                if any(all(D(b[k]) < m[k] < D(b[k + 3]) for k in range(3)) for b in boxes):
                    v = (x1 - x0) * (y1 - y0) * (z1 - z0)
                    vol += v
                    mom = [a + v * c for a, c in zip(mom, m)]
    return vol, [a / vol for a in mom]


def solid(bd, boxes, dz, frame, M):
    """The union of the boxes, stacked by dz and placed in the sheet's frame."""
    parts = []
    for b in boxes:
        x0, y0, z0, x1, y1, z1 = (D(v) for v in b)
        parts.append(bd.Box(float(x1 - x0), float(y1 - y0), float(z1 - z0), align=(bd.Align.MIN,) * 3).moved(
            bd.Location((float(x0), float(y0), float(z0 + dz)))))
    s = parts[0]
    for p in parts[1:]:
        s = s + p
    assert len(s.solids()) == 1, "a part must be one solid"
    s = bd.Solid(s.solids()[0].wrapped)
    for axis, a in zip((bd.Axis.X, bd.Axis.Y, bd.Axis.Z), frame["rot"]):
        if float(a):
            s = bd.Solid(s.rotate(axis, float(a)).wrapped)
    if any(float(v) for v in frame["shift"]):
        s = bd.Solid(s.moved(bd.Location(tuple(float(v) for v in frame["shift"]))).wrapped)
    vol, cen = union_measure(boxes)
    want = apply(M, [float(cen[0]), float(cen[1]), float(cen[2] + dz)])
    got = s.center(bd.CenterOf.MASS)
    err = max(abs(w + float(t) - g) for w, t, g in zip(want, frame["shift"], (got.X, got.Y, got.Z)))
    assert err < 1e-9 and abs(s.volume - float(vol)) <= 1e-9 * float(vol), (boxes, err, s.volume, vol)
    return s


def num(x):
    """The value as a TOML float whose shortest representation is the declared decimal."""
    r = repr(float(x))
    assert D(r) == D(x), x
    return r


def main(argv):
    import build123d as bd
    out = Path(argv[1]).resolve()
    out.mkdir(parents=True, exist_ok=False)
    fixtures = {}
    for name, sh in C.SHEETS.items():
        if argv[2:] and name not in argv[2:]:
            continue
        frame = C.FRAMES[sh["frame"]]
        M = matrix(frame["rot"])
        d = out / name
        d.mkdir()
        step_z = D(20 if name == "far" else 8 if name != "static" else 4)
        solids, roles = [], []
        for k, (cid, c) in enumerate(sh["checks"].items()):
            for role, boxes in c["solids"].items():
                s = solid(bd, boxes, step_z * k, frame, M)
                s.label = f"{cid}_{role}"
                solids.append(s)
                roles.append(s.label)
        root = bd.Compound(children=solids)
        root.label = name
        sp = d / f"{name}.step"
        assert bd.export_step(root, str(sp), timestamp=TIMESTAMP)
        sha = hashlib.sha256(sp.read_bytes()).hexdigest()
        files = {}
        for v in sh["variants"]:
            rev_b, rev_a, rev_t = v in ("v1", "v3"), v in ("v2", "v3"), v == "v3"
            L = ['schema = "motioncheck.core/1"', "[project]", f'name = "analytic17 {name}"', 'units = "mm"', "[inputs.s]",
                 f'file = "{sp.name}"', f'sha256 = "{sha}"']
            for r in (reversed(roles) if rev_t else roles):
                L += [f"[parts.{r}]", 'input = "s"', f'select = "{r}"', f'confirmed_by = "{CONFIRMED}"']
            groups = [(cid, c) for cid, c in sh["checks"].items() if c["type"] == "move" and len(c["movers"]) > 1]
            for cid, c in (reversed(groups) if rev_t else groups):
                mem = [f"{cid}_{m}" for m in c["movers"]]
                L += [f"[groups.{cid}_g]", f"members = {json.dumps(mem[::-1] if rev_a else mem)}",
                      f'confirmed_by = "{CONFIRMED}"']
            for cid, c in sh["checks"].items():
                own = [f"{cid}_{r}" for r in c["solids"]]
                if c["type"] == "move":
                    u = apply(M, [float(x) for x in c["dir"]])
                    obs = [f"{cid}_{o}" for o in c["obstacles"]]
                    ex = [r for r in roles if r not in own]
                    L += ["[[move]]", f'id = "{cid}"',
                          f'moving = "{cid}_g"' if len(c["movers"]) > 1 else f'moving = "{cid}_{c["movers"][0]}"',
                          f"direction = {json.dumps([x + 0.0 for x in u])}", f"from_mm = {num(c['s'][0])}",
                          f"to_mm = {num(c['s'][1])}", f"min_clearance_mm = {num(c['F'])}", f"band_mm = {num(c['b'])}",
                          f"obstacles = {json.dumps(obs[::-1] if rev_b else obs)}", 'basis = "analytic control"']
                    if ex:
                        L.append("excluded = { " + ", ".join(f'{r} = "another check of this sheet"' for r in ex) + " }")
                else:
                    a, b = [f"{cid}_{r}" for r in c["parts"]], [f"{cid}_{r}" for r in c["against"]]
                    L += ["[[clearance]]", f'id = "{cid}"', f"parts = {json.dumps(a[::-1] if rev_a else a)}",
                          f"against = {json.dumps(b[::-1] if rev_b else b)}", f"min_clearance_mm = {num(c['F'])}",
                          f"band_mm = {num(c['b'])}", 'basis = "analytic control"']
            tp = d / f"{name}_{v}.core.toml"
            tp.write_text("\n".join(L) + "\n")
            files[v] = {"file": tp.name, "sha256": hashlib.sha256(tp.read_bytes()).hexdigest()}
        fixtures[name] = {"step": sp.name, "step_sha256": sha, "parts": len(roles), "checks": len(sh["checks"]),
                          "variants": files}
        print(f"{name}: {len(roles)} solids, {len(sh['checks'])} checks, variants {', '.join(files)}", flush=True)
    (out / "FIXTURES.json").write_text(json.dumps(fixtures, indent=1) + "\n")


if __name__ == "__main__":
    main(sys.argv)
