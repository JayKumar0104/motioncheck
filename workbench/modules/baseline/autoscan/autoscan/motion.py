"""Straight-line removal relations and the restricted sequential analysis (SPEC 3.2, 3.3).

A unit (a component, press-fitted components joined, or a confirmed rigid group) translates by s*d. For every other
unit B the relation along d is decided by the first rule that applies:

1. projection disjoint: the outer extents of A and B on two axes perpendicular to d do not overlap (box bounds, then
   exact extents)                                                                      -> free (exact certificate)
2. behind: max(B . d) <= min(A . d) + tol (box bounds, then exact extents)               -> free (exact certificate)
3. contact faces: where A touches B through planar face pairs, every pair with d . n > 0 (n from A to B) is a move
   into B: a Boolean one witness step along d decides blocked. Pairs with d . n <= 0 are moving apart or sliding:
   both faces of each such pair are set aside, and rule 4 runs on the remaining faces. Penetration through a set-aside
   face would need a remaining face of the other unit to cross its plane first, which rule 4 excludes.
4. sweep: exact distances f(s) between A + s d and B (faces that can meet along the stroke) with conservative
   advancement: f is 1-Lipschitz in s, so f > tol holds on [s, s + f(s) - tol). The stroke ends where A passes B
   (rule 2 holds).                                                                      -> free (exact certificate)
5. witness: where f(s) <= tol, a Boolean at s + w (w, 4w, 16w) with common volume above the volume tolerance
                                                                                         -> blocked (exact witness)
6. anything else (budget, kernel failure, a grazing contact without volume, interference at the start that no fit
   or insertion explains)                                                               -> unresolved

Thread-engaged fasteners withdraw along their own axis by assumption (listed; never certified); an inferred nested
insertion withdraws along its insertion axis by assumption (inferred, listed).
"""
from __future__ import annotations

import collections
import math
import time

import numpy as np

from . import occ
from .intent import label as dir_label
from .progress import Cancelled

FREE, BLOCKED, UNRESOLVED, ASSUMED = "free", "blocked", "unresolved", "assumed"
AXES6 = [np.array(v, dtype=float) for v in ((0, 0, 1), (0, 0, -1), (1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0))]


class Unit:
    def __init__(self, uid, solids, kind, inv):
        self.id, self.solids, self.kind = uid, list(solids), kind
        self.shapes = [inv.solids[k].shape for k in solids]
        self.shape = occ.compound(self.shapes) if len(solids) > 1 else self.shapes[0]
        b = np.array([inv.solids[k].box for k in solids])
        self.box = np.concatenate([b[:, :3].min(axis=0), b[:, 3:].max(axis=0)])
        self.dirs = []          # [(vector, label, reasons)]
        self.natural_kind = None  # insertion | fastener | support (how the natural direction was inferred)
        self.natural = []       # indices into dirs
        self.assumed = {}       # dir index -> (reason, partner unit ids)
        self._ext = {}

    def extent(self, n):
        k = tuple(np.round(n, 9))
        if k not in self._ext:
            self._ext[k] = occ.extent(self.shape, n, self.box)
        return self._ext[k]


class Rel:
    __slots__ = ("status", "rule", "s_contact", "s_witness", "volume", "evals", "note", "intrusion", "point",
                 "common_bbox", "verified")

    def __init__(self, status, rule, **kw):
        self.status, self.rule = status, rule
        self.s_contact = kw.get("s_contact")
        self.s_witness = kw.get("s_witness")
        self.volume = kw.get("volume")
        self.evals = kw.get("evals", 0)
        self.note = kw.get("note")
        self.intrusion = kw.get("intrusion")
        self.point = kw.get("point")
        self.common_bbox = kw.get("common_bbox")
        self.verified = None

    def to_json(self):
        d = {"status": self.status, "rule": self.rule}
        for k in ("s_contact", "s_witness", "volume", "evals", "note", "intrusion", "point", "common_bbox",
                  "verified"):
            v = getattr(self, k)
            if v is not None:
                d[k] = v
        return d


class Motion:
    def __init__(self, ctx):
        self.ctx = ctx
        self.inv, self.P = ctx.inv, ctx.profile
        self.units = []
        self.unit_of = {}
        self.rels = {}
        self.tol = self.P["contact_tol_mm"]
        self.vtol = self.P["volume_tol_mm3"]
        self.w = self.P["witness_step_mm"]
        self.max_evals = int(self.P["sweep_max_evals"])
        self.stats = collections.Counter()
        self.table = {}          # assembled-state direction table (filled by run(); partial when stopped)
        self.order = []          # removal sequence found (partial when stopped)
        self.remaining = []      # units not removed

    # ------------------------------------------------------------------------------------------ units and directions
    def build_units(self):
        inv, ctx = self.inv, self.ctx
        comp_of = {}
        parent = {}
        comps = list(inv.components)
        for c in comps:
            parent[c] = c

        def find(c):
            while parent[c] != c:
                parent[c] = parent[parent[c]]
                c = parent[c]
            return c

        joined = collections.defaultdict(list)
        for (i, j), cl in ctx.classes.items():
            if cl.get("cls") == "press_fit":
                a, b = inv.solids[i].component, inv.solids[j].component
                ra, rb = find(a), find(b)
                if ra != rb:
                    parent[max(ra, rb)] = min(ra, rb)
                    joined[min(ra, rb)].append(f"press fit {inv.solids[i].key} / {inv.solids[j].key}")
        for g in (ctx.intent.get("groups") or []):
            members = [m for m in g.get("components", []) if m in parent]
            for m in members[1:]:
                ra, rb = find(members[0]), find(m)
                if ra != rb:
                    parent[max(ra, rb)] = min(ra, rb)
        buckets = collections.OrderedDict()
        for c in comps:
            buckets.setdefault(find(c), []).append(c)
        for root, members in buckets.items():
            solids = [k for c in members for k in inv.components[c]]
            uid = root if len(members) == 1 else f"{root} (+{len(members) - 1} joined)"
            u = Unit(uid, solids, "component" if len(members) == 1 else "joined", inv)
            u.members = members
            u.join_reasons = joined.get(root, [])
            self.units.append(u)
            for k in solids:
                self.unit_of[k] = u
        for u in self.units:
            self._directions(u)

    def _directions(self, u):
        """Candidate directions: +-X, +-Y, +-Z, fastener and insertion axes, away-normals of planar contacts.
        Natural directions (how the part is most plausibly assembled), in this order of precedence: withdrawal along an
        inferred insertion axis; fastener withdrawal along its axis; away from the larger part it rests on (largest
        planar contact area summed per partner, partner larger by volume)."""
        inv, ctx = self.inv, self.ctx
        cands = [(v, "axis") for v in AXES6]
        sol = set(u.solids)
        uvol = sum(abs(inv.solids[k].volume or 0.0) for k in u.solids)
        per_partner = {}
        for (i, j), pr in ctx.pairs.items():
            if pr.status != "touching" or ((i in sol) == (j in sol)):
                continue
            other = inv.solids[j] if i in sol else inv.solids[i]
            for p in pr.planar:
                if p.get("area") and abs(p["gap"]) <= pr.eff_tol:
                    n = np.array(p["n"]) if i in sol else -np.array(p["n"])
                    key = (other.key, tuple(np.round(n, 6)))
                    a, _n, _o = per_partner.get(key, (0.0, n, other))
                    per_partner[key] = (a + p["area"], n, other)
        supports = sorted(per_partner.values(), key=lambda t: -t[0])
        for _a, n, other in supports[:4]:
            cands.append((-n, f"away from planar contact with {other.key}"))
        # the axes of its pin and bore features: coaxial cylinder contacts (touching or within the screening radius)
        # with another unit, both ways (SPEC 3.2; lane Q N1: in a rotated file the world axes are oblique to a pin)
        for (i, j), pr in sorted(ctx.pairs.items()):
            if pr.status not in ("touching", "near") or ((i in sol) == (j in sol)):
                continue
            other = inv.solids[j] if i in sol else inv.solids[i]
            for ax in self._fit_axes(pr):
                cands.append((ax, f"along the axis of a cylinder fit with {other.key}"))
                cands.append((-ax, f"along the axis of a cylinder fit with {other.key}"))
        nat = []
        for (i, j), cl in ctx.classes.items():
            ins = cl.get("insertion")
            if ins and ins.get("removal_direction") and inv.by_key[ins["inserted"]].idx in sol:
                v = np.array(ins["removal_direction"])
                cands.append((v, f"withdrawal from {ins['receiver']} along its insertion axis (inferred)"))
                nat.append((v, f"withdrawal from {ins['receiver']} along the inferred insertion axis"))
                u.natural_kind = "insertion"
        if not nat:
            for (i, j), cl in ctx.classes.items():
                fit = cl.get("fit")
                if fit and cl.get("cls") in ("thread_engagement", "press_fit", "cylindrical_fit_ambiguous",
                                             "fastener_overrun"):
                    sh = inv.by_key[fit["shank_solid"]]
                    if sh.idx in sol:
                        out = self._fastener_out(sh, fit)
                        if out is not None:
                            cands.append((out, f"withdrawal along the axis of {sh.key}"))
                            nat.append((out, f"fastener withdrawal along its axis ({cl['cls']})"))
                            u.natural_kind = "fastener"
            for k in u.solids:
                sc = inv.screws_by_solid.get(inv.solids[k].key)
                if sc:
                    v = -occ.unit(sc["axis_direction"])
                    cands.append((v, f"withdrawal of recognised screw {inv.solids[k].key}"))
                    nat.append((v, "recognised screw withdrawal along its axis"))
                    u.natural_kind = "fastener"
        if not nat:
            larger = [(a, n, other) for a, n, other in supports
                      if other.idx not in sol and abs(other.volume or 0.0) > uvol]
            sandwiched = any(float(np.dot(n1, n2)) < -0.9 for _a1, n1, _o1 in larger for _a2, n2, _o2 in larger)
            if larger and not sandwiched:
                a, n, other = larger[0]
                nat.append((-n, f"away from {other.key}, the larger part it rests on ({a:.4g} mm^2 of planar "
                                f"contact)"))
                u.natural_kind = "support"
        maxd = int(self.P["max_directions"])
        cos1 = 1.0 - 1e-12      # only numerically identical directions merge (lane Q FF2: 1 degree dropped fit axes)
        for v, why in cands:
            v = occ.unit(v)
            for k, (w, _lab, reasons) in enumerate(u.dirs):
                if float(np.dot(v, w)) >= cos1:
                    if why not in reasons:
                        reasons.append(why)
                    break
            else:
                if len(u.dirs) < maxd:
                    u.dirs.append((v, dir_label(v), [why]))
        u.natural_reason = {}
        for v, why in nat:
            v = occ.unit(v)
            for k, (w, _lab, _r) in enumerate(u.dirs):
                if float(np.dot(v, w)) >= cos1:
                    if k not in u.natural:
                        u.natural.append(k)
                        u.natural_reason[k] = why
                    break

    def _fastener_out(self, sh, fit):
        """Outward (withdrawal) direction of a fastener or pin: the recognised screw's head side, else the side of the
        fit's axial midpoint on which the shank's centroid lies (the bulk outside the hole)."""
        sc = self.inv.screws_by_solid.get(sh.key)
        if sc:
            return -occ.unit(sc["axis_direction"])
        if sh.centroid is None:
            return None
        d = occ.unit(fit["axis_direction"])
        m = np.asarray(fit["axis_point_mm"]) + 0.5 * (fit.get("t0", 0.0) + fit.get("t1", 0.0)) * d
        side = float(np.dot(np.asarray(sh.centroid) - m, d))
        if abs(side) < 1e-9:
            return None
        return d if side > 0 else -d

    # ------------------------------------------------------------------------------------------ relations
    def candidates(self, A, d, present):
        """Units that could block A along d (outer box tests: perpendicular projections overlap and B reaches ahead of
        A), nearest first, restricted to `present` (a list or set of units)."""
        key = (A.id, tuple(np.round(d, 9)))
        cache = self.__dict__.setdefault("_cand", {})
        lst = cache.get(key)
        if lst is None:
            e1, e2 = occ.perp_frame(d)
            out = []
            a1, a2 = occ.box_extent(A.box, e1), occ.box_extent(A.box, e2)
            ad = occ.box_extent(A.box, d)
            for B in self.units:
                if B is A:
                    continue
                b1, b2 = occ.box_extent(B.box, e1), occ.box_extent(B.box, e2)
                if a1[1] < b1[0] or b1[1] < a1[0] or a2[1] < b2[0] or b2[1] < a2[0]:
                    continue
                bd = occ.box_extent(B.box, d)
                if bd[1] <= ad[0] + self.tol:
                    continue
                out.append((max(0.0, bd[0] - ad[1]), B))
            out.sort(key=lambda t: (t[0], t[1].id))
            lst = cache[key] = [B for _g, B in out]
        ids = present if isinstance(present, set) else {u.id for u in present}
        return [B for B in lst if B.id in ids]

    def relation(self, A, k, B):
        key = (A.id, k, B.id)
        r = self.rels.get(key)
        if r is None:
            t0 = time.monotonic()
            try:
                r = self._relation(A, A.dirs[k][0], k, B)
            except Cancelled:
                raise
            except Exception as e:  # noqa: BLE001 - a failed relation is unresolved, never free
                r = Rel(UNRESOLVED, "error", note=f"{type(e).__name__}: {e}")
            self.stats[r.status] += 1
            self.stats["rule:" + r.rule] += 1
            self.stats["seconds"] += time.monotonic() - t0
            self.rels[key] = r
        return r

    def _pairs_between(self, A, B):
        out = []
        for a in A.solids:
            for b in B.solids:
                pr = self.ctx.pairs.get((min(a, b), max(a, b)))
                if pr is not None:
                    out.append((a, b, pr))
        return out

    def _relation(self, A, d, k, B):
        tol = self.tol
        # 1-2 with exact extents (the box tests ran in candidates())
        e1, e2 = occ.perp_frame(d)
        for e in (e1, e2):
            ea, eb = A.extent(e), B.extent(e)
            if ea is None or eb is None:
                return Rel(UNRESOLVED, "error", note="exact extent failed")
            if ea[1] < eb[0] - tol or eb[1] < ea[0] - tol:
                return Rel(FREE, "projection_disjoint")
        ad, bd = A.extent(d), B.extent(d)
        if ad is None or bd is None:
            return Rel(UNRESOLVED, "error", note="exact extent failed")
        if bd[1] <= ad[0] + tol:
            return Rel(FREE, "behind")
        S = bd[1] - ad[0] + 2 * tol
        prs = self._pairs_between(A, B)
        # 2b. a separating plane x . n = c with A wholly on its low side, B on its high side and d . n <= 0: A moving
        # along d stays on its side (exact extents; "behind" is the case n = -d)
        for n in self._separating_candidates(A, B, d, prs):
            ea, eb = A.extent(n), B.extent(n)
            if ea is None or eb is None:
                continue
            if ea[1] <= eb[0] + tol:
                return Rel(FREE, "separating_plane", note="plane normal (" + ", ".join(f"{x:.4g}" for x in n) + ")")
        statuses = {pr.status for _a, _b, pr in prs}
        if "unresolved" in statuses:
            return Rel(UNRESOLVED, "pair_unresolved", note="the pair analysis at the CAD pose was unresolved")
        if "interfering" in statuses:
            notes = []
            for a, b, pr in prs:
                if pr.status != "interfering":
                    continue
                cl = self.ctx.classes.get((pr.i, pr.j), {})
                ok = self._assumed_ok(A, d, cl)
                if not ok:
                    return Rel(UNRESOLVED, "starts_interfering",
                               note=f"{self.inv.solids[pr.i].key} and {self.inv.solids[pr.j].key} already interfere "
                                    f"({cl.get('cls', 'unclassified')}); no straight move is decided from an overlap")
                notes.append(ok)
            return Rel(ASSUMED, "assumed", note="; ".join(sorted(set(notes))))
        if "touching" not in statuses:
            return self._sweep_units(A, B, d, S, [])
        into, planes = [], []
        for a, b, pr in prs:
            if pr.status != "touching":
                continue
            for c in pr.coaxial:
                if abs(c["gap"]) > pr.eff_tol:
                    continue
                ax = occ.unit(c["axis_d"])
                a_convex = (c["convex"] == "i") == (pr.i == a)
                cos_d = abs(float(np.dot(d, ax)))
                if cos_d >= 1 - 1e-9 and S * math.sqrt(max(0.0, 1.0 - cos_d * cos_d)) <= pr.eff_tol:
                    # sliding along a line-to-line cylindrical contact: A's side stays inside (or outside) radius r;
                    # only when the move stays on the axis to within the tolerance over the whole stroke (lane Q FF1)
                    planes.append(("cyl", np.asarray(c["axis_o"], dtype=float), ax, c["r_convex"], a_convex))
                else:
                    into.append(("cyl", c))
            for p in pr.planar:
                if not p.get("area") or abs(p["gap"]) > pr.eff_tol:
                    continue
                n = np.array(p["n"]) if pr.i == a else -np.array(p["n"])
                pt = np.array(p["point"]) if p.get("point") else None
                if pt is None:
                    continue
                c = float(np.dot(n, pt))
                if float(np.dot(d, n)) > 1e-9:
                    into.append(("plane", n, c, p["area"], pt))
                else:
                    planes.append(("plane", n, c, p["area"]))
        if into:
            pts = [q[4] for q in into if q[0] == "plane"]
            w = self._witness(A.shapes, B.shapes, A, d, 0.0, S, point=pts[0] if pts else None)
            if w is not None:
                return w
            return Rel(UNRESOLVED, "into_contact_no_volume",
                       note="moving into a planar contact did not produce measurable overlap")
        r = self._sweep_units(A, B, d, S, planes)
        if r.status != UNRESOLVED or not planes:
            return r
        order = sorted((q for q in planes if q[0] == "plane"), key=lambda q: -q[3]) + \
            [q for q in planes if q[0] == "cyl"]
        for surf in order[:3]:
            r2 = self._split(A, B, d, S, planes, surf)
            if r2.status != UNRESOLVED:
                return r2
        return r

    def _fit_axes(self, pr):
        """Axes of the cylinder fits between the two solids of a touching or near pair: the strict coaxial records,
        and any convex cylinder of one solid near a concave cylinder of the other that is nearly coaxial with it
        (axes within 2 degrees, radii within the screening radius, the convex axis's midpoint within the radial gap
        plus 0.05 mm of the concave axis): a tilted or offset pin (lane Q FF3). Both axes are returned; directions are
        candidates only, and the sweep decides."""
        out = [occ.unit(c["axis_d"]) for c in pr.coaxial]
        if pr.near_faces is None:
            return out
        si, sj = self.inv.solids[pr.i], self.inv.solids[pr.j]
        gi = [si.fgeom[k] for k in pr.near_faces[0] if si.fgeom[k].kind == "cylinder"]
        gj = [sj.fgeom[k] for k in pr.near_faces[1] if sj.fgeom[k].kind == "cylinder"]
        cos2 = math.cos(math.radians(2.0))
        rad = max(self.P["static_clearance_mm"], self.P["near_band_mm"]) + 0.05
        for ga in gi:
            for gb in gj:
                if ga.convex == gb.convex or ga.d is None or gb.d is None:
                    continue
                gv, gc = (ga, gb) if ga.convex else (gb, ga)
                if abs(float(np.dot(gv.d, gc.d))) < cos2 or abs(gc.r - gv.r) > rad:
                    continue
                if gv.z0 is None or gv.z1 is None:
                    continue
                mid = gv.o + 0.5 * (gv.z0 + gv.z1) * gv.d
                w = mid - gc.o
                if float(np.linalg.norm(w - float(np.dot(w, gc.d)) * gc.d)) > abs(gc.r - gv.r) + 0.05:
                    continue
                out += [occ.unit(gv.d), occ.unit(gc.d)]
        return out

    def _separating_candidates(self, A, B, d, prs):
        cands = []
        for v in AXES6:
            cands.append(v)
        for a, b, pr in prs:
            if pr.status == "near" and pr.p_i and pr.p_j:
                w = np.array(pr.p_j) - np.array(pr.p_i)
                if pr.i != a:
                    w = -w
                if float(np.linalg.norm(w)) > 1e-9:
                    cands.append(occ.unit(w))
            for p in pr.planar:
                if p.get("area"):
                    n = np.array(p["n"]) if pr.i == a else -np.array(p["n"])
                    cands.append(occ.unit(n))
        out = []
        for n in cands:
            if float(np.dot(d, n)) > 1e-12:
                continue
            if any(float(np.dot(n, w)) > 1 - 1e-9 for w in out):
                continue
            out.append(n)
        return out[:12]

    def _assumed_ok(self, A, d, cl):
        """The reason text when an existing interference is an assumed withdrawal along d, else None: a thread
        engagement or press fit of a fastener or pin of A, withdrawn outward along its own axis; or an inferred
        nested insertion of A, withdrawn along its insertion axis. Both are listed as assumptions, never certified."""
        inv = self.inv
        fit = cl.get("fit")
        if fit and cl.get("cls") in ("thread_engagement", "press_fit", "fastener_overrun"):
            sh = inv.by_key[fit["shank_solid"]]
            if sh.idx in A.solids:
                out = self._fastener_out(sh, fit)
                if out is not None and float(np.dot(d, out)) > 1 - 1e-6:
                    return (f"{cl['cls'].replace('_', ' ')} of {sh.key}: withdrawal along its axis is assumed "
                            "(the thread or fit itself is not modelled)")
        ins = cl.get("insertion")
        if ins and ins.get("removal_direction") and inv.by_key[ins["inserted"]].idx in A.solids:
            if float(np.dot(d, occ.unit(ins["removal_direction"]))) > 1 - 1e-6:
                return (f"inferred insertion of {ins['inserted']} into {ins['receiver']}: withdrawal along the "
                        "insertion axis is assumed")
        return None

    # contact planes: n points from A to B; A lies on the side n . x <= c near the contact, B on n . x >= c
    def _keep_face(self, g, planes, side, solid=None):
        """False for a face lying in one of the contact surfaces with the contact orientation, which rule 3 sets aside:
        a planar face in a contact plane (A side: outward normal n; B side: outward normal -n), or the coaxial
        cylinder of a line-to-line cylindrical contact when the move is along its axis (A side: A's cylinder,
        B side: B's)."""
        if g.kind == "cylinder":
            for q in planes:
                if q[0] != "cyl":
                    continue
                _tag, o, ax, r, a_convex = q
                want_convex = a_convex if side == "A" else (not a_convex)
                if g.convex != want_convex or abs(g.r - r) > 1e-6 + self.tol:
                    continue
                if abs(float(np.dot(g.d, ax))) < 1 - 1e-9:
                    continue
                w = g.o - o
                if float(np.linalg.norm(w - float(np.dot(w, ax)) * ax)) <= 1e-6 + self.tol:
                    return False
            return True
        if g.kind != "plane":
            return True
        for q in planes:
            if q[0] != "plane":
                continue
            _tag, n, c, _a = q
            want = n if side == "A" else -n
            off = g.off if side == "A" else -g.off
            if float(np.dot(g.n, want)) > 1 - 1e-7 and abs(off - c) <= 1e-6 + self.tol:
                return False
        return True

    def _unit_faces(self, U, other_box, d, S, sign, planes, side):
        faces = []
        lo = other_box[:3] - self.tol - 1e-6
        hi = other_box[3:] + self.tol + 1e-6
        shift = sign * S * np.asarray(d)
        for k in U.solids:
            s = self.inv.solids[k]
            fb = s.face_boxes
            if not len(fb):
                continue
            blo = np.minimum(fb[:, :3], fb[:, :3] + shift)
            bhi = np.maximum(fb[:, 3:], fb[:, 3:] + shift)
            ok = np.all(blo <= hi, axis=1) & np.all(bhi >= lo, axis=1)
            for idx in np.nonzero(ok)[0]:
                g = s.fgeom[int(idx)]
                if planes and not self._keep_face(g, planes, side, solid=k):
                    continue
                faces.append(s.faces[int(idx)])
        return faces

    def _shape_faces(self, shape, other_box, d, S, sign, planes, side):
        faces = []
        lo = other_box[:3] - self.tol - 1e-6
        hi = other_box[3:] + self.tol + 1e-6
        shift = sign * S * np.asarray(d)
        for i, f in enumerate(occ.faces_of(shape), 1):
            b = occ.outer_box(f)
            blo = np.minimum(b[:3], b[:3] + shift)
            bhi = np.maximum(b[3:], b[3:] + shift)
            if not (np.all(blo <= hi) and np.all(bhi >= lo)):
                continue
            if planes and not self._keep_face(occ.face_geom(i, f), planes, side):
                continue
            faces.append(f)
        return faces

    def _sweep_units(self, A, B, d, S, planes):
        fa = self._unit_faces(A, B.box, d, S, +1, planes, "A")
        fb = self._unit_faces(B, A.box, d, S, -1, planes, "B")
        return self._sweep(fa, fb, A.shapes, B.shapes, A, d, S)

    def _split(self, A, B, d, S, planes, surf):
        """Rule 3 with one contact surface as a split (exact Booleans). A plane x . n = c (n from A to B; motion with
        d . n <= 0) or the cylinder of a line-to-line cylindrical contact (motion along its axis) divides space into
        A's side and B's side; both are invariant under the motion, so the piece of A on its side and the piece of B
        on its side can never interpenetrate. The other three piece pairs are swept, with the remaining contact
        surfaces set aside."""
        both = np.concatenate([np.minimum(A.box[:3], B.box[:3]), np.maximum(A.box[3:], B.box[3:])])
        center = (both[:3] + both[3:]) / 2.0
        big = float(np.linalg.norm(both[3:] - both[:3])) + S + 10.0
        if surf[0] == "plane":
            _t, n, c, _a = surf
            side_a = occ.slab_solid(n, c - big, c, center, big)
            side_b = occ.slab_solid(n, c, c + big, center, big)
            what = "contact plane"
        else:
            _t, o, ax, r, a_convex = surf
            o2 = o + float(np.dot(center - o, ax)) * ax - big * ax
            cyl = occ.cylinder_solid(o2, ax, r, 2 * big)
            box = occ.slab_solid(ax, float(np.dot(o2, ax)) - 1.0, float(np.dot(o2, ax)) + 2 * big + 1.0, o2, big)
            outside, _v = occ.cut(box, cyl)
            if outside is None:
                return Rel(UNRESOLVED, "error", note="split Boolean failed")
            side_a, side_b = (cyl, outside) if a_convex else (outside, cyl)
            what = "contact cylinder"
        pieces = {}
        for nm, U in (("A", A), ("B", B)):
            side_pieces = {"a": [], "b": []}
            for sh in U.shapes:
                vols = []
                for side, slab in (("a", side_a), ("b", side_b)):
                    shp, vol = occ.common(sh, slab)
                    if vol is None:
                        return Rel(UNRESOLVED, "error", note="split Boolean failed")
                    vols.append(vol)
                    if vol > self.vtol:
                        side_pieces[side].append(shp)
                total = abs(occ.volume(sh))
                if abs(sum(vols) - total) > max(1e-4 * total, 10 * self.vtol):
                    # a silently wrong split could certify a false "free": the pieces must add up to the whole
                    return Rel(UNRESOLVED, "error", note=f"split pieces of a solid of {nm} do not add up to its "
                                                         f"volume ({sum(vols):.6g} vs {total:.6g} mm^3)")
            for side in ("a", "b"):
                pieces[(nm, side)] = side_pieces[side] or None
        rest = [q for q in planes if q is not surf]
        evals = 0
        for xa, yb in (("b", "b"), ("a", "a"), ("b", "a")):
            X, Y = pieces[("A", xa)], pieces[("B", yb)]
            if X is None or Y is None:
                continue
            cx, cy = occ.compound(X), occ.compound(Y)
            bx, by = occ.outer_box(cx), occ.outer_box(cy)
            fx = self._shape_faces(cx, by, d, S, +1, rest, "A")
            fy = self._shape_faces(cy, bx, d, S, -1, rest, "B")
            r = self._sweep(fx, fy, X, Y, A, d, S)
            evals += r.evals
            if r.status != FREE:
                r.note = f"split at the {what}: pieces A-{xa}/B-{yb}: " + (r.note or "")
                return r
        return Rel(FREE, "contact_split", evals=evals,
                   note=f"the units are cut by their {what}; the pieces on opposite sides cannot meet during this "
                        "move, and every other piece pair was swept clear")

    def _sweep(self, fa, fb, shape_a, shape_b, A, d, S):
        """Conservative advancement on the exact distance between face sets fa (moving) and fb (fixed)."""
        if not fa or not fb:
            return Rel(FREE, "no_reachable_faces", note="no faces of either side can meet along the stroke")
        ca, cb = occ.compound(fa), occ.compound(fb)
        center = occ.local_center(ca, cb) + np.round(0.5 * S * np.asarray(d), 0)
        s, evals = 0.0, 0
        tol = self.tol
        min_adv = 1e-3
        while s <= S:
            self.ctx.control.check()
            if evals >= self.max_evals:
                return Rel(UNRESOLVED, "budget", evals=evals, note=f"stroke clear up to s = {s:.4g} of {S:.4g} mm, as the kernel measures it")
            r = occ.distance(occ.translated(ca, d, s), cb, multithread=False, center=center, all_solutions=True)
            evals += 1
            if r is None:
                return Rel(UNRESOLVED, "error", evals=evals, note=f"distance query failed at s = {s:.4g}")
            f = r.value
            if f > tol + min_adv:
                s += f - tol          # 1-Lipschitz: f > tol on [s, s + f - tol)
                continue
            w = self._witness(shape_a, shape_b, A, d, s, S,
                              point=[r.p1] + [sup[4] for sup in (r.supports or [])[1:6]])
            if w is not None:
                w.evals = evals
                if w.status == BLOCKED and w.point is None:
                    w.point = [float(x) for x in r.p2]
                return w
            return Rel(UNRESOLVED, "grazing", evals=evals, s_contact=s,
                       note=f"contact within {f:.2g} mm at s = {s:.4g} mm without measurable overlap just beyond "
                            "(sliding or tangent contact)")
        return Rel(FREE, "sweep", evals=evals, note=f"distance > {tol:g} mm over s in [0, {S:.4g}] mm, as the kernel measures it")

    @staticmethod
    def _shapes(x):
        return list(x) if isinstance(x, (list, tuple)) else [x]

    def _common_sum(self, shapes_a, shapes_b, d=None, s=0.0, verify=False):
        """Sum of exact common volumes over solid pairs (a compound of overlapping solids, such as a joined press fit,
        is never given to a Boolean as one argument). Returns (volume or None, largest common shape)."""
        total, best, bestv = 0.0, None, -1.0
        for a in self._shapes(shapes_a):
            a2 = occ.translated(a, d, s) if d is not None and s else a
            for b in self._shapes(shapes_b):
                shp, v = occ.common(a2, b, verify=verify)
                if v is None:
                    return None, None
                total += v
                if v > bestv:
                    best, bestv = shp, v
        return total, best

    def _witness(self, shape_a, shape_b, A, d, s, S, point=None):
        """Blocked-relation witness at s + w (w, 4w, 16w). First an exact point witness: the moving part's boundary point
        at first contact, carried forward to s + w, classified strictly inside the obstacle proves a positive overlap
        volume (a neighbourhood of an interior point of B meets interior points of A). Otherwise an exact Boolean
        common volume above the volume tolerance. A finding re-verifies its witness (verify_witness)."""
        steps = [s + m * self.w for m in (1.0, 4.0, 16.0) if s + m * self.w <= S + self.w]
        points = [] if point is None else ([point] if np.ndim(point) == 1 else list(point))
        for sw in steps:                       # exact point witnesses first (cheap), at every step
            for p0 in points:
                q = np.asarray(p0, dtype=float) + (sw - s) * np.asarray(d)
                if any(occ.classify(b, q) == "in" for b in self._shapes(shape_b)):
                    return Rel(BLOCKED, "witness_point", s_contact=s, s_witness=sw, point=[float(x) for x in q])
        bsteps = [x for x in (s + 4 * self.w, s + 16 * self.w) if x <= S + self.w] or steps[:1]
        for n, sw in enumerate(bsteps):        # then Booleans: 4w; 16w only after a small non-zero overlap
            vol, shp = self._common_sum(shape_a, shape_b, d, sw)
            if vol is not None and vol <= 1e-9 and n == 0:
                return None                    # no overlap at all: a sliding or tangent contact
            if vol is None:
                return Rel(UNRESOLVED, "error", note=f"witness Boolean failed at s = {sw:.4g}")
            if vol > self.vtol:
                rel = Rel(BLOCKED, "witness", s_contact=s, s_witness=sw, volume=vol)
                try:
                    rel.common_bbox = [float(x) for x in occ.optimal_box(shp)]
                    rel.intrusion = self._intrusion(A, d, sw, shp)
                except Exception:  # noqa: BLE001
                    pass
                return rel
        return None

    def _intrusion(self, A, d, sw, shp):
        """How far the blocking material reaches into A's cross-section from one edge: the smallest one-sided depth over
        two axes perpendicular to d. Material spanning A's whole extent on an axis gives no intrusion on that axis;
        None when no axis has a one-sided intrusion (a full block)."""
        best = None
        for e in occ.perp_frame(d):
            ea = A.extent(e)
            ec = occ.extent(shp, e)
            if ea is None or ec is None:
                continue
            hi = ec[1] >= ea[1] - 1e-3
            lo = ec[0] <= ea[0] + 1e-3
            if hi and lo:
                continue
            if hi:
                v = ea[1] - ec[0]
            elif lo:
                v = ec[1] - ea[0]
            else:
                continue
            best = v if best is None else min(best, v)
        return best

    # ------------------------------------------------------------------------------------------ analysis
    def direction_status(self, A, k, present, complete=False, max_blocked=None):
        """(status, [(B, Rel)]) for unit A along direction k against the units in `present`. Stops at the first
        blocked relation unless complete=True (then at `max_blocked` blocked relations, when given)."""
        rels = []
        status = FREE
        nblk = 0
        for B in self.candidates(A, A.dirs[k][0], present):
            r = self.relation(A, k, B)
            rels.append((B, r))
            if r.status == BLOCKED:
                status = BLOCKED
                nblk += 1
                if not complete or (max_blocked is not None and nblk >= max_blocked):
                    break
            elif r.status == UNRESOLVED and status == FREE:
                status = UNRESOLVED
        if status == FREE and any(r.status == ASSUMED for _b, r in rels):
            status = ASSUMED
        return status, rels

    def run(self, progress, control):
        """Assembled-state direction table, then the restricted sequential removal analysis."""
        units = self.units
        present = list(units)
        progress.begin("directions", "Removal directions in the assembled state",
                       planned=sum(len(u.dirs) for u in units))
        table = {}
        try:
            for u in units:
                for k in range(len(u.dirs)):
                    control.check()
                    table[(u.id, k)] = self.direction_status(u, k, present)
                    progress.tick(unresolved=1 if table[(u.id, k)][0] == UNRESOLVED else 0)
        except Cancelled:
            progress.end("partial", note="stopped: " + (control.reason or "cancelled"))
            self.table = table
            self.order, self.remaining = [], list(units)
            raise
        progress.end()
        self.table = table
        # sequential analysis
        progress.begin("sequence", "Restricted removal sequence (single units, straight moves)", planned=len(units))
        try:
            order, remaining = self._greedy(control, progress=progress)
        except Cancelled:
            progress.end("partial", note="stopped: " + (control.reason or "cancelled"))
            self.order, self.remaining = [], list(units)
            raise
        self.order, self.remaining = order, remaining
        progress.tick(len(remaining))
        progress.end(note=f"{len(order)} units removed in sequence; {len(remaining)} left")

    def verify_witness(self, A, k, B, r):
        """Recompute a blocked relation's witness as an exact Boolean with independent verification (occ.common
        verify=True), filling its volume, bounding box and intrusion. Internal sequencing uses the cheaper point or
        unverified witnesses (a wrong 'blocked' there only makes the analysis more conservative); a finding rests only
        on a verified Boolean. Returns the verified volume, or None (failed, disagreeing or no volume)."""
        if r.status != BLOCKED or r.s_witness is None:
            return None
        if r.verified is not None:
            return r.verified if r.verified > 0 else None
        d = A.dirs[k][0]
        vol, shp = self._common_sum(A.shapes, B.shapes, d, r.s_witness, verify=True)
        if vol is None or vol <= self.vtol:
            r.verified = 0.0
            return None
        r.verified = vol
        r.volume = vol
        try:
            r.common_bbox = [float(x) for x in occ.optimal_box(shp)]
            r.intrusion = self._intrusion(A, d, r.s_witness, shp)
        except Exception:  # noqa: BLE001
            pass
        return vol

    def _greedy(self, control, fixed=None, progress=None):
        """Restricted sequential removal: repeatedly remove a unit with a direction that is free (or assumed) against
        every unit still present. Event driven: a unit that cannot leave waits on the units that blocked it (first
        blocker of each direction, or the undecided ones) and is re-examined only when one of them leaves. `fixed`
        never leaves. Returns (order [(unit, k, status)], remaining units)."""
        present = {u.id for u in self.units}
        by_id = {u.id: u for u in self.units}
        order = []
        waiting = collections.defaultdict(set)
        queue = collections.deque(u for u in self.units if u is not fixed)
        queued = {u.id for u in queue}
        while queue:
            u = queue.popleft()
            queued.discard(u.id)
            if u.id not in present:
                continue
            control.check()
            found, blockers = None, set()
            for k in self._dir_order(u):
                st, rels = self.direction_status(u, k, present)
                if st in (FREE, ASSUMED):
                    found = (k, st)
                    break
                for b, r in rels:
                    if r.status in (BLOCKED, UNRESOLVED):
                        blockers.add(b.id)
            if found:
                present.discard(u.id)
                order.append((u, found[0], found[1]))
                if progress is not None:
                    progress.tick()
                for w in sorted(waiting.pop(u.id, ())):
                    if w in present and w not in queued:
                        queue.append(by_id[w])
                        queued.add(w)
            else:
                for b in blockers:
                    waiting[b].add(u.id)
        return order, [u for u in self.units if u.id in present]

    def removable_while_present(self, fixed, control):
        """Units the restricted sequence can remove while `fixed` stays in place (cached per fixed unit); None when
        the per-scan cap of such analyses is reached (the caller reads that as less certain)."""
        cache = self.__dict__.setdefault("_rwp", {})
        if fixed.id in cache:
            return cache[fixed.id]
        if len(cache) >= 60:
            return None
        order, rest = self._greedy(control, fixed=fixed)
        cache[fixed.id] = {u.id for u, _k, _st in order}
        self.__dict__.setdefault("_rwp_rest", {})[fixed.id] = rest
        return cache[fixed.id]

    def blocker_in(self, X, k, allowed):
        """(B, relation) of the first witnessed blocker of X along direction k among the units in `allowed`."""
        for B in self.candidates(X, X.dirs[k][0], allowed):
            r = self.relation(X, k, B)
            if r.status == BLOCKED:
                return B, r
        return None

    def stuck_set(self, units, anchor_id, control):
        """The greatest set S of `units` such that every candidate direction of every member has a witnessed blocker
        in S (or the anchor). Members are provably not removable by single straight moves while the others (and the
        anchor) stay; a unit held only by undecided or removable units is never in S."""
        S = {u.id for u in units if u.id != anchor_id}
        by_id = {u.id: u for u in self.units}
        extra = {anchor_id} if anchor_id else set()
        changed = True
        while changed:
            changed = False
            for uid in sorted(S):
                control.check()
                X = by_id[uid]
                allowed = (S - {uid}) | extra
                if not all(self.blocker_in(X, k, allowed) is not None for k in range(len(X.dirs))):
                    S.discard(uid)
                    changed = True
        return S

    def stuck_while_present(self, fixed, B, control):
        """True when B is in the stuck set of the units left by the restricted analysis with `fixed` held (anchor)."""
        removed = self.removable_while_present(fixed, control)
        if removed is None or B.id in removed:
            return False
        cache = self.__dict__.setdefault("_stuck", {})
        if fixed.id not in cache:
            rest = self.__dict__.get("_rwp_rest", {}).get(fixed.id) or []
            cache[fixed.id] = self.stuck_set(rest, fixed.id, control)
        return B.id in cache[fixed.id]

    def _dir_order(self, u):
        ks = list(range(len(u.dirs)))
        nat = [k for k in u.natural if k in ks]
        return nat + [k for k in ks if k not in nat]
