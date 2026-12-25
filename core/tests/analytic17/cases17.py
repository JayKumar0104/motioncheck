"""Phase 17 analytic cases: pure geometry and requirements as decimal strings, nothing computed by any engine and no
expected answer (derive17.py computes the answers in exact fractions; make_analytic17.py writes the STEP and TOML).

Every solid is a union of axis-aligned boxes in the case's own frame. A sheet is one STEP file and one or more
motioncheck.core/1 inputs with many independent checks: the parts of the other checks are excluded from a move with a
reason, so one start of the tool covers many cases. A sheet may be placed in a rotated and shifted frame; the answers are
the same there (stations and distances are invariant).

Stations of the vendored checker are printed with six decimals. The endpoint family puts the declared ends off that
grid, on both sides of it: e.g. 0.9999996 rounds to 1.0 (outside the stroke), 1.0000004 rounds to 1.0 (inside, short of
the end). `c` cases stay 2e-7 mm above the FAIL line inside the stroke, `f` cases go 1e-7 mm below it at the very end.
"""
from __future__ import annotations

from decimal import Decimal as D
from decimal import getcontext

getcontext().prec = 60

FRAMES = {"none": {"rot": ("0", "0", "0"), "shift": ("0", "0", "0")},
          "rz37": {"rot": ("0", "0", "37"), "shift": ("-100", "31", "8")},
          "r3": {"rot": ("30", "45", "60"), "shift": ("1111.1", "-333.3", "77.7")}}


def t(x):
    """Plain decimal text of an exact decimal."""
    s = format(D(x), "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def box(x="0", y="0", z="0", lx="1", ly="1", lz="1"):
    x, y, z = D(x), D(y), D(z)
    return tuple(t(v) for v in (x, y, z, x + D(lx), y + D(ly), z + D(lz)))


def mv(solids, movers, obstacles, d, s0, s1, F="0.5", b="0.005", **notes):
    """One move check. solids: {role: [boxes]}; movers/obstacles: roles; d: direction (exact decimals, |d| = 1)."""
    return {"type": "move", "solids": solids, "movers": list(movers), "obstacles": list(obstacles), "dir": d,
            "s": (t(s0), t(s1)), "F": F, "b": b, **notes}


def st(solids, parts, against, F="0.5", b="0.005", **notes):
    return {"type": "static", "solids": solids, "parts": list(parts), "against": list(against), "F": F, "b": b, **notes}


PX, NX = ("1", "0", "0"), ("-1", "0", "0")
DIAG = ("0.6", "0.8", "0")


def front(sign, s0, s1, g_end, **kw):
    """Unit cube a approaching a face head-on: gap(s) = g_end + (s1 - s)."""
    s1_, g = D(s1), D(g_end)
    b = box(x=1 + s1_ + g) if sign > 0 else box(x=-s1_ - g - 1)
    return mv({"a": [box()], "b": [b]}, ["a"], ["b"], PX if sign > 0 else NX, s0, s1, **kw)


def back(sign, s0, s1, g_start, **kw):
    """Unit cube a leaving a face: gap(s) = g_start + (s - s0)."""
    c = D(g_start) - D(s0)
    b = box(x=-c - 1) if sign > 0 else box(x=1 + c)
    return mv({"a": [box()], "b": [b]}, ["a"], ["b"], PX if sign > 0 else NX, s0, s1, **kw)


def diag(s0, s1, g_end, **kw):
    """Corner to corner along (0.6, 0.8, 0): the gap vector stays along the motion, gap(s) = g_end + (s1 - s)."""
    r = D(s1) + D(g_end)
    b = box(x=1 + D("0.6") * r, y=1 + D("0.8") * r)
    return mv({"a": [box()], "b": [b]}, ["a"], ["b"], DIAG, s0, s1, **kw)


CLEAR, FAIL = "0.4940002", "0.4939999"      # 2e-7 above and 1e-7 below the FAIL line 0.494


def endpoint_sheet():
    out = {}
    types = {                                 # name: (family, from, to)
        "fu": (front, "0", "0.9999996"),       # the end prints as 1.0, outside
        "fd": (front, "0", "1.0000004"),       # the end prints as 1.0, inside, short of the end
        "bd": (back, "0.0000004", "1"),        # the start prints as 0.0, outside
        "bu": (back, "-0.0000004", "1"),       # the start prints as -0.0, inside, past the start
        "mfo": (front, "-1.5", "-0.5000004"),  # negative stations: the end prints as -0.5, outside
        "mfi": (front, "-1.5", "-0.4999996"),
        "mbo": (back, "-0.9999996", "0"),      # the start prints as -1.0, outside
        "mbi": (back, "-1.0000004", "0"),
    }
    for sgn, tag in ((1, "p"), (-1, "n")):
        for k, (fam, s0, s1) in types.items():
            out[f"{k}_{tag}_c"] = fam(sgn, s0, s1, CLEAR)
            out[f"{k}_{tag}_f"] = fam(sgn, s0, s1, FAIL)
    out["dg_c"] = diag("0", "0.9999996", CLEAR)
    out["dg_f"] = diag("0", "0.9999996", FAIL)
    return out


def span_sheet():
    """Short strokes, nonzero starts, contact and overlap at off-grid ends, lines at and below zero, tiny floors."""
    return {
        "sp7_c": front(1, "0.3", "0.3000001", "0.4940001"),
        "sp7_f": front(1, "0.3", "0.3000001", "0.49399995"),
        "sp8_f": front(1, "0.1234567", "0.12345674", "0.4"),
        "sp8_c": front(1, "0.1234567", "0.12345674", "0.4940001"),
        "sp9_p": front(1, "0.25", "0.250000001", "1"),
        "sp9_f": front(-1, "0.25", "0.250000001", "0.3"),
        "sp12_p": front(1, "7", "7.000000000001", "1"),
        "sp_out_c": back(1, "0.00000042", "0.00000044", "0.4940001"),   # both ends print as 0.0, outside
        "sp_out_f": back(1, "0.00000042", "0.00000044", "0.3"),
        "near_c": front(1, "0.99999951", "0.9999996", CLEAR),
        "near_f": front(1, "0.99999951", "0.9999996", FAIL),
        "nz_c": front(1, "123.4567894", "125.4567896", CLEAR),
        "nz_f": front(-1, "123.4567894", "125.4567896", FAIL),
        "early_off": front(1, "0.00000003", "0.10000003", "0.20000001"),  # below the line from the off-grid start on
        "stop1": front(1, "0", "0.9999996", "0.0000004", F="0.0060003"),  # 4e-7 at the end, FAIL line 3e-7
        "touch_end": front(1, "0", "0.9999996", "0", F="0.004"),         # exactly touching at the true end
        "touch_start": back(1, "0.0000004", "1", "0", F="0.004"),
        "ov_end": front(1, "0", "1.0000504", "-0.0000504", F="0.004"),   # 5.04e-5 deep at the end
        "ov_start": back(1, "0.0000004", "1", "-0.2"),
        "ov_neg": front(1, "0", "2.3", "-0.3", F="0.002"),               # FAIL line below zero: only a volume can fail
        "neg_line": front(1, "0", "0.9999996", "0.003", F="0.004"),
        "tf_pass": front(1, "0", "0.9999996", "0.0070004", F="0.000000001"),
        "tf_band": front(1, "0", "0.9999996", "0.006", F="0.000000001"),
        "pass_end": front(1, "0", "0.9999996", "0.5060114"),
        "pass_start": back(-1, "0.0000004", "3", "0.5060114"),
        "big_f": front(1, "0", "0.9999996", "49.7989", F="50", b="0.2"),
        "big_c": front(1, "0", "0.9999996", "49.7992", F="50", b="0.2"),
        # binary station arithmetic: 0.2 + (0.9 - 0.2) ends one unit in the last place short, 0.3 + (0.9 - 0.3) one past
        "ulp_lo_p": front(1, "0.2", "0.9", "1"), "ulp_lo_f": front(1, "0.2", "0.9", FAIL),
        "ulp_hi_p": front(1, "0.3", "0.9", "1"), "ulp_hi_c": front(1, "0.3", "0.9", CLEAR),
        "long_c": front(1, "-250.3333337", "249.6666663", CLEAR),       # the longest stroke, 500 mm exactly
        "long_f": front(-1, "-250.3333337", "249.6666663", FAIL),
        # the uncertainty steps at 1e-6: the lowest reading (b, 0.99e-6) decides nothing, the other one (c) does
        "step_mv": mv({"a": [box()], "b": [box("2.00000099", ly="0.4")], "c": [box("2.00000105", "0.6", ly="0.4")]}, "a",
                      ["b", "c"], PX, "0", "1", F="0.0060011"),
        "step_mv1": mv({"a": [box()], "b": [box("2.00000099", ly="0.4")]}, "a", "b", PX, "0", "1", F="0.0060011",
                       accept=["FAIL", "UNDECIDED"]),     # decidable only at a station inside the last 1e-7 mm
    }


def interior_sheet():
    """Violations inside the stroke, away from any regular sample, and clear controls."""
    pin = [box(lx="0.04")]                       # 0.04 x 1 x 1 mover
    post = lambda x, y: [box(x=x, y=y, lx="0.04")]      # noqa: E731
    lat = lambda g: str(1 + D(g))                 # noqa: E731  y of a post passed at lateral gap g
    return {
        "hit": mv({"a": pin, "b": post("37.173", "0")}, "a", "b", PX, "0", "100", F="0.1"),
        "hit_n": mv({"a": pin, "b": [box(x="-37.173", lx="0.04")]}, "a", "b", NX, "-0.0000004", "99.9999996", F="0.1"),
        "lat_f": mv({"a": pin, "b": post("61.803", lat("0.35"))}, "a", "b", PX, "0", "100.0000004", pass_margin="0.003"),
        "lat_graze": mv({"a": pin, "b": post("20.123", lat("0.4939"))}, "a", "b", PX, "0", "41.9999996",
                        pass_margin="0.003"),
        "lat_band": mv({"a": pin, "b": post("61.803", lat("0.5"))}, "a", "b", PX, "0", "100", pass_margin="0.003"),
        "lat_c": mv({"a": pin, "b": post("61.803", lat("0.6"))}, "a", "b", PX, "0", "100.0000004", pass_margin="0.003"),
        "two": mv({"a": pin, "b": post("20.123", lat("0.45")), "c": post("60.5", "0")}, "a", ["b", "c"], PX, "0", "80",
                  pass_margin="0.003"),
        "two_neg": mv({"a": pin, "b": post("5.0071", lat("0.45")), "c": post("9.5", "0")}, "a", ["b", "c"], PX,
                      "-3.3333337", "12.0000004", pass_margin="0.003"),
        "late": mv({"a": pin, "b": post("99.5349998", "0")}, "a", "b", PX, "0", "99.0009996"),
        "free": mv({"a": pin, "b": post("37.173", "3")}, "a", "b", PX, "0", "100"),
    }


def far_sheet():
    """The checker measures only faces near the swept box (within floor + band + 1 mm): above that its distances are
    upper bounds and the closest pose is not known from its samples."""
    a = [box()]
    return {
        "far_end": mv({"a": a, "b": [box("11", "0", "0", "6", "1", "1"), box("16", "0", "-1", "2", "18", "3"),
                                      box("14.8", "16", "-1", "3.2", "2", "3")]}, "a", "b", DIAG, "0", "20",
                      pass_margin="1", bridge=True),
        "far_mid": mv({"a": a, "b": [box("4", "2.45", "2.45", "1", "3", "3"), box("4", "4", "2.8", "9", "1", "2.65"),
                                      box("12", "0", "2.8", "1", "5", "2.65")]}, "a", "b", PX, "0", "20",
                      pass_margin="1", bridge=True),
        "far_pruned": mv({"a": a, "b": [box("4", "2.45", "2.45")], "c": [box("12", "0", "2.8")]}, "a", ["b", "c"], PX,
                         "0", "20", pass_margin="1"),
        "far_ctl": mv({"a": a, "b": [box("8", "2.2", "0", "2", "5", "1")]}, "a", "b", PX, "0", "20", pass_margin="0.1"),
    }


def group_sheet():
    """Rigid groups, ties, displaced copies: every variant (order of obstacles, members and part tables) must agree."""
    g = {}
    row = lambda x, y: [box(x=x, y=y)]           # noqa: E731
    g["g9"] = mv({"a": [box()], "m": row("0", "50"), "b": row("2.4939998", "0"), "f": row("9", "90")}, ["a", "m"],
                 ["b", "f"], PX, "0", "0.9999996")
    g["g9f"] = mv({"a": [box()], "m": row("0", "50"), "b": row("2.4939995", "0"), "f": row("9", "90")}, ["a", "m"],
                  ["b", "f"], PX, "0", "0.9999996")
    g["tie"] = mv({"a": [box()], "m": row("0", "5"), "b": row("3.3", "0"), "c": row("3.3", "5")}, ["a", "m"], ["b", "c"],
                  PX, "0", "2")
    g["tie_c"] = mv({"a": [box()], "m": row("0", "5"), "b": row("2.4939998", "0"), "c": row("2.4939998", "5")},
                    ["a", "m"], ["b", "c"], PX, "0", "0.9999996")
    g["tie_hit"] = mv({"a": [box()], "m": row("0", "5"), "b": row("3.3", "0"), "c": row("3.3", "5")}, ["a", "m"],
                      ["b", "c"], PX, "0", "2.8", F="0.002")
    g["copy3"] = mv({"a": [box()], "m": row("0", "5"), "b": row("3.301", "0"), "c": row("3.3", "5")}, ["a", "m"],
                    ["b", "c"], PX, "0", "2")
    g["copy8"] = mv({"a": [box()], "m": row("0", "5"), "b": row("3.30000005", "0"), "c": row("3.3", "5")}, ["a", "m"],
                    ["b", "c"], PX, "0", "2")
    g["mix"] = mv({"a": [box()], "m": row("0", "5"), "k": row("0", "10"), "b": row("6.2", "0"), "c": row("4.1", "5"),
                   "d": [box("5", "11.45")]}, ["a", "m", "k"], ["b", "c", "d"], PX, "0.0000004", "4.4999996")
    g["two_ends"] = mv({"a": [box()], "m": row("0", "5"), "b": [box("-1.6", "0")], "c": row("3.6", "5")}, ["a", "m"],
                       ["b", "c"], PX, "0", "2")          # equal gaps 0.6 at the start (a/b) and at the end (m/c)
    return g


# ---- static checks. The pair gaps 0.5 (dyadic: exact in binary) carry the equality series; doubles are written with
# their shortest representation, so the lines are exact decimals.
def pair(gap, **kw):
    return st({"a": [box()], "b": [box(x=1 + D(gap))]}, "a", "b", **kw)


def static_sheet():
    tri = {"a": [box()], "b": [box(x="1.3", y="1.4")]}       # 3-4-5: gap 0.5 between two edges
    three = {"a": [box()], "b": [box(x="1.00000099")], "c": [box(x="-1.00000105")]}      # gaps 0.99e-6 and 1.05e-6
    s = {
        # FAIL line L = F - b - 0.001 against reading 0.5 + 1e-8: equality is not below
        "leq": pair("0.5", F="0.507", b="0.00599999", equality="L"),
        "leq_bdn": pair("0.5", F="0.507", b="0.005999989999999999", equality="L"),
        "leq_bup": pair("0.5", F="0.507", b="0.005999990000000001", equality="L"),
        "leq_fup": pair("0.5", F="0.5070000000000001", b="0.00599999", equality="L"),
        "leq_fdn": pair("0.5", F="0.5069999999999999", b="0.00599999", equality="L"),
        # need N = F + b + 0.001 + 0.00001 against the bound 0.5: equality is enough
        "neq": pair("0.5", F="0.49", b="0.00899", equality="N"),
        "neq_fup": pair("0.5", F="0.49000000000000005", b="0.00899", equality="N"),
        "neq_fdn": pair("0.5", F="0.48999999999999994", b="0.00899", equality="N"),
        "neq_bup": pair("0.5", F="0.49", b="0.008990000000000001", equality="N"),
        "neq_bdn": pair("0.5", F="0.49", b="0.008989999999999998", equality="N"),
        # the reviewer's 3-4-5 series (answers follow the recorded reading; see the rule in derive17.py)
        "tri0": st(tri, "a", "b", F="0.507", b="0.00599999000000006", by_reading=True),
        "tri1": st(tri, "a", "b", F="0.507", b="0.00599999000000007", by_reading=True),
        "tri2": st(tri, "a", "b", F="0.507", b="0.00599999000000005", by_reading=True),
        "tri3": st(tri, "a", "b", F="0.507", b="0.005999991"),
        "tri4": st(tri, "a", "b", F="0.507", b="0.005999989", by_reading=True),
        # realistic gaps
        "mm35": pair("0.35"), "mm49": pair("0.49"), "mm50": pair("0.5"), "mm51": pair("0.51"), "mm12": pair("1.2"),
        "lo5": pair("0.493999995"), "lo40": pair("0.49399996"), "hi5": pair("0.494000005"),
        # the uncertainty steps from 2e-7 to 1e-8 at 1e-6 mm
        "step2": st(three, "a", ["b", "c"], F="0.0060011"), "step2r": st(three, "a", ["c", "b"], F="0.0060011"),
        "step_b": st({"a": [box()], "b": [box(x="1.00000099")]}, "a", "b", F="0.0060011"),
        "step_c": st({"a": [box()], "c": [box(x="-1.00000105")]}, "a", "c", F="0.0060011"),
        "step_all": st(three, "a", ["b", "c"], F="0.0060013"),
        # lines at and below zero, contact, overlap
        "neg0": pair("0", F="0.004"), "neg5": pair("0.005", F="0.004"), "neg20": pair("0.02", F="0.004"),
        "negov": pair("-0.01", F="0.004"), "zero0": pair("0", F="0.006"), "zero1": pair("0.001", F="0.006"),
        "touch": pair("0"), "ov": pair("-0.2"), "nest": st({"a": [box("0.3", "0.3", "0.3", "0.2", "0.2", "0.2")],
                                                             "b": [box()]}, "a", "b", F="0.005"),
        # tiny floors and the smallest band
        "tf100": pair("0.00601", F="1e-100"), "tf324": pair("0.00601", F="5e-324"),
        "tf9_p": pair("0.0060101", F="1e-9"), "tf9_u": pair("0.00601", F="1e-9"),
        "tb": pair("0.51", b="0.005000000000000001"),
        "mix4": st({"a": [box()], "m": [box(y="5")], "b": [box(x="1.45")], "c": [box(x="1.7", y="5")]}, ["a", "m"],
                   ["b", "c"]),
    }
    return s


SHEETS = {
    "ends": {"frame": "none", "checks": endpoint_sheet(), "variants": ["v0"]},
    "ends_rz": {"frame": "rz37", "checks": endpoint_sheet(), "variants": ["v0"]},
    "ends_r3": {"frame": "r3", "checks": endpoint_sheet(), "variants": ["v0"]},
    "spans": {"frame": "none", "checks": span_sheet(), "variants": ["v0"]},
    "inside": {"frame": "none", "checks": interior_sheet(), "variants": ["v0"]},
    "inside_r3": {"frame": "r3", "checks": interior_sheet(), "variants": ["v0"]},
    "far": {"frame": "none", "checks": far_sheet(), "variants": ["v0"]},
    # v0 as declared; v1 obstacles (against) reversed; v2 members (parts) reversed; v3 both, and the part tables reversed
    "groups": {"frame": "none", "checks": group_sheet(), "variants": ["v0", "v1", "v2", "v3"]},
    "static": {"frame": "none", "checks": static_sheet(), "variants": ["v0", "v3"]},
    "static_rz": {"frame": "rz37", "checks": {k: v for k, v in static_sheet().items() if "equality" not in v and
                                               not k.startswith(("tri", "step", "tf", "lo", "hi", "neg0", "zero0", "touch"))},
                  "variants": ["v0"]},
}
