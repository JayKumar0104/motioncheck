"""Guided sliding contact (phase9/SPEC.md sections 1-7, errata P9-E1). Phase-9 development feature, not part of the
release baseline: only projects that declare [guides] or an operation of kind "slide" reach this module.

Interfaces (called from procedure.py and project.py):
  parse_guides(d, prj, *, err, num, alias_list) -> {name: GuideDef}
  parse_slide(ov, op, prj, guides, *, err, num, group_list, w)     fills a slide OperationDef
  semantic_guide(prj, guide_id) -> dict      declared keys (part of the operation's semantic_sha256)
  resolve_guide(guide, scene, matches) -> dict   faces measured on this revision, pairs, planes, allowance, binding
  binding_guide(record) -> list              context.binding.guide entries
  run_slide(prj, req, scene, matches, progress, budget) -> (result, items, SlideContext)

The certificate (SPEC 3 with P9-E1). M = moving solid(s), B = base solid(s), u the unit direction, pose t: M + t*u,
t in [0, T]. Guide planes P_k = {n_k.x = c_k}, k <= 3, built from resolved, on-guide pairs; c_k is the maximum over the
plane's declared base faces of their exact support along n_k (P9-E1 7).
  (a) Start pose: Boolean common volume of M and B (> 1e-3 mm^3: FAIL guide_penetration, bracketed by bisection on
      the Boolean along u); touching original face pairs listed with a class (information).
  (b) Cells: every solid of M and B is clipped to the regions of the sign vectors of the planes (Boolean commons with
      half-space prisms, replay.slide_region), verified (volumes sum; exact support extents on their sides within
      1e-6). Every original face is clipped to the cells the same way (face parts; areas sum within 1e-6 relative).
      A cell pair (Mc, Bc) is separated by the planes K where Mc is on the + side and Bc on the - side.
  (c) Separated pairs (P9-E1 1-5): face parts are classed D (declared), G (guide neighbourhood: exact intersection
      with a plane of K within 1e-6 of the declared closure, or inside the closed prism over that plane's declared
      faces), U (any other part reaching a plane of K), H (reaching none). Searches, engine 1-Lipschitz interval search
      on face-part compounds (seat._FaceSetSearch, exact B-rep distance): c1 U_M vs every base part, c2 every moving
      part vs U_B + H_B (floor min_clearance_mm), c3 H_M vs D_B + G_B (contact floor 1e-4). Witnesses of c1/c2 are
      classified on every extremal solution (off the declared closures: verified FAIL; in-plane area > 1e-4 mm^2:
      FAIL undeclared_contact; else INCONCLUSIVE guide_boundary_contact).
  (d) Non-separated pairs: engine.PairSearch on the cell solids (Boolean and containment tests), floor min_clearance.
  (e) Other obstacles: engine.PairSearch on whole solids, per (moving solid, obstacle).
Budget: 1200 decision evaluations per search (P9-E1 10). While the allowance is withheld every distance finding against
the base in (c)/(d) is INCONCLUSIVE `unbound` with the withholding code (P9-E1 8). PASS needs every stage proved and the
allowance granted; FAIL needs a verified witness; everything else is INCONCLUSIVE with a reason. Witnesses (family
"slide") are measured with replay.slide_shape / lift_off_measure, the functions `motioncheck replay` uses.
"""
from __future__ import annotations

import itertools
import math
import re
import time

from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from OCP.BRepGProp import BRepGProp
from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Plane, GeomAbs_Sphere
from OCP.GProp import GProp_GProps
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_VERTEX
from OCP.TopExp import TopExp_Explorer

from . import engine as _engine
from . import seat as _seat
from .errors import SetupError
from .project_types import GuideDef, GuidePairDef, SlideContext, pair_key, solid_key

NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
GUIDE_KEYS = {"moving", "base", "basis", "note", "pair"}
GUIDE_PAIR_KEYS = {"name", "normal", "moving_near_mm", "base_near_mm", "note"}
SLIDE_KEYS = {"guide", "direction", "to_mm", "obstacles", "exclude"}
MAX_PLANES = 3
NORMAL_SAME = 1e-6        # SPEC 1.1: pairs with the same declared normal (within 1e-6) ...
OFFSET_TOL = 1e-4         # ... whose base offsets agree within 1e-4 mm form one plane; on_guide within 1e-4
EPS = 1e-6                # cell sides, plane reach, closure containment (SPEC 3 b, P9-E1 3)
PERP_TOL = 1e-9           # |u.n| (P9-E1 9)
CONTACT_TOL = 1e-4        # mm: contact
VOL_TOL = 1e-3            # mm^3: verified penetration / interference
AREA_TOL = 1e-4           # mm^2: in-plane area contact (P9-E1 5)
MAX_EVALS = 1200          # P9-E1 10
BISECT_RES = 0.002        # mm (P9-E1 11)
RUN_SAMPLES = 16          # samples of one below-floor run classified on their extremal solutions (c1/c2)
FRAME = "assembly frame of input slot 1, mm; t = translation along the declared direction from the CAD pose"
NOT_CLAIMED = ["support or stability along the path: the path is prescribed, and the declared guide pairs can carry "
               "the part only for t in contact_possible_t_mm",
               "friction, force, tilt or rocking about a guide edge",
               "fit range of printed parts",
               "the guide neighbourhood (faces that meet a guide plane only on the declared faces' closures, or lie "
               "under them) is held only to non-penetration"]
REVERSE_CLAIM = "the same poses traversed back from t = {T:g} mm to 0 (sliding in), with the same status"
_PRIORITY = {"guide_penetration": 0, "undeclared_contact": 1, "interference": 2, "below_minimum": 3}
_FACE_CODES = {"missing": "guide_face_missing", "ambiguous": "guide_face_ambiguous", "unsupported": "guide_unsupported",
               "kernel_failure": "kernel_failure"}

_r, _rv, _dot, _unit = _seat._r, _seat._rv, _seat._dot, _seat._unit
_compound, _translate, _dist, _area, _volume = _seat._compound, _seat._translate, _seat._dist, _seat._area, _seat._volume
_gap, _proj, _shift, _point_box_gap = _seat._gap, _seat._proj, _seat._shift, _seat._point_box_gap
_as_edge, _as_vertex = _seat._as_edge, _seat._as_vertex


# =============================================================================================
# parsing (phase9/SPEC.md 1.1, 2; P9-E1 12)
# =============================================================================================

def _vec(v, what, err, num):
    if not isinstance(v, list) or len(v) != 3:
        raise err(f"{what} must be three numbers, e.g. [0, 0, 1]", "bad_range")
    x = [num(c, f"{what} component") for c in v]
    n = math.sqrt(sum(c * c for c in x))
    if not n > 0:
        raise err(f"{what} must not be [0, 0, 0]", "bad_range")
    return tuple(c / n for c in x)


def parse_guides(d, prj, *, err, num, alias_list):
    """[guides.NAME] tables -> {name: GuideDef}. Problems raise err(message, code) before any geometry."""
    raw = d.get("guides")
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise err("[guides] must be a table of guide tables", "bad_range")
    groups = getattr(prj, "groups", None) or {}
    out = {}
    for name, gv in raw.items():
        w = f"[guides.{name}]"
        if not NAME_RE.match(name):
            raise err(f"guide name {name!r} must be lower case letters, digits and _", "bad_range")
        if not isinstance(gv, dict):
            raise err(f"{w} must be a table", "bad_range")
        extra = set(gv) - GUIDE_KEYS
        if extra:
            raise err(f"{w}: unknown key(s) {sorted(extra)} (known: {sorted(GUIDE_KEYS)})", "unknown_key")
        al = {}
        for k in ("moving", "base"):
            if k not in gv:
                raise err(f"{w}: missing {k} (one part alias or group)", "bad_range")
            lst = alias_list(gv[k], f"{w}: {k}", groups_ok=True) if groups else alias_list(gv[k], f"{w}: {k}")
            if len(lst) != 1:
                raise err(f"{w}: {k} must be one part alias or one group", "bad_range")
            if lst[0] not in groups and prj.parts[lst[0]].many:
                raise err(f"{w}: {k} must name one part (alias {lst[0]!r} has many = true)", "bad_range")
            al[k] = lst[0]
        if al["moving"] == al["base"]:
            raise err(f"{w}: moving and base must be different parts", "bad_range")
        if groups:
            from .groups import expand
            both = [a for a in expand(groups, al["moving"]) if a in expand(groups, al["base"])]
            if both:
                raise err(f"{w}: moving and base share {', '.join(both)}; they must share no solid", "bad_range")
        basis = gv.get("basis")
        if basis is not None and (not isinstance(basis, str) or not basis.strip()):
            raise err(f"{w}: basis must be a short text", "bad_range")
        pairs_raw = gv.get("pair")
        if not isinstance(pairs_raw, list) or not pairs_raw:
            raise err(f"{w}: needs at least one [[guides.{name}.pair]] with normal, moving_near_mm and base_near_mm",
                      "bad_range")
        pairs, names = [], set()
        for i, pv in enumerate(pairs_raw, 1):
            pw = f"{w} pair {i}"
            if not isinstance(pv, dict):
                raise err(f"{pw} must be a table", "bad_range")
            extra = set(pv) - GUIDE_PAIR_KEYS
            if extra:
                raise err(f"{pw}: unknown key(s) {sorted(extra)} (known: {sorted(GUIDE_PAIR_KEYS)})", "unknown_key")
            pname = pv.get("name", f"pair_{i}")
            if not isinstance(pname, str) or not NAME_RE.match(pname):
                raise err(f"{pw}: name {pname!r} must be lower case letters, digits and _", "bad_range")
            if pname in names:
                raise err(f"{w}: duplicate pair name {pname!r}", "duplicate_id")
            names.add(pname)
            if "normal" not in pv:
                raise err(f"{pw}: missing normal (the outward unit normal of the base guide face)", "bad_range")
            n = _vec(pv["normal"], f"{pw}: normal", err, num)
            pts = {}
            for k in ("moving_near_mm", "base_near_mm"):
                v = pv.get(k)
                if not isinstance(v, list) or len(v) != 3:
                    raise err(f"{pw}: {k} must be three numbers (mm), a point on the face", "bad_range")
                pts[k] = tuple(num(x, f"{pw}: {k} component") for x in v)
            pairs.append(GuidePairDef(name=pname, normal=n, moving_near_mm=pts["moving_near_mm"],
                                      base_near_mm=pts["base_near_mm"], raw=dict(pv)))
        out[name] = GuideDef(id=name, moving=al["moving"], base=al["base"], pairs=pairs,
                             basis=basis.strip() if isinstance(basis, str) else None,
                             raw={k: v for k, v in gv.items() if k != "pair"})
    return out


def parse_slide(ov, op, prj, guides, *, err, num, group_list, w):
    """Fill a slide OperationDef (SPEC 2): op.guide, op.aliases (moving, base, obstacles, exclude), op.values (from_mm 0,
    to_mm, direction = the normalized declared direction). min_clearance_mm and band_mm are already in op.values."""
    gid = ov.get("guide")
    if not isinstance(gid, str) or gid not in guides:
        raise err(f"{w}: guide must name a guide in [guides] ({', '.join(guides) or 'none declared'})", "bad_range")
    g = guides[gid]
    op.guide = gid
    v = op.values
    if "direction" not in ov:
        raise err(f"{w}: missing direction (the unit slide direction u, e.g. [0, -1, 0])", "bad_range")
    v["direction"] = list(_vec(ov["direction"], f"{w}: direction", err, num))
    if "to_mm" not in ov:
        raise err(f"{w}: missing to_mm (the stroke along the direction)", "bad_range")
    v["to_mm"] = num(ov["to_mm"], f"{w}: to_mm", lo=0.0, lo_incl=False)
    v["from_mm"] = 0.0
    op.aliases = {"moving": [g.moving], "base": [g.base],
                  "obstacles": group_list(ov.get("obstacles", "*"), f"{w}: obstacles", allow_star=True)}
    if "exclude" in ov:
        op.aliases["exclude"] = group_list(ov["exclude"], f"{w}: exclude") if ov["exclude"] else []
    groups = getattr(prj, "groups", None) or {}
    from .groups import expand
    mv = set(expand(groups, g.moving))
    for role in ("obstacles", "exclude"):
        al = op.aliases.get(role)
        if not al or al == "*":
            continue
        both = sorted({m for a in al for m in expand(groups, a) if m in mv})
        if both:
            raise err(f"{w}: {role} names {', '.join(both)}, a moving part of guide {gid}; the moving part is never "
                      "its own obstacle", "bad_range")


def semantic_guide(prj, gid):
    """Declared keys of a guide (part of the operation's semantic_sha256; basis and notes are not hashed)."""
    g = prj.guides[gid]

    def sel(a):
        if a in (getattr(prj, "groups", None) or {}):
            from .groups import selector
            return selector(prj, a)
        pd = prj.parts[a]
        return {"input": pd.input, "select": list(pd.select), "many": pd.many}
    return {"moving": sel(g.moving), "base": sel(g.base),
            "pairs": [{"name": p.name, "normal": [round(float(x), 12) + 0.0 for x in p.normal],
                       "moving_near_mm": list(p.moving_near_mm), "base_near_mm": list(p.base_near_mm)}
                      for p in g.pairs]}


# =============================================================================================
# measurement on every revision (SPEC 1.2, P9-E1 7)
# =============================================================================================

def _support_min(shape, n):
    return -_engine.support(shape, [-x for x in n])[0]


def _support_max(shape, n):
    return _engine.support(shape, list(n))[0]


def _member_of(matches, alias, key):
    m = (matches or {}).get(alias)
    mo = getattr(m, "member_of", None) or {}
    return mo.get(key)


def _overlap_area(mface, bface, n, shift):
    try:
        op = BRepAlgoAPI_Common(_translate(mface, n, shift), bface) if shift else BRepAlgoAPI_Common(mface, bface)
        if not op.IsDone():
            return None
        return _area(op.Shape())
    except Exception:  # noqa: BLE001
        return None


def resolve_guide(guide, scene, matches):
    """SPEC 1.2 on this revision: every pair and side measured from its near point (seat._measure_side), the pair status
    (on_guide / off_guide / missing / ambiguous / unsupported), the guide planes from resolved on-guide pairs (P9-E1
    7, 8), each plane's offset c_k and exactness, the allowance and the binding entries. Never raises for geometry."""
    rec = {"id": guide.id, "moving": guide.moving, "base": guide.base, "planes": [], "pairs": [],
           "allowance": "withheld", "withheld_because": [], "reasons": [], "binding": []}
    cache = {}
    reasons = rec["reasons"]
    faces = {}                      # pair name -> (moving _Face, base _Face)

    def why(code, message, **extra):
        reasons.append({"code": code, "status": "INCONCLUSIVE", "message": message, **extra})

    hint = {"missing": "check the alias and the near point against `motioncheck project parts` and the CAD; the point "
                       "must lie within 0.5 mm of the guide face",
            "ambiguous": "give a point inside one face (moving_near_mm / base_near_mm), away from its edges",
            "unsupported": "a guide face must be planar; sliding on a curved face is not certified"}
    for p in guide.pairs:
        n = list(p.normal)
        pr = {"name": p.name, "plane": None, "status": None, "normal": _rv(n, 12), "moving_face": None,
              "base_face": None, "gap_mm": None, "area_start_mm2": None, "area_end_mm2": None,
              "contact_possible_t_mm": None, "message": None}
        sides = {}
        for side, near, want, alias in (("moving", p.moving_near_mm, [-x for x in n], guide.moving),
                                        ("base", p.base_near_mm, n, guide.base)):
            try:
                frec, fr = _seat._measure_side(alias, side, [float(c) for c in near], want, n, matches, cache)
            except Exception as e:  # noqa: BLE001 - a kernel failure: the face is not measured
                frec, fr = _seat._face_record(alias), None
                frec.update(status="kernel_failure", message=f"measuring the {side} face failed: {type(e).__name__}: {e}")
            if fr is not None:
                mem = _member_of(matches, alias, fr.key)
                if mem is not None:
                    frec["member"] = mem
            pr[f"{side}_face"] = frec
            sides[side] = fr
            if frec["status"] != "resolved":
                why(_FACE_CODES.get(frec["status"], "guide_face_missing"),
                    f"guide {guide.id} pair {p.name}: {side} face {frec['status']}: {frec['message']}",
                    pair=p.name, side=side, next_step=hint.get(frec["status"]))
        mf, bf = pr["moving_face"], pr["base_face"]
        if sides["moving"] is None or sides["base"] is None:
            st = mf["status"] if mf["status"] != "resolved" else bf["status"]
            pr["status"] = "missing" if st == "kernel_failure" else st
            pr["message"] = "; ".join(x["message"] for x in (mf, bf) if x["status"] != "resolved")
        else:
            mfr, bfr = sides["moving"], sides["base"]
            faces[p.name] = (mfr, bfr)
            gap = _dot(n, mfr.plane[1]) - _dot(n, bfr.plane[1])
            pr["gap_mm"] = _r(gap, 9)
            a0 = _overlap_area(mfr.face, bfr.face, n, -gap)
            pr["area_start_mm2"] = None if a0 is None else _r(a0, 6)
            if abs(gap) <= OFFSET_TOL:
                pr["status"] = "on_guide"
                pr["message"] = (f"on the guide: {mfr.name()} over {bfr.name()}, gap {gap:+.2e} mm, overlap at t = 0 "
                                 + (f"{a0:.4f} mm^2" if a0 is not None else "not measured (Boolean failed)"))
            else:
                pr["status"] = "off_guide"
                pr["message"] = (f"the moving face's plane is {gap:+.6f} mm from the base face's along n (limit "
                                 f"{OFFSET_TOL} mm): the pair is not coplanar")
                why("guide_not_seated", f"guide {guide.id} pair {p.name} is off the guide: {pr['message']}",
                    pair=p.name, gap_mm=pr["gap_mm"],
                    next_step="the declared faces must be coplanar (facing) at the CAD pose")
        rec["pairs"].append(pr)
        for side in ("moving", "base"):
            f = pr[f"{side}_face"]
            e = {"pair": p.name, "side": side, "status": f["status"], "solid": f["solid"],
                 "plane_offset_mm": None if f["plane_offset_mm"] is None else _r(f["plane_offset_mm"], 6),
                 "normal": None if f["normal"] is None else _rv(f["normal"], 9),
                 "area_mm2": None if f["area_mm2"] is None else _r(f["area_mm2"], 4)}
            if f.get("member") is not None:
                e["member"] = f["member"]
            rec["binding"].append(e)
    # planes: resolved, on-guide pairs grouped by declared normal (1e-6) and base offset (1e-4), first appearance
    planes = []
    for p, pr in zip(guide.pairs, rec["pairs"]):
        if pr["status"] != "on_guide":
            continue
        mfr, bfr = faces[p.name]
        n = list(p.normal)
        ob = _dot(n, bfr.plane[1])
        hit = next((pl for pl in planes if max(abs(pl["_n"][i] - n[i]) for i in range(3)) <= NORMAL_SAME
                    and abs(pl["_ob"] - ob) <= OFFSET_TOL), None)
        if hit is None:
            hit = {"index": len(planes), "_n": n, "_ob": ob, "pairs": [], "_m": [], "_b": []}
            planes.append(hit)
        hit["pairs"].append(p.name)
        hit["_m"].append(mfr)
        hit["_b"].append(bfr)
        pr["plane"] = hit["index"]
    for pl in planes:
        n = pl["_n"]
        try:
            c = max(_support_max(f.face, n) for f in pl["_b"])
            mins = [(_support_min(f.face, n), f) for f in pl["_m"]]
            low = min(mins, key=lambda x: x[0])
            depth = c - low[0]
            pl.update(offset_mm=c, exact=depth <= EPS, depth_mm=depth,
                      lowest_moving_face={"solid": low[1].key, "face_index": low[1].idx})
        except Exception as e:  # noqa: BLE001
            pl.update(offset_mm=None, exact=False, depth_mm=None, kernel=f"{type(e).__name__}: {e}")
            why("kernel_failure", f"guide {guide.id} plane {pl['index']}: the support extents of its faces could not be "
                f"measured ({pl['kernel']})", plane=pl["index"])
    rec["planes"] = [{"index": pl["index"], "normal": _rv(pl["_n"], 12),
                      "offset_mm": None if pl.get("offset_mm") is None else _r(pl["offset_mm"], 9),
                      "pairs": list(pl["pairs"]), "exact": bool(pl.get("exact")),
                      "depth_mm": None if pl.get("depth_mm") is None else _r(pl["depth_mm"], 9),
                      **({"lowest_moving_face": pl["lowest_moving_face"]} if pl.get("lowest_moving_face") else {})}
                     for pl in planes]
    rec["_planes"] = planes
    rec["_faces"] = faces
    if len(planes) > MAX_PLANES:
        why("guide_unsupported", f"guide {guide.id} has {len(planes)} distinct guide planes; at most {MAX_PLANES} are "
            "supported (phase9/SPEC.md 1.1)", planes=len(planes))
    codes = list(dict.fromkeys(r["code"] for r in reasons))
    rec["withheld_because"] = codes
    rec["allowance"] = "granted" if not codes and all(p["status"] == "on_guide" for p in rec["pairs"]) else "withheld"
    rec["binding_complete"] = all(p["moving_face"]["status"] == "resolved" and p["base_face"]["status"] == "resolved"
                                  for p in rec["pairs"])
    return rec


def binding_guide(record):
    """context.binding.guide: one entry per pair and side (status, solid, member, plane offset rounded to 1e-6 mm,
    normal, area rounded to 1e-4 mm^2)."""
    return None if record is None else record.get("binding")


def public_record(rec):
    """The guide record without the in-memory keys (JSON only)."""
    return {k: v for k, v in (rec or {}).items() if not k.startswith("_")}


# =============================================================================================
# face parts
# =============================================================================================

class _Part:
    """A face part: an original face of a solid (TopExp_Explorer order, from 1) clipped to one cell (and possibly split
    by a guide prism). `spec` is its replay part spec (replay.slide_part_shape)."""
    __slots__ = ("leaf", "key", "idx", "src", "shape", "signs", "clipped", "prisms", "lim", "area", "ext", "member",
                 "role", "inplane")

    def __init__(self, src, shape, signs, clipped, role, member=None, prisms=()):
        self.src, self.leaf, self.key, self.idx = src, src.leaf, src.key, src.idx
        self.shape, self.signs, self.clipped, self.role, self.member = shape, signs, clipped, role, member
        self.prisms = list(prisms)
        self.lim = src.lim if not clipped and not self.prisms else _seat._limits(_seat._bnd(shape))
        self.area = None
        self.ext = {}
        self.inplane = {}

    def spec(self):
        s = {"solid": self.key, "face_index": self.idx, "cell": self.signs if self.clipped else None}
        if self.prisms:
            s["prisms"] = [dict(p) for p in self.prisms]
        return s

    def ref(self):
        r = {"solid": self.key, "face_index": self.idx}
        if self.clipped:
            r["cell"] = self.signs
        if self.prisms:
            r["prism"] = self.prisms[-1]["mode"]
        if self.member is not None:
            r["member"] = self.member
        return r

    def name(self):
        return f"{self.key} face {self.idx}" + (f" (cell {self.signs})" if self.clipped else "") + \
            (f" ({self.prisms[-1]['mode']} the guide prism)" if self.prisms else "")


def _sub_shapes(shape, kind):
    out, e = [], TopExp_Explorer(shape, kind)
    while e.More():
        out.append(e.Current())
        e.Next()
    return out


def usable_solutions(a, b):
    """Every extremal solution of two shapes whose points can be used as a witness: ([(point on a, point on b)],
    number dropped), or (None, 0) when the query fails. BRepExtrema can leave solution points unset at (0, 0, 0) for
    edge-on-face contacts (reproduced on an L-rail tray, phase9/lanes/slide/probes/spurious_points_probe.py);
    seat._solutions rebuilds a point whose pair distance disagrees with the value. On top of that a pair is used only
    when each point lies within 1e-6 mm of its own shape, so an unset point can never decide a classification (fail
    closed: a witness with no usable point is not verified)."""
    sols = _seat._solutions(a, b)
    if sols is None:
        return None, 0
    good, dropped = [], 0
    for p1, p2 in sols:
        d1, d2 = _seat._point_dist(p1, a), _seat._point_dist(p2, b)
        if d1 is None or d2 is None or d1 > EPS or d2 > EPS:
            dropped += 1
            continue
        good.append((p1, p2))
    return good, dropped


def _length(shape):
    g = GProp_GProps()
    BRepGProp.LinearProperties_s(shape, g)
    return abs(g.Mass())


# =============================================================================================
# the certificate
# =============================================================================================

class _Slide:
    def __init__(self, prj, req, scene, matches, progress, budget):
        self.prj, self.req, self.scene, self.matches = prj, req, scene, matches
        self.progress = progress or (lambda *_: None)
        self.t0 = time.time()
        mx = getattr(budget, "max_seconds_per_requirement", None) if budget is not None else None
        self.deadline = self.t0 + float(mx) if mx else None
        v = req.values
        self.u = _unit(v["direction"])
        self.T = float(v["to_mm"])
        self.floor = float(v["min_clearance_mm"])
        self.band = float(v.get("band_mm", 0.005))
        self.rid = req.id
        self.opid = self.rid.split("/", 1)[-1]
        self.reasons, self.fail_cands, self.unproved, self.witness_plans = [], [], [], []
        self.cache = {}
        self.evals = 0
        self.searches = []          # (stage, PairResult, record)
        self.limit_cands = []       # (margin, criterion, closest dict, bound, pair)
        self.M, self.B, self.obstacles = [], [], []
        self.st_floor = _engine.Settings(min_clearance=self.floor, band=self.band, max_evals=MAX_EVALS)
        # c3: FAIL at <= 1e-4 (clamped to 0 by the engine), near_threshold in (1e-4, 1e-4 + band), target 1e-4 + band
        self.st_contact = _engine.Settings(min_clearance=CONTACT_TOL + self.band / 2.0, band=self.band / 2.0,
                                           max_evals=MAX_EVALS)
        self.cells, self.parts, self.regions = {}, {}, {}
        self.split_ok = True
        self.spec = {"planes": []}
        self._lim = None
        self._ff = None
        self.non_guide_closest = []     # closest records of c1/c2/d (the guide item's value)
        self.dropped_points = 0         # extremal solution pairs dropped as unusable (usable_solutions)

    # ---- bookkeeping ----------------------------------------------------------------------------
    def log(self, msg):
        try:
            self.progress("    slide: " + msg)
        except Exception:  # noqa: BLE001
            pass

    def reason(self, code, status, message, **extra):
        r = {"code": code, "status": status, "message": message}
        r.update({k: v for k, v in extra.items() if v is not None})
        self.reasons.append(r)
        return r

    def kernel(self, stage, message, **extra):
        t = extra.get("t_mm")
        self.unproved.append({"interval_mm": [t, t] if t is not None else [0.0, self.T], "pair": extra.get("pair"),
                              "code": "kernel_failure", "stage": stage})
        return self.reason("kernel_failure", "INCONCLUSIVE", f"{stage}: {message}", stage=stage,
                           next_step="re-export the parts; check for broken or self-intersecting solids", **extra)

    def out_of_time(self):
        return self.deadline is not None and time.time() > self.deadline

    def leaves(self, role):
        v = self.req.aliases.get(role)
        if v is None:
            return []
        if v == "*":
            return list(self.scene.leaves)
        present = {id(lf) for lf in self.scene.leaves}
        out, seen = [], set()
        for a in v:
            m = self.matches.get(a)
            if m is None or m.status != "matched" or getattr(m, "identity", None) == "match_changed":
                continue
            for lf in m.leaves:
                if id(lf) in present and id(lf) not in seen:
                    seen.add(id(lf))
                    out.append(lf)
        return out

    def member(self, key):
        for role in ("moving", "base"):
            al = (self.req.aliases.get(role) or [None])[0]
            m = _member_of(self.matches, al, key)
            if m is not None:
                return m
        return None

    # ---- the run ----------------------------------------------------------------------------------
    def run(self):
        req = self.req
        ctx = req.context or {}
        op = ctx.get("operation")
        gid = getattr(op, "guide", None) or (req.raw or {}).get("guide")
        gd = (getattr(self.prj, "guides", None) or {}).get(gid)
        if gd is None:
            raise SetupError(f"{req.id}: guide {gid!r} is not declared in [guides]", code="bad_range")
        rec = ctx.get("guide")
        if not isinstance(rec, dict) or "_planes" not in rec:
            rec = resolve_guide(gd, self.scene, self.matches)
        self.gd, self.rec = gd, rec
        self.M, self.B = self.leaves("moving"), self.leaves("base")
        mb = {id(lf) for lf in self.M + self.B}
        excl = {id(lf) for lf in self.leaves("exclude")}
        self.obstacles = [lf for lf in self.leaves("obstacles") if id(lf) not in mb and id(lf) not in excl]
        self.excluded_base = [solid_key(lf) for lf in self.leaves("exclude") if any(lf is b for b in self.B)]
        self.planes = [pl for pl in rec.get("_planes") or []]
        self.out = self._skeleton()
        self.log(f"guide {gd.id}: {len(rec['pairs'])} pair(s) on {len(self.planes)} plane(s), allowance "
                 f"{rec['allowance']}; {len(self.M)} moving / {len(self.B)} base solid(s), {len(self.obstacles)} other "
                 "obstacle(s)")
        for r in rec.get("reasons") or []:
            self.reasons.append(dict(r, stage="guide"))
            self.unproved.append({"interval_mm": [0.0, 0.0], "pair": None, "code": r["code"], "stage": "guide"})
        self.withheld = rec.get("allowance") != "granted"
        self.withheld_code = (rec.get("withheld_because") or ["guide_not_seated"])[0]
        if not self.M or not self.B:
            self.reason("guide_face_missing", "INCONCLUSIVE", "the moving or base part has no usable solid in this state",
                        stage="guide")
            self.unproved.append({"interval_mm": [0.0, self.T], "pair": None, "code": "guide_face_missing",
                                  "stage": "guide"})
            for k in ("start", "split"):
                self.out[k]["status"] = "not_run"
            return self._finish()
        self.mfaces = [fr for lf in self.M for fr in _seat._faces_of(lf, self.cache)]
        self.bfaces = [fr for lf in self.B for fr in _seat._faces_of(lf, self.cache)]
        self._declared()
        self._motion_fields()
        unsupported = self._unsupported()
        nonexact = [pl for pl in self.planes if not pl.get("exact")]
        self._start()
        if unsupported:
            self.out["split"]["status"] = "not_run"
            self.out["split"]["note"] = "not run: the guide is unsupported (P9-E1 9)"
        elif nonexact:
            self._not_seated(nonexact)
        else:
            self._split()
            if self.split_ok:
                self._pairs()
        self._others()
        return self._finish()

    def _unsupported(self):
        """P9-E1 9: path not perpendicular to every declared guide normal, more than 3 planes, or a non-planar declared
        guide face."""
        bad = False
        seen = set()
        for p in self.gd.pairs:
            n = _unit(p.normal)
            d = abs(_dot(self.u, n))
            key = tuple(round(x, 9) for x in n)
            if d > PERP_TOL and key not in seen:
                seen.add(key)
                ang = math.degrees(math.asin(min(1.0, d)))
                self.reason("guide_unsupported", "INCONCLUSIVE",
                            f"the direction {_rv(self.u, 6)} is not parallel to the guide plane of pair {p.name} (normal "
                            f"{_rv(n, 6)}): |u.n| = {d:.3g}, {ang:.6f} deg out of the plane; the guide contract covers a "
                            "straight path parallel to every guide plane", stage="path", pair=p.name, angle_deg=_r(ang, 9),
                            next_step="give a direction parallel to every guide plane (perpendicular to its normal)")
                self.unproved.append({"interval_mm": [0.0, self.T], "pair": None, "code": "guide_unsupported",
                                      "stage": "path"})
                bad = True
        codes = {r["code"] for r in self.rec.get("reasons") or []}
        if "guide_unsupported" in codes:
            bad = True
        return bad

    def _not_seated(self, nonexact):
        """P9-E1 7: a plane whose declared moving faces reach below c_k - 1e-6: stages (b)-(d) do not run; FAIL
        guide_penetration when the start volume exceeds 1e-3 mm^3 (already reasoned by (a)), else guide_not_seated."""
        self.out["split"]["status"] = "not_run"
        self.out["split"]["note"] = "not run: a guide plane is not exact (P9-E1 7)"
        if self.out["start"].get("penetration") is not None:
            return
        for pl in nonexact:
            depth = pl.get("depth_mm")
            self.reason("guide_not_seated", "INCONCLUSIVE",
                        f"guide plane {pl['index']} (pairs {', '.join(pl['pairs'])}) is not exact: a declared moving face "
                        + (f"reaches {depth:.9f} mm below the plane offset c = {pl['offset_mm']:.9f} mm (limit {EPS} mm)"
                           if depth is not None else "could not be measured")
                        + "; the cells cannot be separated exactly", stage="guide", plane=pl["index"],
                        depth_mm=None if depth is None else _r(depth, 9), faces=pl.get("lowest_moving_face"),
                        next_step="make the declared moving and base faces coplanar in CAD (or declare the true contact)")
            self.unproved.append({"interval_mm": [0.0, self.T], "pair": None, "code": "guide_not_seated",
                                  "stage": "guide"})

    # ---- skeleton, declared faces, per-operation pair fields ------------------------------------------
    def _skeleton(self):
        rec = self.rec
        return {
            "kind": "slide", "verdict": "INCONCLUSIVE", "reasons": [],
            "guide": {"id": self.gd.id, "moving": self.gd.moving, "base": self.gd.base, "planes": rec.get("planes") or [],
                      "pairs": [dict(p) for p in rec.get("pairs") or []], "allowance": rec.get("allowance"),
                      "withheld_because": list(rec.get("withheld_because") or []),
                      "binding_complete": rec.get("binding_complete")},
            "path": {"direction": _rv(self.u, 12), "from_mm": 0.0, "to_mm": self.T, "frame": FRAME},
            "requirement": {"min_clearance_mm": self.floor, "band_mm": self.band, "contact_floor_mm": CONTACT_TOL,
                            "basis": self.req.values.get("basis")},
            "solids": {"moving": [solid_key(lf) for lf in self.M], "base": [solid_key(lf) for lf in self.B],
                       "obstacles": [solid_key(lf) for lf in self.obstacles],
                       **({"excluded_base": self.excluded_base} if self.excluded_base else {})},
            "start": {"status": None, "common_volume_mm3": None, "boolean_ok": None, "contacts": [], "penetration": None},
            "split": {"status": None, "verified": None, "planes": None, "cells": {"moving": [], "base": []},
                      "face_parts": None},
            "separated": [], "traces": [], "non_separated": [], "others": [],
            "first_failure": None, "first_unproved": None, "limiting": None, "reverse": None,
            "end_pose": {"t_mm": self.T, "translation_mm": [_r(self.T * c, 9) for c in self.u]},
            "search_budget": {"max_evals": MAX_EVALS, "basis": "phase9/SPEC.md 3 (g), P9-E1 10: the 1-Lipschitz search's "
                              "decision budget per search; the proof rules are unchanged"},
            "witnesses": [],
        }

    def _declared(self):
        """The declared guide faces (global, on the original solids, P9-E1 1) per plane and side."""
        faces = self.rec.get("_faces") or {}
        byref = {(fr.key, fr.idx): fr for fr in self.mfaces + self.bfaces}
        self.dm_plane, self.db_plane = {}, {}
        for pl in self.planes:
            k = pl["index"]
            self.dm_plane[k] = [byref.get((f.key, f.idx), f) for f in pl["_m"]]
            self.db_plane[k] = [byref.get((f.key, f.idx), f) for f in pl["_b"]]
        self.dm_all = {(f.key, f.idx) for fs in self.dm_plane.values() for f in fs}
        self.db_all = {(f.key, f.idx) for fs in self.db_plane.values() for f in fs}
        self.pair_faces = faces

    def _motion_fields(self):
        """Per pair: area at t = T and contact_possible_t_mm (P9-E1 11), for this operation's u and T."""
        u, T = self.u, self.T
        for pr in self.out["guide"]["pairs"]:
            ff = self.pair_faces.get(pr["name"])
            if ff is None:
                continue
            mfr, bfr = ff
            n = pr["normal"]
            gap = pr.get("gap_mm") or 0.0
            try:
                sh = _translate(_translate(mfr.face, n, -gap), u, T)
                op = BRepAlgoAPI_Common(sh, bfr.face)
                pr["area_end_mm2"] = _r(_area(op.Shape()), 6) if op.IsDone() else None
            except Exception:  # noqa: BLE001
                pr["area_end_mm2"] = None
            try:
                mn_m, mx_m = _support_min(mfr.face, u), _support_max(mfr.face, u)
                mn_b, mx_b = _support_min(bfr.face, u), _support_max(bfr.face, u)
                v = [n[1] * u[2] - n[2] * u[1], n[2] * u[0] - n[0] * u[2], n[0] * u[1] - n[1] * u[0]]
                vn = math.sqrt(sum(x * x for x in v))
                lateral = True
                if vn > 1e-12:
                    v = [x / vn for x in v]
                    lm = (_support_min(mfr.face, v), _support_max(mfr.face, v))
                    lb = (_support_min(bfr.face, v), _support_max(bfr.face, v))
                    lateral = lm[0] <= lb[1] + EPS and lb[0] <= lm[1] + EPS
                a, b = max(0.0, mn_b - mx_m), min(T, mx_b - mn_m)
                pr["contact_possible_t_mm"] = [_r(a, 6), _r(b, 6)] if (a <= b and lateral) else None
            except Exception:  # noqa: BLE001 - reporting only
                pr["contact_possible_t_mm"] = None
            pr["contact_possible_note"] = "a window that contains every t of overlap (u-extents; v-extents checked)"

    # ---- (a) start pose ---------------------------------------------------------------------------
    def _volume_at(self, t):
        tot = 0.0
        for m in self.M:
            mm = _translate(m.shape, self.u, t) if t else m.shape
            mlim = _shift(_seat._limits(_seat._bnd(m.shape)), self.u, t)
            for b in self.B:
                if _gap(mlim, _seat._limits(_seat._bnd(b.shape))) > 0.0:
                    continue
                v = _engine._common_volume(mm, b.shape)
                if v is None:
                    return None
                tot += v
        return tot

    def _start(self):
        st = self.out["start"]
        v = self._volume_at(0.0)
        st["boolean_ok"] = v is not None
        st["common_volume_mm3"] = None if v is None else _r(v, 9)
        if v is None:
            st["status"] = "INCONCLUSIVE"
            self.kernel("start", "the Boolean common of the moving and base solids failed at t = 0; penetration cannot be "
                        "excluded", t_mm=0.0)
            return
        self.witness_plans.append({"kind": "start_volume", "t": 0.0,
                                   "m": [{"solid": solid_key(lf), "face_index": None, "cell": None} for lf in self.M],
                                   "o": [{"solid": solid_key(lf), "face_index": None, "cell": None} for lf in self.B],
                                   "measure": ["distance", "common_volume"],
                                   "claim": "penetration" if v > VOL_TOL else "no_penetration",
                                   "source": "result.start.common_volume_mm3", "item": "guide"})
        faces = None
        if v > VOL_TOL:
            lo, hi, vhi = 0.0, None, None
            vt = self._volume_at(self.T) if not self.out_of_time() else None
            if vt is not None and vt <= VOL_TOL:
                hi, vhi = self.T, vt
            elif vt is not None:
                lo = self.T
            while hi is not None and hi - lo > BISECT_RES and not self.out_of_time():
                mid = (lo + hi) / 2.0
                vm = self._volume_at(mid)
                if vm is None:
                    break
                if vm > VOL_TOL:
                    lo = mid
                else:
                    hi, vhi = mid, vm
            faces = self._penetration_faces()
            pen = {"t_mm": 0.0, "common_volume_mm3": _r(v, 9), "interval_mm": [0.0, _r(lo, 6)],
                   "bracket_mm": [0.0, _r(hi if hi is not None else self.T, 6)],
                   "end_bracket_mm": [_r(lo, 6), None if hi is None else _r(hi, 6)],
                   "volume_at_end_bracket_mm3": [None, None if vhi is None else _r(vhi, 9)], "faces": faces,
                   "note": "overlap measured by the Boolean at t = 0; its end bracketed by bisection on the Boolean along u"
                           + ("" if hi is not None else "; still overlapping at t = to_mm")}
            st["penetration"] = pen
            pair = [solid_key(self.M[0]), solid_key(self.B[0])]
            if faces.get("pairs"):
                pair = [faces["pairs"][0]["moving_face"]["solid"], faces["pairs"][0]["base_face"]["solid"]]
            self.reason("guide_penetration", "FAIL",
                        f"the moving and base solids overlap at the start pose: common volume {v:.6f} mm^3 (> {VOL_TOL} "
                        f"mm^3); still overlapping at t = {lo:.4f} mm" + (f", clear by t = {hi:.4f} mm" if hi is not None
                                                                          else ""),
                        t_mm=0.0, interval=[0.0, _r(lo, 6)], bracket_mm=pen["bracket_mm"], pair=pair,
                        faces=faces.get("pairs"), stage="start",
                        next_step="a face of the base reaches into the moving part at the CAD pose: correct it in CAD")
            fp = faces.get("pairs") or []
            ffaces = {"moving": fp[0]["moving_face"] if fp else None, "base": fp[0]["base_face"] if fp else None,
                      "pairs": fp}
            self.fail_cands.append({"t": 0.0, "kind": "guide_penetration", "interval_mm": pen["interval_mm"],
                                    "bracket_mm": pen["bracket_mm"], "pair": pair, "faces": ffaces,
                                    "common_volume_mm3": _r(v, 9), "distance_mm": 0.0, "stage": "start",
                                    "witness_id": f"{self.rid}/start_volume"})
        self._start_contacts(faces)
        st["status"] = ("FAIL" if st["penetration"] else "PASS")

    def _penetration_faces(self):
        mset, bset = set(), set()
        for m in self.M:
            for b in self.B:
                try:
                    op = BRepAlgoAPI_Common(m.shape, b.shape)
                    if not op.IsDone():
                        continue
                    for fr in _seat._faces_of(m, self.cache):
                        if not op.IsDeleted(fr.face):
                            mset.add((fr.key, fr.idx))
                    for fr in _seat._faces_of(b, self.cache):
                        if not op.IsDeleted(fr.face):
                            bset.add((fr.key, fr.idx))
                except Exception:  # noqa: BLE001 - reporting only
                    continue
        byref = {(fr.key, fr.idx): fr for fr in self.mfaces + self.bfaces}
        pairs = []
        for mk in sorted(mset):
            for bk in sorted(bset):
                fm, fb = byref.get(mk), byref.get(bk)
                if fm is None or fb is None or _gap(fm.lim, fb.lim) > CONTACT_TOL:
                    continue
                r = _dist(fm.face, fb.face)
                if r is not None and r[0] <= CONTACT_TOL:
                    pairs.append({"moving_face": fm.ref(), "base_face": fb.ref(), "witness_mm": _rv(r[1], 6)})
        self._pen_sets = (mset, bset)
        return {"moving": [{"solid": k, "face_index": i} for k, i in sorted(mset)],
                "base": [{"solid": k, "face_index": i} for k, i in sorted(bset)], "pairs": pairs}

    def _start_contacts(self, pen_faces):
        """Touching original face pairs at t = 0 with a class (information only; (c)-(e) decide; P9-E1 11)."""
        st = self.out["start"]
        pm, pb = getattr(self, "_pen_sets", (set(), set()))
        dm = _compound([f.face for fs in self.dm_plane.values() for f in fs]) if self.dm_all else None
        db = _compound([f.face for fs in self.db_plane.values() for f in fs]) if self.db_all else None
        plane_m = {(f.key, f.idx): k for k, fs in self.dm_plane.items() for f in fs}
        plane_b = {(f.key, f.idx): k for k, fs in self.db_plane.items() for f in fs}
        n_cls = {}
        for fm in self.mfaces:
            for fb in self.bfaces:
                if _gap(fm.lim, fb.lim) > CONTACT_TOL:
                    continue
                r = _dist(fm.face, fb.face)
                if r is None or r[0] > CONTACT_TOL:
                    continue
                mk, bk = (fm.key, fm.idx), (fb.key, fb.idx)
                c = {"moving_face": fm.ref(), "base_face": fb.ref(), "class": None, "area_mm2": None,
                     "witness_mm": _rv(r[2], 6), "distance_mm": _r(r[0], 9)}
                if mk in plane_m and bk in plane_b and plane_m[mk] == plane_b[bk]:
                    c["class"] = "guide"
                elif pen_faces is not None and mk in pm and bk in pb:
                    c["class"] = "penetration"
                else:
                    sols, dropped = usable_solutions(fm.face, fb.face)
                    self.dropped_points += dropped
                    if dm is None or db is None:
                        c["class"] = "undeclared"
                    elif not sols:
                        c["class"] = "unclassified"
                        c["why"] = f"no usable extremal solution ({dropped} dropped: a point off its own shape)"
                    else:
                        on = True
                        for p1, p2 in sols:
                            a, b = _seat._point_dist(p1, dm), _seat._point_dist(p2, db)
                            if a is None or b is None or a > EPS or b > EPS:
                                on = False
                                break
                        c["class"] = "patch_boundary" if on else "undeclared"
                pm_, pb_ = fm.plane, fb.plane
                if pm_ is not None and pb_ is not None and max(abs(pm_[0][i] + pb_[0][i]) for i in range(3)) <= 1e-6:
                    nb = pb_[0]
                    a = _overlap_area(fm.face, fb.face, nb, _dot(nb, pb_[1]) - _dot(nb, pm_[1]))
                    c["area_mm2"] = None if a is None else _r(a, 6)
                n_cls[c["class"]] = n_cls.get(c["class"], 0) + 1
                st["contacts"].append(c)
        st["contact_classes"] = n_cls
        st["note"] = "information only (phase9/SPEC.md 3 a): stages (c)-(e) decide"
        self.log(f"start pose: common volume {st['common_volume_mm3']} mm^3; {len(st['contacts'])} touching face "
                 f"pair(s) {n_cls}")

    # ---- (b) cells and face parts ---------------------------------------------------------------
    def _split(self):
        from .replay import lift_off_clip, lift_off_clip_solid, slide_region
        sp = self.out["split"]
        K = len(self.planes)
        allb = [fr.lim for fr in self.mfaces + self.bfaces]
        box = [min(b[i] for b in allb) for i in range(3)] + [max(b[i + 3] for b in allb) for i in range(3)]
        centre = [(box[i] + box[i + 3]) / 2.0 for i in range(3)]
        half = math.dist(box[:3], box[3:]) + 10.0
        self.spec = {"planes": [{"index": pl["index"], "normal": list(pl["_n"]), "offset_mm": float(pl["offset_mm"])}
                                for pl in self.planes],
                     "centre_mm": [_r(c, 6) for c in centre], "half_size_mm": _r(half, 3)}
        self.n = [list(pl["_n"]) for pl in self.planes]
        self.c = [float(pl["offset_mm"]) for pl in self.planes]
        sp["planes"] = self.spec
        all_signs = ["".join(s) for s in itertools.product("+-", repeat=K)] if K else [""]
        self.regions = {}
        for s in all_signs:
            if not s:
                continue
            try:
                self.regions[s] = slide_region(self.spec, s)
            except Exception as e:  # noqa: BLE001
                self.split_ok = False
                self.kernel("split", f"the cell region {s} could not be built: {type(e).__name__}: {e}")
        if not self.split_ok:
            sp["status"], sp["verified"] = "INCONCLUSIVE", False
            return
        live = [s for s in all_signs if not s or self.regions.get(s) is not None]
        self.cells = {}
        rows = {"moving": [], "base": []}
        for role, leaves in (("moving", self.M), ("base", self.B)):
            for lf in leaves:
                key = solid_key(lf)
                mem = self.member(key)
                probs = []
                try:
                    vol = _volume(lf.shape)
                    sides = self._sides(lf.shape, _seat._limits(_seat._bnd(lf.shape)))
                    cand = [s for s in live if all(s[k] in sides[k] for k in range(K))]
                    tot = 0.0
                    for s in cand:
                        if len(cand) == 1:
                            sh, v = lf.shape, vol
                        else:
                            sh = lift_off_clip_solid(lf.shape, self.regions[s])
                            v = _volume(sh) if sh is not None else 0.0
                        tot += v
                        if not v > 0.0:
                            continue
                        lo = [_support_min(sh, self.n[k]) for k in range(K)]
                        hi = [_support_max(sh, self.n[k]) for k in range(K)]
                        for k in range(K):
                            if s[k] == "+" and lo[k] < self.c[k] - EPS:
                                probs.append(f"cell {s} reaches n{k}.x = {lo[k]:.9f} < {self.c[k]:.9f} - {EPS}")
                            if s[k] == "-" and hi[k] > self.c[k] + EPS:
                                probs.append(f"cell {s} reaches n{k}.x = {hi[k]:.9f} > {self.c[k]:.9f} + {EPS}")
                        cell = {"id": f"{key}#{s}" if s else key, "solid": key, "signs": s, "shape": sh, "volume": v,
                                "leaf": lf, "role": role, "clipped": len(cand) > 1, "member": mem, "lo": lo, "hi": hi}
                        self.cells[(id(lf), s)] = cell
                        rows[role].append({"id": cell["id"], "solid": key, **({"member": mem} if mem else {}),
                                           "sides": s, "volume_mm3": _r(v, 6),
                                           "extent_mm": [[_r(lo[k], 9), _r(hi[k], 9)] for k in range(K)]})
                    if abs(tot - vol) > 1e-6 * vol + 1e-6:
                        probs.append(f"cell volumes sum to {tot:.6f}, the solid's is {vol:.6f} mm^3")
                except Exception as e:  # noqa: BLE001
                    probs.append(f"{type(e).__name__}: {e}")
                if probs:
                    self.split_ok = False
                    self.kernel("split", f"splitting {key} at the guide planes failed verification: {'; '.join(probs)}")
        sp["cells"] = rows
        # face parts: every original face clipped to the cells of its solid (P9-E1 1)
        self.parts = {}
        nparts, nclip = 0, 0
        for role, frs in (("moving", self.mfaces), ("base", self.bfaces)):
            for fr in frs:
                cells = [c for (lid, s), c in self.cells.items() if lid == id(fr.leaf)]
                try:
                    sides = self._sides(fr.face, fr.lim, fr)
                    cand = [c for c in cells if all(c["signs"][k] in sides[k] for k in range(K))]
                    if not cand:
                        raise RuntimeError("the face lies in no cell of its solid")
                    mem = self.member(fr.key)
                    if len(cand) == 1:
                        p = _Part(fr, fr.face, cand[0]["signs"], False, role, mem)
                        self.parts.setdefault((id(fr.leaf), cand[0]["signs"]), []).append(p)
                        nparts += 1
                        continue
                    tot, got = _area(fr.face), 0.0
                    for c in cand:
                        sh = lift_off_clip(fr.face, self.regions[c["signs"]])
                        if sh is None:
                            continue
                        a = _area(sh)
                        if not a > 0.0:
                            continue
                        got += a
                        p = _Part(fr, sh, c["signs"], True, role, mem)
                        p.area = a
                        for k in range(K):
                            if c["signs"][k] == "+" and _support_min(sh, self.n[k]) < self.c[k] - EPS:
                                raise RuntimeError(f"part in cell {c['signs']} reaches below plane {k}")
                            if c["signs"][k] == "-" and _support_max(sh, self.n[k]) > self.c[k] + EPS:
                                raise RuntimeError(f"part in cell {c['signs']} reaches above plane {k}")
                        self.parts.setdefault((id(fr.leaf), c["signs"]), []).append(p)
                        nparts += 1
                    nclip += 1
                    if abs(got - tot) > 1e-6 * max(1.0, tot):
                        raise RuntimeError(f"face part areas sum to {got:.9f}, the face's is {tot:.9f} mm^2")
                except Exception as e:  # noqa: BLE001
                    self.split_ok = False
                    self.kernel("split", f"clipping {fr.name()} to the cells failed verification: {type(e).__name__}: {e}")
        sp["face_parts"] = {"parts": nparts, "faces_clipped": nclip,
                            "note": "every original face clipped to the cells of its solid (areas sum within 1e-6 "
                                    "relative; extents on their sides within 1e-6); cut faces are never traces (P9-E1 1)"}
        sp["verified"] = self.split_ok
        sp["status"] = "PASS" if self.split_ok else "INCONCLUSIVE"
        self.log(f"split at {K} plane(s): {len(self.cells)} cell(s), {nparts} face part(s) ({nclip} face(s) clipped), "
                 f"{'verified' if self.split_ok else 'FAILED'}")

    def _sides(self, shape, lim, fr=None):
        """Per plane, the allowed cell signs of a shape: '+', '-' or '+-' (crossing). A planar face lying in the plane
        goes to the side of its material (outward normal -n: '+', +n: '-')."""
        out = []
        for k in range(len(self.planes)):
            n, c = self.n[k], self.c[k]
            lo, hi = _proj(lim, n)
            if lo - 1e-3 <= c <= hi + 1e-3:
                lo, hi = _support_min(shape, n), _support_max(shape, n)
            if lo >= c - EPS and hi <= c + EPS:
                pl = fr.plane if fr is not None else None
                if pl is not None and max(abs(pl[0][i] + n[i]) for i in range(3)) <= 1e-6:
                    out.append("+")
                elif pl is not None and max(abs(pl[0][i] - n[i]) for i in range(3)) <= 1e-6:
                    out.append("-")
                else:
                    out.append("+-")
            elif lo >= c - EPS:
                out.append("+")
            elif hi <= c + EPS:
                out.append("-")
            else:
                out.append("+-")
        return out

    # ---- cell pairs ------------------------------------------------------------------------------
    def _pairs(self):
        K = len(self.planes)
        R = self.floor + self.band + 1.0
        mcells = [c for c in self.cells.values() if c["role"] == "moving"]
        bcells = [c for c in self.cells.values() if c["role"] == "base"]
        seps, nons = [], []
        for mc in mcells:
            mlim = _seat._limits(_seat._bnd(mc["shape"]))
            swept = tuple(min(mlim[i], mlim[i] + self.u[i % 3] * self.T) if i < 3 else
                          max(mlim[i], mlim[i] + self.u[i % 3] * self.T) for i in range(6))
            for bc in bcells:
                Ks = [k for k in range(K) if mc["signs"][k] == "+" and bc["signs"][k] == "-"]
                gap = _gap(swept, _seat._limits(_seat._bnd(bc["shape"])))
                entry = {"mc": mc, "bc": bc, "K": Ks, "box_gap": gap}
                (seps if Ks else nons).append(entry)
        self.log(f"cell pairs: {len(seps)} separated, {len(nons)} non-separated")
        for e in seps:
            if self.out_of_time():
                self._time_out("traces", e)
                continue
            self._separated(e, R)
        for e in nons:
            if self.out_of_time():
                self._time_out("non_separated", e)
                continue
            self._non_separated(e)

    def _time_out(self, stage, e):
        pk = [e["mc"]["solid"], e["bc"]["solid"]]
        self.reason("search_limit", "INCONCLUSIVE", f"{stage}: time budget spent before {e['mc']['id']} / "
                    f"{e['bc']['id']} was searched", stage=stage, pair=pk, interval=[0.0, self.T])
        self.unproved.append({"interval_mm": [0.0, self.T], "pair": pk, "code": "search_limit", "stage": stage})

    # ---- (c) separated pairs: classes and searches (P9-E1 2-5) ----------------------------------------
    def _reach(self, part, k):
        n, c = self.n[k], self.c[k]
        key = ("reach", k)
        if key not in part.ext:
            lo, hi = _proj(part.lim, n)
            if lo > c + EPS + 1e-3 or hi < c - EPS - 1e-3:
                part.ext[key] = False
            else:
                try:
                    lo, hi = _support_min(part.shape, n), _support_max(part.shape, n)
                    part.ext[key] = lo <= c + EPS and hi >= c - EPS
                    part.inplane[k] = lo >= c - EPS and hi <= c + EPS
                except Exception:  # noqa: BLE001 - unknown extent: treated as reaching (fail closed)
                    part.ext[key] = True
                    part.inplane[k] = False
        return part.ext[key]

    def _inplane(self, part, k):
        self._reach(part, k)
        return bool(part.inplane.get(k))

    def _plane_face(self, k):
        key = ("plane_face", k)
        if key not in self.cache:
            from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
            from OCP.gp import gp_Dir, gp_Pln, gp_Pnt
            n, c = self.n[k], self.c[k]
            ctr = self.spec["centre_mm"]
            h = float(self.spec["half_size_mm"])
            s = sum(ctr[i] * n[i] for i in range(3)) - c
            p0 = [ctr[i] - s * n[i] for i in range(3)]
            self.cache[key] = BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(*p0), gp_Dir(*n)), -h, h, -h, h).Face()
        return self.cache[key]

    def _contained(self, part, k, D):
        """P9-E1 3: is the exact intersection of the part with P_k within 1e-6 of the closure of D (a compound of
        declared faces)? True / False; non-planar surfaces other than cylinders and spheres fail closed (False)."""
        n, c = self.n[k], self.c[k]
        faces = _sub_shapes(part.shape, TopAbs_FACE)
        if part.inplane.get(k):
            try:
                op = BRepAlgoAPI_Common(part.shape, D)
                if not op.IsDone():
                    return False
                a = part.area if part.area is not None else _area(part.shape)
                return _area(op.Shape()) >= a - 1e-6 * max(1.0, a)
            except Exception:  # noqa: BLE001
                return False
        pieces = []          # shapes (edges / vertices) forming the exact intersection with P_k
        for f in faces:
            try:
                typ = BRepAdaptor_Surface(_seat._face(f)).GetType()
            except Exception:  # noqa: BLE001
                return False
            if typ == GeomAbs_Cylinder:
                gen = self._cylinder_line(f, n, c, part.signs[k])        # P10-E3 5: the part's side
                if gen is False:
                    return False
                if gen is not None:
                    pieces.append(gen)
            elif typ == GeomAbs_Sphere:
                pt = self._sphere_point(f, n, c, part.signs[k])          # P10-E3 5: the part's side
                if pt is False:
                    return False
                if pt is not None:
                    pieces.append(_seat._vertex(pt))
            elif typ != GeomAbs_Plane:
                return False
            for e in _sub_shapes(f, TopAbs_EDGE):
                try:
                    lo, hi = _support_min(e, n), _support_max(e, n)
                    if lo >= c - EPS and hi <= c + EPS:
                        pieces.append(e)
                    elif lo <= c + EPS:         # an edge that touches the plane only at points (a tangent arc)
                        sols = _seat._solutions(e, self._plane_face(k))
                        if not sols:
                            return False
                        pieces += [_seat._vertex(p1) for p1, p2 in sols if math.dist(p1, p2) <= EPS]
                except Exception:  # noqa: BLE001
                    return False
            for vx in _sub_shapes(f, TopAbs_VERTEX):
                p = _seat._pt(_seat.BRep_Tool.Pnt_s(_as_vertex(vx)))
                if abs(_dot(n, p) - c) <= EPS:
                    pieces.append(vx)
        if not pieces:
            return False
        for sh in pieces:
            if sh.ShapeType() == TopAbs_VERTEX:
                p = _seat._pt(_seat.BRep_Tool.Pnt_s(_as_vertex(sh)))
                d = _seat._point_dist(p, D)
                if d is None or d > EPS:
                    return False
                continue
            try:
                L = _length(sh)
                op = BRepAlgoAPI_Common(sh, D)
                if not op.IsDone():
                    return False
                if L - _length(op.Shape()) > 2 * EPS:
                    return False
            except Exception:  # noqa: BLE001
                return False
        return True

    def _cylinder_line(self, f, n, c, side="+"):
        """A cylindrical face: the generatrix where n.x is extreme on the surface toward P_k (axis perpendicular to n) --
        the minimum for a part on the + side, the maximum for a part on the - side (P10-E3 5) -- within the face, as an
        edge when it lies in P_k (None when the surface extreme is not at c; False on a failure)."""
        try:
            from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
            from OCP.gp import gp_Pnt
            cyl = BRepAdaptor_Surface(_seat._face(f)).Cylinder()
            ax = cyl.Axis()
            a = [ax.Direction().X(), ax.Direction().Y(), ax.Direction().Z()]
            if abs(_dot(a, n)) > 1e-12:
                return None                     # n.x changes along the axis: the minimum lies on the boundary
            o = [ax.Location().X(), ax.Location().Y(), ax.Location().Z()]
            r = cyl.Radius()
            sg = 1.0 if side == "-" else -1.0   # + side: the lowest line (o.n - r); - side: the highest (o.n + r)
            if abs(_dot(o, n) + sg * r - c) > EPS:
                return None                     # the surface's extreme line toward the plane is not on it
            base = [o[i] + sg * r * n[i] for i in range(3)]
            lim = _seat._limits(_seat._bnd(f))
            span = math.dist(lim[:3], lim[3:]) + 1.0
            p0 = [base[i] - span * a[i] for i in range(3)]
            p1 = [base[i] + span * a[i] for i in range(3)]
            e = BRepBuilderAPI_MakeEdge(gp_Pnt(*p0), gp_Pnt(*p1)).Edge()
            op = BRepAlgoAPI_Common(e, f)
            if not op.IsDone():
                return False
            sh = op.Shape()
            return sh if _sub_shapes(sh, TopAbs_EDGE) else None
        except Exception:  # noqa: BLE001
            return False

    def _sphere_point(self, f, n, c, side="+"):
        try:
            sph = BRepAdaptor_Surface(_seat._face(f)).Sphere()
            o = sph.Location()
            r = sph.Radius()
            sg = 1.0 if side == "-" else -1.0   # P10-E3 5: + side the lowest point, - side the highest
            p = [o.X() + sg * r * n[0], o.Y() + sg * r * n[1], o.Z() + sg * r * n[2]]
            if abs(_dot(p, n) - c) > EPS:
                return None
            d = _seat._point_dist(p, f)
            if d is None:
                return False
            return p if d <= 1e-7 else None
        except Exception:  # noqa: BLE001
            return False

    def _prism(self, k, side):
        from .replay import slide_prism
        key = ("prism", k, side)
        if key not in self.cache:
            fs = self.dm_plane[k] if side == "moving" else self.db_plane[k]
            self.cache[key] = (slide_prism([f.face for f in fs], self.n[k], self.spec["half_size_mm"]),
                               [{"solid": f.key, "face_index": f.idx} for f in fs])
        return self.cache[key]

    def _classify(self, part, Ks, side):
        """[(part, class)] of one face part in a separated pair with separating planes Ks (P9-E1 3). A part that meets
        the closure of a plane's declared faces without being contained in it is split by that plane's prism."""
        from .replay import slide_prism_part
        key = ("cls", id(part), tuple(Ks))
        if key in self.cache:
            return self.cache[key]
        Dkeys = self.dm_all if side == "moving" else self.db_all
        dfaces = [f for k in Ks for f in (self.dm_plane[k] if side == "moving" else self.db_plane[k])]
        out = []
        todo = [(part, set())]
        while todo:
            p, done = todo.pop()
            if (p.key, p.idx) in Dkeys and any((p.key, p.idx) == (f.key, f.idx) for f in dfaces):
                out.append((p, "D"))
                continue
            reach = [k for k in Ks if self._reach(p, k)]
            if not reach:
                out.append((p, "H"))
                continue
            D = _compound([f.face for f in dfaces]) if dfaces else None
            if D is not None and any(self._contained(p, k, D) for k in reach):
                out.append((p, "G"))
                continue
            split = None
            for k in reach:
                if k in done:
                    continue
                fs = self.dm_plane[k] if side == "moving" else self.db_plane[k]
                if not fs:
                    continue
                Dk = _compound([f.face for f in fs])
                r = _dist(p.shape, Dk)
                if r is None or r[0] > EPS:
                    continue
                try:
                    prism, pfaces = self._prism(k, side)
                    inside = slide_prism_part(p.shape, prism, "in")
                    outside = slide_prism_part(p.shape, prism, "out")
                    a = p.area if p.area is not None else _area(p.shape)
                    ai = _area(inside) if inside is not None else 0.0
                    ao = _area(outside) if outside is not None else 0.0
                    if abs(ai + ao - a) > 1e-6 * max(1.0, a):
                        raise RuntimeError(f"prism split areas {ai:.9f} + {ao:.9f} differ from {a:.9f} mm^2")
                    split = (k, inside, outside, ai, ao, pfaces)
                    break
                except Exception as e:  # noqa: BLE001
                    self.kernel("traces", f"splitting {p.name()} by the guide prism of plane {k} failed: "
                                f"{type(e).__name__}: {e}; the part is undeclared (fail closed)")
                    break
            if split is None:
                out.append((p, "U"))
                continue
            k, inside, outside, ai, ao, pfaces = split
            for sh, mode, a in ((inside, "in", ai), (outside, "out", ao)):
                if sh is None or not a > 0.0:
                    continue
                q = _Part(p.src, sh, p.signs, p.clipped, p.role, p.member,
                          prisms=p.prisms + [{"plane": k, "mode": mode, "faces": pfaces}])
                q.area = a
                if mode == "in":
                    out.append((q, "G"))
                else:
                    todo.append((q, done | {k}))
        self.cache[key] = out
        return out

    def _separated(self, e, R):
        mc, bc, Ks = e["mc"], e["bc"], e["K"]
        planes = [self.planes[k]["index"] for k in Ks]
        rec = {"moving_cell": mc["id"], "base_cell": bc["id"], "plane": planes[0], "planes": planes,
               **({"member": mc["member"]} if mc.get("member") else {}),
               **({"base_member": bc["member"]} if bc.get("member") else {})}
        par = [k for k in Ks for j in Ks if j != k and max(abs(self.n[k][i] - self.n[j][i]) for i in range(3)) <= 1e-9
               and abs(self.c[k] - self.c[j]) > EPS]
        if par:
            s = max(abs(self.c[k] - self.c[j]) for k in Ks for j in Ks if j != k) - 2 * EPS
            rec["parallel_gap_mm"] = _r(s, 9)
        rec["claim"] = (f"plane-separated by plane(s) {planes}: n.x is the same at every pose (u is parallel to the "
                        "plane), so these cells never interpenetrate and touch only on the plane(s); contact location "
                        "and floors are proved by the trace searches")
        self.out["separated"].append(rec)
        if e["box_gap"] > R:
            rec["searches"] = "pruned: the cells' boxes over the stroke are more than the floor apart"
            for which in ("c1", "c2", "c3"):
                self.out["traces"].append({"plane": planes[0], "planes": planes, "moving_cell": mc["id"],
                                           "base_cell": bc["id"],
                                           "search": which, "status": "PASS",
                                           "certified_lower_bound_mm": _r(e["box_gap"], 6), "closest": None,
                                           "note": "proved clear by the bounding boxes of the swept cells"})
            return
        mparts = self.parts.get((id(mc["leaf"]), mc["signs"]), [])
        bparts = self.parts.get((id(bc["leaf"]), bc["signs"]), [])
        mcl = [x for p in mparts for x in self._classify(p, Ks, "moving")]
        bcl = [x for p in bparts for x in self._classify(p, Ks, "base")]
        cnt = lambda lst: {c: sum(1 for _, x in lst if x == c) for c in "DGUH"}   # noqa: E731
        rec["classes"] = {"moving": cnt(mcl), "base": cnt(bcl)}
        UM = [p for p, c in mcl if c == "U"]
        HM = [p for p, c in mcl if c == "H"]
        allM = [p for p, _ in mcl]
        allB = [p for p, _ in bcl]
        UB = [p for p, c in bcl if c in ("U", "H")]
        DGB = [p for p, c in bcl if c in ("D", "G")]
        dm = _compound([f.face for k in Ks for f in self.dm_plane[k]])
        db = _compound([f.face for k in Ks for f in self.db_plane[k]])
        ctx = {"Ks": Ks, "dm": dm, "db": db, "mc": mc, "bc": bc, "planes": planes,
               "mcls": {id(p): c for p, c in mcl}, "bcls": {id(p): c for p, c in bcl}}
        for which, ms, bs, st in (("c1", UM, allB, self.st_floor), ("c2", allM, UB, self.st_floor),
                                  ("c3", HM, DGB, self.st_contact)):
            row = {"plane": planes[0], "planes": planes, "moving_cell": mc["id"], "base_cell": bc["id"], "search": which,
                   "moving_parts": len(ms), "base_parts": len(bs)}
            if not ms or not bs:
                what = {"c1": "undeclared moving parts", "c2": "undeclared or hovering base parts",
                        "c3": "hovering moving parts against the base's guide faces"}[which]
                row.update(status="PASS", certified_lower_bound_mm=None, closest=None,
                           note=f"no part pair to search ({what}: {len(ms)} moving, {len(bs)} base)")
                self.out["traces"].append(row)
                continue
            self._trace_search(which, ms, bs, st, row, ctx)
            self.out["traces"].append(row)

    def _trace_search(self, which, ms, bs, st, row, ctx):
        mc, bc = ctx["mc"], ctx["bc"]
        pk = [mc["solid"], bc["solid"]]
        ps = _seat._FaceSetSearch((f"{mc['id']} ({len(ms)} parts)", _compound([p.shape for p in ms])),
                                  (f"{bc['id']} ({len(bs)} parts)", _compound([p.shape for p in bs])),
                                  tuple(self.u), 0.0, self.T, st.min_clearance, st)
        res = self._search(ps)
        cl = self._closest(res.closest, ms, bs)
        row.update(status=res.status, certified_lower_bound_mm=res.certified_lower_bound,
                   pruned_bound_mm=res.pruned_bound, poses=res.evals, seconds=res.seconds,
                   closest={k: v for k, v in (cl or {}).items() if not k.startswith("_")} or None)
        self.searches.append(("traces", res, row))
        floor = CONTACT_TOL if which == "c3" else self.floor
        if cl is not None:
            pair = self._pair_of(cl, pk)
            self.limit_cands.append((cl["_d"] - floor, "guide_trace", cl, res.certified_lower_bound, pair, which))
            if which in ("c1", "c2"):
                self.non_guide_closest.append(cl)
        self._absorb_trace(res, which, ms, bs, row, ctx, pk, st)
        self.log(f"traces {which} [{mc['id']} / {bc['id']}]: {res.status}, proven >= {res.certified_lower_bound} mm "
                 f"({res.evals} poses, {res.seconds}s)")

    def _search(self, ps):
        try:
            res = ps.run()
        except Exception as e:  # noqa: BLE001
            res = ps.res
            res.status = "INCONCLUSIVE"
            res.reasons.append({"code": "evaluation_failure", "status": "INCONCLUSIVE",
                                "message": f"{type(e).__name__}: {e}"})
        self.evals += res.evals
        return res

    def _locate(self, p, parts, t=0.0):
        best = None
        for q in parts:
            lim = _shift(q.lim, self.u, t) if t else q.lim
            if _point_box_gap(p, lim) > 1e-5:
                continue
            pp = [p[i] - self.u[i] * t for i in range(3)] if t else p
            d = _seat._point_dist(pp, q.shape)
            if d is not None and (best is None or d < best[0]):
                best = (d, q)
        return best[1] if best is not None and best[0] <= 1e-5 else None

    def _closest(self, smp, ms, bs, word="base"):
        if smp is None:
            return None
        out = {"t_mm": _r(smp.s, 6), "distance_mm": _r(smp.d, 6), "moving_xyz_mm": _rv(smp.p_moving, 4),
               f"{word}_xyz_mm": _rv(smp.p_obstacle, 4), "faces": None, "_s": smp.s, "_d": smp.d,
               "_ref": smp.p_obstacle}
        try:
            fm = self._locate(smp.p_moving, ms, smp.s) if smp.p_moving else None
            fo = self._locate(smp.p_obstacle, bs) if smp.p_obstacle else None
            out["faces"] = {"moving": fm.ref() if fm else None, word: fo.ref() if fo else None}
            out["_parts"] = (fm, fo)
        except Exception:  # noqa: BLE001
            pass
        return out

    def _pair_of(self, cl, default):
        fc = (cl or {}).get("faces") or {}
        a = (fc.get("moving") or {}).get("solid")
        b = (fc.get("base") or fc.get("obstacle") or {}).get("solid")
        return [a, b] if a and b else list(default)

    def _classify_sample(self, smp, ms, bs, ctx, which):
        """P9-E1 5 on one sample of c1/c2: ('verified', point pair) | ('area', area) | ('boundary', None) | (None, why)."""
        t = smp.s
        try:
            msh = _translate(_compound([p.shape for p in ms]), self.u, t)
            sols, dropped = usable_solutions(msh, _compound([p.shape for p in bs]))
        except Exception:  # noqa: BLE001
            sols, dropped = None, 0
        self.dropped_points += dropped
        if not sols:
            return None, ("the extremal solutions could not be measured" if sols is None else
                          f"no usable extremal solution ({dropped} dropped: a point off its own shape)")
        dm_t = _translate(ctx["dm"], self.u, t)
        for p1, p2 in sols:
            a, b = _seat._point_dist(p1, dm_t), _seat._point_dist(p2, ctx["db"])
            if a is None or b is None:
                return None, "a closure distance query failed"
            if a > EPS or b > EPS:
                return "verified", (p1, p2)
        if smp.d <= CONTACT_TOL:
            und = [p for p in (ms if which == "c1" else bs)
                   if any(self._inplane(p, k) for k in ctx["Ks"])
                   and (ctx["mcls"] if which == "c1" else ctx["bcls"]).get(id(p)) == "U"]
            other = [p for p in (bs if which == "c1" else ms) if any(self._inplane(p, k) for k in ctx["Ks"])]
            for q in und:
                for o in other:
                    try:
                        a_sh = _translate(q.shape, self.u, t) if which == "c1" else q.shape
                        b_sh = o.shape if which == "c1" else _translate(o.shape, self.u, t)
                        op = BRepAlgoAPI_Common(a_sh, b_sh)
                        if op.IsDone():
                            ar = _area(op.Shape())
                            if ar > AREA_TOL:
                                return "area", ar
                    except Exception:  # noqa: BLE001
                        continue
        return "boundary", None

    def _absorb_trace(self, res, which, ms, bs, row, ctx, pk, st):
        """Engine reasons of one trace search -> slide reasons, failure candidates and unproved intervals (P9-E1 5, 6,
        8)."""
        floor = CONTACT_TOL if which == "c3" else self.floor
        stage = "traces"
        label = f"{which} {ctx['mc']['id']} / {ctx['bc']['id']}"
        for r in res.reasons:
            code, iv = r["code"], r.get("interval")
            if code == "below_minimum":
                continue                         # classified below, run by run
            if code in ("evaluation_failure", "overlap_unknown"):
                code = "kernel_failure"
            self.reason(code, r["status"], f"{stage} {label}: {r['message']}", stage=stage, pair=pk,
                        interval=[_r(iv[0], 6), _r(iv[1], 6)] if iv else None, search=which, engine_code=r["code"],
                        next_step=r.get("next_step"), faces=(row.get("closest") or {}).get("faces"))
            if r["status"] == "INCONCLUSIVE":
                ivs = iv or ([r["s"], r["s"]] if r.get("s") is not None else [0.0, self.T])
                self.unproved.append({"interval_mm": [_r(ivs[0], 6), _r(ivs[1], 6)], "pair": pk, "code": code,
                                      "stage": stage, "faces": (row.get("closest") or {}).get("faces")})
        runs = sorted([v for v in res.violations if v.get("kind") != "interference"], key=lambda v: v["s_from"])
        verdicts = []
        for v in runs:
            smps = [x for x in res.samples if v["s_from"] - 1e-12 <= x.s <= v["s_to"] + 1e-12
                    and x.d < st.min_clearance - st.band]
            verdict = None
            if which == "c3":
                first = smps[0] if smps else v.get("first")
                verdict = ("verified", first, None)
            else:
                touched = [x for x in smps if x.d <= CONTACT_TOL]
                order = smps[:RUN_SAMPLES] + [x for x in touched[:4] if x not in smps[:RUN_SAMPLES]]
                for x in order:
                    kind, info = self._classify_sample(x, ms, bs, ctx, which)
                    if kind in ("verified", "area"):
                        verdict = (kind, x, info)
                        break
                if verdict is None:
                    verdict = ("boundary", v.get("first"), None)
            verdicts.append((v, verdict))
        for v, (kind, smp, info) in verdicts:
            iv = [_r(v["s_from"], 6), _r(v["s_to"], 6)]
            if kind == "boundary":
                self.reason("guide_boundary_contact", "INCONCLUSIVE",
                            f"{stage} {label}: below the floor over t = {iv[0]:.4f}..{iv[1]:.4f} mm with every extremal "
                            "point on the closures of the declared guide faces: contact along a declared face's boundary "
                            "that the rule cannot tell from an undeclared one (lowest evaluated "
                            f"{v['min']:.6f} mm)", stage=stage, pair=pk, interval=iv, search=which,
                            faces=(self._closest(smp, ms, bs) or {}).get("faces") if smp else None,
                            next_step="a chamfer or relief on either part at that edge removes the ambiguity")
                self.unproved.append({"interval_mm": iv, "pair": pk, "code": "guide_boundary_contact", "stage": stage})
                continue
            d = smp.d
            touching = [x for x in res.samples if v["s_from"] - 1e-12 <= x.s <= v["s_to"] + 1e-12
                        and x.d <= CONTACT_TOL]
            fkind = "undeclared_contact" if (which == "c3" or kind == "area" or d <= CONTACT_TOL) else "below_minimum"
            cl = self._closest(smp, ms, bs)
            if self.withheld:
                self._unbound(stage, label, pk, iv, fkind, d, cl, which)
                continue
            what = ("contact (within 1e-4 mm) of a hovering moving face with the base's guide faces" if which == "c3"
                    else f"in-plane area contact {info:.6f} mm^2 of an undeclared face part" if kind == "area"
                    else "an extremal point off the declared guide faces' closures")
            self.reason(fkind, "FAIL",
                        f"{stage} {label}: {'touching' if fkind == 'undeclared_contact' else 'below the floor'} from t = "
                        f"{smp.s:.4f} mm (stretch {iv[0]:.4f}..{iv[1]:.4f} mm, start between {v['bracket_from'][0]:.4f} "
                        f"and {v['s_from']:.4f}), {d:.6f} mm: {what}", stage=stage, pair=self._pair_of(cl, pk),
                        interval=iv, t_mm=_r(smp.s, 6), search=which, faces=(cl or {}).get("faces"))
            if fkind == "below_minimum" and touching:
                tv = [_r(touching[0].s, 6), _r(touching[-1].s, 6)]
                self.reason("undeclared_contact", "FAIL",
                            f"{stage} {label}: touching (<= {CONTACT_TOL} mm) over t = {tv[0]:.4f}..{tv[1]:.4f} mm",
                            stage=stage, pair=self._pair_of(cl, pk), interval=tv, search=which)
            self.fail_cands.append({"t": smp.s, "kind": fkind, "interval_mm": iv,
                                    "bracket_mm": [_r(v["bracket_from"][0], 6), _r(v.get("bracket_to", [0, v["s_to"]])[1], 6)],
                                    "start_bracket_mm": [_r(x, 6) for x in v["bracket_from"]],
                                    "pair": self._pair_of(cl, pk), "faces": (cl or {}).get("faces"),
                                    "distance_mm": _r(d, 6), "stage": stage, "search": which,
                                    "witness": {"moving_xyz_mm": _rv(smp.p_moving, 6), "base_xyz_mm": _rv(smp.p_obstacle, 6)},
                                    "_sample": smp, "_parts": (cl or {}).get("_parts"), "_floor": floor})

    def _unbound(self, stage, label, pk, iv, fkind, d, cl, which):
        """P9-E1 8: a distance finding against the base while the allowance is withheld."""
        self.reason(self.withheld_code, "INCONCLUSIVE",
                    f"{stage} {label}: {fkind.replace('_', ' ')} over t = {iv[0]:.4f}..{iv[1]:.4f} mm ({d:.6f} mm), but "
                    "the guide allowance is withheld (see the guide reasons): this may be the very contact the "
                    "unresolved or off-guide declaration covers (unbound, P9-E1 8)", stage=stage, pair=self._pair_of(cl, pk),
                    interval=iv, unbound=True, finding=fkind, search=which, faces=(cl or {}).get("faces"))
        self.unproved.append({"interval_mm": iv, "pair": pk, "code": self.withheld_code, "stage": stage})

    # ---- (d) non-separated pairs ----------------------------------------------------------------
    def _non_separated(self, e):
        mc, bc = e["mc"], e["bc"]
        pk = [mc["solid"], bc["solid"]]
        label = f"{mc['id']} / {bc['id']}"
        ps = _engine.PairSearch((label.split(" / ")[0], mc["shape"]), (bc["id"], bc["shape"]), tuple(self.u), 0.0, self.T,
                                self.floor, self.st_floor)
        res = self._search(ps)
        mparts = [p for p in self.parts.get((id(mc["leaf"]), mc["signs"]), [])]
        bparts = [p for p in self.parts.get((id(bc["leaf"]), bc["signs"]), [])]
        cl = self._closest(res.closest, mparts, bparts) if res.closest is not None else None
        row = {"moving_cell": mc["id"], "base_cell": bc["id"], "status": res.status,
               "certified_lower_bound_mm": res.certified_lower_bound if res.pruned_bound is None else res.pruned_bound,
               "pruned_bound_mm": res.pruned_bound, "poses": res.evals, "seconds": res.seconds,
               "closest": {k: v for k, v in (cl or {}).items() if not k.startswith("_")} or None,
               **({"member": mc["member"]} if mc.get("member") else {}),
               **({"base_member": bc["member"]} if bc.get("member") else {})}
        if res.pruned_bound is not None:
            row["note"] = "proved clear by the bounding box of the swept path"
        self.out["non_separated"].append(row)
        self.searches.append(("non_separated", res, row))
        if cl is not None:
            self.limit_cands.append((cl["_d"] - self.floor, "floor", cl, res.certified_lower_bound,
                                     self._pair_of(cl, pk), "d", (mc, bc)))
            self.non_guide_closest.append(cl)
        for r in res.reasons:
            code, iv = r["code"], r.get("interval")
            if code in ("evaluation_failure", "overlap_unknown"):
                code = "kernel_failure"
            if r["status"] == "FAIL":
                continue                          # failure candidates below, from the violation runs
            self.reason(code, r["status"], f"non_separated {label}: {r['message']}", stage="non_separated", pair=pk,
                        interval=[_r(iv[0], 6), _r(iv[1], 6)] if iv else None, engine_code=r["code"],
                        next_step=r.get("next_step"), faces=row["closest"]["faces"] if row["closest"] else None)
            ivs = iv or ([r["s"], r["s"]] if r.get("s") is not None else [0.0, self.T])
            self.unproved.append({"interval_mm": [_r(ivs[0], 6), _r(ivs[1], 6)], "pair": pk, "code": code,
                                  "stage": "non_separated", "faces": row["closest"]["faces"] if row["closest"] else None})
        for v in sorted(res.violations, key=lambda v: v["s_from"]):
            first = v.get("first")
            kind = "interference" if v.get("kind") == "interference" else "below_minimum"
            iv = [_r(v["s_from"], 6), _r(v["s_to"], 6)]
            vcl = self._closest(first, mparts, bparts) if first is not None else None
            if kind == "below_minimum" and self.withheld:
                self._unbound("non_separated", label, pk, iv, kind, first.d if first else 0.0, vcl, "d")
                continue
            self.reason(kind, "FAIL",
                        f"non_separated {label}: " + (f"interference (common volume up to {v.get('overlap_max', 0):.4f} "
                                                      f"mm^3) over t = {iv[0]:.4f}..{iv[1]:.4f} mm" if kind == "interference"
                                                      else f"below the floor {self.floor:g} mm (band {self.band:g}) from "
                                                      f"t = {iv[0]:.4f} to {iv[1]:.4f} mm (start between "
                                                      f"{v['bracket_from'][0]:.4f} and {v['s_from']:.4f}); lowest evaluated "
                                                      f"{v['min']:.6f} mm"),
                        stage="non_separated", pair=self._pair_of(vcl, pk), interval=iv, t_mm=iv[0],
                        faces=(vcl or {}).get("faces"))
            self.fail_cands.append({"t": v["s_from"], "kind": kind, "interval_mm": iv,
                                    "bracket_mm": [_r(v["bracket_from"][0], 6), _r(v.get("bracket_to", [0, v["s_to"]])[1], 6)],
                                    "start_bracket_mm": [_r(x, 6) for x in v["bracket_from"]],
                                    "pair": self._pair_of(vcl, pk), "faces": (vcl or {}).get("faces"),
                                    "distance_mm": _r(first.d, 6) if first else None, "stage": "non_separated",
                                    "common_volume_mm3": _r(v.get("overlap_max"), 6) if kind == "interference" else None,
                                    "witness": ({"moving_xyz_mm": _rv(first.p_moving, 6),
                                                 "base_xyz_mm": _rv(first.p_obstacle, 6)} if first else None),
                                    "_sample": first, "_cells": (mc, bc), "_floor": self.floor})
        self.log(f"non_separated [{label}]: {res.status}, proven >= {row['certified_lower_bound_mm']} mm ({res.evals} "
                 f"poses, {res.seconds}s)")

    # ---- (e) other obstacles ----------------------------------------------------------------------
    def _others(self):
        self.other_results = []
        for o in self.obstacles:
            for m in self.M:
                pk = [solid_key(m), solid_key(o)]
                mem = self.member(solid_key(m))
                if self.out_of_time():
                    self.reason("search_limit", "INCONCLUSIVE", f"others: time budget spent before {o.path}",
                                stage="others", pair=pk, interval=[0.0, self.T])
                    self.unproved.append({"interval_mm": [0.0, self.T], "pair": pk, "code": "search_limit",
                                          "stage": "others"})
                    self.out["others"].append({"obstacle": solid_key(o), "moving": solid_key(m), "status": "INCONCLUSIVE",
                                               "certified_lower_bound_mm": None, "closest": None,
                                               "note": "not searched: time budget"})
                    continue
                ps = _engine.PairSearch((m.path, m.shape), (o.path, o.shape), tuple(self.u), 0.0, self.T, self.floor,
                                        self.st_floor)
                res = self._search(ps)
                entry = {"obstacle": solid_key(o), "moving": solid_key(m), **({"member": mem} if mem else {}),
                         "status": res.status, "certified_lower_bound_mm": res.certified_lower_bound, "closest": None}
                if res.pruned_bound is not None:
                    entry.update(pruned_bound_mm=res.pruned_bound, certified_lower_bound_mm=res.pruned_bound,
                                 note="proved clear by the bounding box of the swept path")
                    self.out["others"].append(entry)
                    self.other_results.append((m, o, res, None))
                    continue
                mfrs, ofrs = _seat._faces_of(m, self.cache), _seat._faces_of(o, self.cache)
                cl = self._closest_faces(res.closest, mfrs, ofrs)
                entry["closest"] = {k: v for k, v in (cl or {}).items() if not k.startswith("_")} or None
                entry.update(poses=res.evals, seconds=res.seconds,
                             violations=[{"interval_mm": [_r(v["s_from"], 6), _r(v["s_to"], 6)],
                                          "start_bracket_mm": [_r(x, 6) for x in v["bracket_from"]],
                                          "kind": v.get("kind"), "min_distance_mm": _r(v.get("min"), 6)}
                                         for v in res.violations])
                self.out["others"].append(entry)
                self.other_results.append((m, o, res, cl))
                self.searches.append(("others", res, entry))
                if cl is not None:
                    self.limit_cands.append((cl["_d"] - self.floor, "floor", cl, res.certified_lower_bound, pk, "e"))
                for r in res.reasons:
                    code, iv = r["code"], r.get("interval")
                    if code in ("evaluation_failure", "overlap_unknown"):
                        code = "kernel_failure"
                    self.reason(code, r["status"], f"others {m.path} / {o.path}: {r['message']}", stage="others",
                                pair=pk, interval=[_r(iv[0], 6), _r(iv[1], 6)] if iv else None, engine_code=r["code"],
                                next_step=r.get("next_step"), obstacle=solid_key(o))
                    if r["status"] == "INCONCLUSIVE":
                        ivs = iv or ([r["s"], r["s"]] if r.get("s") is not None else [0.0, self.T])
                        self.unproved.append({"interval_mm": [_r(ivs[0], 6), _r(ivs[1], 6)], "pair": pk, "code": code,
                                              "stage": "others"})
                for v in sorted(res.violations, key=lambda v: v["s_from"])[:1]:
                    first = v.get("first")
                    kind = "interference" if v.get("kind") == "interference" else "below_minimum"
                    vcl = self._closest_faces(first, mfrs, ofrs) if first is not None else None
                    self.fail_cands.append({"t": v["s_from"], "kind": kind, "interval_mm": [_r(v["s_from"], 6),
                                                                                           _r(v["s_to"], 6)],
                                            "bracket_mm": [_r(v["bracket_from"][0], 6),
                                                           _r(v.get("bracket_to", [0, v["s_to"]])[1], 6)],
                                            "start_bracket_mm": [_r(x, 6) for x in v["bracket_from"]], "pair": pk,
                                            "faces": (vcl or {}).get("faces"), "stage": "others",
                                            "distance_mm": _r(first.d, 6) if first else None,
                                            "common_volume_mm3": _r(v.get("overlap_max"), 6) if kind == "interference"
                                            else None,
                                            "witness": ({"moving_xyz_mm": _rv(first.p_moving, 6),
                                                         "obstacle_xyz_mm": _rv(first.p_obstacle, 6)} if first else None),
                                            "_sample": first, "_solids": (m, o), "_floor": self.floor})
                self.log(f"others {m.path} vs {o.path}: {res.status} ({res.evals} poses, {res.seconds}s)")

    def _closest_faces(self, smp, mfrs, ofrs):
        if smp is None:
            return None
        out = {"t_mm": _r(smp.s, 6), "distance_mm": _r(smp.d, 6), "moving_xyz_mm": _rv(smp.p_moving, 4),
               "obstacle_xyz_mm": _rv(smp.p_obstacle, 4), "faces": None, "_s": smp.s, "_d": smp.d,
               "_ref": smp.p_obstacle}

        def loc(p, frs, t):
            best = None
            for fr in frs:
                lim = _shift(fr.lim, self.u, t) if t else fr.lim
                if _point_box_gap(p, lim) > 1e-5:
                    continue
                q = [p[i] - self.u[i] * t for i in range(3)] if t else p
                d = _seat._point_dist(q, fr.face)
                if d is not None and (best is None or d < best[0]):
                    best = (d, fr)
            return best[1] if best is not None and best[0] <= 1e-5 else None
        try:
            fm = loc(smp.p_moving, mfrs, smp.s) if smp.p_moving else None
            fo = loc(smp.p_obstacle, ofrs, 0.0) if smp.p_obstacle else None
            out["faces"] = {"moving": fm.ref() if fm else None, "obstacle": fo.ref() if fo else None}
        except Exception:  # noqa: BLE001
            pass
        return out

    # ---- verdict, records, items, witnesses -------------------------------------------------------
    def _finish(self):
        out = self.out
        out["reasons"] = self.reasons
        fails = [r for r in self.reasons if r["status"] == "FAIL"]
        incs = [r for r in self.reasons if r["status"] == "INCONCLUSIVE"]
        verdict = "FAIL" if fails else "INCONCLUSIVE" if incs else "PASS"
        out["verdict"] = verdict
        for k in ("start", "split"):
            if out[k].get("status") is None:
                out[k]["status"] = "not_run"
        ff = None
        if self.fail_cands:
            c = min(self.fail_cands, key=lambda c: (c["t"], _PRIORITY.get(c["kind"], 9)))
            ff = {"t_mm": _r(c["t"], 6), "interval_mm": c.get("interval_mm"), "bracket_mm": c.get("bracket_mm"),
                  "pair": c.get("pair"), "faces": c.get("faces"), "kind": c["kind"],
                  "common_volume_mm3": c.get("common_volume_mm3"), "distance_mm": c.get("distance_mm"),
                  "witness": c.get("witness"), "stage": c.get("stage")}
            if c.get("start_bracket_mm"):
                ff["start_bracket_mm"] = c["start_bracket_mm"]
            if c.get("search"):
                ff["search"] = c["search"]
            pair = c.get("pair") or []
            if pair:
                ff["member"] = self.member(pair[0])
                if len(pair) > 1 and self.member(pair[1]) is not None and c.get("stage") != "others":
                    ff["base_member"] = self.member(pair[1])
            ff["translation_mm"] = [_r(c["t"] * x, 9) for x in self.u]
            self._ff = c
            plan = self._plan_from_candidate("first_failure", c)
            if plan is not None:
                self.witness_plans.append(plan)
            ff["witness_id"] = c.get("witness_id") or (f"{self.rid}/first_failure" if plan is not None else None)
        out["first_failure"] = ff
        fu = None
        if self.unproved and verdict != "PASS":
            order = {"guide": 0, "path": 1, "start": 2, "split": 3, "traces": 4, "non_separated": 5, "others": 6}
            u = min(self.unproved, key=lambda u: (u["interval_mm"][0] if u["interval_mm"][0] is not None else 0.0,
                                                  order.get(u["stage"], 9)))
            fu = {"interval_mm": u["interval_mm"], "pair": u["pair"], "faces": u.get("faces"), "code": u["code"],
                  "stage": u["stage"]}
        out["first_unproved"] = fu
        out["limiting"] = self._limiting()
        out["reverse"] = {"status": verdict,
                          "claim": (REVERSE_CLAIM.format(T=self.T) if verdict == "PASS" else
                                    f"not certified: the reverse traversal (sliding in) is the same set of poses, so it "
                                    f"has the same status ({verdict})")}
        npairs, nplanes = len(self.rec.get("pairs") or []), len(self.planes)
        uv = "[" + ", ".join(f"{x:g}" for x in _rv(self.u, 6)) + "]"
        out["claims"] = ([f"slide along u = {uv} from t = 0 to {self.T:g} mm on the declared guide ({npairs} face pair"
                          f"{'s' if npairs != 1 else ''} on {nplanes} plane{'s' if nplanes != 1 else ''}): no "
                          "interpenetration at any t; touching the base only on the closures of the declared guide faces "
                          "(within 1e-6 mm, plus 1e-6/sin θ for a face at angle θ to the plane), and no other moving face "
                          "within the 1e-4 mm contact tolerance of the base's guide faces; every base face other than "
                          "the declared guide faces and their guide neighbourhood ≥ floor "
                          f"({self.floor:g} mm) from the moving part, and every other present solid ≥ floor, over [0, "
                          f"{self.T:g}]; the same poses traversed back (sliding in)"] if verdict == "PASS" else [])
        out["not_claimed"] = list(NOT_CLAIMED)
        out["coverage"] = {"poses_evaluated": self.evals, "searches": len(self.searches),
                           "extremal_points_dropped": self.dropped_points,
                           "extremal_points_note": ("extremal solution pairs with a point more than 1e-6 mm off its own "
                                                    "shape (BRepExtrema can leave points unset at the origin) are never "
                                                    "used to classify a witness (fail closed)"),
                           "method": ("start pose by Boolean; cells by verified Boolean split at the guide planes; "
                                      "separated cell pairs by trace classes and face-part searches (c1-c3), "
                                      "non-separated cell pairs and other obstacles by the 1-Lipschitz interval search "
                                      "(engine.PairSearch): every interval between evaluated poses is proven, bracketed "
                                      "as a violation, or reported unproved")}
        items = self._items()
        witnesses = self._witnesses(items)
        out["witnesses"] = [w.get("id") for w in witnesses]
        out["summary"] = self._summary()
        out["seconds"] = round(time.time() - self.t0, 2)
        self.log(f"{verdict} in {out['seconds']}s")
        return out, items, SlideContext(requirement_id=self.rid, result=out, witnesses=witnesses)

    def _limiting(self):
        if not self.limit_cands:
            return None
        self._lim = min(self.limit_cands, key=lambda x: x[0])
        m, crit, c, bound, pair, which = self._lim[:6]
        out = {"pair": pair, "faces": c.get("faces"), "criterion": crit, "search": which,
               "proved_bound_mm": bound, "worst_observed_mm": c["distance_mm"], "at_t_mm": c["t_mm"],
               "margin_mm": _r(m, 6),
               "note": "the searched pair with the smallest margin over its own floor (min_clearance_mm; c3: 1e-4)"}
        if pair:
            out["member"] = self.member(pair[0])
            if which != "e" and len(pair) > 1:
                out["base_member"] = self.member(pair[1])
        return out

    def _items(self):
        items = []
        T = self.floor
        pruned = []
        for m, o, res, cl in getattr(self, "other_results", []):
            if res.pruned_bound is not None:
                pruned.append((m, o, res))
                continue
            c = res.closest
            it = {"key": pair_key(m, o), "kind": "pair", "label": f"{m.path.split('/')[-1]} / {o.path.split('/')[-1]}",
                  "parts": [solid_key(m), solid_key(o)], "status": res.status, "value_mm": None, "requirement_mm": T,
                  "margin_mm": None, "margin_proved_mm": None, "margin_kind": "evaluated", "where": None,
                  "correction": None, "stage": "others"}
            if c is not None:
                it["value_mm"] = _r(c.d, 6)
                it["where"] = {"xyz_mm": _rv(c.p_obstacle, 4), "mover_xyz_mm": _rv(c.p_moving, 4),
                               "at_stroke_mm": _r(c.s, 6), "at_t_mm": _r(c.s, 6)}
                it["margin_mm"] = _r(c.d - T, 6)
                if res.status == "FAIL":
                    it["margin_kind"] = "at_most"
                    v0 = min(res.violations, key=lambda v: v["s_from"]) if res.violations else None
                    if v0 is not None and v0.get("first") is not None:
                        f = v0["first"]
                        it["where"] = {"xyz_mm": _rv(f.p_obstacle, 4), "mover_xyz_mm": _rv(f.p_moving, 4),
                                       "at_stroke_mm": _r(f.s, 6), "at_t_mm": _r(f.s, 6), "note": "first violating pose"}
                elif res.status == "PASS" and res.certified_lower_bound is not None:
                    it["margin_proved_mm"] = _r(res.certified_lower_bound - T, 6)
            items.append(it)
        if pruned:
            b = min(res.pruned_bound for _, _, res in pruned)
            items.append({"key": "slide:others_by_bounding_box", "kind": "pruned_obstacles",
                          "label": f"{len(pruned)} other solid pair(s), clear by bounding box", "parts": [],
                          "status": "PASS", "value_mm": None, "requirement_mm": T, "margin_mm": None,
                          "margin_proved_mm": _r(b - T, 6), "margin_kind": "at_least", "where": None,
                          "correction": None, "stage": "others", "solids": [solid_key(o) for _, o, _ in pruned]})
        if self.M and self.B:
            items.append(self._guide_item())
        return items

    def _guide_item(self):
        """P9-E1 11 / S20: requirement min_clearance_mm; value the smallest evaluated non-guide distance to the base
        (c1, c2, d closest); margin_proved from the certified bounds."""
        T = self.floor
        m0, b0 = self.M[0], self.B[0]
        stages = [r for r in self.reasons if r.get("stage") in ("guide", "path", "start", "split", "traces",
                                                                  "non_separated")]
        status = ("FAIL" if any(r["status"] == "FAIL" for r in stages) else
                  "INCONCLUSIVE" if any(r["status"] == "INCONCLUSIVE" for r in stages) else "PASS")
        parts = [solid_key(m0), solid_key(b0)]
        base_fail = [c for c in self.fail_cands if c.get("stage") in ("start", "traces", "non_separated")]
        if base_fail:
            c = min(base_fail, key=lambda c: (c["t"], _PRIORITY.get(c["kind"], 9)))
            if c.get("pair") and len(c["pair"]) == 2:
                parts = list(c["pair"])
        val = min((c["_d"] for c in self.non_guide_closest), default=None)
        if base_fail and any(c["kind"] in ("guide_penetration", "undeclared_contact") for c in base_fail):
            val = 0.0
        bounds = [r.get("certified_lower_bound_mm") for st, _, r in self.searches
                  if st in ("traces", "non_separated") and r.get("search") != "c3"]
        bounds = [b for b in bounds if b is not None]
        where = None
        if base_fail:
            c = min(base_fail, key=lambda c: (c["t"], _PRIORITY.get(c["kind"], 9)))
            w = c.get("witness") or {}
            where = {"xyz_mm": w.get("base_xyz_mm"), "mover_xyz_mm": w.get("moving_xyz_mm"), "at_stroke_mm": _r(c["t"], 6),
                     "at_t_mm": _r(c["t"], 6), "kind": c["kind"]}
        elif self.non_guide_closest:
            c = min(self.non_guide_closest, key=lambda c: c["_d"])
            where = {"xyz_mm": c.get("base_xyz_mm"), "mover_xyz_mm": c.get("moving_xyz_mm"), "at_stroke_mm": c["t_mm"],
                     "at_t_mm": c["t_mm"]}
        return {"key": pair_key(m0, b0), "kind": "guide",
                "label": f"{m0.path.split('/')[-1]} / {b0.path.split('/')[-1]} (guide {self.gd.id})",
                "parts": parts, "status": status, "value_mm": None if val is None else _r(val, 6), "requirement_mm": T,
                "margin_mm": None if val is None else _r(val - T, 6),
                "margin_proved_mm": _r(min(bounds) - T, 6) if (status == "PASS" and bounds) else None,
                "margin_kind": "at_most" if status == "FAIL" else "evaluated", "where": where, "correction": None,
                "stage": "guide", "floor_mm": T, "allowance": self.rec.get("allowance"),
                "note": "value: the smallest evaluated distance of non-guide geometry to the base (c1, c2, d)"}

    # ---- witnesses ------------------------------------------------------------------------------
    def _plan_from_candidate(self, kind, c):
        smp = c.get("_sample")
        if smp is None:
            return None
        stage = c.get("stage")
        if stage == "traces":
            fm, fo = c.get("_parts") or (None, None)
            if fm is None or fo is None:
                return None
            m, o, measure = [fm.spec()], [fo.spec()], ["distance"]
            item = "guide"
        elif stage == "non_separated":
            mc, bc = c["_cells"]
            m = [{"solid": mc["solid"], "face_index": None, "cell": mc["signs"] if mc["clipped"] else None}]
            o = [{"solid": bc["solid"], "face_index": None, "cell": bc["signs"] if bc["clipped"] else None}]
            measure, item = ["distance", "common_volume"], "guide"
        elif stage == "others":
            ml, ol = c["_solids"]
            m = [{"solid": solid_key(ml), "face_index": None, "cell": None}]
            o = [{"solid": solid_key(ol), "face_index": None, "cell": None}]
            measure, item = ["distance", "common_volume"], pair_key(ml, ol)
        else:
            return None
        return {"kind": kind, "t": smp.s, "m": m, "o": o, "measure": measure,
                "claim": ("interference" if c["kind"] == "interference" else "contact"
                          if c["kind"] == "undeclared_contact" else "below_floor"),
                "requirement": c.get("_floor", self.floor), "item": item,
                "source": f"result.first_failure ({stage})", "ref": smp.p_obstacle}

    def _witnesses(self, items):
        plans = list(self.witness_plans)
        for pr in self.out["guide"]["pairs"]:
            ff = self.pair_faces.get(pr["name"])
            if ff is None:
                continue
            mfr, bfr = ff
            plans.append({"kind": "guide_contact", "suffix": pr["name"], "t": 0.0,
                          "m": [{"solid": mfr.key, "face_index": mfr.idx, "cell": None}],
                          "o": [{"solid": bfr.key, "face_index": bfr.idx, "cell": None}], "measure": ["distance"],
                          "claim": "contact" if pr["status"] == "on_guide" and (pr.get("gap_mm") or 0) <= CONTACT_TOL
                          else "value", "item": "guide", "source": f"result.guide.pairs[{pr['name']}]",
                          "area": pr.get("area_start_mm2")})
        lim = self._lim
        if lim is not None and self.out["verdict"] != "FAIL":
            m_, crit, c, bound, pair, which = lim[:6]
            plan = None
            if which in ("c1", "c2", "c3"):
                fm, fo = c.get("_parts") or (None, None)
                if fm is not None and fo is not None:
                    plan = {"m": [fm.spec()], "o": [fo.spec()], "measure": ["distance"], "item": "guide"}
            elif which == "d":
                mc, bc = lim[6]
                plan = {"m": [{"solid": mc["solid"], "face_index": None, "cell": mc["signs"] if mc["clipped"] else None}],
                        "o": [{"solid": bc["solid"], "face_index": None, "cell": bc["signs"] if bc["clipped"] else None}],
                        "measure": ["distance", "common_volume"], "item": "guide"}
            elif which == "e" and pair and len(pair) == 2:
                plan = {"m": [{"solid": pair[0], "face_index": None, "cell": None}],
                        "o": [{"solid": pair[1], "face_index": None, "cell": None}],
                        "measure": ["distance", "common_volume"], "item": pair_key(pair[0], pair[1])}
            if plan is not None:
                plan.update(kind="limiting", t=c["_s"], claim="value",
                            requirement=CONTACT_TOL if which == "c3" else self.floor, source="result.limiting",
                            ref=c.get("_ref"))
                plans.append(plan)
        out, counts = [], {}
        for p in plans:
            k = p["kind"]
            counts[k] = counts.get(k, 0) + 1
            wid = f"{self.rid}/{k}" + (f"_{p['suffix']}" if p.get("suffix") else
                                      (f"_{counts[k]}" if counts[k] > 1 else ""))
            try:
                out.append(self._witness(wid, p))
            except Exception as e:  # noqa: BLE001 - a witness problem never changes a verdict
                out.append({"id": wid, "kind": k, "family": "slide", "rule": self.rid, "error": f"{type(e).__name__}: {e}"})
        return out

    def _inputs(self):
        roles = {i: role for i, (role, _) in enumerate(getattr(self.prj, "inputs", None) or [], 1)}
        from .witnesses import file_sha256
        out = []
        for slot, path, sha in getattr(self.scene, "files", None) or []:
            e = {"slot": slot, "file": _seat._abspath(path), "sha256": sha or file_sha256(path)}
            if roles.get(slot):
                e["role"] = roles[slot]
            out.append(e)
        return out

    def _witness(self, wid, p):
        from .replay import lift_off_claim, lift_off_measure, slide_shape
        t = float(p["t"])
        tr = [self.u[i] * t for i in range(3)]
        lookup = {lf_key: lf.shape for lf in self.M + self.B + self.obstacles for lf_key in [solid_key(lf)]}
        spec = self.spec if self.spec.get("planes") else {"planes": [], "centre_mm": None, "half_size_mm": None}
        cache = self.cache.setdefault("witness_shapes", {})
        m_shape = slide_shape(p["m"], lambda k: lookup[k], spec, tr, cache)
        o_shape = slide_shape(p["o"], lambda k: lookup[k], spec, None, cache)
        meas = lift_off_measure(m_shape, o_shape, p["measure"], p.get("ref"))
        exp = {"distance_mm": meas["distance_mm"]}
        if "common_volume" in p["measure"]:
            exp["common_volume_mm3"] = meas["common_volume_mm3"]
        if p.get("requirement") is not None:
            exp["requirement_mm"] = p["requirement"]
            exp["band_mm"] = self.band if p.get("requirement") != CONTACT_TOL else self.band / 2.0
        exp["claim"] = p["claim"]
        exp["holds"] = lift_off_claim(p["claim"], meas, exp)
        if p.get("area") is not None:
            exp["contact_area_mm2"] = p["area"]
        item = p.get("item")
        w = {"id": wid, "kind": p["kind"], "family": "slide", "rule": self.rid,
             "item": pair_key(solid_key(self.M[0]), solid_key(self.B[0])) if item == "guide" else item,
             "source": p.get("source"), "inputs": self._inputs(),
             "mover": {"solids": sorted({x["solid"] for x in p["m"]}), "parts": p["m"]},
             "obstacle": {"solids": sorted({x["solid"] for x in p["o"]}), "parts": p["o"]},
             "guide_planes": spec,
             "pose": {"frame": FRAME, "t_mm": t, "direction": list(self.u), "mover_translation_mm": tr},
             "measure": list(p["measure"]), "expected": exp,
             "points": {"mover_xyz_mm": _rv(meas["mover_xyz_mm"], 6), "obstacle_xyz_mm": _rv(meas["obstacle_xyz_mm"], 6)},
             "replay": f"motioncheck replay RESULT.json --witness {wid}"}
        return w

    def _summary(self):
        out = self.out
        v = out["verdict"]
        lim = out.get("limiting") or {}

        def lab(k):
            return k.split(":", 1)[-1].split("/")[-1] if isinstance(k, str) else str(k)

        def fref(f):
            return f"f{f.get('face_index')}" if isinstance(f, dict) and f.get("face_index") is not None else "f?"
        if v == "FAIL":
            ff = out["first_failure"] or {}
            pair = ff.get("pair") or ["?", "?"]
            fc = ff.get("faces") if isinstance(ff.get("faces"), dict) else {}
            text = {"below_minimum": "below the floor", "undeclared_contact": "in undeclared contact",
                    "interference": "interferes", "guide_penetration": "penetrates"}.get(ff.get("kind"), ff.get("kind"))
            other = fc.get("base") or fc.get("obstacle")
            head = (f"{self.opid} FAIL: {lab(pair[0])} {fref(fc.get('moving'))} {text} against {lab(pair[1])} "
                    f"{fref(other)} at t = {ff.get('t_mm')} mm ({ff.get('distance_mm')} mm)")
        elif v == "PASS":
            fc = lim.get("faces") or {}
            pair = lim.get("pair") or ["?", "?"]
            head = (f"{self.opid} PASS: slide to {self.T:g} mm on guide {self.gd.id}"
                    + (f"; limiting {lab(pair[0])} {fref(fc.get('moving'))} against {lab(pair[1])} "
                       f"{fref(fc.get('base') or fc.get('obstacle'))} ({lim.get('criterion')}) {lim.get('worst_observed_mm')} "
                       f"mm at t = {lim.get('at_t_mm')} mm, proven >= {lim.get('proved_bound_mm')} mm" if lim else ""))
        else:
            fu = out["first_unproved"]
            codes = sorted({r["code"] for r in self.reasons if r["status"] == "INCONCLUSIVE"})
            head = (f"{self.opid} INCONCLUSIVE: {', '.join(codes)}"
                    + (f"; first unproved t = {fu['interval_mm']} ({fu['code']})" if fu else ""))
        lines = [head]
        if v == "PASS" and out.get("claims"):
            lines.append(out["claims"][0])
        return {"headline": head, "lines": lines}


def run_slide(prj, req, scene, matches, progress, budget=None):
    """phase9/SPEC.md 3 / 5 with P9-E1. Returns (result, items, SlideContext). Geometry and kernel problems become
    INCONCLUSIVE reasons; only a definition problem raises SetupError."""
    out, items, ctx = _Slide(prj, req, scene, matches, progress, budget).run()
    return out, items, ctx


__all__ = ["parse_guides", "parse_slide", "semantic_guide", "resolve_guide", "binding_guide", "run_slide",
           "public_record"]
