"""Do two parts overlap? A distance of 0 does not say it (audit of rc3, findings 4 and 5).

The checker calls every distance up to its contact tolerance (0.0001 mm) contact, and at rest it writes 0 for it. Two cubes 0.0000004 mm apart read 0 like two that share 8 mm3. What tells them apart
is a common volume above the checker's own tolerance, or that one solid lies inside the other. So there are three answers, and every surface takes them from here:

    True    a common volume, or one inside the other, is recorded
    False   it was looked at, and there is none: they touch, or are at most 0.0001 mm apart; or the distance is above 0
    None    the record does not say it: they touch, overlap, or are at most 0.0001 mm apart

Standard library only: the Workbench's server reads this file by its text, as it does enough.py."""
from __future__ import annotations

import math
import re

NONE_MM3 = 1e-9                                                       # a Boolean's arithmetic; between the two a small volume was found, and nobody says what it is
VOLUME_MM3 = 1e-3                                                     # engine.Settings.overlap_vol_tol: below it a common volume is none
CLOSE = "at most 0.0001 mm apart"                                     # engine.Settings.contact_tol
SAID = {True: "overlap", False: f"touch, or are {CLOSE}", None: f"touch, overlap, or are {CLOSE}"}
_NAMES = (("moving", "obstacle"), ("a", "b"))
_VOLUMES = ("overlap_mm3", "overlap_max", "common_volume_mm3", "overlap_max_mm3")


def _num(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) else None


def _solid(x):
    """"@1:door#o" -> "door": a solid as the records name it, with its input or without, whole or a piece of it."""
    return re.sub(r"^@[^:]*:", "", x).split("#")[0] if isinstance(x, str) else None


def _pair(d):
    for k in ("pair", "parts"):
        if isinstance(d.get(k), list) and len(d[k]) == 2 and all(isinstance(x, str) for x in d[k]):
            return frozenset(map(_solid, d[k]))
    return next((frozenset((_solid(d[a]), _solid(d[b]))) for a, b in _NAMES if isinstance(d.get(a), str) and isinstance(d.get(b), str)), None)


def of(record, pair, value=None):
    """The answer for one pair, from the record of its check (`result` of a requirement, or the result of a rule). `value`: its smallest distance."""
    want, seen = frozenset(map(_solid, pair or ())), {"overlap": False, "looked": False, "some": False}

    def walk(x, mine):
        if isinstance(x, list):
            for v in x:
                walk(v, mine)
        elif isinstance(x, dict):
            named = _pair(x)
            mine = mine if named is None else named == want
            if mine:
                volumes = [v for v in (_num(x.get(k)) for k in _VOLUMES) if v is not None]
                # (a lift-off records a stretch of interference by its `kind`, a slide and a swing by its `code`)
                if x.get("contained") is True or "interference" in (x.get("kind"), x.get("code")) or any(v > VOLUME_MM3 for v in volumes):
                    seen["overlap"] = True
                elif volumes and "could not be computed" not in str(x.get("kind")):
                    seen["looked"], seen["some"] = True, seen["some"] or max(volumes) > NONE_MM3
            for v in x.values():
                if isinstance(v, (dict, list)):
                    walk(v, mine)
    walk(record, False)
    if seen["overlap"]:
        return True
    return False if (_num(value) or 0) > 0 or seen["looked"] and not seen["some"] else None


def at(intervals, pair, station, value):
    """The answer for one station of a motion. `intervals`: [{"lo", "hi", "kind", "volume_mm3", "pair"}], the stretches of the record (the server's tracks.certified)."""
    if (_num(value) or 0) > 0:
        return False
    want, looked = frozenset(map(_solid, pair or ())), False
    for iv in intervals or []:
        if not isinstance(iv, dict) or not (iv.get("lo", math.inf) - 1e-6 <= station <= iv.get("hi", -math.inf) + 1e-6) or iv.get("pair") and frozenset(map(_solid, iv["pair"])) != want:
            continue
        if iv.get("kind") == "interference":
            return True
        looked |= _num(iv.get("volume_mm3")) is not None and iv["volume_mm3"] <= NONE_MM3
    return False if looked else None


_CHECKER = re.compile(r"^(?P<a>.+) and (?P<b>.+) overlap: separate them by the overlap plus (?P<need>\d+(?:\.\d+)?) mm; (?P<rest>section near .*)$")


def told(text, overlap, band=None):
    """The checker says "A and B overlap" of every distance of 0 (project._static_correction, which is pinned). That sentence, with what the record shows; and what gap a PASS takes."""
    m = _CHECKER.match(text) if isinstance(text, str) else None
    if not m or overlap is True:
        return text
    gap = math.ceil(round((float(m["need"]) + (_num(band) or 0.0) + 2e-6) * 1000, 6)) / 1000
    if overlap is False:
        way = f"move them apart by at least {gap:.3f} mm" + (" for a PASS" if _num(band) is not None else "")
    else:
        way = f"separate them, so that a gap of at least {gap:.3f} mm remains" + (" for a PASS" if _num(band) is not None else "")
    return f"{m['a']} and {m['b']} {SAID[overlap]}: {way}; {m['rest']}"


def outward(lo, hi, digits=6, way=None):
    """A stretch between two recorded stations, as wide as their rounding (half of the sixth decimal) allows: the true place of a crossing lies in it. Rounded outward, and cut at the two ends
    of the way (`way`, in the same measure): nothing on a way lies before its start or after its end (set C, 16: "to 8.01 mm" of a lift of 8.000)."""
    k = 10 ** digits
    a, b = math.floor(round((lo - 5e-7) * k, 6)) / k, math.ceil(round((hi + 5e-7) * k, 6)) / k
    if way and None not in map(_num, way):
        first, last = min(way), max(way)
        a, b = min(max(a, first), last), max(min(b, last), first)
    return a, b


def station(x, digits, way=None):
    """A place on a way as text: with so many decimals, or as many more as it takes for the text not to lie outside of the way, and for an end of the way to be that end."""
    way = None if not way or None in map(_num, way) else way
    end = way and min(abs(x - w) for w in way) < 1e-9
    for n in range(digits, 7):
        text = f"{x:.{n}f}"
        if not way or min(way) - 1e-9 <= float(text) <= max(way) + 1e-9 and (not end or abs(float(text) - x) < 6e-7):
            break
    return text
