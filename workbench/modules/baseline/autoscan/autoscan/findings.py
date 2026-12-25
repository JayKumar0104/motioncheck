"""Findings (SPEC section 5): one record per physical condition, with stable ids, evidence class, confidence,
priority, reproducible witness, thresholds with their profile, assumptions and an action. Grouping folds repeated
conditions (instances of the same definitions with similar measured values) into one group; filtering and the text
summary work on groups so the user is not flooded.
"""
from __future__ import annotations

import collections
import hashlib
import json

CHECKS = {
    "C00": "identity",
    "C01": "invalid geometry",
    "C02": "units and coordinates",
    "C03": "duplicate or coincident components",
    "C04": "volumetric interference",
    "C05": "insufficient clearance",
    "C06": "near-coincident surfaces",
    "C07": "enclosed or inaccessible openings",
    "C08": "mounting-hole misalignment",
    "C09": "fastener and tool access",
    "C10": "obstructed insertion or removal directions",
    "C11": "potentially trapped components",
    "C12": "disconnected or unsupported components",
    "C13": "inconsistent repeated features",
}
EVIDENCE = ("exact_measurement", "exact_witness", "exact_certificate", "inferred_intent", "screening_threshold",
            "unresolved")
KINDS = ("defect", "review", "info", "coverage")
PRIORITY_TEXT = {1: "P1 likely defect (measured)", 2: "P2 review (measured)",
                 3: "P3 review (inference or screening band)", 4: "P4 information (classified intended condition)"}


def _r(x, nd=10):
    """Rounded to nd significant digits (never to fixed decimals: a 5.12e-7 mm^3 sliver stays 5.12e-7)."""
    if isinstance(x, float):
        if x == 0.0 or x != x:
            return x
        return float(f"{x:.{nd}g}")
    if isinstance(x, (list, tuple)):
        return [_r(v, nd) for v in x]
    if isinstance(x, dict):
        return {k: _r(v, nd) for k, v in x.items()}
    return x


def measured(name, value, unit, **extra):
    d = {"name": name, "value": _r(value) if isinstance(value, (int, float)) else value, "unit": unit}
    d.update(extra)
    return d


class Findings:
    def __init__(self, inv, profile):
        self.inv, self.profile = inv, profile
        self.items = []
        self._ids = {}

    def add(self, check, classification, kind, title, explanation, components, *, evidence, confidence, priority,
            action, faces=None, location=None, witness=None, measured_values=None, thresholds=None,
            assumptions=None, needs_user_input=False, user_input=None, key=(), also=(), score=0.0,
            related=None, extra=None):
        assert kind in KINDS and evidence in EVIDENCE and confidence in ("high", "medium", "low"), \
            (kind, evidence, confidence)
        comp_keys = sorted(c["key"] for c in components)
        blob = json.dumps([check, classification, comp_keys, list(key)], sort_keys=True, default=str)
        fid = f"F-{check}-{hashlib.sha256(blob.encode()).hexdigest()[:10]}"
        if fid in self._ids:            # the same condition reported twice: keep the first (dedup by identity)
            return self._ids[fid]
        f = {"id": fid, "check": check, "check_name": CHECKS[check], "also_checks": list(also),
             "classification": classification, "kind": kind, "title": title, "explanation": explanation,
             "components": components, "faces": faces or [], "location_mm": _r(location) if location else None,
             "witness": _r(witness) if witness else None, "measured": measured_values or [],
             "thresholds": thresholds or [], "assumptions": assumptions or [], "evidence": evidence,
             "confidence": confidence, "priority": int(priority), "score": float(score), "action": action,
             "needs_user_input": bool(needs_user_input), "user_input": user_input,
             "group": None, "related": list(related or []), "proposals": [], "acknowledged": None}
        if extra:
            f.update(extra)
        self.items.append(f)
        self._ids[fid] = f
        return f

    def get(self, fid):
        return self._ids.get(fid)

    def link(self, a, b):
        if a and b and a["id"] != b["id"]:
            if b["id"] not in a["related"]:
                a["related"].append(b["id"])
            if a["id"] not in b["related"]:
                b["related"].append(a["id"])


def _bucket(v):
    if not isinstance(v, (int, float)):
        return str(v)
    if abs(v) < 0.01:
        return f"{round(v / 0.01) * 0.01:.2f}"
    return f"{v:.2g}"


SYSTEMATIC = {"C05", "C06", "C12"}


def group(findings, inv):
    """Group repeated conditions.
    - Default: same check and class, components that are instances of the same definitions in the same roles, primary
      measured value in the same 2-significant-digit bucket (about 5 %; 0.01 mm near zero).
    - Systematic offsets (C05, C06, C12): same check and class, same anchor (the largest solid involved, e.g. the board
      every component floats above) and the same value to 0.001 mm, whatever the other parts' definitions: one ECAD
      export convention then reads as one group, not dozens."""
    by = collections.OrderedDict()
    defs = {s.key: (s.definition or s.key) for s in inv.solids}
    vols = {s.key: abs(s.volume or 0.0) for s in inv.solids}
    for f in findings:
        prim = f["measured"][0]["value"] if f["measured"] else None
        if f["check"] in SYSTEMATIC and f["components"]:
            anchor = max(f["components"], key=lambda c: vols.get(c["key"], 0.0))["key"]
            val = f"{round(prim, 3):.3f}" if isinstance(prim, (int, float)) else str(prim)
            k = (f["check"], f["classification"], f["kind"], ("anchor", anchor), val)
        else:
            sig = tuple(sorted((c.get("role") or "", defs.get(c["key"], c["key"])) for c in f["components"]))
            k = (f["check"], f["classification"], f["kind"], sig, _bucket(prim))
        by.setdefault(k, []).append(f)
    groups = []
    labels = {s.key: s.label for s in inv.solids}
    for (check, cls, kind, sig, val), members in by.items():
        members.sort(key=lambda f: f["id"])
        gid = "G-" + hashlib.sha256("|".join(m["id"] for m in members).encode()).hexdigest()[:10]
        rep = members[0]
        for m in members:
            m["group"] = gid
        title = rep["title"] if len(members) == 1 else f"{rep['title']} (and {len(members) - 1} more like it)"
        if isinstance(sig, tuple) and sig and sig[0] == "anchor" and len(members) > 1:
            ndef = len({defs.get(c["key"]) for m in members for c in m["components"] if c["key"] != sig[1]})
            what = {"C12": "parts touch nothing; each is", "C05": "parts are", "C06": "face pairs are"}.get(check, "are")
            title = (f"{len(members)} {what} {val} mm from {labels.get(sig[1], sig[1])}"
                     + (f" ({ndef} different parts: a systematic offset, e.g. an export convention)" if ndef > 1 else ""))
        groups.append({"id": gid, "check": check, "check_name": CHECKS[check], "classification": cls, "kind": kind,
                       "count": len(members), "priority": min(m["priority"] for m in members),
                       "score": max(m["score"] for m in members), "title": title, "representative": rep["id"],
                       "members": [m["id"] for m in members],
                       "components": sorted({c["key"] for m in members for c in m["components"]})})
    groups.sort(key=lambda g: (g["priority"], g["check"], -g["score"], g["id"]))
    return groups


def sort_findings(items):
    items.sort(key=lambda f: (f["priority"], f["check"], -f["score"], f["id"]))


def select(result, *, checks=None, kinds=None, max_priority=None, component=None, confidence=None, ids=None):
    """Filter findings of a result (any of the arguments may be None)."""
    out = []
    for f in result["findings"]:
        if checks and f["check"] not in checks and not set(f.get("also_checks", [])) & set(checks):
            continue
        if kinds and f["kind"] not in kinds:
            continue
        if max_priority and f["priority"] > max_priority:
            continue
        if component and not any(component in (c["key"], c["selector"], c["label"], c.get("component"))
                                 or component in c["key"] for c in f["components"]):
            continue
        if confidence and f["confidence"] not in confidence:
            continue
        if ids and f["id"] not in ids:
            continue
        out.append(f)
    return out


def summary(findings, groups):
    by_p = collections.Counter(f["priority"] for f in findings)
    by_c = collections.Counter(f["check"] for f in findings)
    by_k = collections.Counter(f["kind"] for f in findings)
    return {"findings": len(findings), "groups": len(groups),
            "by_priority": {f"P{k}": by_p.get(k, 0) for k in (1, 2, 3, 4)},
            "by_kind": {k: by_k.get(k, 0) for k in KINDS},
            "by_check": {k: by_c.get(k, 0) for k in sorted(CHECKS) if by_c.get(k)},
            "needs_user_input": sum(1 for f in findings if f["needs_user_input"])}
