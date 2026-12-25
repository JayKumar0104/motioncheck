"""Register the KiCad board frame in the enclosure assembly frame.

Methods (``[registration] method``):

* ``board_solid`` - match the board's outline and holes to a board solid already in the assembly (KiCad's STEP export
  inside an MCAD assembly is the usual case). Independent of the enclosure's mounting features, so it can then be used
  to measure them.
* ``holes``       - match the board's mounting holes to coaxial cylinder groups (bosses, standoffs, pilots, screws) of
  the enclosure. The residuals are themselves the alignment information.
* ``points``      - three or more guided point pairs (board feature or KiCad coordinate -> assembly XYZ).
* ``explicit``    - a declared transform, always cross-checked against whatever evidence exists.
* ``auto``        - board_solid, else holes; every method that has evidence is run and compared.

Every result states the transform, the residual of every matched feature, the alternatives that fit equally well
(``ambiguous``), and the detected problems: a board that only fits mirrored, a unit scale error, a declared transform
that disagrees with the evidence (rotation or offset), a board in the assembly from another revision.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from . import occ

UNIT_FACTORS = [(25.4, "inch drawn as mm (x25.4)"), (1 / 25.4, "mm drawn as inch (/25.4)"), (10.0, "cm drawn as mm (x10)"),
                (0.1, "mm drawn as cm (/10)"), (1000.0, "m drawn as mm (x1000)"), (0.001, "mm drawn as m (/1000)"),
                (2.54, "0.1 inch (VRML) units (x2.54)"), (1 / 2.54, "0.1 inch units the other way (/2.54)")]


# ---------------------------------------------------------------------------------------------------------- 2D matching
@dataclass
class F2:
    x: float
    y: float
    r: float = 0.0
    label: str = ""


@dataclass
class Match2D:
    R: np.ndarray
    t: np.ndarray
    mirrored: bool
    pairs: list                 # (board index, target index)
    residuals: list
    inliers: int
    rms: float
    max: float

    def apply(self, p):
        q = np.array([p[0], -p[1] if self.mirrored else p[1]])
        return self.R @ q + self.t

    def angle_deg(self):
        return math.degrees(math.atan2(self.R[1, 0], self.R[0, 0]))


def kabsch2(A, B):
    A, B = np.asarray(A, float), np.asarray(B, float)
    ca, cb = A.mean(0), B.mean(0)
    H = (A - ca).T @ (B - cb)
    U, S, Vt = np.linalg.svd(H)
    d = np.sign(np.linalg.det(Vt.T @ U.T)) or 1.0
    D = np.diag([1, d])
    R = Vt.T @ D @ U.T
    return R, cb - R @ ca


def kabsch3(A, B, allow_reflection=False):
    A, B = np.asarray(A, float), np.asarray(B, float)
    ca, cb = A.mean(0), B.mean(0)
    H = (A - ca).T @ (B - cb)
    U, S, Vt = np.linalg.svd(H)
    d = np.sign(np.linalg.det(Vt.T @ U.T)) or 1.0
    if allow_reflection:
        d = 1.0
    R = Vt.T @ np.diag([1, 1, d]) @ U.T
    M = np.eye(4)
    M[:3, :3] = R
    M[:3, 3] = cb - R @ ca
    return M


def umeyama3(A, B):
    """Similarity (scale, rotation incl. possible reflection flag, translation) from A to B."""
    A, B = np.asarray(A, float), np.asarray(B, float)
    ca, cb = A.mean(0), B.mean(0)
    Ac, Bc = A - ca, B - cb
    va = (Ac ** 2).sum() / len(A)
    H = Ac.T @ Bc / len(A)
    U, S, Vt = np.linalg.svd(H)
    det = np.linalg.det(Vt.T @ U.T)
    D = np.diag([1, 1, 1 if det >= 0 else -1])
    R = Vt.T @ D @ U.T
    s = float(np.trace(np.diag(S) @ D) / va) if va > 0 else 1.0
    return s, R, cb - s * R @ ca, det < 0


def match_2d(board, target, tol=0.1, use_radius=True, r_tol=0.06, mirrored_too=True, max_base=8, keep=12):
    """Hypotheses mapping board features onto target features (rigid, optionally mirrored), best first."""
    if len(board) < 2 or len(target) < 2:
        return []
    B = np.array([[f.x, f.y] for f in board])
    T = np.array([[f.x, f.y] for f in target])
    # base pairs: the most separated board features (large features first, they are the most distinctive)
    order = sorted(range(len(board)), key=lambda i: -board[i].r)
    cand = order[:max(4, min(len(order), 10))]
    bases = sorted(((float(np.linalg.norm(B[i] - B[j])), i, j) for k, i in enumerate(cand) for j in cand[k + 1:]),
                   reverse=True)[:max_base]
    if not bases:
        return []
    tdist = np.linalg.norm(T[:, None, :] - T[None, :, :], axis=2)
    hyps = []

    def rmatch(bf, tf):
        return not use_radius or abs(bf.r - tf.r) <= r_tol + 0.02 * bf.r

    for d, i, j in bases:
        if d < 1e-6:
            continue
        ii, jj = np.where(np.abs(tdist - d) <= 2 * tol)
        for p, q in zip(ii, jj):
            if p == q or not rmatch(board[i], target[p]) or not rmatch(board[j], target[q]):
                continue
            for mir in ((False, True) if mirrored_too else (False,)):
                bi = np.array([B[i][0], -B[i][1] if mir else B[i][1]])
                bj = np.array([B[j][0], -B[j][1] if mir else B[j][1]])
                R, t = kabsch2([bi, bj], [T[p], T[q]])
                hyps.append((R, t, mir))
        if len(hyps) > 4000:
            break
    out = []
    for R, t, mir in hyps:
        m = _score(board, target, B, T, R, t, mir, tol, use_radius, r_tol)
        if m is not None:
            out.append(m)
    out.sort(key=lambda m: (-m.inliers, m.rms))
    uniq = []
    for m in out:
        if any(_same(m, u) for u in uniq):
            continue
        uniq.append(m)
        if len(uniq) >= keep:
            break
    return uniq


def _score(board, target, B, T, R, t, mir, tol, use_radius, r_tol):
    Bm = B.copy()
    if mir:
        Bm[:, 1] = -Bm[:, 1]
    P = Bm @ R.T + t
    d = np.linalg.norm(P[:, None, :] - T[None, :, :], axis=2)
    pairs, used = [], set()
    for i in np.argsort(d.min(1)):
        js = np.argsort(d[i])
        for j in js[:3]:
            if d[i, j] > tol * 3:
                break
            if j in used:
                continue
            if use_radius and abs(board[i].r - target[j].r) > r_tol + 0.02 * board[i].r:
                continue
            pairs.append((int(i), int(j)))
            used.add(j)
            break
    if len(pairs) < 2:
        return None
    A = np.array([Bm[i] for i, _ in pairs])
    C = np.array([T[j] for _, j in pairs])
    R2, t2 = kabsch2(A, C)
    P2 = Bm @ R2.T + t2
    res = [float(np.linalg.norm(P2[i] - T[j])) for i, j in pairs]
    inl = [(i, j, r) for (i, j), r in zip(pairs, res) if r <= tol]
    if len(inl) < 2:
        return None
    if len(inl) != len(pairs):
        A = np.array([Bm[i] for i, _, _ in inl])
        C = np.array([T[j] for _, j, _ in inl])
        R2, t2 = kabsch2(A, C)
        P2 = Bm @ R2.T + t2
    pairs = [(i, j) for i, j, _ in inl]
    res = [float(np.linalg.norm(P2[i] - T[j])) for i, j in pairs]
    return Match2D(R2, t2, mir, pairs, res, len(pairs), float(np.sqrt(np.mean(np.square(res)))), float(max(res)))


def _same(a: Match2D, b: Match2D, tol=0.02):
    if a.mirrored != b.mirrored:
        return False
    da = abs(((a.angle_deg() - b.angle_deg()) + 180) % 360 - 180)
    return da < 0.05 and float(np.linalg.norm(a.t - b.t)) < tol


# ------------------------------------------------------------------------------------------------- board-like solids
@dataclass
class Slab:
    solid: object
    path: str
    normal: tuple             # outward normal of the "feature" face
    face: object
    origin: tuple             # a point on the feature face plane
    thickness: float
    area: float
    u: tuple = (1, 0, 0)
    v: tuple = (0, 1, 0)
    holes: list = field(default_factory=list)       # F2 in the (u, v) frame of the feature face
    outline: list = field(default_factory=list)     # sampled outer boundary (u, v), evidence only
    cutouts: list = field(default_factory=list)


def find_slabs(solids, min_area=50.0):
    """Thin plate-like solids: two antiparallel planar faces of similar, dominant area, close together."""
    out = []
    for s in solids:
        if s.kind != "solid":
            continue
        bb = s.bbox
        ext = sorted([bb[3] - bb[0], bb[4] - bb[1], bb[5] - bb[2]])
        if ext[0] <= 0 or ext[0] / max(ext[2], 1e-9) > 0.2:
            continue
        pf = occ.planar_faces(s.shape)
        if len(pf) < 2:
            continue
        pf.sort(key=lambda x: -x[3])
        f1 = pf[0]
        if f1[3] < min_area * 0.0001:
            continue
        n1 = np.array(f1[2])
        best = None
        for f2 in pf[1:6]:
            n2 = np.array(f2[2])
            if float(n1 @ n2) > -0.9999:
                continue
            if abs(f2[3] - f1[3]) / f1[3] > 0.25:
                continue
            t = abs(float((np.array(f2[1]) - np.array(f1[1])) @ n1))
            best = (f2, t)
            break
        if best is None:
            continue
        t = best[1]
        if t <= 0 or t / math.sqrt(f1[3]) > 0.15:
            continue
        if s.volume > 0 and abs(s.volume - f1[3] * t) / (f1[3] * t) > 0.35:
            continue
        out.append(Slab(s.shape, s.path, tuple(n1), f1[0], f1[1], t, f1[3]))
    return out


def slab_features(slab: Slab):
    """Holes (circles), cutouts and the sampled outer boundary of the slab's feature face, in a 2D (u, v) frame."""
    from OCP.BRepTools import BRepTools
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Circle
    n = np.array(slab.normal)
    a = np.array([1.0, 0, 0]) if abs(n[0]) < 0.9 else np.array([0, 1.0, 0])
    u = a - (a @ n) * n
    u /= np.linalg.norm(u)
    v = np.cross(n, u)
    slab.u, slab.v = tuple(u), tuple(v)
    o = np.array(slab.origin)

    def to2(p):
        d = np.array(p) - o
        return float(d @ u), float(d @ v)
    outer = BRepTools.OuterWire_s(slab.face)
    wires = []
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopAbs import TopAbs_WIRE
    from OCP.TopoDS import TopoDS
    ex = TopExp_Explorer(slab.face, TopAbs_WIRE)
    while ex.More():
        wires.append(TopoDS.Wire(ex.Current()))
        ex.Next()
    for w in wires:
        es = occ.edges(w)
        if w.IsSame(outer):
            pts = []
            for e in es:
                c = BRepAdaptor_Curve(e)
                f, l = c.FirstParameter(), c.LastParameter()
                k = 2 if c.GetType() != GeomAbs_Circle else max(4, int(abs(l - f) / 0.05))
                for i in range(k + 1):
                    p = c.Value(f + (l - f) * i / k)
                    pts.append(to2((p.X(), p.Y(), p.Z())))
            slab.outline = pts
            continue
        circ = []
        ok = True
        for e in es:
            c = BRepAdaptor_Curve(e)
            if c.GetType() != GeomAbs_Circle:
                ok = False
                break
            ci = c.Circle()
            circ.append(((ci.Location().X(), ci.Location().Y(), ci.Location().Z()), ci.Radius()))
        if ok and circ and all(np.linalg.norm(np.array(c[0]) - np.array(circ[0][0])) < 1e-4 and abs(c[1] - circ[0][1]) < 1e-4
                               for c in circ):
            x, y = to2(circ[0][0])
            slab.holes.append(F2(x, y, circ[0][1], f"hole@{x:.3f},{y:.3f}"))
        else:
            bb = occ.bbox(w)
            cx, cy = to2(((bb[0] + bb[3]) / 2, (bb[1] + bb[4]) / 2, (bb[2] + bb[5]) / 2))
            slab.cutouts.append(F2(cx, cy, 0.0, "cutout"))
    return slab


# ------------------------------------------------------------------------------------------------------- results
@dataclass
class Registration:
    method: str
    status: str                       # registered | ambiguous | failed | declared_unverified
    T: np.ndarray | None = None       # board frame -> assembly frame
    residuals: list = field(default_factory=list)      # {"feature", "residual_mm", "board_xy", "assembly_xyz"}
    rms: float | None = None
    max: float | None = None
    uncertainty_mm: float = 0.0
    alternatives: list = field(default_factory=list)
    problems: list = field(default_factory=list)       # {"code", "message"}
    evidence: list = field(default_factory=list)
    board_solid: str | None = None
    board_solid_thickness: float | None = None
    unmatched_board_holes: list = field(default_factory=list)
    unmatched_assembly_holes: int = 0
    information: str = "measured"
    checks: list = field(default_factory=list)         # cross-checks between methods

    def problem(self, code, msg):
        self.problems.append({"code": code, "message": msg})

    def as_dict(self):
        T = None if self.T is None else [[round(float(v), 9) for v in row] for row in self.T]
        rot = None
        if self.T is not None:
            R = self.T[:3, :3]
            n = R @ np.array([0, 0, 1.0])
            rot = {"board_normal_in_assembly": [round(float(x), 6) for x in n],
                   "board_x_axis_in_assembly": [round(float(x), 6) for x in R @ np.array([1.0, 0, 0])],
                   "determinant": round(float(np.linalg.det(R)), 9)}
        return {"method": self.method, "status": self.status, "transform_board_to_assembly": T, "axes": rot,
                "rms_mm": None if self.rms is None else round(self.rms, 6),
                "max_residual_mm": None if self.max is None else round(self.max, 6),
                "uncertainty_mm": round(self.uncertainty_mm, 6), "residuals": self.residuals,
                "alternatives": self.alternatives, "problems": self.problems, "evidence": self.evidence,
                "board_solid": self.board_solid, "board_solid_thickness_mm": self.board_solid_thickness,
                "unmatched_board_holes": self.unmatched_board_holes,
                "unmatched_assembly_holes": self.unmatched_assembly_holes, "information": self.information,
                "cross_checks": self.checks}


def _board_holes_2d(board, kinds=("mounting", "tooling", "locating", "component")):
    return [F2(h.x, h.y, h.diameter / 2, h.name) for h in board.holes if h.kind in kinds and h.slot_length <= 0]


def _outline_vertices(board):
    pts = []
    for p in board.outline.outer.prims:
        pts.append(p.start)
        if p.kind == "arc":
            pts.append(p.pts[1])
    return pts


def _frame_T(slab, m: Match2D, z_flip_base):
    """3D transform from the 2D match: board (X, Y, Z) -> assembly. Proper 2D match: the board's top faces the slab's
    feature-face normal; mirrored: the board is seen from below (top faces away)."""
    o, u, v, n = (np.array(x) for x in (slab.origin, slab.u, slab.v, slab.normal))
    R2 = m.R
    t2 = m.t
    pts_b, pts_a = [], []
    for X, Y in [(0.0, 0.0), (10.0, 0.0), (0.0, 10.0)]:
        q = np.array([X, -Y if m.mirrored else Y])
        uv = R2 @ q + t2
        if not m.mirrored:   # board bottom (Z=0) is the slab face opposite the feature face
            base = o - slab.thickness * n
            up = n
        else:                # board seen from below: the feature face is the board's bottom face
            base = o
            up = -n
        P0 = base + uv[0] * u + uv[1] * v
        pts_b += [(X, Y, 0.0), (X, Y, 1.0)]
        pts_a += [tuple(P0), tuple(P0 + up)]
    return kabsch3(pts_b, pts_a)


def register_board_solid(board, solids, tol=0.05, cfg=None) -> Registration:
    cfg = cfg or {}
    reg = Registration("board_solid", "failed", information="measured")
    if not board.outline.usable:
        reg.problem("outline_unusable", "the board outline is not usable: " + "; ".join(board.outline.problems))
        return reg
    sel = cfg.get("board_solid")
    cands = [s for s in solids if sel is None or s.path == sel or s.name == sel or __import__("fnmatch").fnmatchcase(s.path, sel)]
    slabs = find_slabs(cands)
    if not slabs:
        reg.problem("no_board_solid", "no thin plate-like solid in the assembly (the board is not in the STEP)")
        return reg
    A_board = board.outline.outer.area - sum(c.area for c in board.outline.cutouts)
    bh = _board_holes_2d(board)
    results = []
    for sl in slabs:
        slab_features(sl)
        ratio = math.sqrt(sl.area / A_board) if A_board > 0 else 0
        scale = 1.0
        if abs(ratio - 1) > 0.08:
            hit = next(((f, why) for f, why in UNIT_FACTORS if abs(ratio / f - 1) < 0.03), None)
            if hit is None:
                continue
            scale = hit[0]
            results.append(("unit", sl, hit, ratio))
            continue
        feats = bh if len(bh) >= 2 else []
        matches = match_2d(feats, sl.holes, tol=max(tol, 0.02), use_radius=True) if feats else []
        if not matches:
            continue
        results.append(("ok", sl, matches, ratio))
    oks = [r for r in results if r[0] == "ok"]
    if not oks:
        units = [r for r in results if r[0] == "unit"]
        if units:
            _, sl, (f, why), ratio = units[0]
            reg.board_solid = sl.path
            reg.problem("unit_mismatch", f"the board solid {sl.path!r} is {ratio:.4f} times the KiCad board's size: "
                                         f"{why}; no rigid registration exists")
            return reg
        reg.problem("no_match", f"{len(slabs)} plate-like solid(s) found, none matches the board's holes "
                                f"(different board, or a different revision)")
        return reg
    # best slab: most inliers, then lowest rms
    oks.sort(key=lambda r: (-r[2][0].inliers, r[2][0].rms))
    _, sl, matches, ratio = oks[0]
    best = matches[0]
    reg.board_solid = sl.path
    reg.board_solid_thickness = round(sl.thickness, 6)
    # decide orientation (proper/mirrored) evidence and ambiguity
    good = [m for m in matches if m.inliers >= max(2, int(0.9 * best.inliers)) and m.rms <= max(tol, best.rms * 3 + 1e-4)]
    distinct = []
    for m in good:
        if not any(_same(m, d, 0.05) for d in distinct):
            distinct.append(m)
    T = _frame_T(sl, best, False)
    reg.T = T
    hole_res = []
    for (i, j), r in zip(best.pairs, best.residuals):
        a = occ.apply(T, (bh[i].x, bh[i].y, 0.0))
        hole_res.append({"feature": bh[i].label, "residual_mm": round(r, 6), "board_xy": [round(bh[i].x, 4), round(bh[i].y, 4)],
                         "assembly_xyz": [round(c, 4) for c in a]})
    matched = {i for i, _ in best.pairs}
    reg.unmatched_board_holes = [bh[i].label for i in range(len(bh)) if i not in matched]
    reg.unmatched_assembly_holes = len(sl.holes) - len(best.pairs)
    # outline residual: KiCad outline vertices mapped into the slab's 2D frame vs the slab's sampled boundary
    out_res = _outline_residual(board, best, sl)
    reg.residuals = hole_res
    allr = [h["residual_mm"] for h in hole_res]
    reg.rms = float(np.sqrt(np.mean(np.square(allr)))) if allr else None
    reg.max = max(allr) if allr else None
    reg.evidence.append(f"board solid {sl.path!r}: {best.inliers} of {len(bh)} board holes matched "
                        f"({len(sl.holes)} round holes in the solid), rms {reg.rms:.6f} mm, max {reg.max:.6f} mm")
    reg.evidence.append(f"outline: {out_res['n']} KiCad outline vertices within {out_res['max']:.6f} mm of the solid's "
                        f"boundary (sampled boundary, evidence only)")
    reg.evidence.append(f"thickness: board solid {sl.thickness:.4f} mm, KiCad board {board.thickness:.4f} mm"
                        + (" (KiCad's STEP export models only the dielectric: 1.51 mm for a 1.6 mm stackup)"
                           if abs(sl.thickness - board.thickness) > 0.01 else ""))
    reg.checks.append({"check": "outline_vs_solid", "max_mm": round(out_res["max"], 6), "vertices": out_res["n"]})
    if out_res["max"] > max(0.05, 5 * tol):
        reg.problem("outline_mismatch", f"the KiCad outline is up to {out_res['max']:.3f} mm from the board solid's "
                                        f"boundary: the assembly's board is not this board's outline (revision?)")
    if reg.unmatched_board_holes:
        reg.problem("holes_unmatched", f"{len(reg.unmatched_board_holes)} board hole(s) have no counterpart in the "
                                       f"assembly's board solid: " + ", ".join(reg.unmatched_board_holes[:12]))
    # orientation: which face of the solid carries the components? (the KiCad top side)
    if best.mirrored:
        reg.evidence.append("the board's top side faces away from the solid's feature face (seen from below)")
    if len(distinct) > 1:
        reg.status = "ambiguous"
        for m in distinct[1:]:
            reg.alternatives.append({"angle_deg": round(m.angle_deg(), 4), "mirrored": m.mirrored, "inliers": m.inliers,
                                     "rms_mm": round(m.rms, 6),
                                     "transform": [[round(float(x), 6) for x in r] for r in _frame_T(sl, m, False)]})
        reg.problem("ambiguous", f"{len(distinct)} placements fit the board solid equally well (symmetric holes and "
                                 f"outline); declare the orientation or a datum")
    else:
        reg.status = "registered"
    reg.uncertainty_mm = _uncertainty(board, reg.max or 0.0, [(bh[i].x, bh[i].y) for i, _ in best.pairs])
    return reg


def _outline_residual(board, m: Match2D, sl: Slab):
    poly = np.array(sl.outline) if sl.outline else None
    if poly is None or len(poly) < 3:
        return {"n": 0, "max": float("inf")}
    best = 0.0
    verts = _outline_vertices(board)
    for p in verts:
        q = m.apply(p)
        d = np.min(np.linalg.norm(poly - q, axis=1))
        # refine with segment distances
        a, b = poly, np.roll(poly, -1, axis=0)
        ab = b - a
        L2 = (ab ** 2).sum(1)
        L2[L2 == 0] = 1e-12
        tt = np.clip(((q - a) * ab).sum(1) / L2, 0, 1)
        proj = a + ab * tt[:, None]
        d = float(np.min(np.linalg.norm(proj - q, axis=1)))
        best = max(best, d)
    return {"n": len(verts), "max": best}


def _uncertainty(board, max_res, used_pts):
    """Bound on the position error anywhere on the board from a rigid fit with the given max residual: the residual
    plus its rotation lever arm across the board (residual x extent / feature spread)."""
    if not used_pts or max_res <= 0:
        return max_res
    P = np.array(used_pts)
    c = P.mean(0)
    spread = float(np.sqrt(((P - c) ** 2).sum(1).mean())) or 1.0
    bb = board.outline.outer.bbox()
    corners = np.array([[bb[0], bb[1]], [bb[2], bb[1]], [bb[2], bb[3]], [bb[0], bb[3]]])
    reach = float(np.max(np.linalg.norm(corners - c, axis=1)))
    return float(max_res * (1 + reach / spread))


# ----------------------------------------------------------------------------------------------------- mount axes
@dataclass
class MountAxis:
    point: tuple              # a point on the axis (3D)
    axis: tuple
    features: list            # CylFeature
    owners: list

    def radii(self):
        return sorted({round(f.radius, 4) for f in self.features})


def mount_axes(solids, normal_hint=None, angle_tol_deg=1.0, merge_tol=0.05, max_r=6.0):
    """Coaxial cylinder groups (bosses, standoffs, pilots, screws) whose axes are parallel to the dominant direction
    (or the hint). Returns (normal, [MountAxis])."""
    feats = []
    for s in solids:
        if s.kind != "solid":
            continue
        for c in occ.cylinders(s.shape, s.path, 0.4, max_r):
            if c.angle_deg < 180:            # a fillet or partial cylinder is not a mounting feature
                continue
            feats.append(c)
    if not feats:
        return None, []
    dirs = []
    for f in feats:
        d = np.array(f.axis)
        if d[np.argmax(np.abs(d))] < 0:
            d = -d
        dirs.append(d)
    if normal_hint is not None:
        n = np.array(normal_hint, float)
        n /= np.linalg.norm(n)
    else:
        best, n = -1, None
        for d in dirs:
            cnt = sum(1 for e in dirs if abs(float(d @ e)) > math.cos(math.radians(angle_tol_deg)))
            if cnt > best:
                best, n = cnt, d
    keep = [(f, d) for f, d in zip(feats, dirs) if abs(float(d @ n)) > math.cos(math.radians(angle_tol_deg))]
    axes = []
    for f, d in keep:
        p = np.array(f.point)
        p = p - (p @ n) * n
        for a in axes:
            q = np.array(a.point)
            if np.linalg.norm(q - p) <= merge_tol:
                a.features.append(f)
                if f.owner not in a.owners:
                    a.owners.append(f.owner)
                break
        else:
            axes.append(MountAxis(tuple(p), tuple(n), [f], [f.owner]))
    return tuple(n), axes


def register_holes(board, solids, cfg=None, tol=0.6, board_solid_b=None) -> Registration:
    """Mounting holes -> enclosure mount axes. The board's height comes from support faces (planar faces facing the
    board at two or more axes); each candidate height is accepted only if the exact board solid rests there without
    sharing volume with any enclosure part."""
    cfg = cfg or {}
    reg = Registration("holes", "failed", information="measured")
    mh = [h for h in board.holes if h.kind == "mounting"]
    names = cfg.get("holes")
    if names:
        mh = [h for h in board.holes if h.name in names or h.ref in names]
    if len(mh) < 2:
        reg.problem("too_few_holes", f"{len(mh)} mounting hole(s); hole registration needs at least 2 (3 for a unique "
                                     f"placement in general)")
        return reg
    obst = [s for s in solids if s.role in ("enclosure", "fasteners", "")]
    # mounts are defined by the enclosure only: fasteners follow the board in an MCAD model (a screw drawn in the
    # board's hole says nothing about where its standoff is), so they never define a mount axis
    mounts = [s for s in obst if s.role != "fasteners"]
    n, axes = mount_axes(mounts, cfg.get("normal"))
    if not axes:
        reg.problem("no_mount_features", "no cylindrical mounting features in the enclosure")
        return reg
    n = np.array(n)
    a = np.array([1.0, 0, 0]) if abs(n[0]) < 0.9 else np.array([0, 1.0, 0])
    u = a - (a @ n) * n
    u /= np.linalg.norm(u)
    v = np.cross(n, u)
    tgt = [F2(float(np.array(ax.point) @ u), float(np.array(ax.point) @ v), 0.0, ",".join(ax.owners)) for ax in axes]
    src = [F2(h.x, h.y, 0.0, h.name) for h in mh]
    matches = match_2d(src, tgt, tol=tol, use_radius=False)
    full = [m for m in matches if m.inliers == len(src)]
    outliers = []
    if not full and len(src) >= 4:
        # robust fit: one mount out of place must not hide the others; accept n-1 holes that agree exactly
        part = [m for m in matches if m.inliers >= max(3, len(src) - 1) and m.max <= 0.05]
        if part:
            full = [part[0]]
            used = {i for i, _ in part[0].pairs}
            outliers = [src[i].label for i in range(len(src)) if i not in used]
    if not full:
        for f, why in UNIT_FACTORS:
            scaled = [F2(h.x * f, h.y * f, 0.0, h.label) for h in src]
            ms = match_2d(scaled, tgt, tol=max(tol * f, 0.02), use_radius=False)
            if any(m.inliers == len(src) and m.max <= 0.02 * max(f, 1) for m in ms):
                reg.problem("unit_mismatch", f"the mounting holes fit the enclosure only after scaling the board by "
                                             f"{f:.5g}: {why}; no rigid registration exists")
                return reg
        reg.problem("no_match", f"no placement matches all {len(src)} mounting holes to the enclosure's "
                                f"{len(axes)} mount axes within {tol} mm")
        if matches:
            reg.evidence.append(f"best partial: {matches[0].inliers} of {len(src)} holes")
        return reg
    mount_side = cfg.get("mount_side", "bottom")
    sign = 1.0 if mount_side == "bottom" else -1.0
    distinct = []
    best_max = min(m.max for m in full)
    for m in sorted(full, key=lambda m: (m.max, m.mirrored)):
        if m.max <= max(best_max * 2, best_max + 0.05) and not any(_same(m, d, 0.05) for d in distinct):
            distinct.append(m)
    # a proper 2D match puts the board's top along +n (mount_side bottom); a mirrored one needs the board flipped
    physical = [m for m in distinct if m.mirrored == (sign < 0)]
    flipped = [m for m in distinct if m.mirrored != (sign < 0)]
    if not physical:
        reg.problem("mirrored", "the mounting holes only fit the enclosure mirrored: the MCAD board is a mirror image "
                                "of the KiCad board (a Y-axis convention error), or the board is mounted with its "
                                f"{'component' if sign > 0 else 'solder'} side facing the supports")
        return reg
    best = physical[0]
    if best.max > 0.05 and len(src) >= 4 and not outliers:
        # leave one out: when the others agree exactly, one displaced mount must not spread its error over the board
        cands = []
        for i in range(len(src)):
            idx = [k for k in range(len(src)) if k != i]
            sub = [src[k] for k in idx]
            for m in match_2d(sub, tgt, tol=0.05, use_radius=False):
                if m.inliers == len(sub) and m.max <= 0.05 and m.mirrored == best.mirrored and \
                        abs(((m.angle_deg() - best.angle_deg()) + 180) % 360 - 180) < 5:
                    pairs = [(idx[a], b) for a, b in m.pairs]
                    cands.append((i, Match2D(m.R, m.t, m.mirrored, pairs, m.residuals, m.inliers, m.rms, m.max)))
                    break
        if len(cands) == 1:
            i, best = cands[0]
            outliers = [src[i].label]
            reg.evidence.append(f"leave-one-out: without {src[i].label} the other {len(src) - 1} holes agree within "
                                f"{best.max:.4f} mm; the full fit had {physical[0].max:.4f} mm")
        elif len(cands) > 1:
            reg.evidence.append(f"leave-one-out is not decisive ({len(cands)} holes could be the outlier); the full fit "
                                f"is kept")
    heights = {}
    for (i, j) in best.pairs:
        for hgt, path in _face_heights(obst, n, axes[j]):
            heights.setdefault(round(hgt, 3), set()).add(j)
    need = min(2, len(best.pairs))
    cands = sorted(((len(js), hgt) for hgt, js in heights.items() if len(js) >= need), key=lambda c: (-c[0], -c[1]))

    def T_of(m, z0):
        pts_b, pts_a = [], []
        for X, Y in [(0.0, 0.0), (10.0, 0.0), (0.0, 10.0)]:
            q = np.array([X, -Y if m.mirrored else Y])
            uv = m.R @ q + m.t
            up = n * sign
            P0 = uv[0] * u + uv[1] * v + z0 * n + (0.0 if sign > 0 else -board.thickness) * n
            pts_b += [(X, Y, 0.0), (X, Y, 1.0)]
            pts_a += [tuple(P0), tuple(P0 + up)]
        return kabsch3(pts_b, pts_a)
    chosen, tried = None, []
    for cnt, hgt in cands[:10]:
        Tz = T_of(best, hgt)
        ok, why = True, ""
        if board_solid_b is not None:
            bs = occ.moved(board_solid_b, Tz)
            bb = occ.bbox(bs)
            for s in obst:
                # fasteners follow the board in an MCAD model; they never constrain its position
                if s.kind != "solid" or s.role == "fasteners" or occ.box_distance(bb, s.bbox) > 0:
                    continue
                if occ.distance(bs, s.shape).value > 1e-6:               # (proven: a lid that is missed would accept a height)
                    continue
                vol, _ = occ.common_volume(bs, s.shape)
                if vol > occ.VOLUME_EPS:
                    ok, why = False, f"the board would share {vol:.3f} mm3 with {s.path}"
                    break
        tried.append({"height_mm": hgt, "supporting_axes": cnt, "accepted": ok, "why": why})
        if ok:
            chosen = (hgt, cnt)
            break
    reg.checks.append({"check": "support_height_candidates", "candidates": tried})
    if chosen is None:
        reg.problem("no_support_plane", "no support height lets the board rest without overlapping the enclosure")
        return reg
    z0 = chosen[0]
    reg.evidence.append(f"board bottom at {z0:.4f} mm along {tuple(round(float(x), 6) for x in n)}: support faces at "
                        f"{chosen[1]} of {len(best.pairs)} axes; the board solid there overlaps nothing")
    reg.T = T_of(best, z0)
    for (i, j), r in zip(best.pairs, best.residuals):
        reg.residuals.append({"feature": src[i].label, "residual_mm": round(r, 6), "mount_axis": tgt[j].label,
                              "board_xy": [round(src[i].x, 4), round(src[i].y, 4)],
                              "assembly_xyz": [round(c, 4) for c in occ.apply(reg.T, (src[i].x, src[i].y, 0.0))]})
    reg.rms, reg.max = best.rms, best.max
    reg.evidence.append(f"{best.inliers} mounting holes matched to mount axes; rms {best.rms:.4f} mm, max {best.max:.4f} mm")
    for lab in outliers:
        h = next(x for x in src if x.label == lab)
        p = np.array(occ.apply(reg.T, (h.x, h.y, 0.0)))
        dmin = min(float(np.linalg.norm((p - np.array(ax.point)) - ((p - np.array(ax.point)) @ n) * n)) for ax in axes)
        reg.problem("hole_outlier", f"{lab} is {dmin:.3f} mm from the nearest mount axis; the board is registered on the "
                                    f"other {best.inliers} holes, which agree within {best.max:.4f} mm (see the mounting check)")
    if flipped:
        reg.evidence.append(f"{len(flipped)} further fit(s) need the board flipped (excluded: mount_side = {mount_side!r})")
    if len(physical) > 1:
        reg.status = "ambiguous"
        for m in physical[1:]:
            reg.alternatives.append({"angle_deg": round(m.angle_deg(), 4), "mirrored": m.mirrored, "max_mm": round(m.max, 6),
                                     "transform": [[round(float(x), 6) for x in r] for r in T_of(m, z0)]})
        reg.problem("ambiguous", f"{len(physical)} placements fit the mounting holes (symmetric hole pattern, e.g. a "
                                 f"180 degree turn); disambiguate with the board solid, points or an explicit transform")
    else:
        reg.status = "registered"
    reg.uncertainty_mm = _uncertainty(board, reg.max, [(src[i].x, src[i].y) for i, _ in best.pairs])
    return reg


def _face_heights(solids, n, ax, reach=2.2):
    """Heights (along n) of planar faces facing +n that reach the axis (within ``reach``), per enclosure solid."""
    out = []
    p = np.array(ax.point)
    p0 = p - (p @ n) * n
    dims = [k for k in range(3) if abs(n[k]) < 0.5]
    for s in solids:
        if s.kind != "solid" or s.role == "fasteners":
            continue
        lo, hi = np.array(s.bbox[:3]), np.array(s.bbox[3:])
        if any(p0[k] < lo[k] - reach or p0[k] > hi[k] + reach for k in dims):
            continue
        for f, c, nn, ar in occ.planar_faces(s.shape):
            if float(np.array(nn) @ n) < 0.999:
                continue
            h = float(np.array(c) @ n)
            fb = occ.bbox(f)
            q = p0 + h * n
            if any(q[k] < fb[k] - reach or q[k] > fb[k + 3] + reach for k in dims):
                continue
            if occ.distance(f, occ.vertex(tuple(q)), prove=False).value > reach:
                continue
            if not _coaxial_circle(f, p0, n):
                continue           # a plate that merely covers the axis is not a mounting boss or standoff face
            out.append((h, s.path))
    return out


def _coaxial_circle(face, p0, n, tol=0.05):
    """True if the face has a circular edge coaxial with the mount axis (a boss, standoff or pilot-hole edge)."""
    for ctr, ax, r in occ.circle_edges(face):
        if not (0.3 <= r <= 8.0) or abs(float(np.array(ax) @ n)) < 0.999:
            continue
        c = np.array(ctr)
        c0 = c - (c @ n) * n
        if np.linalg.norm(c0 - p0) <= tol:
            return True
    return False


# -------------------------------------------------------------------------------------------------- points / explicit
def resolve_board_point(board, spec):
    """A board point from a declaration: [x, y] (KiCad file coordinates, y down) or [x, y, z]; "H1" (a hole or
    footprint anchor); "J1.3" (a pad); "outline:min_x_min_y" style bounding-box corners."""
    if isinstance(spec, (list, tuple)):
        x, y = float(spec[0]), float(spec[1])
        z = float(spec[2]) if len(spec) > 2 else 0.0
        return (x, -y, z), f"KiCad ({x}, {y})"
    s = str(spec)
    if s.startswith("outline:"):
        bb = board.outline.outer.bbox()
        key = s.split(":", 1)[1]
        x = bb[0] if "min_x" in key else bb[2]
        y = bb[1] if "min_y" in key else bb[3]
        return (x, y, 0.0), s
    for h in board.holes:
        if h.name == s or (h.ref == s and h.kind in ("mounting", "tooling")):
            return (h.x, h.y, 0.0), f"hole {h.name}"
    if "." in s:
        ref, pad = s.split(".", 1)
        fp = board.footprints.get(ref)
        if fp:
            for p in fp.pads:
                if p.number == pad:
                    return (p.x, p.y, 0.0), f"pad {s}"
    fp = board.footprints.get(s)
    if fp:
        return (fp.x, fp.y, 0.0), f"anchor of {s}"
    raise ValueError(f"unknown board point {spec!r}")


def register_points(board, pairs, tol=0.05) -> Registration:
    reg = Registration("points", "failed", information="declared")
    if len(pairs) < 3:
        reg.problem("too_few_points", "point registration needs at least three point pairs")
        return reg
    B, A, labels = [], [], []
    for p in pairs:
        bp, lab = resolve_board_point(board, p["board"])
        B.append(bp)
        A.append(tuple(float(x) for x in p["assembly"]))
        labels.append(lab)
    Bn = np.array(B)
    c = Bn - Bn.mean(0)
    sv = np.linalg.svd(c[:, :2], compute_uv=False)
    if len(sv) < 2 or sv[1] < 1e-3 * max(sv[0], 1e-9):
        reg.problem("degenerate", "the board points are collinear: the rotation is undetermined")
        return reg
    s, R, t, refl = umeyama3(B, A)
    hit = next(((f, why) for f, why in UNIT_FACTORS if abs(s / f - 1) < 0.01), None)
    if hit:
        reg.problem("unit_mismatch", f"the point pairs fit with scale {s:.5f}: {hit[1]}")
    elif abs(s - 1) > 0.002:
        reg.problem("scale_mismatch", f"the point pairs need a scale of {s:.5f} to fit (wrong points or units)")
    # points on the board plane are coplanar: reflection is not decidable from the points alone unless z varies
    T = kabsch3(B + [tuple(np.array(b) + (0, 0, 1)) for b in B[:1]],
                A + [tuple(np.array(A[0]) + R @ np.array([0, 0, 1.0]))])
    if refl:
        reg.problem("mirrored", "the point pairs only fit mirrored: the assembly's board is a mirror image of the KiCad "
                                "board (a Y-axis convention error), or a point is misassigned")
    T = kabsch3(B, A) if np.linalg.matrix_rank(c) == 3 else T
    reg.T = T
    for b, a, lab in zip(B, A, labels):
        r = float(np.linalg.norm(np.array(occ.apply(T, b)) - np.array(a)))
        reg.residuals.append({"feature": lab, "residual_mm": round(r, 6), "board_xy": [round(b[0], 4), round(b[1], 4)],
                              "assembly_xyz": [round(x, 4) for x in a]})
    rr = [r["residual_mm"] for r in reg.residuals]
    reg.rms, reg.max = float(np.sqrt(np.mean(np.square(rr)))), max(rr)
    reg.status = "registered" if not any(p["code"] in ("mirrored", "unit_mismatch") for p in reg.problems) else "failed"
    if reg.max > max(tol, 0.0) and reg.status == "registered":
        reg.problem("residual_high", f"point residuals up to {reg.max:.4f} mm exceed the {tol} mm tolerance")
    reg.uncertainty_mm = _uncertainty(board, reg.max, [(b[0], b[1]) for b in B])
    reg.evidence.append(f"{len(B)} declared point pairs; scale {s:.6f}; rms {reg.rms:.4f} mm, max {reg.max:.4f} mm")
    return reg


def register_explicit(board, spec) -> Registration:
    reg = Registration("explicit", "declared_unverified", information="declared")
    if "matrix" in spec:
        M = np.array(spec["matrix"], float)
        if M.shape == (3, 4):
            M = np.vstack([M, [0, 0, 0, 1]])
    else:
        M = occ.mat_translate(spec.get("translate", (0, 0, 0)))
        rx, ry, rz = spec.get("rotate_deg", (0, 0, 0))
        order = spec.get("order", "zyx")
        R = np.eye(4)
        rots = {"x": occ.mat_rot_axis((1, 0, 0), rx), "y": occ.mat_rot_axis((0, 1, 0), ry), "z": occ.mat_rot_axis((0, 0, 1), rz)}
        for ax in order:
            R = R @ rots[ax]
        M = M @ R
        if spec.get("kicad_frame"):
            M = M @ np.diag([1.0, -1.0, 1.0, 1.0])
    Rm = M[:3, :3]
    det = float(np.linalg.det(Rm))
    sv = np.linalg.svd(Rm, compute_uv=False)
    if det < 0:
        reg.problem("mirrored", f"the declared transform is a reflection (determinant {det:.4f}): a physical board "
                                f"cannot be mirrored; KiCad's y axis points down, the board frame's up")
        reg.status = "failed"
    if np.max(np.abs(sv - 1)) > 1e-6:
        s = float(np.mean(sv))
        hit = next(((f, why) for f, why in UNIT_FACTORS if abs(s / f - 1) < 0.01), None)
        reg.problem("unit_mismatch" if hit else "not_rigid",
                    f"the declared transform scales by {s:.5f}" + (f": {hit[1]}" if hit else " (not a rigid motion)"))
        reg.status = "failed"
    reg.T = M
    reg.evidence.append("declared transform; cross-checked against the assembly when evidence exists")
    return reg


def compare(a: Registration, b: Registration, board) -> dict:
    """Disagreement between two registrations over the board: largest displacement of an outline corner, and the
    rotation between them."""
    bb = board.outline.outer.bbox()
    corners = [(bb[0], bb[1], 0), (bb[2], bb[1], 0), (bb[2], bb[3], 0), (bb[0], bb[3], 0),
               (bb[0], bb[1], board.thickness), (bb[2], bb[3], board.thickness)]
    d = max(float(np.linalg.norm(np.array(occ.apply(a.T, c)) - np.array(occ.apply(b.T, c)))) for c in corners)
    Rrel = b.T[:3, :3].T @ a.T[:3, :3]
    ang = math.degrees(math.acos(max(-1.0, min(1.0, (np.trace(Rrel) - 1) / 2))))
    nz = float((a.T[:3, :3] @ np.array([0, 0, 1.0])) @ (b.T[:3, :3] @ np.array([0, 0, 1.0])))
    return {"between": [a.method, b.method], "max_displacement_mm": round(d, 6), "rotation_deg": round(ang, 4),
            "normals_agree": nz > 0.9999}
