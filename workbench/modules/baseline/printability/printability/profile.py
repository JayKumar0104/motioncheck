import json
import math
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
DEFAULT = json.loads((BASE / "profiles/a1.json").read_text())
PETG = json.loads((BASE / 'profiles/a1-petg.json').read_text())
WEIGHTS = dict(exposure=4, contact=2, height=1, bridge=2, holes=2, cosmetic=4)


def validated(raw=None):
    base = PETG if (raw or {}).get('preset') == PETG['preset'] else DEFAULT
    p = {**base, **(raw or {})}
    if p['preset']!=base['preset']:
        raise ValueError('Unknown source preset')
    if set(p) != set(DEFAULT):
        raise ValueError("Unknown process field")
    for key in p:
        if key in ("material", "name"):
            if not isinstance(p[key], str) or not 0 < len(p[key].strip()) <= 60:
                raise ValueError("Specify " + key)
        elif key in ("sources","preset") or (key == "spread" and p[key] is None):
            continue
        elif type(p[key]) not in (int, float) or not math.isfinite(p[key]) or not (
                (0 if key == "spread" else 0.00001) <= p[key] <= (90 if key == "angle" else 10000)):
            raise ValueError("Invalid value for " + key)
    p["sources"] = dict(base["sources"], edits=[k for k in p if k != "sources" and p[k] != base[k]])
    return p


def rank(rows, weights=None):
    w = {**WEIGHTS, **(weights or {})}
    if set(w) != set(WEIGHTS) or any(type(v) not in (int, float) or not 0 <= v <= 10 for v in w.values()) or not sum(w.values()):
        raise ValueError("Use priorities in 0–10 with at least one active")
    for row in rows:
        row["cost"] = 0
        row["penalties"] = {}
    for key in w:
        vals = [r[key] for r in rows]
        lo, hi = min(vals), max(vals)
        for r in rows:
            v = (hi-r[key] if key == "contact" else r[key]-lo) / (hi-lo) if hi-lo > 1e-6 else 0
            r["penalties"][key] = v * w[key] / sum(w.values())
            r["cost"] += r["penalties"][key]
    return sorted(rows, key=lambda r: (not r["fits"], r["cost"]))
