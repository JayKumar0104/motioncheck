"""DFMA integration boundary (phase12/SPEC.md 5; invariants I1, I7, I8). Lead-owned.

mcdfma (MotionCheck DFMA) is used through one boundary, never copied:
- **Runs**: `bin/mcdfma` (the frozen read-only snapshot phase12/dfma_snapshot on the checker's interpreter) in a
  subprocess, through the job runner (jobs.py kinds dfma_check / dfma_select). Verdicts come from its result JSON.
- **Geometry proposals**: the snapshot's own `mcdfma.cad.axial.screw_axis` and `features` (exact coaxial features
  along a screw axis) are imported to list the stack a joint is built from. The Workbench only arranges them into a
  proposed joint that the user confirms; it computes no margin.
- **Project files**: the sidecar `NAME.dfma.toml` next to the MotionCheck project, in mcdfma's own format
  (schema/PROJECT_FORMAT.md), written with tomldoc (round-trip proof, history copy).

Experimental families (I8) are listed in dfma_status.json (lead-maintained, dated): a family with an open independent
audit finding is EXPERIMENTAL wherever its checks appear. Advisories (I7) stay on their own axis.
"""
from __future__ import annotations

import copy
import hashlib
import re
import json
import math
import os
import sys
import tomllib
from pathlib import Path

from . import tomldoc

REPO = Path(__file__).resolve().parents[2]
SNAPSHOT = REPO / "phase12" / "dfma_snapshot"
STATUS_FILE = Path(__file__).with_name("dfma_status.json")

EVIDENCE_KINDS = ("measured_cad", "standard", "manufacturer_spec", "user_requirement", "process_calibration",
                  "measured_physical")
ADVISORY_KINDS = ("default_recommendation", "unverified_assumption")


class DfmaError(ValueError):
    def __init__(self, message, code="dfma_error"):
        super().__init__(message)
        self.code = code


def _axial():
    """mcdfma's own coaxial feature module, from the frozen snapshot (appended to sys.path, so it never shadows)."""
    p = str(SNAPSHOT)
    if p not in sys.path:
        sys.path.append(p)
    try:
        from mcdfma.cad import axial  # noqa: E402
    except ImportError:
        raise DfmaError("the fastener engine is not part of this package: no fastener stack can be read from a screw here", "engine_not_included") from None
    return axial


# ================================================================================================ status

def status():
    """Engine identity, audit state and experimental families (shown wherever DFMA verdicts appear)."""
    reg = {}
    try:
        reg = json.loads(STATUS_FILE.read_text())
    except (OSError, ValueError):
        reg = {}
    man = REPO / "phase12" / "evidence" / "DFMA_SOURCE_MANIFEST.sha256"
    mh = hashlib.sha256(man.read_bytes()).hexdigest()[:12] if man.exists() else "unknown"
    return {"engine": f"mcdfma 0.1.0 (frozen snapshot, manifest {mh})",
            "audit": reg.get("audit_summary") or "no independent audit found",
            "audit_dir": None, "audit_files": [],            # the audit itself is not part of this repository
            "experimental_families": reg.get("experimental_families") or {},
            "default_experimental": reg.get("default_experimental"),
            "checked_utc": reg.get("checked_utc"),
            # P12-E4: the quarantine (fails closed: a missing or unreadable policy file is QUARANTINED too)
            "integration": reg.get("integration") or "QUARANTINED",
            "quarantined": (reg.get("integration") or "QUARANTINED") != "CERTIFIED",
            "never": reg.get("never") or ["an overall engineering PASS", "a verified fix",
                                          "a hardware purchasing recommendation", "a manufacturing approval"],
            "blocked_operations": reg.get("blocked_operations") or {"select": "quarantined", "compare": "quarantined",
                                                                    "export_mc": "quarantined"},
            "capabilities": reg.get("capabilities") or {},
            "check_capability": reg.get("check_capability") or {},
            "audit_archive": reg.get("audit_archive")}


def blocked(operation):
    """The reason an mcdfma operation is blocked by the quarantine (P12-E4), or None. Fails closed."""
    st = status()
    if not st["quarantined"]:
        return None
    return st["blocked_operations"].get(operation)


UNCERTIFIED = "UNCERTIFIED"


def family_of(check_id, kind=None):
    tail = str(check_id).split("/")[-1]
    return (tail.split(":")[0] if "/" in str(check_id) else (kind or tail.split(":")[0])) or "unknown"


# ================================================================================================ results

def _num(s):
    """mcdfma writes exact numbers as strings ('~' marks a rounded float). -> float or None."""
    if s is None:
        return None
    try:
        return float(str(s).lstrip("~"))
    except ValueError:
        return None


# requirement key (without unit suffix) -> the check id it limits (mcdfma joint.py `add(...)` names)
REQUIREMENT_CHECKS = {"min_engagement": "engagement", "min_overlap": "overlap",
                      "min_bottom_clearance": "bottom_clearance", "min_protrusion_past_nut": "protrusion_past_nut",
                      "max_protrusion_past_nut": "protrusion_past_nut_max", "min_thread_past_nut": "thread_past_nut",
                      "min_head_recess": "head_recess", "max_head_protrusion": "head_recess",
                      "max_interface_gap": "interface_gap", "min_radial_clearance": "radial_clearance"}


def _requested_limits(doc, snap):
    """joint id -> requirement names the DFMA file requested, read from the file the result names when its SHA-256
    still matches (otherwise None: the request cannot be compared)."""
    inp = doc.get("input") or {}
    raw = snap.read(inp.get("path"))
    if raw is None or snap.digest(inp.get("path")) != inp.get("sha256"):
        return {}
    try:
        d = tomllib.loads(raw.decode("utf-8"))
    except Exception:  # noqa: BLE001
        return {}
    out = {}
    for jid, jt in (d.get("joints") or {}).items():
        req = (jt or {}).get("requirements") or {}
        out[jid] = sorted({re.sub(r"_(mm|in|um)$", "", k) for k in req if k != "source"})
    return out


def _unevaluated(j, names):
    """review12 (audit L5): a requested limit whose check is absent from the result was never evaluated; the joint's
    copied verdict does not include it, and the Workbench says so beside it."""
    if not names:
        return []
    ids = [str(c.get("id") or "") for c in j.get("checks") or []]
    out = []
    for n in names:
        chk = REQUIREMENT_CHECKS.get(n)
        if chk and not any(i.split("/", 1)[-1].split(":", 1)[0] == chk for i in ids):
            out.append({"requirement": n, "check": chk,
                        "note": f"{n} was requested but mcdfma evaluated no {chk} check (e.g. no blind bottom was found: "
                                "audit L5); the joint verdict does not include it"})
    return out


def load_result(path, snapshot=None):
    """mcdfma result JSON -> the view the Fasteners panel draws. Every verdict is copied; json_path names its source.
    Phase 17: the result (and the file it names) is read once, in the caller's custody.Snapshot when it has one."""
    from .custody import Snapshot, absolute
    snap = snapshot if snapshot is not None else Snapshot()
    p = Path(path)
    src = snap.file(absolute(path), True)
    if src.data is None:
        raise DfmaError(f"{p.name} cannot be read ({src.error})", "unreadable")
    doc = json.loads(src.data.decode("utf-8"))
    if not isinstance(doc, dict) or doc.get("tool") != "mcdfma" or \
            not str(doc.get("schema", "")).startswith("mcdfma.result/"):
        raise DfmaError(f"{p.name} is not an mcdfma result", "not_dfma")
    st = status()
    exp = st["experimental_families"]
    dflt = st.get("default_experimental")

    quarantined = st["quarantined"]
    capmap = st.get("check_capability") or {}
    caps = st.get("capabilities") or {}

    def check_view(c, path_):
        fam = family_of(c.get("id"), c.get("kind"))
        out = dict(c)
        # P12-E4: the engine's word is kept (with its JSON path) as engine_verdict; no field named "verdict" leaves
        # the adapter, so nothing downstream can show it as an engineering verdict
        out["engine_verdict"] = out.pop("verdict", None)
        out["engine_verdict_path"] = f"{path_}.verdict"
        out["display"] = UNCERTIFIED if quarantined else out["engine_verdict"]
        out["family"] = fam
        cap = capmap.get(fam) or capmap.get(str(c.get("kind") or ""))
        out["capability"] = cap
        out["capability_audit"] = (caps.get(cap) or {}).get("audit") if cap else None
        reason = exp.get(fam) or exp.get(c.get("kind")) or dflt
        out["experimental"] = bool(reason) or quarantined
        out["experimental_reason"] = reason
        out["json_path"] = path_
        out.setdefault("reasons", [])
        return out

    joints = []
    axes = ((doc.get("cad") or {}).get("axes") or {})
    requested = _requested_limits(doc, snap)
    for i, j in enumerate(doc.get("joints") or []):
        jp = f"$.joints[{i}]"
        corr = []
        for k, c in enumerate(j.get("corrections") or []):
            cc = dict(c)
            after = cc.pop("joint_verdict_after", None)
            corr.append({**cc, "re_evaluated": after is not None, "engine_verdict_after": after,
                         "json_path": f"{jp}.corrections[{k}]",
                         "note": ("an uncertified engine suggestion (audit HOLD: corrective dimensions): re-evaluated "
                                  "by mcdfma with the changed value only; no CAD revision exists and it is never a "
                                  "verified fix")})
        joints.append({"id": j.get("id"), "fastener": j.get("fastener"), "engine_verdict": j.get("verdict"),
                       "engine_verdict_path": f"{jp}.verdict", "display": UNCERTIFIED if quarantined else j.get("verdict"),
                       "checks": [check_view(c, f"{jp}.checks[{k}]") for k, c in enumerate(j.get("checks") or [])],
                       "limiting": j.get("limiting"), "section": j.get("section"), "corrections": corr,
                       "advisories": j.get("advisories") or [], "axis": axes.get(j.get("id")),
                       "variables": j.get("variables") or [], "unknown_dimensions": j.get("unknown_dimensions") or [],
                       "reasons": j.get("reasons") or [], "thread_pairing": j.get("thread_pairing"),
                       "envelope_intrusion_check": j.get("envelope_intrusion_check"), "json_path": jp,
                       "unevaluated_requirements": _unevaluated(j, requested.get(j.get("id")))})
    view = {"path": str(p), "sha256": src.sha256, "tool": doc.get("tool"),
            "version": doc.get("version"), "schema": doc.get("schema"), "command": doc.get("command"),
            "project_name": (doc.get("project") or {}).get("name") if isinstance(doc.get("project"), dict)
            else doc.get("name"),
            "input": doc.get("input"), "engine_verdict": doc.get("verdict"), "engine_verdict_path": "$.verdict",
            "display": UNCERTIFIED if quarantined else doc.get("verdict"), "joints": _engine_words(joints),
            "cad_checks": _engine_words([check_view(c, f"$.cad_checks[{k}]") for k, c in enumerate(doc.get("cad_checks") or [])]),
            "captive_nuts": _engine_words(doc.get("captive_nuts") or []), "hardware": doc.get("hardware") or {},
            "advisories": doc.get("advisories") or [], "reasons": doc.get("reasons") or [],
            "summary": _engine_words(doc.get("summary") or []), "status": st,
            "quarantined": quarantined, "certified": False,
            "never": st["never"] if quarantined else [],
            "experimental": bool(dflt or exp) or quarantined,
            "experimental_note": (st.get("audit") if (dflt or exp or quarantined) else None)}
    if doc.get("command") == "select":
        sel = {k: doc.get(k) for k in ("name", "single_spec_possible", "checks", "candidates",
                                       "evaluations", "reverification", "consolidation_analysis",
                                       "inventory_owned", "waivers")}
        view["selection"] = {**_engine_words(sel), "quarantined": bool(blocked("select")),
                             "note": (blocked("select") or "") + " Not a purchasing recommendation."}
    return view


def _engine_words(x):
    """Rename every "verdict" key to "engine_verdict" (recursively): the engine's words are kept as data, never as a
    field a consumer could render as an engineering verdict (P12-E4)."""
    if isinstance(x, dict):
        return {("engine_verdict" if k == "verdict" else k): _engine_words(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_engine_words(v) for v in x]
    return x


# ================================================================================================ geometry proposals

def profile(model_id, screw_key, *, r_probe=None, margin_mm=3.0):
    """The exact coaxial stack along a modelled screw: mcdfma's screw_axis on the screw, then mcdfma's features on
    every other solid near the axis. Returns {axis, screw, rows} with s measured from the axis origin (head -> tip)."""
    from . import geometry
    import numpy as np
    ax_mod = _axial()
    m = geometry.get_model(model_id)
    with geometry.LOCK:
        lf = m.leaf(screw_key)
        p0, u, info = ax_mod.screw_axis(lf.shape)
        p0 = np.asarray(p0, float)
        u = np.asarray(u, float)
        own, _ = ax_mod.features(lf.shape, p0, u, (-50.0, 200.0), 50.0, "screw")
        smin = min([f.get("s", f.get("s0", 0.0)) for f in own] + [0.0])
        smax = max([f.get("s", f.get("s1", 0.0)) for f in own] + [0.0])
        shank_r = float(info.get("shank_radius_mm") or 0.0)
        head_r = float(info.get("head_radius_mm") or 0.0)
        rp = float(r_probe or max(head_r, shank_r) + 2.0)
        span = (smin - margin_mm, smax + margin_mm)
        rows = []
        ea, eb = p0 + span[0] * u, p0 + span[1] * u
        lo = np.minimum(ea, eb) - rp
        hi = np.maximum(ea, eb) + rp
        for key, leaf in m.leaves.items():
            if key == screw_key:
                continue
            bl = geometry._box_limits(m.box(key))
            if bl is not None:
                x0, y0, z0, x1, y1, z1 = bl
                if x0 > hi[0] or x1 < lo[0] or y0 > hi[1] or y1 < lo[1] or z0 > hi[2] or z1 < lo[2]:
                    continue
            feats, other = ax_mod.features(leaf.shape, p0, u, span, rp, leaf.path)
            for f in feats:
                rows.append({**_clean_feat(f), "solid": key, "selector": leaf.path})
            for o in other:
                rows.append({"type": "non_axisymmetric", "solid": key, "selector": leaf.path,
                             "surface": o.get("type"), "s": o.get("s_at_closest"),
                             "distance_to_axis_mm": o.get("distance_to_axis_mm"), "face": o.get("face")})
    bearing = [f for f in own if f["type"] == "plane" and f.get("facing") == "tip" and not f.get("covers_axis")]
    s_bearing = min((f["s"] for f in bearing), default=None)
    rows.sort(key=lambda r: (r.get("s", r.get("s0", 0.0)), r["selector"]))
    return {"axis": {"point_mm": [round(float(x), 6) for x in p0], "direction": [round(float(x), 12) for x in u]},
            "screw": {"solid": screw_key, "selector": m.leaf(screw_key).path, "shank_radius_mm": shank_r,
                      "head_radius_mm": head_r, "length_on_axis_mm": info.get("length_on_axis_mm"),
                      "s_head_top": round(smin, 6), "s_bearing": None if s_bearing is None else round(s_bearing, 6),
                      "s_tip": round(smax, 6), "method": "mcdfma.cad.axial.screw_axis (frozen snapshot)"},
            "span_mm": [round(span[0], 6), round(span[1], 6)], "probe_radius_mm": rp, "rows": rows}


def _clean_feat(f):
    out = {}
    for k, v in f.items():
        if isinstance(v, float):
            out[k] = round(v, 6)
        elif isinstance(v, (int, str, bool)) or v is None:
            out[k] = v
        elif isinstance(v, list):
            out[k] = [round(x, 6) if isinstance(x, float) else x for x in v]
    if "s" in out:
        pass
    return out


def propose_joint(prof):
    """Arrange a profile into a proposed joint (head seat, clamped layers, female). Every role is a proposal with its
    reason; ambiguities are listed. Nothing here is engineering intent until the user confirms it."""
    sc = prof["screw"]
    r_sh = sc["shank_radius_mm"]
    sb = sc["s_bearing"]
    rows = [r for r in prof["rows"] if r["type"] != "non_axisymmetric"]
    notes, amb = [], []
    by_part = {}
    for r in rows:
        by_part.setdefault(r["selector"], []).append(r)
    seat = None
    if sb is not None:
        cands = [r for r in rows if r["type"] == "plane" and r.get("facing") == "head" and abs(r["s"] - sb) <= 0.05]
        if len(cands) == 1:
            seat = cands[0]
            notes.append(f"head seat: {seat['selector']} plane at s {seat['s']:.3f} under the head bearing face "
                         f"(s {sb:.3f})")
        elif len(cands) > 1:
            amb.append("several planes lie under the head bearing face: " +
                       ", ".join(f"{c['selector']} s {c['s']:.3f}" for c in cands))
        else:
            amb.append(f"no plane of another part touches the head bearing face (s {sb:.3f}): the head may be "
                       "proud or seated on a countersink; choose the seat by hand")
    layers, female = [], None
    for part, fs in by_part.items():
        holes = [f for f in fs if f["type"] == "cylinder" and f.get("internal") and f.get("s1", 0) > (sb or 0)]
        if not holes:
            continue
        big = [h for h in holes if h["r"] > r_sh + 1e-6]
        small = [h for h in holes if h["r"] <= r_sh + 1e-6]
        tops = [f for f in fs if f["type"] == "plane" and f.get("facing") == "head"]
        bots = [f for f in fs if f["type"] == "plane" and f.get("facing") == "tip"]
        if small:
            pil = min(small, key=lambda h: h["s0"])
            entry = min(tops, key=lambda t: abs(t["s"] - pil["s0"])) if tops else None
            bottom = [t for t in tops if t.get("covers_axis") and t["s"] >= pil["s1"] - 1e-6]
            bottom = min(bottom, key=lambda t: t["s"]) if bottom else None
            cand = {"part": part, "solid": fs[0]["solid"], "pilot": pil, "entry": entry, "bottom": bottom,
                    "kind": "pilot_thread_forming" if pil["r"] < r_sh - 1e-6 else "tapped_blind"}
            if female is not None:
                amb.append(f"two parts hold a bore smaller than the shank: {female['part']} and {part}")
            female = cand
            notes.append(f"female: {part} bore D {2 * pil['r']:.3f} (< shank D {2 * r_sh:.3f}), "
                         f"s {pil['s0']:.3f}..{pil['s1']:.3f}" + (f", bottom at s {bottom['s']:.3f}" if bottom
                                                                    else ", no bottom face (through)"))
        elif big:
            h = min(big, key=lambda h: h["s0"])
            top = min(tops, key=lambda t: abs(t["s"] - h["s0"])) if tops else None
            bot = min(bots, key=lambda t: abs(t["s"] - h["s1"])) if bots else None
            layers.append({"part": part, "solid": fs[0]["solid"], "hole": h, "entry": top, "exit": bot})
    layers.sort(key=lambda L: L["hole"]["s0"])
    for L in layers:
        notes.append(f"clamped layer: {L['part']} hole D {2 * L['hole']['r']:.3f} s {L['hole']['s0']:.3f}.."
                     f"{L['hole']['s1']:.3f}")
    if female is None:
        amb.append("no bore smaller than the shank lies on the axis: choose the female part (nut, insert, tapped "
                   "hole) by hand")
    return {"seat": seat, "layers": layers, "female": female, "notes": notes, "ambiguities": amb,
            "label": "inferred geometry, not engineering intent: confirm every role"}


# ================================================================================================ sidecar documents

def sidecar_path(project_path):
    p = Path(project_path)
    return str(p.with_name(p.stem + ".dfma.toml"))


def open_sidecar(path):
    path = os.path.abspath(path)
    out = {"path": path, "sha256": None, "text": "", "name": None, "screws": {}, "nuts": {}, "washers": {},
           "joints": {}, "cad_joints": {}, "access": {}, "inventory": [], "selection": None, "fdm": None,
           "parse_error": None, "exists": os.path.exists(path)}
    if not out["exists"]:
        return out
    blob = Path(path).read_bytes()
    out["sha256"] = hashlib.sha256(blob).hexdigest()
    out["text"] = blob.decode("utf-8")
    try:
        d = tomllib.loads(out["text"])
    except tomllib.TOMLDecodeError as e:
        out["parse_error"] = str(e)
        return out
    hw = d.get("hardware") or {}
    out.update(name=(d.get("project") or {}).get("name"), screws=hw.get("screws") or {}, nuts=hw.get("nuts") or {},
               washers=hw.get("washers") or {}, joints=d.get("joints") or {},
               cad_joints=((d.get("cad") or {}).get("joints") or {}), access=((d.get("cad") or {}).get("access") or {}),
               fdm=d.get("fdm"))
    sel_path = Path(path).with_name(Path(path).stem.replace(".dfma", "") + ".selection.toml")
    if sel_path.exists():
        try:
            sd = tomllib.loads(sel_path.read_text())
            out["selection"] = sd.get("selection")
            out["inventory"] = list(((sd.get("selection") or {}).get("inventory") or {}).get("owned") or [])
            out["selection_path"] = str(sel_path)
        except (OSError, tomllib.TOMLDecodeError) as e:
            out["selection"] = {"parse_error": str(e)}
    return out


def _dim(v, what):
    """A dimension from a form: {nominal_mm, plus_mm, minus_mm | range_mm, source} or "unknown"."""
    if v == "unknown" or v is None:
        return "unknown"
    if not isinstance(v, dict) or "nominal_mm" not in v:
        raise DfmaError(f"{what}: give nominal_mm (and a tolerance) or 'unknown'", "bad_value")
    out = {"nominal_mm": float(v["nominal_mm"])}
    if v.get("range_mm"):
        lo, hi = (float(x) for x in v["range_mm"])
        if lo > hi:
            raise DfmaError(f"{what}: range lo > hi", "bad_value")
        out["range_mm"] = [lo, hi]
    else:
        for k in ("plus_mm", "minus_mm"):
            if v.get(k) not in (None, ""):
                x = float(v[k])
                if x < 0:
                    raise DfmaError(f"{what}: {k} must be >= 0", "bad_value")
                out[k] = x
    if v.get("source"):
        out["source"] = _source(v["source"], what)
    return out


def _source(s, what):
    if not isinstance(s, dict) or s.get("kind") not in EVIDENCE_KINDS + ADVISORY_KINDS:
        raise DfmaError(f"{what}: source kind must be one of {', '.join(EVIDENCE_KINDS + ADVISORY_KINDS)}",
                        "bad_source")
    if not str(s.get("ref") or "").strip():
        raise DfmaError(f"{what}: the source needs a reference (a drawing, a datasheet, a declared value)",
                        "bad_source")
    return {"kind": s["kind"], "ref": str(s["ref"]).strip()}


def _near(axis, s):
    p, u = axis["point_mm"], axis["direction"]
    return [round(p[i] + s * u[i], 6) for i in range(3)]


def build_joint(spec, prof):
    """A confirmed joint spec -> ([joints.J] table, [cad.joints.J] table). Feature references are near points on the
    screw axis at the confirmed s positions; mcdfma re-measures them on every run (its own resolution rule)."""
    jid = spec.get("id")
    if not isinstance(jid, str) or not jid.replace("_", "").isalnum():
        raise DfmaError("joint id: letters, digits and _", "bad_id")
    ax = prof["axis"]
    feats = {}
    J = {"fastener": spec["fastener"]}
    seat = spec.get("seat")
    if not seat:
        raise DfmaError("confirm the head seat", "missing_value")
    sel = lambda r: r.get("selector") or r.get("part")  # noqa: E731 - proposal rows carry "part", rows "selector"
    feats["seat"] = {"part": sel(seat), "type": "plane", "facing": "head", "near_mm": _near(ax, seat["s"])}
    J["head_seat"] = {"kind": "flat", "plane": "cad:seat.s", "surface": "cad:seat.s"}
    layers = []
    for i, L in enumerate(spec.get("layers") or []):
        n = f"l{i + 1}"
        if not (L.get("entry") and L.get("exit") and L.get("hole")):
            raise DfmaError(f"layer {i + 1}: entry face, exit face and hole are needed", "missing_value")
        feats[f"{n}_top"] = {"part": sel(L), "type": "plane", "facing": "head", "near_mm": _near(ax, L["entry"]["s"])}
        feats[f"{n}_bottom"] = {"part": sel(L), "type": "plane", "facing": "tip", "near_mm": _near(ax, L["exit"]["s"])}
        hm = 0.5 * (L["hole"]["s0"] + L["hole"]["s1"])
        feats[f"{n}_hole"] = {"part": sel(L), "type": "cylinder", "internal": True, "near_mm": _near(ax, hm)}
        layers.append({"part": sel(L), "entry": f"cad:{n}_top.s", "exit": f"cad:{n}_bottom.s",
                       "hole_diameter": f"cad:{n}_hole.diameter", "offset": f"cad:{n}_hole.offset"})
    if layers:
        J["layers"] = layers
    fe = spec.get("female")
    if not fe:
        raise DfmaError("confirm the female part (pilot, tapped hole, nut)", "missing_value")
    pm = 0.5 * (fe["pilot"]["s0"] + fe["pilot"]["s1"])
    feats["pilot"] = {"part": sel(fe), "type": "cylinder", "internal": True, "near_mm": _near(ax, pm)}
    feats["female_entry"] = {"part": sel(fe), "type": "plane", "facing": "head", "near_mm": _near(ax, fe["entry"]["s"])}
    female = {"kind": fe.get("kind", "pilot_thread_forming"), "part": sel(fe), "entry": "cad:female_entry.s",
              "diameter": "cad:pilot.diameter"}
    if fe.get("bottom"):
        feats["pilot_bottom"] = {"part": sel(fe), "type": "plane", "facing": "head",
                                 "near_mm": _near(ax, fe["bottom"]["s"])}
        female["bottom"] = "cad:pilot_bottom.s"
    if female["kind"] == "pilot_thread_forming":
        female["lead_in"] = "0 mm"
    J["female"] = female
    req = {}
    for k in ("min_overlap_mm", "min_engagement_mm", "min_bottom_clearance_mm", "min_head_recess_mm",
              "max_head_protrusion_mm", "min_radial_clearance_mm", "min_head_bearing_mm", "max_interface_gap_mm"):
        if spec.get("requirements", {}).get(k) not in (None, ""):
            req[k] = float(spec["requirements"][k])
    if not req:
        raise DfmaError("state at least one requirement (e.g. min_bottom_clearance_mm)", "missing_value")
    # P12-E2 boundary guard (audit finding L5/L9): a requested limit whose operand does not exist would vanish inside
    # mcdfma; refuse it here instead of writing a joint that can PASS without the check
    if "min_bottom_clearance_mm" in req and "bottom" not in female:
        raise DfmaError("min_bottom_clearance_mm needs a blind bottom: the female part has no bottom face on the axis "
                        "(a through hole); remove the requirement or confirm the bottom", "requirement_without_operand")
    req["source"] = _source(spec.get("requirements", {}).get("source"), "requirements")
    J["requirements"] = req
    sp = prof["span_mm"]
    cadj = {"axis": {"screw": prof["screw"]["selector"]}, "probe_radius_mm": round(prof["probe_radius_mm"], 3),
            "envelope_radius_mm": round(max(prof["screw"]["head_radius_mm"], prof["screw"]["shank_radius_mm"]), 3),
            "s_span_mm": [round(sp[0], 3), round(sp[1], 3)], "features": feats}
    return J, cadj


def screw_table(spec):
    """A screw specification form -> [hardware.screws.ID] (every dimension with its unit and provenance)."""
    sid = spec.get("id")
    if not isinstance(sid, str) or not sid.strip():
        raise DfmaError("screw id is required", "bad_id")
    out = {}
    for k in ("standard", "size", "thread_type", "head", "length_convention", "drive"):
        if spec.get(k) not in (None, ""):
            out[k] = spec[k]
    for k in ("size", "thread_type", "head", "length_convention"):
        if k not in out:
            raise DfmaError(f"screw {sid}: {k} is required", "missing_value")
    for k in ("length", "major_diameter", "head_diameter", "head_height", "bearing_diameter", "point_incomplete",
              "underhead_unthreaded", "dk_theoretical", "underhead_fillet_diameter"):
        if k in spec:
            out[k] = _dim(spec[k], f"screw {sid}: {k}")
    if "head_angle" in spec:
        # review12 D9: countersunk heads; mcdfma reads the angle in degrees (nominal_deg / plus_deg / minus_deg)
        a = _dim(spec["head_angle"], f"screw {sid}: head_angle")
        out["head_angle"] = a if a == "unknown" else {k.replace("_mm", "_deg"): v for k, v in a.items()}
    if out.get("head") == "countersunk":
        for k in ("dk_theoretical", "head_angle"):
            if k not in out:
                raise DfmaError(f"screw {sid}: a countersunk head needs {k} (or 'unknown', which leaves the "
                                "countersink checks INCONCLUSIVE)", "missing_value")
    for k in ("length", "major_diameter"):
        if k not in out:
            raise DfmaError(f"screw {sid}: {k} is required", "missing_value")
    out["source"] = _source(spec.get("source"), f"screw {sid}")
    return sid, out


def apply(path, action, *, project_path=None, model_id=None, base_sha256=None, commit=False):
    """Edit the sidecar. action.op: put_screw {spec} | delete_screw {id} | put_joint {spec, profile} |
    delete_joint {id} | set_inventory {owned: [...]}."""
    from .authoring import _write_atomic, save_history, validate_text  # noqa: F401 (history and atomic write)
    path = os.path.abspath(path)
    text = Path(path).read_text() if os.path.exists(path) else ""
    sha = hashlib.sha256(text.encode()).hexdigest() if text else None
    if base_sha256 and sha and base_sha256 != sha:
        raise DfmaError("the DFMA file changed on disk since it was opened; reload it", "conflict")
    doc = tomllib.loads(text) if text else {}
    doc = copy.deepcopy(doc)
    if not doc.get("project"):
        doc["project"] = {"name": Path(path).stem.replace(".dfma", "") + " fasteners"}
    if project_path and not (doc.get("cad") or {}).get("inputs"):
        pd = tomllib.loads(Path(project_path).read_text())
        base = os.path.dirname(project_path)
        ins = []
        for p in (pd.get("inputs") or {}).values():
            q = os.path.expanduser(p)
            q = q if os.path.isabs(q) else os.path.normpath(os.path.join(base, q))
            ins.append(os.path.relpath(q, os.path.dirname(path)))
        doc.setdefault("cad", {})["inputs"] = ins
    op = action.get("op")
    if op == "put_screw":
        sid, tab = screw_table(action.get("spec") or {})
        doc.setdefault("hardware", {}).setdefault("screws", {})[sid] = tab
    elif op == "delete_screw":
        users = [j for j, jv in (doc.get("joints") or {}).items() if jv.get("fastener") == action.get("id")]
        if users:
            raise DfmaError(f"screw {action.get('id')} is used by joints {', '.join(users)}", "in_use")
        (doc.get("hardware") or {}).get("screws", {}).pop(action.get("id"), None)
    elif op == "put_joint":
        spec = action.get("spec") or {}
        if spec.get("fastener") not in ((doc.get("hardware") or {}).get("screws") or {}):
            raise DfmaError(f"fastener {spec.get('fastener')!r} is not a screw in this file: add its specification "
                            "first", "missing_value")
        J, cadj = build_joint(spec, action.get("profile") or {})
        old = (doc.get("joints") or {}).get(spec["id"]) or {}
        for k in ("corrections", "keepouts"):
            if k in old:
                J[k] = old[k]
        doc.setdefault("joints", {})[spec["id"]] = J
        doc.setdefault("cad", {}).setdefault("joints", {})[spec["id"]] = cadj
    elif op == "delete_joint":
        jid = action.get("id")
        (doc.get("joints") or {}).pop(jid, None)
        ((doc.get("cad") or {}).get("joints") or {}).pop(jid, None)
        for aid, av in list(((doc.get("cad") or {}).get("access") or {}).items()):
            if av.get("joint") == jid:
                del doc["cad"]["access"][aid]
    else:
        raise DfmaError(f"unknown action {op!r}", "bad_action")
    out_text, mode = tomldoc.render(text, doc)
    res = {"text": out_text, "mode": mode, "saved": False, "sha256": None, "history": None,
           "validation": _validate(path, out_text)}
    if commit:
        if res["validation"]["status"] != "ok":
            raise DfmaError(f"not saved: mcdfma refuses the file: {res['validation']['message']}", "setup_error")
        if os.path.exists(path):
            res["history"] = save_history(path)
        _write_atomic(path, out_text)
        res.update(saved=True, sha256=hashlib.sha256(out_text.encode()).hexdigest(), document=open_sidecar(path))
    return res


def _validate(path, text):
    """mcdfma's own project parser (declared values only; no CAD), so a save never writes a file mcdfma refuses."""
    p = str(SNAPSHOT)
    if p not in sys.path:
        sys.path.append(p)
    try:
        from mcdfma.errors import SetupError
        from mcdfma.project import load_project
    except ImportError as e:
        return {"status": "unavailable", "message": f"mcdfma not importable: {e}"}
    try:
        load_project(tomllib.loads(text), os.path.dirname(path), cad=False)
    except SetupError as e:
        return {"status": "setup_error", "message": str(e)}
    except Exception as e:  # noqa: BLE001 - reported as a refusal, never as success
        return {"status": "setup_error", "message": f"{type(e).__name__}: {e}"}
    return {"status": "ok", "message": "mcdfma accepts the file (declared values; CAD is measured when it runs)"}


def revision_copy(sidecar, overrides, out_dir):
    """A copy of the sidecar whose [cad] inputs name revised STEP files (mcdfma has no --input option). The copy is
    kept with the run's results as evidence; the original is not touched. Documented conversion (SPEC 2)."""
    d = tomllib.loads(Path(sidecar).read_text())
    base = os.path.dirname(sidecar)
    ins = list((d.get("cad") or {}).get("inputs") or [])
    if not ins:
        # review12 D10: a DFMA file with no CAD binding reads no STEP: a revision changes nothing for it, and an empty
        # [cad] table would be a usage error (exit 2). Run the file itself.
        return str(sidecar)
    new = []
    for i, p in enumerate(ins):
        q = os.path.expanduser(p)
        q = q if os.path.isabs(q) else os.path.normpath(os.path.join(base, q))
        new.append(overrides.get(i, q))
    d.setdefault("cad", {})["inputs"] = new
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, Path(sidecar).name.replace(".dfma.toml", ".revision.dfma.toml"))
    Path(out).write_text("# Revision copy written by the Workbench: [cad] inputs replaced; everything else as in\n"
                         f"# {sidecar}\n" + tomldoc.dumps(d))
    return out


def write_selection(sidecar, sel, *, commit=False):
    """NAME.selection.toml next to the sidecar: candidate templates and lengths, the user's owned inventory and the
    objective order (mcdfma's [selection] format). mcdfma select does the comparison; nothing is ranked here.
    Blocked while the quarantine blocks selection (P12-E4); the code stays for a corrected engine."""
    why = blocked("select")
    if why:
        raise DfmaError(f"hardware comparison is quarantined: {why}", "quarantined")
    from .authoring import _write_atomic, save_history
    side = Path(sidecar)
    path = side.with_name(side.stem.replace(".dfma", "") + ".selection.toml")
    text = path.read_text() if path.exists() else ""
    doc = tomllib.loads(text) if text else {}
    s = copy.deepcopy(doc.get("selection") or {})
    s["name"] = sel.get("name") or s.get("name") or "hardware comparison"
    s["project"] = os.path.relpath(str(side), str(path.parent))
    if "candidates" in sel:
        cands = []
        for c in sel["candidates"]:
            if not c.get("template") or not c.get("lengths_mm"):
                raise DfmaError("each candidate family needs a template screw and lengths", "missing_value")
            cands.append({"template": c["template"], "lengths_mm": [float(x) for x in c["lengths_mm"]],
                          "length_range": c.get("length_range", "template"),
                          "id_format": c.get("id_format") or (c["template"].split("x")[0] + "x{L}")})
        s["candidates"] = cands
    if "owned" in sel:
        s["inventory"] = {"owned": [str(x) for x in sel["owned"] if str(x).strip()]}
    if "objective" in sel:
        s["objective"] = sel["objective"]
    s.setdefault("objective", {"order": ["distinct_specs", "purchases", "distinct_drivers", "length_preference"],
                               "length_preference": "shorter"})
    if sel.get("waive"):
        if not sel.get("waiver_basis"):
            raise DfmaError("a waiver needs its basis (FAIL is never waived)", "missing_value")
        s["waive"], s["waiver_basis"] = list(sel["waive"]), sel["waiver_basis"]
    doc["selection"] = s
    out_text, mode = tomldoc.render(text, doc)
    res = {"path": str(path), "text": out_text, "saved": False}
    if commit:
        if path.exists():
            res["history"] = save_history(str(path))
        _write_atomic(str(path), out_text)
        res["saved"] = True
    return res
