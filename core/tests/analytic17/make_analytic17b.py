"""Fixtures of the addendum (cases17b.py): one STEP file per sheet, one motioncheck.core/1 input per variant, as
make_analytic17.py, whose geometry, frames and construction check are used. New here: `products` of a case, roles written as
one product with several solids (the loader names them NAME, NAME#1, ...). Nothing here is an expected answer and nothing
imports mccore.

usage: <qualified python> -B make_analytic17b.py OUT_DIR [SHEET ...]     (refuses an existing OUT_DIR)
"""
from __future__ import annotations

import hashlib
import json
import sys
from decimal import Decimal as D
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import cases17b as C  # noqa: E402
import make_analytic17 as M  # noqa: E402

STEP_Z = D(8)
CONFIRMED = "generated analytic control (tests/analytic17/make_analytic17b.py): the label names the drawing row"


def main(argv):
    import build123d as bd
    out = Path(argv[1]).resolve()
    out.mkdir(parents=True, exist_ok=False)
    fixtures = {}
    for name, sh in C.SHEETS.items():
        if argv[2:] and name not in argv[2:]:
            continue
        frame = C.FRAMES[sh["frame"]]
        T = M.matrix(frame["rot"])
        d = out / name
        d.mkdir()
        products, select = [], {}
        for k, (cid, c) in enumerate(sh["checks"].items()):
            made = {r: M.solid(bd, boxes, STEP_Z * k, frame, T) for r, boxes in c["solids"].items()}
            joint = c.get("products") or {}
            inside = {r: (p, n) for p, rs in joint.items() for n, r in enumerate(rs)}
            for r, s in made.items():
                p, n = inside.get(r, (r, 0))
                select[f"{cid}_{r}"] = f"{cid}_{p}" + (f"#{n}" if n else "")
                if r == p:
                    if p in joint:
                        s = bd.Compound([made[x] for x in joint[p]])
                    s.label = f"{cid}_{p}"
                    products.append(s)
        root = bd.Compound(children=products)
        root.label = name
        sp = d / f"{name}.step"
        assert bd.export_step(root, str(sp), timestamp=M.TIMESTAMP)
        sha, roles = hashlib.sha256(sp.read_bytes()).hexdigest(), list(select)
        files = {}
        for v in sh["variants"]:
            rev = v == "v3"

            def order(x):
                return list(x)[::-1] if rev else list(x)
            L = ['schema = "motioncheck.core/1"', "[project]", f'name = "analytic17b {name}"', 'units = "mm"', "[inputs.s]",
                 f'file = "{sp.name}"', f'sha256 = "{sha}"']
            for r in order(roles):
                L += [f"[parts.{r}]", 'input = "s"', f'select = "{select[r]}"', f'confirmed_by = "{CONFIRMED}"']
            for cid, c in order(sh["checks"].items()):
                if c["type"] == "move" and len(c["movers"]) > 1:
                    L += [f"[groups.{cid}_g]", f"members = {json.dumps(order(f'{cid}_{m}' for m in c['movers']))}",
                          f'confirmed_by = "{CONFIRMED}"']
            for cid, c in sh["checks"].items():
                own = [f"{cid}_{r}" for r in c["solids"]]
                if c["type"] == "move":
                    u = M.apply(T, [float(x) for x in c["dir"]])
                    ex = ", ".join(f'{r} = "another check of this sheet"' for r in roles if r not in own)
                    L += ["[[move]]", f'id = "{cid}"',
                          f'moving = "{cid}_g"' if len(c["movers"]) > 1 else f'moving = "{cid}_{c["movers"][0]}"',
                          f"direction = {json.dumps([x + 0.0 for x in u])}", f"from_mm = {M.num(c['s'][0])}",
                          f"to_mm = {M.num(c['s'][1])}", f"min_clearance_mm = {M.num(c['F'])}", f"band_mm = {M.num(c['b'])}",
                          f"obstacles = {json.dumps(order(f'{cid}_{o}' for o in c['obstacles']))}",
                          'basis = "analytic control"', f"excluded = {{ {ex} }}"]
                else:
                    L += ["[[clearance]]", f'id = "{cid}"', f"parts = {json.dumps(order(f'{cid}_{r}' for r in c['parts']))}",
                          f"against = {json.dumps(order(f'{cid}_{r}' for r in c['against']))}",
                          f"min_clearance_mm = {M.num(c['F'])}", f"band_mm = {M.num(c['b'])}", 'basis = "analytic control"']
            tp = d / f"{name}_{v}.core.toml"
            tp.write_text("\n".join(L) + "\n")
            files[v] = {"file": tp.name, "sha256": hashlib.sha256(tp.read_bytes()).hexdigest()}
        fixtures[name] = {"step": sp.name, "step_sha256": sha, "parts": len(roles), "checks": len(sh["checks"]),
                          "variants": files}
        print(f"{name}: {len(roles)} solids, {len(sh['checks'])} checks, variants {', '.join(files)}", flush=True)
    (out / "FIXTURES.json").write_text(json.dumps(fixtures, indent=1) + "\n")


if __name__ == "__main__":
    main(sys.argv)
