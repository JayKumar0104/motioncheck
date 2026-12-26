"""Findings, verdict policy and the shared geometry context of the checks.

Verdict policy (the same rules as MotionCheck; ``docs/VERDICTS.md``):

* PASS         only when the geometry proves the requirement: every body involved is exact B-rep or a declared outer
               envelope, the clearance net of the tolerance stack and the registration uncertainty is at least the
               requirement plus the band, and nothing the check depends on is missing.
* FAIL         only with a demonstrated violation: exact geometry on both sides, a violation larger than the band and
               the registration uncertainty, or a tolerance scenario re-measured exactly that violates.
* INCONCLUSIVE everything else, with reason codes: an envelope or courtyard approximation in the way, a missing model,
               a value within the band, an unresolved tolerance range, an uncertain or ambiguous registration, an
               unsupported feature, or a kernel failure.

Setup and internal errors are never success. A conservative-envelope overlap is reported as INCONCLUSIVE
(``envelope_overlap``), never as a demonstrated collision.
"""
from __future__ import annotations

import fnmatch
import functools
import math
from dataclasses import dataclass, field, replace

import numpy as np

from .. import occ, proof
from ..errors import SetupError
from .play import TOUCH, Place, Play, direction, drawn_alone, places, shifted, touched

BAND = 0.005            # mm: values within the band of a requirement are near-threshold (MotionCheck's default delta)
SPARE = 3.0             # mm: how much farther than it has to a check looks, so that a PASS can say what is near
ORDER = {"FAIL": 3, "INCONCLUSIVE": 2, "PASS": 1, "NOT_APPLICABLE": 0}


def r6(v):
    if v is None:
        return None
    if isinstance(v, (list, tuple)):
        return [r6(x) for x in v]
    if isinstance(v, float) and not math.isfinite(v):
        return None
    return round(float(v), 6)


def down(v, places=6):
    """A proved lower bound as it is written: rounded down, after 1e-9 mm for the arithmetic, so that it is not above the bound."""
    if v is None or not math.isfinite(v):
        return None
    return math.floor((v - 1e-9) * 10 ** places) / 10 ** places


KERNEL = 2e-6           # mm: what a distance of the kernel and the arithmetic can hide
PLACES = ". Amounts are for the places named alone: the same parts can be as close elsewhere, so check again after the change"
NOTHING_SURE = "no direction or amount that is sure to help is known for these shapes, so change it and check again"
UNPROVEN = "No shift of the board was found at which the minimum is not kept there, but that is not proven for the whole play; "
ROOM = ". Whether there is room for it (the board's edge, copper, other holes, the enclosure) is not looked at here"


def asked(ctx, req, exact=0.0, play=0.0):
    """The gap as drawn that a PASS takes: what is asked for and everything that can come off it. Whatever is closer than this has to be looked at."""
    return req + ctx.band + exact + play + ctx.u_reg


def look(ctx, req, exact=0.0, play=0.0, spare=SPARE):
    """How far a check looks for obstacles. Every check takes it from here: a distance of its own is one that forgets a tolerance. That nothing was found says something about this distance alone."""
    return asked(ctx, req, exact, play) + spare


def up(v, places=3):
    """An amount that has to be enough, as it is written: rounded up, after KERNEL. (Limits, "must fit in", go down.)"""
    return math.ceil(round((v + KERNEL) * 10 ** places, 6)) / 10 ** places


def amount(v, least=True):
    """The words for it. `least`: less than this does not do. Otherwise it is enough and perhaps more than needed (Ctx.in_full)."""
    return f"at least {up(v):.3f} mm" if least else f"{up(v):.3f} mm (enough; a little less may do, because the board's play is counted in full)"


def toward(v):
    """A direction in the frame of the assembly: "+X", or its three components."""
    n = math.sqrt(sum(float(x) ** 2 for x in v))
    v = [float(x) / n for x in v]
    k = max(range(3), key=lambda i: abs(v[i]))
    return ("+" if v[k] > 0 else "-") + "XYZ"[k] if abs(v[k]) > 1 - 1e-9 else "(" + ", ".join(f"{x:.6f}" for x in v) + ")"


@dataclass
class Lack:
    """A wall that is too close for a PASS. `need`: how much farther away along `way` it has to be (None when the two touch or overlap as drawn: then no
    amount is known, and `gap` is what has to remain); `least`: nothing less does. `short`: by how much the least gap found in the play misses the requirement (what comes first in the advice).
    `holds`: no shift was found at which it is too close, and that there is none is not proven: what a PASS takes there is the room for a proof."""
    who: str
    path: str
    gap: float
    need: float | None
    way: tuple | None
    at: tuple
    least: bool
    overlap: bool = False
    short: float = math.inf
    holds: bool = False
    seen: float | None = None         # the least gap found there, when no direction and no amount is sure to help (then `need` is None, though the two do not touch as drawn)


def _holds(ctx, p, x, req):
    """Is it proven that this wall alone keeps what is asked for, over the whole play? (The same cells as those of the check.)"""
    def dist_at(s):
        d = occ.distance(shifted(p.moving, s), x.face)
        return d.value - p.red, -math.inf if d.least is None else d.least - p.red
    if x.face is None:
        return False
    out = tolerance_cells(ctx, dist_at, req + ctx.band + ctx.u_reg, req - ctx.band - ctx.u_reg, budget=40) if p.play else None
    return out is not None and out["status"] == "proved"


def lacking(ctx, pairs, req):
    """[Lack] of some pairs, each wall by itself (an enclosure of one solid has many), the one that misses most first.

    What a PASS takes is gap = req + band + exact offsets + play + registration between the two as drawn. The way is the line between the two closest points where they come closest: along it the
    distance of two convex bodies grows by just as much as one of them is moved. When the two points are proven to be the closest ones only down to `least`, it grows by least / value of that (the
    bodies lie on the two sides of a gap of `least`, so its normal and the line have a cosine of at least least / value).
    Two places of one obstacle with the same way are one: the larger amount."""
    out = {}
    for p in pairs:
        asked = req + ctx.band + p.red + ctx.u_reg
        gap, over = req + ctx.band + p.red + p.play + ctx.u_reg, p.volume > occ.VOLUME_EPS
        for at, shares in met_as_drawn(p, over):                                                  # (each place of it: two sides of a slot are two)
            out[p.path, shares, *(round(float(c), 3) + 0.0 for c in at)] = Lack(p.who, p.path, gap, None, None, at, p.play == 0, shares)
        flat = all(occ.flat(f) for f in occ.faces(p.moving))
        some = p.places(ctx, req)
        settled = [x for x in some if x.gap >= asked and _holds(ctx, p, x, req)]
        if not some and not over and p.d.value > TOUCH:                                        # (only the proof is missing: two points farther apart than what is proven)
            some = [drawn_alone(Play(ctx, bool(p.play)), p.moving, p.fixed, p.d, p.whole)]
        if len(settled) == len(some) and not over and p.d.value > TOUCH:                      # each of them by itself, and not all of them together
            settled = []
        for x in some:
            if x in settled:
                continue
            short, holds = asked - x.gap, x.gap >= asked
            d = x.d
            if x.sure and x.face is not None and flat and occ.flat(x.face):
                d = replace(d, least=d.value, why="")                                     # (a closed form)
            elif x.sure and x.face is not None:
                d = occ.distance(shifted(p.moving, x.at), x.face)                         # curved: the kernel's own number is no proof
            least = d.least
            if not x.sure or not d.real or d.value <= TOUCH or least is None or least < 0.9 * d.value:
                e = d if x.at == x.shift else occ.distance(shifted(p.moving, x.shift), x.face or p.fixed)          # (what is there, not what a direction says)
                seen = min(max(x.gap, 0.0), e.value) if x.at == x.shift and e.real else e.value if e.real else p.d.value
                y = Lack(p.who, p.path, gap, None, None, x.d.p2, False, short=max(short, asked - seen), holds=holds and seen >= asked, seen=seen)
            else:
                way = tuple(float(c) for c in direction(d))
                there = gap - float(np.array(way) @ np.array(x.at))                       # what has to be there at that shift, so that `gap` is there as drawn
                y = Lack(p.who, p.path, gap, (there - least) * d.value / least, way, d.p2, not ctx.in_full(way, p.play), short=short, holds=holds)
                if y.need <= 0:
                    continue
            # (without a direction only faces that are met at one and the same point are one place; with one it is a place of its own on every face: two steps of a wall are two)
            if y.way is None:
                key = p.path, "?", *(round(float(c), 3) + 0.0 for c in y.at)
            else:
                key = p.path, *(round(float(c), 6) + 0.0 for c in y.way), round(float(np.dot(y.way, d.p2)), 3) if x.face is None else tuple(round(c, 3) for c in occ.bbox(x.face))
            old = out.get(key)
            if old is None:
                out[key] = y
            else:                                                                         # the larger amount, and what is worse of the two in everything else
                more = (y if y.short > old.short else old) if y.way is None else y if y.need > old.need else old
                out[key] = replace(more, holds=old.holds and y.holds, short=max(old.short, y.short), least=old.least and y.least)
    return sorted(out.values(), key=lambda x: (x.need is not None or x.seen is not None, not x.overlap, x.holds, -round(x.short, 7)))


def met_as_drawn(p, over):
    """[(point, do they share volume there)] of every place at which the two overlap or touch as drawn."""
    if not over and p.d.value > TOUCH:
        return []
    out = []
    if over:
        try:
            some = occ.solids(occ.common_volume(p.moving, p.fixed)[1])
        except occ.KernelError:
            some = []
        for s in some if len(some) > 1 else ():
            b = occ.bbox(s)
            out.append((tuple((b[k] + b[k + 3]) / 2 for k in range(3)), True))
        out = out or [(p.d.p2, True)]
    out += [(at, False) for at in touched(p.moving, p.fixed)]
    return out or [(p.d.p2, False)]


def near(at):
    return "[" + ", ".join(f"{float(c):.4f}".rstrip("0").rstrip(".") for c in at) + "]"


def unsure(x):
    """The words for a place of which no direction and no amount is sure to help."""
    return (f"{x.who} near {near(x.at)}: " + ("they meet there in the play of the board" if x.seen <= TOUCH else f"{x.seen:.4f} mm at the closest place that was found") + f"; {NOTHING_SURE}")


def others(lacks):
    """What follows the first of them: the rest, each with its own amount, and what an amount does not say. `lacks`: all of them. Every one that is too close is named, however many there are;
    of those that only lack a proof the first four."""
    end = PLACES if any(x.need is not None for x in lacks) else ""
    names = [x.path for x in lacks]

    def one(x):
        if x.seen is not None:
            return unsure(x)
        at = f" near {near(x.at)}" if x.need is None or names.count(x.path) > 1 else ""
        return f"{x.who} (touches or overlaps)" + at if x.need is None else f"{x.who} by {amount(x.need, x.least)} toward {toward(x.way)}" + at

    def said(some, most=None):
        return "; ".join(one(x) for x in some[:most]) + (f"; and {len(some) - most} more" if most and len(some) > most else "")
    close, open_ = [x for x in lacks[1:] if not x.holds], [x for x in lacks[1:] if x.holds]
    return (". Also too close: " + said(close) if close else "") + (". " + UNPROVEN + "a PASS takes more room there, too: " + said(open_, 4) if open_ else "") + end


def first(lack):
    """What stands before the first of them, when it is not too close anywhere that was looked at."""
    return UNPROVEN + "a PASS takes more room: " if lack.holds else ""


@dataclass
class Finding:
    id: str
    check: str
    verdict: str
    title: str
    reasons: list = field(default_factory=list)          # {"code", "message"}
    subjects: dict = field(default_factory=dict)
    requirement: dict | None = None
    measured: dict | None = None
    margin_mm: float | None = None
    tolerance: dict | None = None
    evidence: dict = field(default_factory=dict)
    information: dict = field(default_factory=lambda: {"measured": [], "declared": [], "inferred": [], "missing": []})
    location: dict = field(default_factory=dict)
    action: str = ""
    viewer: dict = field(default_factory=dict)
    _defaults: set = field(default_factory=set, repr=False)    # generic codes added by judge(), refined later

    def reason(self, code, msg):
        if code in self._defaults:              # a specific message replaces judge()'s generic one for the same code
            self._defaults.discard(code)
            for r in self.reasons:
                if r["code"] == code:
                    r["message"] = msg
                    return
        self.reasons.append({"code": code, "message": msg})

    def info(self, cls, text):
        if text not in self.information[cls]:
            self.information[cls].append(text)

    def as_dict(self):
        return {"id": self.id, "check": self.check, "verdict": self.verdict, "title": self.title, "reasons": self.reasons,
                "subjects": self.subjects, "requirement": self.requirement, "measured": self.measured,
                "margin_mm": r6(self.margin_mm), "tolerance": self.tolerance, "evidence": self.evidence,
                "information": self.information, "location": self.location, "action": self.action,
                "viewer": self.viewer}


@dataclass
class CheckResult:
    check: str
    title: str
    findings: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    summary: dict = field(default_factory=dict)
    requirement: dict | None = None
    error: str | None = None

    @property
    def verdict(self):
        if self.error:
            return "INCONCLUSIVE"
        if not self.findings:
            return "NOT_APPLICABLE"
        return max((f.verdict for f in self.findings), key=lambda v: ORDER[v])

    def counts(self):
        c = {"PASS": 0, "FAIL": 0, "INCONCLUSIVE": 0}
        for f in self.findings:
            c[f.verdict] = c.get(f.verdict, 0) + 1
        return c

    def as_dict(self):
        return {"check": self.check, "title": self.title, "verdict": self.verdict, "counts": self.counts(),
                "requirement": self.requirement, "summary": self.summary, "notes": self.notes, "error": self.error,
                "findings": [f.as_dict() for f in self.findings]}


_ALL = object()


def judge(f: Finding, clearance, requirement, proves, demonstrates, u_pass=0.0, u_reg=0.0, band=BAND,
          overlap=False, witness=None, evidence_names=(), least=_ALL, why=""):
    """Set f.verdict from a measured clearance (distance at the nominal pose; 0 when touching or overlapping).

    least   - what is proven of the clearance (occ.Dist.least): a PASS rests on it. None: nothing, and `why` says why. Left out: the
              clearance itself is a closed form.

    u_pass  - worst-case reduction of the clearance (tolerance bound + registration uncertainty): PASS needs
              clearance - u_pass >= requirement + band.
    u_reg   - registration uncertainty: a violation smaller than it (plus the band) is not demonstrated.
    witness - clearance re-measured in the worst checked tolerance scenario (exact), when one was evaluated.
    overlap - the bodies share volume (common volume above the threshold)."""
    f.margin_mm = None if clearance is None else clearance - requirement
    if clearance is None:
        f.verdict = "INCONCLUSIVE"
        return f
    viol_nom = requirement - clearance
    least = clearance if least is _ALL else least
    if proves and least is not None and least - u_pass >= requirement + band and not overlap:
        f.verdict = "PASS"
        return f
    if demonstrates and (viol_nom > band + u_reg or (overlap and requirement > u_reg + band)
                         or (overlap and u_reg <= 1e-6)):
        f.verdict = "FAIL"
        if not any(r["code"] in ("interference", "below_minimum") for r in f.reasons):
            if overlap:
                f.reason("interference", "the bodies share volume (exact Boolean)")
                f._defaults.add("interference")
            else:
                f.reason("below_minimum", f"clearance {clearance:.4f} mm is below the {requirement:.4f} mm requirement")
                f._defaults.add("below_minimum")
        if f.margin_mm >= 0:                                        # bodies that share volume where nothing but that is asked: 0 less 0 is no margin of it
            f.margin_mm = None
        return f
    if demonstrates and witness is not None and requirement - witness > band + u_reg:
        f.verdict = "FAIL"
        f.margin_mm = witness - requirement                         # of the case that fails, and not of the drawing, which has something to spare
        f.reason("fails_within_tolerance", f"nominal clearance {clearance:.4f} mm meets the requirement, but the worst "
                                           f"checked tolerance scenario measures {witness:.4f} mm")
        return f
    f.verdict = "INCONCLUSIVE"
    if proves and clearance - u_pass >= requirement + band and not overlap:
        f.reason("not_proven", f"clearance {clearance:.4f} mm is the closest place that was found; " +
                 (f"only {down(least, 4):.4f} mm is proven" if least is not None else f"that nothing is closer is not proven: {why}"))
        return f
    if not proves or not demonstrates:
        names = ", ".join(evidence_names) if evidence_names else "a body"
        if overlap or viol_nom > band:
            if not demonstrates:
                f.reason("envelope_overlap" if proves else "approximate_geometry",
                         f"{names}: the violation is on {'a conservative envelope' if proves else 'approximate or missing geometry'}"
                         f", not a demonstrated collision")
        elif not proves:
            f.reason("approximate_geometry", f"{names}: clearance measured on geometry that cannot prove it")
    if abs(viol_nom) <= band:
        f.reason("near_threshold", f"clearance {clearance:.4f} mm is within the {band} mm band of the "
                                   f"{requirement:.4f} mm requirement")
    elif viol_nom <= band and proves and clearance - u_pass < requirement + band:
        f.reason("tolerance_unresolved", f"nominal clearance {clearance:.4f} mm meets {requirement:.4f} mm, but the "
                                         f"worst-case bound net of tolerances and registration ({clearance - u_pass:.4f} mm) "
                                         f"does not")
    elif viol_nom > band and demonstrates and viol_nom <= band + u_reg:
        f.reason("registration_uncertain", f"the violation ({viol_nom:.4f} mm) is within the registration uncertainty "
                                           f"({u_reg:.4f} mm)")
    if not f.reasons:
        f.reason("unresolved", "the evidence neither proves nor demonstrates the requirement")
    return f


class Seen:
    """What one check looked at, and why it did not look at the rest."""

    def __init__(self):
        self.asked, self.looked, self.subject, self.why = False, set(), set(), {}


DEFAULTS = {"perimeter": 0.0, "component_clearance": 0.0, "connector": 0.0, "install": 0.0, "screw_access": 0.1}      # mm: what a check asks for when the project declares no min_mm


def say_no_minimum(check, got, cfg):
    """A requirement that nobody declared is said in every finding that is judged by it: a PASS at 0 mm says only that the parts do not touch."""
    if check not in DEFAULTS:
        return

    def told(declared, value, key="min_mm"):
        return None if declared else f"no {key} is declared, so the requirement is {value:g} mm" + ("" if value else ": what passes only does not overlap")
    for f in getattr(got, "findings", got):
        if f.id.startswith("plug_insertion/"):
            text = told("min_mm" in (cfg.get("plug") or {}) or "plug_min_mm" in cfg, 0.0, "min_mm of the plug")
        else:
            text = told("min_mm" in cfg, DEFAULTS[check])
        if text:
            f.reason("no_minimum", text)
            if f.requirement:
                f.requirement = {**f.requirement, "basis": "not declared (default)"}
    if "min_mm" not in cfg and getattr(got, "requirement", None):
        got.requirement = {**got.requirement, "basis": "not declared (default)"}


def scoped(check):
    """For a check of the room that something has: each of its findings names, under `not_checked`, every solid of the assembly that it did not look at, and why. A PASS that is silent about a
    part that `ignore`, the state, a list of parts or its role has kept out reads as if it covered it (independent review of the rc4 packages, W1). It comes from what the check asked for in
    `Ctx.obstacles`, so no check has to remember to say it."""
    @functools.wraps(check)
    def run(ctx, *args, **kw):
        before, ctx.seen = ctx.seen, Seen()
        try:
            got = check(ctx, *args, **kw)
            for f in getattr(got, "findings", got):
                left = ctx.not_looked_at((f.subjects or {}).get("components") or [])
                if left:
                    f.information["not_checked"] = left
            say_no_minimum(check.__name__, got, args[0] if args else kw.get("cfg") or {})
            return got
        finally:
            ctx.seen = before
    return run


class Ctx:
    """Everything a check needs, in the assembly frame."""

    def __init__(self, project, board, reg, asm, components, board_solid, tolerances, band=BAND):
        self.project = project
        self.board = board
        self.reg = reg
        self.T = reg.T
        self.asm = asm
        self.components = components          # ref -> geometry.Component (bodies in the board frame)
        self.board_solid_b = board_solid      # board frame
        self.board_solid = occ.moved(board_solid, reg.T) if board_solid is not None else None
        t = tolerances.get("board_position_mm") or ()                 # (the project file is checked when it is read; a size below zero would add to a clearance, whoever asks)
        for k, v in (("band_mm", band), *((k, v) for k, v in tolerances.items() if k.endswith("_mm") and k != "board_position_mm"), *(("board_position_mm", v) for v in t)):
            if v is not None and not (float(v) >= 0 and math.isfinite(float(v))):
                raise SetupError(f"{k} = {v}: a tolerance is a size, zero or more", "bad_tolerance")
        self.tol = tolerances
        self.band = band
        self._moved = {}
        self.used_states = set()              # the assembly states that a check has asked for
        self.allowed = []                     # (glob of a ref, path of a solid): contacts that the project allows, and that are not evaluated
        self.seen = Seen()                    # what the check that runs now has looked at (scoped)
        self.u_reg = reg.uncertainty_mm or 0.0
        self.normal = tuple(occ.apply_dir(reg.T, (0, 0, 1)))

    def bodies(self, ref):
        """Bodies of a component in the assembly frame (cached)."""
        if ref not in self._moved:
            c = self.components[ref]
            self._moved[ref] = [(b, occ.moved(b.shape, self.T)) for b in c.bodies]
            for b, s in self._moved[ref]:
                b.abox = occ.bbox(s)
        return self._moved[ref]

    def obstacles(self, roles=("enclosure",), state=None, exclude=()):
        sol = [s for s in self.asm.solids if s.role in roles and s.kind == "solid" and s.path not in exclude]
        self.seen.asked = True
        self.seen.why.update({p: "left out by this check" for p in exclude})
        if state:
            st = self.project.states.get(state)
            if st is None:
                raise KeyError(f"unknown assembly state {state!r}")
            self.used_states.add(state)
            absent = set(st.get("absent_paths", []))
            sol = [s for s in sol if s.path not in absent]
            self.seen.why.update({p: f"absent in state {state!r}" for p in absent})
        self.seen.looked |= {s.path for s in sol}
        return sol

    def leave_out(self, paths, why):
        """The check that runs now does not look at these after all."""
        paths = set(paths) & self.seen.looked
        self.seen.looked -= paths
        self.seen.why.update({p: why for p in paths})

    def not_looked_at(self, refs=()):
        """["NAME: why"] for the check that runs now. The board and the parts on it are its subject, not something it left out; `refs`: the parts of the finding (a contact that the project
        allows for one of them is not evaluated). Nothing for a check that ended before it asked for any solid: it says itself why it has no answer."""
        out = []
        if not self.seen.asked:
            return out
        for s in self.asm.solids:
            if s.role in ("board", "board_parts") or s.path in self.seen.subject:
                continue
            if s.path in self.seen.looked:
                if any(p == s.path and any(fnmatch.fnmatchcase(r, g) for r in refs) for g, p in self.allowed):
                    out.append(f"{s.path}: its contact with {', '.join(refs)} is declared as allowed ([[mate]] or allow_contact)")
                continue
            out.append(f"{s.path}: " + (self.seen.why.get(s.path) or ("it is not a closed solid" if s.kind != "solid" else "declared as not physical (role ignore)" if s.role == "ignore"
                                                                      else f"this check does not look at parts of the role {s.role or 'none'}")))
        return out

    def to_board(self, p):
        return occ.apply(np.linalg.inv(self.T), p)

    def to_asm(self, p):
        return occ.apply(self.T, p)

    def board_dir(self, v):
        return occ.apply_dir(self.T, v)

    # tolerance helpers ---------------------------------------------------------------------------------------------
    def placement_vec(self):
        """Board placement tolerance as an assembly-frame box half-size vector norm and its components."""
        t = self.tol.get("board_position_mm")
        if not t:
            return 0.0, (0.0, 0.0, 0.0)
        tx, ty, tz = (list(t) + [0, 0, 0])[:3]
        return math.sqrt(tx * tx + ty * ty + tz * tz), (tx, ty, tz)

    def in_full(self, v, play):
        """Is more taken off for the board's play than it can take off along v (assembly frame)? The bound is the length of the whole vector: along v the
        board can come closer by the sum of |v_k| t_k alone, and tolerance cells can show it."""
        if not play:
            return False
        _, pvec = self.placement_vec()
        return play - sum(abs(float(c)) * t for c, t in zip(self.T[:3, :3].T @ np.array(v, float), pvec)) > 1e-9

    def stack(self, kinds):
        """(exact reduction, Lipschitz placement bound, description list) for the tolerance kinds a check uses."""
        exact, desc = 0.0, []
        for k in kinds:
            if k == "board_position":
                continue
            v = self.tol.get(f"{k}_mm")
            if v:
                exact += float(v)
                desc.append({"tolerance": k, "value_mm": float(v), "effect": "exact offset (reduces clearance by the value)"})
        pnorm, pvec = (self.placement_vec() if "board_position" in kinds else (0.0, (0, 0, 0)))
        if pnorm:
            desc.append({"tolerance": "board_position", "value_mm": list(pvec),
                         "effect": f"Lipschitz bound: a rigid shift reduces any distance by at most {pnorm:.4f} mm"})
        return exact, pnorm, desc


def tolerance_cells(ctx: Ctx, dist_at, pass_at, fail_below, max_depth=4, budget=48):
    """Rigorous treatment of the board placement tolerance box with Lipschitz cells (as MotionCheck's tolerance proofs):
    ``dist_at(shift)`` is the clearance (already net of exact offsets) with the board moved by an assembly-frame
    vector, or (the clearance, what is proven of it). A cell with centre c and half-diagonal h is proved when dist(c) - h >= pass_at; an evaluated point below
    ``fail_below`` is a witness. Returns a dict: status proved | witness | unresolved, bound, witness value and shift,
    evaluations."""
    _, (tx, ty, tz) = ctx.placement_vec()
    R = ctx.T[:3, :3]
    half = np.array([tx, ty, tz], float)
    if not half.any():
        return None
    cells = [(np.zeros(3), half)]
    bound = math.inf
    low = (math.inf, None)
    n = 0
    for depth in range(max_depth + 1):
        nxt = []
        for c, h in cells:
            if n >= budget:
                return {"status": "unresolved", "bound": None, "min_seen": low[0], "min_shift": low[1], "evaluations": n}
            shift = tuple(float(x) for x in R @ c)
            d = dist_at(shift)
            d, proven = d if isinstance(d, tuple) else (d, d)
            n += 1
            if d < low[0]:
                low = (d, shift)
            if d < fail_below:
                return {"status": "witness", "bound": None, "min_seen": d, "min_shift": shift, "evaluations": n}
            hd = float(np.linalg.norm(h))
            if proven - hd >= pass_at:
                bound = min(bound, proven - hd)
                continue
            axes = [k for k in range(3) if h[k] > 0]
            for corner in range(1 << len(axes)):
                off = np.zeros(3)
                for bit, k in enumerate(axes):
                    off[k] = (h[k] / 2) * (1 if corner >> bit & 1 else -1)
                nxt.append((c + off, np.where(h > 0, h / 2, 0.0)))
        cells = nxt
        if not cells:
            return {"status": "proved", "bound": bound, "min_seen": low[0], "min_shift": low[1], "evaluations": n}
    return {"status": "unresolved", "bound": None, "min_seen": low[0], "min_shift": low[1], "evaluations": n}


def refine_with_cells(ctx: Ctx, f: Finding, shape_b, obstacle_shape, exact_red, req, comp_proves=True, demonstrates=True):
    """When the simple Lipschitz bound leaves a nominally passing clearance unresolved, settle it with cells.
    ``shape_b`` is the moving body in the assembly frame at the nominal pose. Updates the finding in place. Returns the distance (occ.Dist) at the shift of the witness, if there is one."""
    if f.verdict != "INCONCLUSIVE" or not any(r["code"] == "tolerance_unresolved" for r in f.reasons):
        return None
    pn, _ = ctx.placement_vec()
    m = req + ctx.band + ctx.u_reg + exact_red + pn + 1.0
    bb = occ.bbox(shape_b)
    target = occ.crop(obstacle_shape, (bb[0] - m, bb[1] - m, bb[2] - m, bb[3] + m, bb[4] + m, bb[5] + m))

    seen = {}

    def dist_at(shift):
        # exact below m (the crop keeps every obstacle point within m of the shifted body); a lower bound above it
        if target is None:
            return m - exact_red
        d = seen[shift] = occ.distance(occ.moved(shape_b, occ.mat_translate(shift)), target)
        return (min(d.value, m) - exact_red if d.real else math.inf), (-math.inf if d.least is None else min(d.least, m) - exact_red)
    out = tolerance_cells(ctx, dist_at, req + ctx.band + ctx.u_reg, req - ctx.band - ctx.u_reg, budget=40)
    if out is None:
        return None
    f.tolerance = dict(f.tolerance or {})
    f.tolerance["cells"] = {k: (r6(v) if isinstance(v, float) else (r6(list(v)) if isinstance(v, tuple) else v))
                            for k, v in out.items()}
    if out["status"] == "proved" and comp_proves:
        f.verdict = "PASS"
        f.reasons = [x for x in f.reasons if x["code"] != "tolerance_unresolved"]
        f.reason("proved_with_cells", f"proved over the board placement tolerance box with {out['evaluations']} exact "
                                      f"evaluations: clearance >= {down(out['bound'], 4):.4f} mm net of exact offsets")
        f.tolerance["proved_bound_mm"] = down(out["bound"])
    elif out["status"] == "witness" and demonstrates:
        f.verdict = "FAIL"
        f.reasons = [x for x in f.reasons if x["code"] != "tolerance_unresolved"]
        f.reason("fails_within_tolerance", f"with the board shifted by {r6(list(out['min_shift']))} mm (inside the "
                                           f"declared float) the clearance is {out['min_seen']:.4f} mm net of exact "
                                           f"offsets, below {req} mm")
        f.margin_mm = out["min_seen"] - req
        f.tolerance["worst_checked_mm"] = r6(out["min_seen"])
        return seen.get(out["min_shift"])
    return None


def settle(rows, reach):
    """`rows`: (occ.Dist of a first look, moving shape, obstacle shape). The same with what is proven of each: the closest one, and every one
    that is closer than `reach`, measured with a proof; of the others, that they are not closer than that and than the closest one."""
    out, order = list(rows), sorted(range(len(rows)), key=lambda i: rows[i][0].value)
    level = reach
    for n, i in enumerate(order):
        d, a, b = rows[i]
        if n and d.value > level and proof.keeps(a, b, level):
            out[i] = (replace(d, least=level, why=""), a, b)
            continue
        out[i] = (occ.distance(a, b), a, b)
        if not n and out[i][0].least is not None:
            level = max(level, out[i][0].least)
    return out


@dataclass
class Pair:
    """One moving body and one obstacle of a check. `d`: their occ.Dist as drawn; `red`: exact offsets that come off; `play`: the bound of the board's play; `exact`: may it show
    a violation (exact geometry on both sides); `proves`: may it prove a clearance."""
    who: str
    path: str
    moving: object
    fixed: object
    d: object
    volume: float = 0.0
    red: float = 0.0
    play: float = 0.0
    proves: bool = True
    exact: bool = True
    names: tuple = ()
    row: object = None
    also: tuple = ()                                                      # a shift at which the tolerance cells came closer than the search
    known: object = None
    whole: object = None                                                  # everything that moves with `moving` and that a wall which gives way must not run into (None: `moving` alone)
    check: object = None                                                  # shift -> occ.Dist or None: what there is at that shift, where `fixed` holds more than can be there at one time (perimeter)

    def places(self, ctx, req):
        """[play.Place] of the walls that are closer as drawn than what the bound of the whole play asks for, the one that comes closest in the play first."""
        if self.known is None:
            asked = req + ctx.band + self.red + ctx.u_reg
            some = places(ctx, self.moving, self.fixed, self.d, asked + self.play, bool(self.play), self.also, self.whole, asked)
            self.known = [x for x in some if x.drawn < asked + self.play or x.gap < asked]
        return self.known


@dataclass
class Decision:
    """What the pairs of a check say, each judged by itself. `pair` is the one that decides, and everything a finding names (parts, points, value, reasons, advice) is this pair's:
    the closest pair as drawn can be another one than the pair that fails once the board has moved. `at`, `shift`: its distance at the shift of the board at which it was found to be closest;
    `drawn`: the gap of that same place as drawn, which need not be the closest one there."""
    pair: Pair
    judged: Finding
    at: object = None
    shift: tuple | None = None
    bound: float | None = None                                            # proven of all pairs, net of tolerances (the registration's uncertainty left in, as elsewhere)
    open: list = field(default_factory=list)                              # the pairs that do not pass by themselves, the deciding one first
    drawn: float | None = None

    def lacks(self, ctx, req):
        return sorted(lacking(ctx, self.open, req), key=lambda x: x.path != self.pair.path)       # (stable: the rest as lacking() has them)


def _closest_in_play(ctx, p, req):
    """(occ.Dist, shift, the gap of that place as drawn) where the board comes closest in its play, as far as a place was found; Nones when there is none to look for. The two points are on the wall that
    the advice names: two walls can be equally close there."""
    walls = p.places(ctx, req)
    while walls:
        x = walls[0]
        at = occ.distance(shifted(p.moving, x.shift), p.fixed)
        if at.real:
            break
        walls.pop(0)                                                                      # (two points that are not on the two parts say nothing, nor does what was found with them)
    else:
        return None, None, None
    if at.value < x.gap - 10 * TOUCH:                                                     # something of the solid is closer there than the wall that was found: this place is known, and no more
        walls.insert(0, Place(at, x.shift, None, at.value, at.value, x.shift, None, at.value, False))
        return at, x.shift, None
    if x.gap > TOUCH and x.at == x.shift and abs(at.value - x.d.value) <= 10 * TOUCH:
        at = replace(at, p1=x.d.p1, p2=x.d.p2)
    return at, x.shift, x.rest


def _judge_pair(ctx, p, req):
    """What _judge_alone says. When `p.fixed` holds everything that can come near in the play, a PASS rests on it, but no violation: that is one only if it is there at that very shift (p.check)."""
    got = _judge_alone(ctx, p, req)
    if p.check is None or got[0].verdict == "PASS":
        return got
    zero = (0.0, 0.0, 0.0)

    def there(s, value):
        d = p.check(s)
        return d is not None and d.real and abs(d.value - value) <= 10 * TOUCH
    if there(zero, p.d.value) and there(got[2] or zero, got[5] + p.red):
        return got
    p.exact, p.known, p.also = False, None, ()
    f, at, shift, drawn, bound, worst = _judge_alone(ctx, p, req)
    _, (_x, _y, tz) = ctx.placement_vec()
    up_ = np.array(ctx.T[:3, 2], float)
    best = None
    for s in {zero, shift or zero, *(x.shift for x in (p.known or [])[:4])}:                 # these, and the same at the two ends of the play across the board
        flat = np.array(s) - (np.array(s) @ up_) * up_
        for v in dict.fromkeys((s, tuple(float(c) + 0.0 for c in flat + tz * up_), tuple(float(c) + 0.0 for c in flat - tz * up_))):
            d = p.check(v)
            if d is not None and d.real and (best is None or (round(d.value, 7), sum(c * c for c in v)) < (round(best[0].value, 7), sum(c * c for c in best[1]))):
                best = d, v
    if best is not None and req - (best[0].value - p.red) > ctx.band + ctx.u_reg:
        d, s = best
        g = Finding("", "", "FAIL", "", margin_mm=d.value - p.red - req, tolerance={"worst_checked_mm": r6(d.value - p.red)})
        if any(s):
            g.reason("fails_within_tolerance", f"with the board shifted by {r6(list(s))} mm (inside the declared float) the clearance is {d.value - p.red:.4f} mm net of exact offsets, below {req} mm")
        else:
            g.reason("below_minimum", f"clearance {d.value:.4f} mm is below the {req:.4f} mm requirement")
        return g, d, s if any(s) else None, None, bound, d.value - p.red
    f.reasons = [r for r in f.reasons if r["code"] != "envelope_overlap"]                    # (what is measured is no envelope, but what can be beside the edge at some time)
    f.reason("enters_in_the_play", f"{p.who} has material beside the band that this check looks at, and the board's play or a tolerance can bring it into the band; no shift was found at which that is a violation")
    return f, at, shift, drawn, bound, worst


def _judge_alone(ctx, p, req):
    """(finding, distance at the shift that decides or None, that shift, the gap of that place as drawn, proven bound, worst value seen) of one pair by itself."""
    f, over = Finding("", "", "PASS", ""), p.volume > occ.VOLUME_EPS
    u, shift, at, drawn, wit = p.red + p.play + ctx.u_reg, None, None, None, None
    shows = p.exact and p.d.real
    clear = p.proves and p.d.least is not None and p.d.least - u >= req + ctx.band
    if p.play and not over and not clear and p.d.value > TOUCH:
        at, shift, drawn = _closest_in_play(ctx, p, req)
    if at is not None and shows and at.real:
        wit = at.value - p.red
    judge(f, p.d.value, req, p.proves, shows, u_pass=u, u_reg=ctx.u_reg, overlap=over, witness=wit, band=ctx.band, evidence_names=p.names, least=p.d.least, why=p.d.why)
    bound = down(p.d.least - u + ctx.u_reg) if p.proves and p.d.least is not None else None
    f.tolerance = {"worst_checked_mm": r6(wit)}
    if p.proves and p.play:                                                               # (two that move together do not move to each other)
        w = refine_with_cells(ctx, f, p.moving, p.fixed, p.red, req, p.proves, shows)
    cells = f.tolerance.get("cells") or {}
    if cells.get("status") == "proved" and f.verdict == "PASS":
        bound = f.tolerance.get("proved_bound_mm", bound)
    if cells.get("status") == "witness" and f.verdict == "FAIL":                          # they came closer than the search: go on from there
        p.also, p.known = (tuple(cells["min_shift"]),), None
        near, there, gap = _closest_in_play(ctx, p, req)
        if near is None or not near.real or near.value - p.red > cells["min_seen"] + TOUCH:      # at a wall that the search does not see (the kernel misses it): the place of the cells is known, and no more
            there, gap = tuple(cells["min_shift"]), None
            near = w or occ.distance(shifted(p.moving, there), p.fixed)
            seen = min(near.value, cells["min_seen"] + p.red)
            p.known = [Place(near, there, None, seen, seen, there, None, seen, False), *(p.known or [])]
        at, shift, drawn = near, there, gap
        f.tolerance["worst_checked_mm"] = r6(at.value - p.red)
    if f.verdict == "PASS" or shift is not None and not any(shift):                       # (or it is closest where it is drawn)
        at = shift = drawn = None
    worst = (p.d if at is None else at).value - p.red
    if p.play and f.verdict != "PASS":                                    # of the place that the finding names, less the offsets: also where that is the one as drawn
        f.margin_mm = worst - req
        if over and f.margin_mm >= 0:                                     # (as in judge: nothing but no shared volume is asked for)
            f.margin_mm = None
    return f, at, shift, drawn, bound, worst


def decide(ctx, pairs, req, beyond=math.inf):
    """The verdict of several pairs is the worst of their own (PASS: every pair passes by itself), and the finding is that of one pair: of a failing check the one that lacks most,
    of an undecided one the one that comes closest in the play, or has the least that is proven.
    `beyond`: nothing that the check has left out of `pairs` comes closer than this in the play (net of offsets): what is proven of all is no more than that."""
    got = [(p, *_judge_pair(ctx, p, req)) for p in pairs]

    def rank(x):
        p, f, at, _shift, _drawn, _bound, worst = x
        net = (p.d.least if p.d.least is not None else p.d.value) - p.red - p.play if f.verdict == "INCONCLUSIVE" and at is None and p.known is None else worst          # (known: it was searched, with or without a place found)
        return -ORDER[f.verdict], -(p.volume if p.volume > occ.VOLUME_EPS else 0.0), p.d.value > TOUCH, round(net, 7), p.known[0].gap if at is not None and p.known else net      # (of two that meet in the play, both 0 there, the one that is missing more)
    got.sort(key=rank)
    p, f, at, shift, drawn, _bound, _worst = got[0]
    bounds = [x[5] for x in got]
    return Decision(p, f, at, shift, None if None in bounds else min(*bounds, math.inf if beyond == math.inf else down(beyond)), [x[0] for x in got if x[1].verdict != "PASS"], drawn)


def tell(f, dec, desc, ctx, moves=()):
    """The verdict, the reasons, the tolerance record and the place of a decision, into the finding of a check. `moves`: what goes with the board in this check, as the viewer names it."""
    g = dec.judged
    f.verdict, f.margin_mm = g.verdict, g.margin_mm
    for r in g.reasons:
        f.reason(r["code"], r["message"])
    f._defaults |= g._defaults
    f.tolerance = {**(f.tolerance or {}), "stack": desc, **g.tolerance, "proved_bound_mm": dec.bound, "registration_uncertainty_mm": r6(ctx.u_reg)}
    d = dec.at or dec.pair.d
    f.location = {**f.location, "points": [*(f.location.get("points") or []), [round(float(x), 4) for x in d.p1], [round(float(x), 4) for x in d.p2]]}
    if dec.shift is not None:
        f.location["shift_mm"], f.location["shifted"] = r6(list(dec.shift)), ["board", *moves]
        f.measured = {**(f.measured or {}), "at_shift": {"shift_mm": r6(list(dec.shift)), "value_mm": r6(d.value), "same_place_as_drawn_mm": r6(dec.drawn)}}
        f.reason("at_a_shift", f"the closest place that was found is {dec.pair.who} with the board shifted by {r6(list(dec.shift))} mm, inside its declared play: {d.value:.4f} mm there"
                 + (f", {dec.drawn:.4f} mm as drawn" if dec.drawn is not None else ""))


def proven(dists):
    """(what is proven of the least of these distances, why nothing is)."""
    open_ = next((d for d in dists if d.least is None), None)
    return (None, open_.why) if open_ is not None else (min(d.least for d in dists), "")


def min_distance(shape, obstacles, cutoff=math.inf, need_overlap=True):
    """Exact minimum distance from a shape to obstacle solids; skips obstacles whose boxes are farther than cutoff.
    Returns (distance, obstacle, Dist, overlap volume) of the closest obstacle, or (inf, None, None, 0)."""
    bb = occ.bbox(shape)
    best = (math.inf, None, None, 0.0)
    for ob in sorted(obstacles, key=lambda o: occ.box_distance(bb, o.bbox)):
        bd = occ.box_distance(bb, ob.bbox)
        if bd > min(cutoff, best[0]):
            continue
        d = occ.distance(shape, ob.shape)
        vol = 0.0
        if d.value <= 1e-7 and need_overlap:
            vol, _ = occ.common_volume(shape, ob.shape)
        if d.value < best[0] or (d.value == best[0] and vol > best[3]):
            best = (d.value, ob, d, vol)
    return best
