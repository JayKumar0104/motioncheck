"""Genuine STEP re-export acceptance test (phase4/SPEC.md section 1).

  motioncheck reexport TEST.toml [--out R.json] [--brief] [--quiet] [--no-tolerance] [--results-dir DIR]

A test names one exporter, a phase-3 project, the project input `role` that the exports replace, an
optional `source` (the file the design was imported from) and a list of exports. The first export
is the reference: part identities are pinned on it (in a temporary lock; nothing is ever written
next to the test, the project or the exports). Later exports are either `same_as` the reference (an
unchanged re-export) or carry one intended `change` (`moved` by a vector, or `renamed`).

Checks (SPEC 1.3), each `pass` or `fail` with evidence; `not_applicable` when the test gives no
`source` and the check needs one (X6):

  X1 exporter     header originating_system / preprocessor_version / schema recorded; `exporter` occurs
                  in originating_system of every export
  X2 units        declared length unit and its conversion recorded; millimetre, or a known unit the importer
                  converted (P4-E3: Fusion declares centimetres); model extents (union of tight solid
                  boxes) equal those of `source` within 1e-3 mm
  X3 placements   loader placement cross-check ok; every source solid has exactly one export solid with
                  the same label, tight bounding box within 2e-2 mm and volume within 1e-4 relative, one
                  to one (strict, erratum P4-E1); the path mapping (Fusion adds a top-level component: a
                  path prefix) is listed. A solid found again only under the exporter's duplicate-name
                  suffix (Fusion "Name (3)") is reported `label_changed`: same geometry, not a pass
  X4 identity     pin on the reference, resolve every export: same_as -> every alias unchanged; change ->
                  the named alias has the implied identity, an alias sharing solids with it reports the
                  change of those solids (per node), every other alias unchanged (erratum P4-E2)
  X5 repeatable   project check on every export (role input replaced): same_as -> identical verdicts, item
                  margins within 1e-6 mm, compare() with no change; change -> the same, except in
                  requirements that use the changed alias
  X6 source       project check on `source` and on the reference: identical verdicts, item margins within
                  1e-3 mm, items matched across the path prefix through the X3 mapping

Exit codes: 0 the test passes, 1 a check fails, 3 setup error (the test or project cannot be run as
written; R.json is still written with --out), 2 command-line misuse.

Interpretations of the SPEC that this module makes are listed in lanes/reexport/COVERAGE.md and,
where a contract change is proposed, in lanes/reexport/PROPOSALS.md.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import sys
import tempfile
import time
import tomllib

from . import __version__, words
from .errors import SetupError

KIND = "motioncheck.reexport_result"
SCHEMA = 1
EXIT_PASS, EXIT_FAIL, EXIT_SETUP = 0, 1, 3

EXTENT_TOL_MM = 1e-3          # X2
BOX_TOL_MM = 2e-2             # X3
VOL_REL_TOL = 1e-4            # X3
MOVE_TOL_MM = 0.01            # X4, centroid delta against by_mm
REPEAT_TOL_MM = 1e-6          # X5
SOURCE_TOL_MM = 1e-3          # X6
CHECK_IDS = ("X1", "X2", "X3", "X4", "X5", "X6")
CHECK_NAMES = {"X1": "exporter", "X2": "units", "X3": "placements", "X4": "identity",
               "X5": "repeatable results", "X6": "source equivalence"}
UNCHANGED_ROW = {"unchanged", "still_failing"}

# Fusion makes component names unique on import by appending " (N)"; the STEP importer spells it "__N_".
_DUP_SUFFIX = re.compile(r"(?:\s\(\d+\)|__\d+_)$")


# =============================================================================================
# the test file
# =============================================================================================

class Test:
    def __init__(self, **kw):
        self.__dict__.update(kw)


def _abs(base, p):
    p = os.path.expanduser(p)
    return p if os.path.isabs(p) else os.path.normpath(os.path.join(base, p))


def _sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def _finite3(v):
    return (isinstance(v, list) and len(v) == 3
            and all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) for x in v))


def load_test(path) -> Test:
    """Parse and validate TEST.toml (SPEC 1.2). Every problem is a SetupError (exit 3)."""
    where = os.path.basename(path)

    def err(msg, code="bad_test", next_step=None):
        return SetupError(f"{where}: {msg}", code=code,
                          next_step=next_step or "fix the test file (phase4/SPEC.md section 1.2)")
    try:
        with open(path, "rb") as fh:
            blob = fh.read()
    except OSError as e:
        raise SetupError(f"cannot read test file {path!r}: {e.strerror}", code="bad_test",
                         next_step="check the path to TEST.toml")
    try:
        d = tomllib.loads(blob.decode())
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
        raise err(f"not valid TOML: {e}")
    base = os.path.dirname(os.path.abspath(path))
    extra = set(d) - {"test", "export"}
    if extra:
        raise err(f"unknown section(s) {sorted(extra)} (known: [test], [[export]])", "unknown_key")
    t = d.get("test")
    if not isinstance(t, dict):
        raise err("missing [test] section")
    extra = set(t) - {"name", "exporter", "project", "role", "source", "description"}
    if extra:
        raise err(f"unknown key(s) {sorted(extra)} in [test]", "unknown_key")
    for k in ("name", "exporter", "project", "role"):
        if not isinstance(t.get(k), str) or not t[k]:
            raise err(f"[test] {k} is required (a non-empty string)")
    project = _abs(base, t["project"])
    if not os.path.isfile(project):
        raise err(f"project file not found: {project}", "input_missing")
    source = None
    if t.get("source") is not None:
        if not isinstance(t["source"], str) or not t["source"]:
            raise err("[test] source must be a STEP file path")
        source = _abs(base, t["source"])
        if not os.path.isfile(source):
            raise err(f"source file not found: {source}", "input_missing")
    exps = d.get("export")
    if not isinstance(exps, list) or not exps:
        raise err("at least one [[export]] is required; the first is the reference")
    out, ids = [], set()
    for k, e in enumerate(exps):
        w = f"[[export]] #{k + 1}"
        if not isinstance(e, dict):
            raise err(f"{w} must be a table")
        extra = set(e) - {"id", "file", "same_as", "change", "note"}
        if extra:
            raise err(f"unknown key(s) {sorted(extra)} in {w}", "unknown_key")
        eid = e.get("id")
        if not isinstance(eid, str) or not re.match(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$", eid or ""):
            raise err(f"{w}: id must be a short name (letters, digits, _ . -)")
        if eid in ids:
            raise err(f"{w}: duplicate id {eid!r}", "duplicate_id")
        ids.add(eid)
        if not isinstance(e.get("file"), str) or not e["file"]:
            raise err(f"export {eid}: file is required")
        f = _abs(base, e["file"])
        if not os.path.isfile(f):
            raise err(f"export {eid}: file not found: {f}", "input_missing")
        same_as, change = e.get("same_as"), e.get("change")
        if k == 0:
            if same_as is not None or change is not None:
                raise err(f"export {eid} is the reference (the first [[export]]): it takes neither same_as nor change")
        else:
            if (same_as is None) == (change is None):
                raise err(f"export {eid}: give exactly one of same_as = \"{out[0]['id']}\" or change = {{...}}")
            if same_as is not None and same_as != out[0]["id"]:
                raise err(f"export {eid}: same_as must name the reference export {out[0]['id']!r} "
                          f"(got {same_as!r}); identities are pinned on the reference")
        if change is not None:
            change = _parse_change(change, eid, err)
        out.append({"id": eid, "file": f, "file_as_written": e["file"], "same_as": same_as, "change": change,
                    "reference": k == 0})
    return Test(path=os.path.abspath(path), sha256=hashlib.sha256(blob).hexdigest(), name=t["name"],
                exporter=t["exporter"], project=project, role=t["role"], source=source,
                source_as_written=t.get("source"), exports=out, raw=d)


def _parse_change(c, eid, err):
    if not isinstance(c, dict):
        raise err(f"export {eid}: change must be a table {{ part = ..., kind = ... }}")
    kind = c.get("kind")
    if kind == "moved":
        extra = set(c) - {"part", "kind", "by_mm"}
        if extra:
            raise err(f"export {eid}: unknown key(s) {sorted(extra)} in change", "unknown_key")
        if not _finite3(c.get("by_mm")):
            raise err(f"export {eid}: a moved change needs by_mm = [dx, dy, dz] (finite numbers, mm)")
        out = {"part": c.get("part"), "kind": "moved", "by_mm": [float(x) for x in c["by_mm"]]}
    elif kind == "renamed":
        extra = set(c) - {"part", "kind", "to"}
        if extra:
            raise err(f"export {eid}: unknown key(s) {sorted(extra)} in change", "unknown_key")
        if not isinstance(c.get("to"), str) or not c["to"]:
            raise err(f"export {eid}: a renamed change needs to = \"NEW NAME\"")
        out = {"part": c.get("part"), "kind": "renamed", "to": c["to"]}
    else:
        raise err(f"export {eid}: change kind must be \"moved\" or \"renamed\" (got {kind!r})")
    if not isinstance(out["part"], str) or not out["part"]:
        raise err(f"export {eid}: change part must name a project part alias")
    return out


# =============================================================================================
# geometry helpers
# =============================================================================================

def _solid_props(shape):
    """(|volume| mm^3, centroid, tight box) of one solid: BRepBndLib.AddOptimal without triangulation
    and without the shape tolerance, so an exporter's vertex tolerance or a B-spline's control hull
    does not enter the comparison."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from .step_loader import limits
    p = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, p)
    c = p.CentreOfMass()
    b = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, b, False, False)
    return abs(p.Mass()), (c.X(), c.Y(), c.Z()), tuple(limits(b))


def _solids_of(asm, slot):
    out = []
    for lf in asm.leaves:
        if lf.slot != slot:
            continue
        v, c, b = _solid_props(lf.shape)
        out.append({"path": lf.path, "node": lf.node_path, "label": lf.label, "volume_mm3": v,
                    "centroid_mm": c, "bbox_mm": b})
    return out


def _union(boxes):
    boxes = list(boxes)
    if not boxes:
        return None
    return tuple(min(b[i] for b in boxes) for i in range(3)) + tuple(max(b[i + 3] for b in boxes) for i in range(3))


def _r(x, nd=6):
    return None if x is None else round(float(x), nd) + 0.0


def _rv(v, nd=6):
    return None if v is None else [_r(x, nd) for x in v]


def _box_dev(a, b):
    return max(abs(x - y) for x, y in zip(a, b))


def _vol_rel(vs, ve):
    return abs(ve - vs) / max(abs(vs), 1e-12)


def _strip_dup(label):
    return _DUP_SUFFIX.sub("", label)


# =============================================================================================
# X1 / X2: header and units
# =============================================================================================

def _header(path):
    from .doctor import StepText, classify
    st = StepText(path)
    vendor, schema, synthetic = classify(st.header)
    units = [{"unit": u, "mm_per_unit": f} for u, f in st.length_units()]
    return {"is_step": st.is_step, "originating_system": st.header.get("originating_system", ""),
            "preprocessor_version": st.header.get("preprocessor_version", ""),
            # the header's own FILE_SCHEMA string first (the evidence), then the friendly name
            "schema": (" / ".join(st.header.get("schema") or []) + (f" ({schema})" if schema else "")).strip()
                      or schema, "schema_name": schema, "schema_raw": st.header.get("schema", []),
            "file_name": st.header.get("name", ""), "time_stamp": st.header.get("time_stamp", ""),
            "description": st.header.get("description", []), "vendor": vendor,
            "synthetic_fixture_mark": synthetic, "length_units": units, "raw_extent": st.raw_extent()}


def _units_verdict(hdr, loaded_size):
    """(ok, text). mm passes; another known length unit passes when the importer converted it (loaded
    size / raw vertex span close to the declared factor, as the doctor tests it)."""
    units = hdr["length_units"]
    if not units:
        return False, "no length unit declared in the file"
    if any(u["mm_per_unit"] is None for u in units):
        return False, f"length unit not understood: {[u['unit'] for u in units]}"
    if len({u["mm_per_unit"] for u in units}) > 1:
        return False, f"several length units declared: {[u['unit'] for u in units]}"
    f = units[0]["mm_per_unit"]
    if f == 1.0:
        return True, "millimetre"
    raw = hdr["raw_extent"]
    if raw > 0 and loaded_size:
        ratio = loaded_size / raw
        converted = abs(math.log(max(ratio, 1e-12) / f)) < abs(math.log(max(ratio, 1e-12)))
        # the ratio compares the loaded model size with the largest raw vertex span, a rough sanity check of the
        # declared factor (assembly placements make it differ from the factor itself); the factor is the evidence
        if converted:
            return True, (f"{units[0]['unit']}: declared factor {f:g} mm per unit, converted to mm by the importer "
                          f"(sanity check: loaded size / raw vertex span = {ratio:.4g})")
        return False, (f"{units[0]['unit']}: declared factor {f:g} mm per unit, NOT converted by the importer "
                       f"(loaded size / raw vertex span = {ratio:.4g})")
    return False, f"{units[0]['unit']} ({f:g} mm): conversion could not be verified"


# =============================================================================================
# X3: round trip against the source
# =============================================================================================

def round_trip(src, exp, *, skip_src=(), skip_exp=()):
    """Map source solids onto export solids (SPEC 1.3 X3). src/exp: _solids_of() lists.

    Pass rule (strict, not relaxed; erratum P4-E1): each source solid has exactly one export solid
    with the same label (the importer's spelling of the same name counts as the same label), tight
    box within 2e-2 mm and volume within 1e-4 relative, and the mapping is one to one; no export
    solid is left over.

    Diagnostics (never a pass): a source solid with no same-label match is looked up again under the
    exporter's duplicate-name suffix (Fusion: "Name (3)", spelled "Name__3_"). If exactly one such
    solid agrees in box and volume the row is `label_changed`: same geometry and placement, different
    label. These pairs are listed and are used to key items across the path prefix in X6.

    skip_*: paths exempt (the changed part of a change export); listed, not judged."""
    from .step_loader import _sanitized
    S = [s for s in src if s["path"] not in skip_src]
    E = [e for e in exp if e["path"] not in skip_exp]
    exact, dup = {}, {}
    for j, e in enumerate(E):
        exact.setdefault(e["label"], []).append(j)
        st = _strip_dup(e["label"])
        if st != e["label"]:
            dup.setdefault(st, []).append(j)

    def geo(s, js):
        good, best = [], None
        for j in js:
            bd_, vr = _box_dev(s["bbox_mm"], E[j]["bbox_mm"]), _vol_rel(s["volume_mm3"], E[j]["volume_mm3"])
            key = (bd_ > BOX_TOL_MM or vr > VOL_REL_TOL, bd_, vr)
            if best is None or key < best[0]:
                best = (key, j, bd_, vr)
            if bd_ <= BOX_TOL_MM and vr <= VOL_REL_TOL:
                good.append((j, bd_, vr))
        return good, best

    rows, claimed = [], {}
    for i, s in enumerate(S):
        labs = [s["label"]] + ([_sanitized(s["label"])] if _sanitized(s["label"]) != s["label"] else [])
        js = sorted({j for lab in labs for j in exact.get(lab, [])})
        good, best = geo(s, js)
        row = {"source_path": s["path"], "source_label": s["label"], "same_label_candidates": len(js)}
        if len(good) == 1:
            j, bd_, vr = good[0]
            row.update(status="ok", export_path=E[j]["path"], export_label=E[j]["label"],
                       bbox_dev_mm=_r(bd_), volume_rel_dev=_r(vr, 9))
            claimed.setdefault(j, []).append(i)
        elif len(good) > 1:
            row.update(status="several_matches", export_paths=[E[j]["path"] for j, *_ in good])
        else:
            djs = sorted({j for lab in labs for j in dup.get(lab, [])} - set(js))
            dgood, dbest = geo(s, djs)
            if len(dgood) == 1:
                j, bd_, vr = dgood[0]
                row.update(status="label_changed", export_path=E[j]["path"], export_label=E[j]["label"],
                           bbox_dev_mm=_r(bd_), volume_rel_dev=_r(vr, 9),
                           note="same geometry and placement under the exporter's duplicate-name suffix; "
                                "the label differs, so this solid does not round-trip")
                claimed.setdefault(j, []).append(i)
            else:
                row["status"] = "no_same_label" if not js else "no_geometric_match"
                near = best or dbest
                if near is not None:
                    _, j, bd_, vr = near
                    row.update(nearest_export_path=E[j]["path"], nearest_export_label=E[j]["label"],
                               bbox_dev_mm=_r(bd_), volume_rel_dev=_r(vr, 9),
                               source_bbox_mm=_rv(s["bbox_mm"], 4), export_bbox_mm=_rv(E[j]["bbox_mm"], 4),
                               source_volume_mm3=_r(s["volume_mm3"], 4), export_volume_mm3=_r(E[j]["volume_mm3"], 4))
        rows.append(row)
    for j, idx in claimed.items():
        if len(idx) > 1:
            for i in idx:
                rows[i]["status"] = "shared_match"
                rows[i]["note"] = f"{E[j]['path']} is the match of {len(idx)} source solids"
    extra = [E[j]["path"] for j in range(len(E)) if j not in claimed]
    ok_rows = [r for r in rows if r["status"] == "ok"]
    geo_rows = [r for r in rows if r["status"] in ("ok", "label_changed")]
    bad = [r for r in rows if r["status"] != "ok"]
    # path mapping: export path = prefix + source path (segments may be renamed)
    prefixes, renamed = {}, []
    for r in geo_rows:
        sp, ep = r["source_path"].split("/"), r["export_path"].split("/")
        if len(ep) >= len(sp):
            pre, tail = "/".join(ep[:len(ep) - len(sp)]), ep[len(ep) - len(sp):]
        else:
            pre, tail = "<shorter>", ep
        prefixes[pre] = prefixes.get(pre, 0) + 1
        diff = [(a, b) for a, b in zip(sp, tail) if a != b]
        if diff:
            renamed.append({"source_path": r["source_path"], "export_path": r["export_path"],
                            "segments": [list(x) for x in diff]})
    devs = [r["bbox_dev_mm"] for r in geo_rows]
    vols = [r["volume_rel_dev"] for r in geo_rows]
    counts = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    return {"ok": not bad and not extra, "source_solids": len(S), "export_solids": len(E),
            "round_tripped": len(ok_rows), "status_counts": counts, "failed": bad,
            "extra_export_solids": extra, "prefixes": prefixes, "renamed_segments": renamed,
            "max_bbox_dev_mm": _r(max(devs)) if devs else None,
            "max_volume_rel_dev": _r(max(vols), 9) if vols else None,
            "max_volume_rel_dev_at": max(geo_rows, key=lambda r: r["volume_rel_dev"])["source_path"] if geo_rows else None,
            "max_bbox_dev_at": max(geo_rows, key=lambda r: r["bbox_dev_mm"])["source_path"] if geo_rows else None,
            "skipped_source": sorted(skip_src), "skipped_export": sorted(skip_exp),
            "mapping": {r["source_path"]: r["export_path"] for r in ok_rows},
            "geometric_mapping": {r["source_path"]: r["export_path"] for r in geo_rows}}


# =============================================================================================
# X4: identity
# =============================================================================================

def _sanitized_name(s):
    from .step_loader import _sanitized
    return {s, _sanitized(s)}


def _identity_row(m):
    ch = m.changes or {}
    out = {"status": m.status, "identity": m.identity, "nodes": [n["node_path"] for n in m.nodes]}
    if ch.get("centroid_delta_mm") is not None:
        out["centroid_delta_mm"] = ch["centroid_delta_mm"]
    if isinstance(ch.get("nodes"), list):
        out["node_changes"] = [{k: r.get(k) for k in ("path", "pinned_path", "identity", "centroid_delta_mm")}
                               for r in ch["nodes"]]
    if m.candidates:
        out["candidates"] = [{"path": c.get("path"), "label": c.get("label"), "reason": c.get("reason"),
                              "fingerprint_match": str(c.get("reason", "")).startswith("same shape")}
                             for c in m.candidates[:5]]
    if m.message and m.identity not in ("unchanged",):
        out["message"] = m.message
    return out


def _node_moves(m):
    """[(node path, identity, centroid delta)] for every current node of an alias."""
    ch = m.changes or {}
    if m.identity == "unchanged":
        return [(n["node_path"], "unchanged", [0.0, 0.0, 0.0]) for n in m.nodes]
    if isinstance(ch.get("nodes"), list):
        return [(r.get("path") or r.get("pinned_path"), r.get("identity"), r.get("centroid_delta_mm"))
                for r in ch["nodes"]]
    return [(ch.get("path"), m.identity, ch.get("centroid_delta_mm"))]


def _judge_identity(matches, change, overlap):
    """{alias: {..., "expected", "ok", "why"}} and the list of failures. overlap: {alias: set of
    reference node paths of the changed part that this alias also selects}."""
    rows, bad = {}, []
    cpart = change["part"] if change else None
    for alias, m in matches.items():
        row = _identity_row(m)
        if alias == cpart:
            if change["kind"] == "moved":
                row["expected"] = f"moved by {change['by_mm']} mm (centroid delta within {MOVE_TOL_MM} mm)"
                moves = _node_moves(m)
                devs = [math.dist(d, change["by_mm"]) if d is not None else math.inf for _, _, d in moves]
                ok = m.status == "matched" and m.identity == "moved" and bool(moves) and max(devs) <= MOVE_TOL_MM
                row["delta_error_mm"] = _r(max(devs)) if devs and max(devs) < math.inf else None
                if not ok:
                    row["why"] = (f"identity {m.identity} (status {m.status})" if m.identity != "moved" else
                                  f"centroid delta {[d for _, _, d in moves]} differs from {change['by_mm']} by "
                                  f"{max(devs):.4f} mm")
            else:
                names = _sanitized_name(change["to"])
                row["expected"] = f"missing, with '{change['to']}' among the candidates as a fingerprint match"
                hits = [c for c in m.candidates
                        if str(c.get("reason", "")).startswith("same shape")
                        and (c.get("label") in names or str(c.get("path", "")).rsplit("/", 1)[-1] in names)]
                ok = m.status == "missing" and bool(hits)
                if hits:
                    row["renamed_to"] = {"path": hits[0].get("path"), "reason": hits[0].get("reason"),
                                         "same_place": bool(hits[0].get("pinned_match"))}
                if not ok:
                    row["why"] = (f"status {m.status}, identity {m.identity}" if m.status != "missing" else
                                  f"'{change['to']}' is not a fingerprint-match candidate")
        elif alias in overlap:
            shared = overlap[alias]
            row["overlaps_changed_part"] = sorted(shared)
            if change["kind"] == "moved":
                row["expected"] = (f"the node(s) it shares with '{cpart}' moved by {change['by_mm']} mm, the others "
                                   "unchanged")
                moves = _node_moves(m)
                probs = []
                for path, ident, d in moves:
                    if path in shared:
                        if ident != "moved" or d is None or math.dist(d, change["by_mm"]) > MOVE_TOL_MM:
                            probs.append(f"{path}: {ident} {d}")
                    elif ident != "unchanged":
                        probs.append(f"{path}: {ident} {d}")
                ok = m.status == "matched" and not probs and m.identity in ("moved", "unchanged")
                if not ok:
                    row["why"] = "; ".join(probs) or f"identity {m.identity}"
            else:
                row["expected"] = f"its nodes other than those shared with '{cpart}' unchanged"
                probs = [f"{p}: {i}" for p, i, _ in _node_moves(m) if p not in shared and i != "unchanged"]
                ok = m.status == "matched" and not probs
                if not ok:
                    row["why"] = "; ".join(probs) or f"status {m.status}"
        else:
            row["expected"] = "unchanged"
            ok = m.status == "matched" and m.identity == "unchanged"
            if not ok:
                row["why"] = f"status {m.status}, identity {m.identity}"
        row["ok"] = bool(ok)
        rows[alias] = row
        if not ok:
            bad.append(f"{alias}: {row.get('why')}")
    return rows, bad


# =============================================================================================
# X5 / X6: project results
# =============================================================================================

def _digest(res):
    """The parts of a project result that X5/X6 compare."""
    out = {"setup_error": not res.get("requirements") and bool(res.get("reasons")),
           "verdict": dict(res.get("verdict") or {}), "requirements": {}}
    if out["setup_error"]:
        out["reasons"] = res.get("reasons")
    for r in res.get("requirements") or []:
        tol = r.get("tolerance") or {}
        out["requirements"][r["id"]] = {
            "verdict": r.get("verdict"), "tolerance_verdict": tol.get("verdict") if r.get("tolerance") else None,
            "margin_mm": (r.get("margin") or {}).get("margin_mm"),
            "reasons": sorted({x.get("code") for x in r.get("reasons") or [] if isinstance(x, dict) and x.get("code")}),
            "items": {i["key"]: {"status": i.get("status"), "margin_mm": i.get("margin_mm"),
                                 "margin_proved_mm": i.get("margin_proved_mm")} for i in r.get("items") or []},
            "tolerance_items": {i["key"]: {"status": i.get("status"), "worst_margin_mm": i.get("worst_margin_mm"),
                                           "proved_margin_mm": i.get("proved_margin_mm")}
                                for i in tol.get("items") or []} if r.get("tolerance") else {},
            "definition": r.get("definition")}
    return out


def _num_diff(a, b):
    if a is None and b is None:
        return 0.0
    if a is None or b is None:
        return math.inf
    return abs(float(a) - float(b))


def diff_results(ref, other, *, tol_mm, gated_fields, keymap=None, only=None):
    """Compare two _digest()s. keymap(key) -> key translates `other`'s item keys into `ref`'s. Returns
    {requirement id: {"problems": [...], "max_diff_mm": {field: x}}}. `only`: requirement ids to judge."""
    km = keymap or (lambda k: k)
    out = {}
    ids = list(ref["requirements"]) + [i for i in other["requirements"] if i not in ref["requirements"]]
    for rid in ids:
        if only is not None and rid not in only:
            continue
        a, b = ref["requirements"].get(rid), other["requirements"].get(rid)
        probs, mx = [], {}
        if a is None or b is None:
            out[rid] = {"problems": [f"requirement only in {'the reference' if b is None else 'this run'}"],
                        "max_diff_mm": {}}
            continue
        for k in ("verdict", "tolerance_verdict"):
            if a[k] != b[k]:
                probs.append(f"{k} {a[k]} -> {b[k]}")
        d = _num_diff(a["margin_mm"], b["margin_mm"])
        mx["requirement_margin_mm"] = d
        if d > tol_mm:
            probs.append(f"requirement margin {a['margin_mm']} -> {b['margin_mm']}")
        for block, fields in (("items", ("margin_mm", "margin_proved_mm")),
                              ("tolerance_items", ("worst_margin_mm", "proved_margin_mm"))):
            ai = a[block]
            bi = {}
            for k, v in b[block].items():
                bi[km(k)] = v
            only_a = sorted(set(ai) - set(bi))
            only_b = sorted(set(bi) - set(ai))
            if only_a:
                probs.append(f"{block}: {len(only_a)} key(s) only in the reference, e.g. {only_a[:3]}")
            if only_b:
                probs.append(f"{block}: {len(only_b)} key(s) only in this run, e.g. {only_b[:3]}")
            for k in set(ai) & set(bi):
                if ai[k]["status"] != bi[k]["status"]:
                    probs.append(f"{block} {k}: status {ai[k]['status']} -> {bi[k]['status']}")
                for f in fields:
                    dd = _num_diff(ai[k][f], bi[k][f])
                    mx[f"{block}.{f}"] = max(mx.get(f"{block}.{f}", 0.0), dd)
                    if f in gated_fields and dd > tol_mm:
                        probs.append(f"{block} {k}: {f} {ai[k][f]} -> {bi[k][f]} (diff {dd:.3g} mm)")
        out[rid] = {"problems": probs, "max_diff_mm": {k: (None if v == math.inf else _r(v, 9)) for k, v in mx.items()}}
    return out


def _verdict_diff(ref, other):
    probs = []
    for k in ("nominal", "tolerance", "overall"):
        if ref["verdict"].get(k) != other["verdict"].get(k):
            probs.append(f"overall {k} verdict {ref['verdict'].get(k)} -> {other['verdict'].get(k)}")
    return probs


def comparison_changes(cmp, allowed_reqs=(), allowed_aliases=()):
    """Every change in a compare() result outside the allowed requirements / aliases (empty list = no change)."""
    out = []
    if "error" in cmp:
        return [f"comparison failed: {cmp['error']}"]
    for r in cmp.get("requirements") or []:
        if r["id"] in allowed_reqs:
            continue
        if r.get("presence") != "both":
            out.append(f"{r['id']}: {r.get('presence')}")
            continue
        if r.get("definition_changed"):
            out.append(f"{r['id']}: definition changed")
        for asp in ("nominal", "tolerance"):
            a = r.get(asp) or {}
            ch = a.get("change")
            if ch == "not_compared" and a.get("before_state") == a.get("after_state") == "skipped":
                continue            # --no-tolerance on both sides: nothing to compare
            if ch not in UNCHANGED_ROW:
                out.append(f"{r['id']} ({asp}): {ch}")
        for i in r.get("items") or []:
            if i.get("change") not in UNCHANGED_ROW:
                out.append(f"{r['id']} ({i.get('aspect')}) {i.get('key')}: {i.get('change')}")
    for p in cmp.get("parts") or []:
        if p["alias"] in allowed_aliases:
            continue
        if p.get("change") != "unchanged":
            out.append(f"part {p['alias']}: {p.get('change')}")
    return out


def requirements_using(ref_result, aliases):
    """{requirement id: why} for requirements of the reference result that use any of `aliases`: named in
    the requirement, or through obstacles = "*" (every solid), or through an applied tolerance."""
    aliases = set(aliases)
    out = {}
    for r in ref_result.get("requirements") or []:
        d = r.get("definition") or {}
        why = []
        named = aliases & set((d.get("parts") or {}).keys())
        if named:
            why.append("names " + ", ".join(sorted(named)))
        raw = d.get("requirement") or {}
        if any(v == "*" for v in raw.values()):
            why.append("obstacles = \"*\" (every solid)")
        for t in d.get("tolerances") or []:
            if aliases & set(t.get("parts") or []):
                why.append(f"tolerance {t.get('id')}")
        if why:
            out[r["id"]] = "; ".join(why)
    return out


def _brief_result(res):
    """A compact view of one project result for R.json."""
    reqs = []
    for r in res.get("requirements") or []:
        reqs.append({"id": r["id"], "verdict": r.get("verdict"),
                     "tolerance_verdict": (r.get("tolerance") or {}).get("verdict") if r.get("tolerance") else None,
                     "margin_mm": (r.get("margin") or {}).get("margin_mm"),
                     "limiting_item": (r.get("margin") or {}).get("item"),
                     "reasons": sorted({x.get("code") for x in r.get("reasons") or [] if isinstance(x, dict)
                                        and x.get("code")}),
                     "items": len(r.get("items") or []), "seconds": r.get("seconds")})
    return {"verdict": res.get("verdict"), "requirements": reqs, "seconds": res.get("seconds"),
            "parts": [{"alias": p["alias"], "status": p["status"], "identity": p["identity"]}
                      for p in res.get("parts") or []],
            "reasons": res.get("reasons") or []}


# =============================================================================================
# running a test
# =============================================================================================

def _tool():
    try:
        import OCP
        k = f"OCP {OCP.__version__}" if hasattr(OCP, "__version__") else "OCP"
    except ImportError:          # pragma: no cover
        k = None
    return {"name": "motioncheck", "version": __version__, "kernel": k}


def _check(cid, status, summary, **evidence):
    return {"id": cid, "name": CHECK_NAMES[cid], "status": status, "summary": summary, "evidence": evidence}


def setup_result(path, err, seconds=0.0, test=None):
    reason = err.as_reason() if hasattr(err, "as_reason") else {"code": "setup_error", "message": str(err)}
    return {"kind": KIND, "schema": SCHEMA, "tool": _tool(),
            "test": {"file": os.path.abspath(path), "name": getattr(test, "name", None)},
            "verdict": "setup_error", "failing_checks": [], "reasons": [reason], "checks": [],
            "exports": [], "exporters_exercised": [],
            "summary": {"headline": f"SETUP ERROR: {reason['message']}",
                        "lines": [f"SETUP ERROR: {reason['message']}"] + (
                            [f"next: {reason['next_step']}"] if reason.get("next_step") else [])},
            "seconds": round(seconds, 2)}


def run_test(path, *, progress=None, no_tolerance=False, results_dir=None) -> dict:
    """Run one re-export test (SPEC 1.2-1.3) and return R.json. Setup errors return a result with
    verdict "setup_error" (never raise)."""
    log = progress or (lambda *_: None)
    t0 = time.time()
    tmp = tempfile.mkdtemp(prefix="motioncheck-reexport-")
    test = None
    try:
        test = load_test(path)
        return _run(test, log, no_tolerance, results_dir, tmp, t0)
    except SetupError as e:
        return setup_result(path, e, time.time() - t0, test)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _load_prj(test, file):
    from .project import load_project
    prj = load_project(test.project, {test.role: os.path.abspath(file)})
    return prj


def _run(test, log, no_tolerance, results_dir, tmp, t0):
    from .compare import compare
    from .identity import make_lock, resolve_parts, write_lock
    from .project import run_project
    from .step_loader import load_step, load_steps

    ref = test.exports[0]
    prj0 = _load_prj(test, ref["file"])          # SetupError -> exit 3
    roles = [r for r, _ in prj0.inputs]
    if test.role not in roles:                   # load_project already refuses this; keep the message plain
        raise SetupError(f"role {test.role!r} is not an input of {prj0.path} (inputs: {roles})", code="bad_test")
    slot = roles.index(test.role) + 1
    for e in test.exports:
        if e["change"] and e["change"]["part"] not in prj0.parts:
            raise SetupError(f"export {e['id']}: change part {e['change']['part']!r} is not a part alias of the "
                             f"project (aliases: {', '.join(prj0.parts)})", code="bad_test",
                             next_step="name a [parts] alias of the project in change.part")
    lock_path = os.path.join(tmp, "reference.lock.json")
    other_inputs = [(r, p) for r, p in prj0.inputs if r != test.role]

    # ---- source --------------------------------------------------------------------------
    src = None
    if test.source:
        log(f"loading source {os.path.basename(test.source)}")
        try:
            sasm = load_step(test.source, slot=slot)
        except SetupError as e:
            raise SetupError(f"source {test.source} cannot be loaded: {e.message}", code="bad_test")
        src = {"file": test.source, "sha256": sasm.sha256, "solids": _solids_of(sasm, slot),
               "placement_check": sasm.load_check}
        src["extents_mm"] = _union(s["bbox_mm"] for s in src["solids"])
        try:
            src["header"] = _header(test.source)
        except OSError:
            src["header"] = None
        del sasm

    # ---- per export: header, units, load, round trip, identity ---------------------------
    exports, lock, ref_matches, ref_map, ref_alias_paths = [], None, None, {}, {}
    for e in test.exports:
        log(f"[{e['id']}] reading {os.path.basename(e['file'])}")
        ex = {"id": e["id"], "file": e["file"], "sha256": _sha(e["file"]), "same_as": e["same_as"],
              "change": e["change"], "reference": e["reference"]}
        exports.append(ex)
        try:
            ex["header"] = _header(e["file"])
        except OSError as er:
            ex["header"] = None
            ex["load_error"] = f"cannot read: {er}"
            continue
        paths = [p for _, p in prj0.inputs]
        paths[slot - 1] = e["file"]
        try:
            asm = load_steps(paths if len(paths) > 1 else paths[0])
        except SetupError as er:
            ex["load_error"] = er.message
            continue
        except Exception as er:  # noqa: BLE001 - an importer crash is an export problem, reported
            ex["load_error"] = f"{type(er).__name__}: {er}"
            continue
        checks = asm.load_check.get("files") or [{"file": asm.source, **asm.load_check}]
        ex["placement_check"] = {k: checks[slot - 1].get(k) for k in
                                 ("ok", "solids_in_step", "named_leaves", "leaves_not_matching_occt_placement",
                                  "non_solid_occurrences")}
        ex["other_inputs_placement_ok"] = all(c.get("ok") for i, c in enumerate(checks) if i != slot - 1)
        sol = _solids_of(asm, slot)
        ex["solids"] = len(sol)
        ex["_solids"] = sol
        ex["extents_mm"] = _union(s["bbox_mm"] for s in sol)
        size = max(ex["extents_mm"][i + 3] - ex["extents_mm"][i] for i in range(3)) if ex["extents_mm"] else 0.0
        ex["units_ok"], ex["units_text"] = _units_verdict(ex["header"], size)
        slot_of = {r: i for i, (r, _) in enumerate(prj0.inputs, 1)}
        # identity: pin on the reference (temp lock), then resolve this export against it
        if e["reference"]:
            m0 = resolve_parts(asm, prj0.parts, slot_of, None, project=prj0.path)
            unpinned = [a for a, m in m0.items() if m.status != "matched"]
            ins = [(r, p, _sha(p)) for r, p in zip(roles, paths)]
            lock = make_lock(asm, m0, ins)
            write_lock(lock_path, lock)
            ex["pinned"] = {"aliases": sorted(lock["parts"]), "not_pinned": unpinned,
                            "lock": "temporary (deleted after the test)"}
            ref_alias_paths = {a: {n["node_path"] for n in m.nodes} for a, m in m0.items() if m.status == "matched"}
            ref_matches = {a: [lf.path for lf in m.leaves if lf.slot == slot] for a, m in m0.items()}
        if lock is not None:
            matches = resolve_parts(asm, prj0.parts, slot_of, lock, project=prj0.path)
            ex["_matches"] = matches
            # export-side solids of the changed part (exempt from X2/X3 for a change export)
            if e["change"]:
                m = matches[e["change"]["part"]]
                skip = {lf.path for lf in m.leaves if lf.slot == slot}
                if e["change"]["kind"] == "renamed":
                    names = _sanitized_name(e["change"]["to"])
                    for c in m.candidates:
                        if c.get("label") in names and str(c.get("reason", "")).startswith("same shape"):
                            skip |= {lf.path for lf in asm.leaves if lf.slot == slot and
                                     (lf.node_path == c["path"] or lf.node_path.startswith(c["path"] + "/"))}
                ex["_skip_exp"] = skip
        del asm

    # ---- X1 -------------------------------------------------------------------------------
    rows, bad = [], []
    for ex in exports:
        h = ex.get("header")
        ok = bool(h and h["is_step"] and test.exporter in h["originating_system"])
        rows.append({"export": ex["id"], "originating_system": h and h["originating_system"],
                     "preprocessor_version": h and h["preprocessor_version"], "schema": h and h["schema"],
                     "vendor": h and h["vendor"], "synthetic_fixture_mark": h and h["synthetic_fixture_mark"],
                     "ok": ok})
        if not ok:
            bad.append(ex["id"])
    x1 = _check("X1", "fail" if bad else "pass",
                (f"'{test.exporter}' is not in originating_system of {', '.join(bad)}" if bad else
                 f"'{test.exporter}' occurs in originating_system of all {len(exports)} export(s)"),
                exporter=test.exporter, exports=rows)

    # ---- X3 (before X2: X2 uses the changed-part exemptions) -------------------------------
    skip_src_for = {}
    rows, bad = [], []
    rt_ref = None
    for ex in exports:
        row = {"export": ex["id"]}
        if "load_error" in ex:
            row.update(ok=False, why=f"not loaded: {ex['load_error']}")
            rows.append(row)
            bad.append(ex["id"])
            continue
        pc = ex["placement_check"]
        row["placement_check"] = pc
        ok = bool(pc.get("ok"))
        why = [] if ok else ["loader placement cross-check failed"]
        if src is not None:
            skip_src, skip_exp = set(), set()
            if ex["change"] and rt_ref is not None:
                # the changed part's source solids, through the reference mapping
                inv = {v: k for k, v in rt_ref["geometric_mapping"].items()}
                skip_src = {inv[p] for p in (ref_matches or {}).get(ex["change"]["part"], []) if p in inv}
                skip_exp = set(ex.get("_skip_exp") or ())
            elif ex["change"]:
                row["note"] = "the reference did not round-trip, so the changed part could not be exempted"
            rt = round_trip(src["solids"], ex["_solids"], skip_src=skip_src, skip_exp=skip_exp)
            skip_src_for[ex["id"]] = (skip_src, skip_exp)
            if ex["reference"]:
                rt_ref = rt
                ref_map.update(rt["geometric_mapping"])
            row["round_trip"] = {k: v for k, v in rt.items() if k not in ("mapping", "geometric_mapping")}
            row["round_trip"]["failed"] = rt["failed"][:200]
            if ex["reference"]:
                row["round_trip"]["mapping"] = rt["geometric_mapping"]
            if not rt["ok"]:
                ok = False
                cnt = {k: v for k, v in rt["status_counts"].items() if k != "ok"}
                why.append(f"{len(rt['failed'])} of {rt['source_solids']} source solid(s) do not round-trip ("
                           + ", ".join(f"{v} {k}" for k, v in sorted(cnt.items())) + ")"
                           + (f", {len(rt['extra_export_solids'])} extra export solid(s)" if rt["extra_export_solids"] else ""))
        else:
            row["round_trip"] = "not_applicable (no source in the test)"
        row["ok"] = ok
        if why:
            row["why"] = "; ".join(why)
        rows.append(row)
        if not ok:
            bad.append(ex["id"])
    first_why = next((r.get("why") for r in rows if r.get("why")), None)
    x3 = _check("X3", "fail" if bad else "pass",
                (f"placements or round trip fail for {', '.join(bad)}" + (f" ({first_why})" if first_why else "")
                 if bad else
                 "loader cross-check ok for every export" + (
                     "; every source solid round-trips (label, box 2e-2 mm, volume 1e-4)" if src else "")),
                exports=rows)

    # ---- X2 -------------------------------------------------------------------------------
    rows, bad = [], []
    for ex in exports:
        row = {"export": ex["id"], "length_units": (ex.get("header") or {}).get("length_units")}
        if "load_error" in ex:
            row.update(ok=False, why=f"not loaded: {ex['load_error']}")
            rows.append(row)
            bad.append(ex["id"])
            continue
        ok, why = ex["units_ok"], []
        lu = row["length_units"] or []
        row["unit_declared"] = lu[0]["unit"] if len(lu) == 1 else [u["unit"] for u in lu]
        row["unit"] = ex["units_text"]
        if not ok:
            why.append(ex["units_text"])
        row["extents_mm"] = _rv(ex["extents_mm"], 4)
        if src is not None:
            ss, se = skip_src_for.get(ex["id"], (set(), set()))
            a = _union(s["bbox_mm"] for s in src["solids"] if s["path"] not in ss)
            b = _union(s["bbox_mm"] for s in ex["_solids"] if s["path"] not in se)
            dev = _box_dev(a, b) if a and b else math.inf
            row["source_extents_mm"] = _rv(src["extents_mm"], 4)
            if ss or se:
                row["compared_without_changed_part"] = {"source": _rv(a, 4), "export": _rv(b, 4)}
            row["extents_dev_mm"] = _r(dev) if dev < math.inf else None
            if dev > EXTENT_TOL_MM:
                ok = False
                why.append(f"extents differ from the source by {dev:.4g} mm (limit {EXTENT_TOL_MM} mm)")
        row["ok"] = ok
        if why:
            row["why"] = "; ".join(why)
        rows.append(row)
        if not ok:
            bad.append(ex["id"])
    x2 = _check("X2", "fail" if bad else "pass",
                (f"units or extents fail for {', '.join(bad)}" if bad else
                 "declared unit(s): " + ", ".join(sorted({str(r.get("unit_declared")) for r in rows})) + (
                     "" if all(r.get("unit_declared") == "millimetre" for r in rows) else
                     "; not millimetre, but converted by the importer (erratum P4-E3)") + (
                     f"; extents equal the source's within {EXTENT_TOL_MM} mm" if src else "")),
                source_header_units=(src or {}).get("header", {}).get("length_units") if src else None,
                exports=rows)

    # ---- X4 -------------------------------------------------------------------------------
    rows, bad = [], []
    for ex in exports:
        row = {"export": ex["id"], "same_as": ex["same_as"], "change": ex["change"]}
        if "_matches" not in ex:
            row.update(ok=False, why=("not loaded: " + ex["load_error"]) if "load_error" in ex else
                       "the reference could not be pinned")
        else:
            change = ex["change"]
            overlap = {}
            if change:
                cnodes = ref_alias_paths.get(change["part"], set())
                for a, ns in ref_alias_paths.items():
                    if a == change["part"]:
                        continue
                    sh = {n for n in ns for c in cnodes if n == c or n.startswith(c + "/") or c.startswith(n + "/")}
                    if sh:
                        overlap[a] = sh
            arows, probs = _judge_identity(ex["_matches"], change, overlap)
            not_pinned = (exports[0].get("pinned") or {}).get("not_pinned") or []
            if not_pinned:
                probs.append(f"not pinned on the reference (did not resolve there): {', '.join(not_pinned)}")
            row["aliases"] = arows
            row["ok"] = not probs
            if probs:
                row["why"] = "; ".join(probs)
        rows.append(row)
        if not row["ok"]:
            bad.append(ex["id"])
    x4 = _check("X4", "fail" if bad else "pass",
                (f"unexpected part identity in {', '.join(bad)}" if bad else
                 "every alias has the identity the test declares (pinned on the reference), by volume, size and centre: equal values do not show that no feature moved"),
                pinned_on=ref["id"], pinned=exports[0].get("pinned"), exports=rows)

    # ---- X5: project check on every export ----------------------------------------------------
    results = {}

    def run_on(label, file):
        log(f"[{label}] project check ({'nominal only' if no_tolerance else 'with tolerances'})")
        prj = _load_prj(test, file)
        prj.lock_path = lock_path if lock is not None else os.path.join(tmp, "absent.lock.json")
        res = run_project(prj, progress=lambda m: log(f"  {m}"), no_tolerance=no_tolerance)
        if results_dir:
            os.makedirs(results_dir, exist_ok=True)
            with open(os.path.join(results_dir, f"{label}.json"), "w") as fh:
                json.dump(words.texts(res), fh, indent=1)
        return res

    for ex in exports:
        if "load_error" in ex and ex["reference"]:
            break
        results[ex["id"]] = run_on(ex["id"], ex["file"])
    rows, bad = [], []
    ref_res = results.get(ref["id"])
    ref_dig = _digest(ref_res) if ref_res else None
    for ex in exports:
        row = {"export": ex["id"], "same_as": ex["same_as"], "change": ex["change"]}
        res = results.get(ex["id"])
        if res is None:
            row.update(ok=False, why="not run (the reference export could not be loaded)")
            rows.append(row)
            bad.append(ex["id"])
            continue
        row["result"] = _brief_result(res)
        dig = _digest(res)
        if ex["reference"]:
            row["ok"] = not dig["setup_error"]
            if dig["setup_error"]:
                row["why"] = "the project could not be run on the reference: " + json.dumps(dig.get("reasons"))[:400]
            rows.append(row)
            if not row["ok"]:
                bad.append(ex["id"])
            continue
        allowed = {}
        if ex["change"]:
            uses = {ex["change"]["part"]}
            for a, ns in ref_alias_paths.items():           # aliases sharing nodes with the changed part
                cn = ref_alias_paths.get(ex["change"]["part"], set())
                if any(n == c or n.startswith(c + "/") or c.startswith(n + "/") for n in ns for c in cn):
                    uses.add(a)
            allowed = requirements_using(ref_res, uses)
            row["requirements_using_changed_part"] = allowed
        judged = [rid for rid in ref_dig["requirements"] if rid not in allowed]
        d = diff_results(ref_dig, dig, tol_mm=REPEAT_TOL_MM, only=set(judged) | set(
            i for i in dig["requirements"] if i not in ref_dig["requirements"]),
            gated_fields={"margin_mm", "margin_proved_mm", "worst_margin_mm", "proved_margin_mm"})
        probs = [f"{rid}: {p}" for rid, v in d.items() for p in v["problems"]]
        if dig["setup_error"]:
            probs.insert(0, "project setup error: " + json.dumps(dig.get("reasons"))[:300])
        if not ex["change"]:
            probs += _verdict_diff(ref_dig, dig)
        cmp = compare(ref_res, res)
        allowed_aliases = set()
        if ex["change"]:
            allowed_aliases = {ex["change"]["part"]} | {a for a in ref_alias_paths if any(
                n == c or n.startswith(c + "/") or c.startswith(n + "/")
                for n in ref_alias_paths[a] for c in ref_alias_paths.get(ex["change"]["part"], set()))}
        cch = comparison_changes(cmp, allowed_reqs=set(allowed), allowed_aliases=allowed_aliases)
        probs += [f"comparison: {c}" for c in cch]
        row["comparison"] = {"headline": (cmp.get("summary") or {}).get("headline"),
                             "changes_outside_allowed": cch,
                             "lines": ((cmp.get("summary") or {}).get("lines") or [])[:12]}
        row["max_diff_mm"] = {rid: v["max_diff_mm"] for rid, v in d.items()}
        if allowed:
            dd = diff_results(ref_dig, dig, tol_mm=REPEAT_TOL_MM, only=set(allowed),
                              gated_fields={"margin_mm", "margin_proved_mm", "worst_margin_mm", "proved_margin_mm"})
            row["differences_in_allowed_requirements"] = {rid: v["problems"][:8] for rid, v in dd.items()}
        row["ok"] = not probs
        if probs:
            row["why"] = probs[:30]
        rows.append(row)
        if not row["ok"]:
            bad.append(ex["id"])
        if not ex["reference"]:
            results.pop(ex["id"], None)
    x5 = _check("X5", "fail" if bad else "pass",
                (f"results not repeatable for {', '.join(bad)}" if bad else
                 f"same_as exports give identical results (margins within {REPEAT_TOL_MM} mm, no comparison "
                 "change); change exports differ only in requirements that use the changed part"),
                tolerance_analysis=not no_tolerance, exports=rows)

    # ---- X6: source equivalence -------------------------------------------------------------
    if src is None:
        x6 = _check("X6", "not_applicable", "no source in the test")
    elif ref_res is None:
        x6 = _check("X6", "fail", "the reference could not be run")
    else:
        sres = run_on("source", test.source)
        sdig = _digest(sres)
        mp = dict(ref_map)
        unmapped = set()

        def keymap(k):
            def one(tok):
                m = re.match(r"^@(\d+):(.*)$", tok)
                if not m or int(m.group(1)) != slot:
                    return tok
                p = m.group(2)
                if p in mp:
                    return f"@{slot}:{mp[p]}"
                unmapped.add(tok)
                return tok
            return " | ".join(one(t) for t in k.split(" | "))
        d = diff_results(ref_dig, sdig, tol_mm=SOURCE_TOL_MM, keymap=keymap,
                         gated_fields={"margin_mm", "worst_margin_mm"})
        probs = [f"{rid}: {p}" for rid, v in d.items() for p in v["problems"]]
        if sdig["setup_error"]:
            probs.insert(0, "project setup error on the source: " + json.dumps(sdig.get("reasons"))[:300])
        probs += _verdict_diff(ref_dig, sdig)
        ev = {"source": test.source, "source_result": _brief_result(sres), "reference_result": _brief_result(ref_res),
              "max_diff_mm": {rid: v["max_diff_mm"] for rid, v in d.items()},
              "gated": ["verdicts", "item status", "margin_mm", "tolerance worst_margin_mm"],
              "reported_only": ["margin_proved_mm", "tolerance proved_margin_mm"],
              "items_keyed_through": "the X3 reference mapping (source path -> export path, same label or label_changed with the same geometry)",
              "unmapped_item_tokens": sorted(unmapped)[:20]}
        if probs:
            ev["why"] = probs[:30]
        x6 = _check("X6", "fail" if probs else "pass",
                    ("source and reference results differ: " + "; ".join(probs[:3])) if probs else
                    f"identical verdicts on source and reference; item margins within {SOURCE_TOL_MM} mm", **ev)

    checks = [x1, x2, x3, x4, x5, x6]
    failing = [c["id"] for c in checks if c["status"] == "fail"]
    verdict = "fail" if failing else "pass"

    # exporters exercised (exports and the project's other inputs, grouped by header)
    groups = {}
    for ex in exports:
        h = ex.get("header") or {}
        k = (h.get("originating_system"), h.get("preprocessor_version"), h.get("schema"))
        groups.setdefault(k, []).append(os.path.basename(ex["file"]))
    for r, p in other_inputs:
        try:
            h = _header(p)
        except OSError:
            continue
        k = (h.get("originating_system"), h.get("preprocessor_version"), h.get("schema"))
        groups.setdefault(k, []).append(f"{os.path.basename(p)} (project input '{r}')")
    exercised = [{"originating_system": k[0], "preprocessor_version": k[1], "schema": k[2], "files": v}
                 for k, v in groups.items()]

    lines = [f"re-export test {test.name}: {verdict.upper()}" + (f" (failing: {', '.join(failing)})" if failing else "")]
    for c in checks:
        lines.append(f"  {c['id']} {c['name']}: {c['status']}: {c['summary']}")
    out_exports = []
    for ex in exports:
        h = ex.get("header") or {}
        out_exports.append({k: ex.get(k) for k in ("id", "file", "sha256", "same_as", "change", "reference", "solids",
                                                     "load_error") if k in ex}
                           | {"header": {k: h.get(k) for k in ("originating_system", "preprocessor_version", "schema",
                                                               "schema_name", "schema_raw", "file_name", "time_stamp",
                                                               "length_units")}}
                           | {"extents_mm": _rv(ex.get("extents_mm"), 4)})
    return {"kind": KIND, "schema": SCHEMA, "tool": _tool(),
            "test": {"file": test.path, "sha256": test.sha256, "name": test.name, "exporter": test.exporter,
                     "project": test.project, "project_sha256": prj0.sha256, "role": test.role, "source": test.source,
                     "source_sha256": src["sha256"] if src else None,
                     "other_inputs": [{"role": r, "file": p, "sha256": _sha(p)} for r, p in other_inputs]},
            "options": {"tolerance": not no_tolerance,
                        "limits": {"extents_mm": EXTENT_TOL_MM, "bbox_mm": BOX_TOL_MM, "volume_rel": VOL_REL_TOL,
                                   "moved_mm": MOVE_TOL_MM, "repeat_mm": REPEAT_TOL_MM, "source_mm": SOURCE_TOL_MM},
                        "bbox": "tight (BRepBndLib.AddOptimal, no triangulation, no shape tolerance)",
                        "lock": "temporary, pinned on the reference export, deleted after the test"},
            "verdict": verdict, "failing_checks": failing, "checks": checks, "exports": out_exports,
            "exporters_exercised": exercised,
            "summary": {"headline": lines[0], "lines": lines},
            "seconds": round(time.time() - t0, 2)}


# =============================================================================================
# CLI
# =============================================================================================

def format_text(res, brief=False):
    lines = list((res.get("summary") or {}).get("lines") or [])
    if brief or res.get("verdict") == "setup_error":
        return "\n".join(lines)
    for c in res.get("checks") or []:
        for row in (c.get("evidence") or {}).get("exports") or []:
            if isinstance(row, dict) and row.get("ok") is False:
                why = row.get("why")
                why = "; ".join(why) if isinstance(why, list) else why
                lines.append(f"    {c['id']} {row.get('export')}: {why}")
        if c.get("status") == "fail" and c["id"] == "X6":
            for w in (c.get("evidence") or {}).get("why") or []:
                lines.append(f"    X6: {w}")
    ex = res.get("exporters_exercised") or []
    for g in ex:
        lines.append(f"  exporter: {g['originating_system']} / {g['preprocessor_version']} / {g['schema']}: "
                     f"{', '.join(g['files'])}")
    lines.append(f"  {res.get('seconds')} s")
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="motioncheck reexport", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("test", help="TEST.toml (phase4/SPEC.md section 1.2)")
    ap.add_argument("--out", help="write R.json here (also for setup errors)")
    ap.add_argument("--brief", action="store_true", help="print only the verdict and one line per check")
    ap.add_argument("--quiet", action="store_true", help="no progress messages")
    ap.add_argument("--no-tolerance", action="store_true",
                    help="nominal geometry only in X5/X6 (faster; the acceptance test runs with tolerances)")
    ap.add_argument("--results-dir", help="also write each project result (EXPORT_ID.json, source.json) here")
    a = ap.parse_args(argv)
    log = (lambda *_: None) if (a.quiet or a.brief) else (lambda m: print(m, file=sys.stderr))
    res = run_test(a.test, progress=log, no_tolerance=a.no_tolerance, results_dir=a.results_dir)
    if a.out:
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        with open(a.out, "w") as fh:
            json.dump(words.texts(res), fh, indent=1)
    print(format_text(res, a.brief))
    return {"pass": EXIT_PASS, "fail": EXIT_FAIL}.get(res["verdict"], EXIT_SETUP)


if __name__ == "__main__":      # pragma: no cover
    sys.exit(main())
