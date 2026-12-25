"""ECAD <-> MCAD interchange (``mcecad.ecad_interchange``, schema 1).

One JSON document carries, for one exact board file:

* ``design``       - identity: the board file's SHA-256 (the same ``files`` entries Circuitique's identity manifest uses:
                     path, sha256, bytes, role), the title block, KiCad version and the mechanical fingerprint;
* ``frame``        - the board frame every coordinate is in (KiCad x, -y; z up from the bottom face; mm);
* ``board``        - thickness, exact outline primitives, holes;
* ``components``   - references, footprints, placement, side, attributes, 3D model references, courtyards and an
                     *inferred* mechanical role with its basis;
* ``requirements`` - mechanical intent from either side (external access, not populated, body outlines, keepouts,
                     maximum heights), each with its source;
* ``findings``     - mechanical findings keyed to ECAD identities (references, holes, KiCad coordinates), written from an
                     mcecad result, for an ECAD tool to show next to its own results.

Neither tool imports the other: the document is the only coupling, and the identity hash decides whether two results
are about the same board. Circuitique is never required. The interchange needs no OpenCASCADE.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re

from .. import TOOL, __version__

KIND = "mcecad.ecad_interchange"
SCHEMA = 1
FRAME = {"name": "kicad_board_v1", "units": "mm",
         "description": "X = KiCad x, Y = -KiCad y (KiCad's y axis points down), Z up from the board's bottom face; "
                        "the front (F.Cu) side faces +Z. Equal to KiCad's STEP export frame without origin options."}
REQUIREMENT_KINDS = ("external_access", "not_populated", "body_outline", "keepout", "max_height", "mounting", "faces")


def _now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


CONNECTOR_LIB = re.compile(r"connector|usb|jack|audio|barrel|rj45|terminal|header|socket|sd_card|microsd|hdmi|dsub", re.I)
CONTROL_LIB = re.compile(r"button|switch|sw_push|rotaryencoder|encoder|potentiometer|slide", re.I)


def infer_role(board, fp):
    """Mechanical role of a footprint, with the rule that produced it (inferred, never declared)."""
    lib = fp.lib_id
    ref = fp.ref
    if fp.board_only or "MountingHole" in lib or re.match(r"^(H|MH)\d+$", ref):
        return "mounting", "inferred: board-only or mounting-hole footprint"
    if CONTROL_LIB.search(lib) or re.match(r"^(SW|ENC|RV|S)\d+$", ref):
        return "user_control", "inferred: library name or reference prefix of a switch, encoder or potentiometer"
    if CONNECTOR_LIB.search(lib) or re.match(r"^(J|P|CN|USB|X)\d+$", ref):
        if board.outline.usable and fp.courtyard:
            poly = fp.courtyard_polygon()
            d = min(board.outline.outer.distance(p) for p in poly)
            out = any(not board.outline.outer.contains(p) for p in poly)
            if out or d < 1.0:
                return "external_connector", f"inferred: connector library/reference and its courtyard reaches " \
                                             f"{'past' if out else 'within 1 mm of'} the board edge"
        return "connector", "inferred: connector library or reference prefix"
    return "generic", "no rule"


def export(board_path, variables=None, requirements=None, design_revision=None) -> dict:
    from ..kicad.board import load_board
    b = load_board(board_path)
    ident = b.identity()
    comps = []
    for ref, fp in sorted(b.footprints.items()):
        role, basis = infer_role(b, fp)
        d = fp.as_dict(full=False)
        d["courtyard"] = [[[round(x, 4), round(y, 4)] for x, y in lp.points(0.02)] for lp in fp.courtyard]
        d["mechanical_role"] = role
        d["mechanical_role_basis"] = basis
        comps.append(d)
    doc = {
        "kind": KIND, "schema": SCHEMA, "producer": {"tool": TOOL, "version": __version__}, "created_utc": _now(),
        "design": {"design_revision": design_revision or ident["revision"],
                   "files": [{"path": os.path.abspath(board_path), "sha256": ident["sha256"], "bytes": ident["bytes"],
                              "role": "board"}],
                   "board_identity": {k: ident[k] for k in ("title", "revision", "date", "kicad_series",
                                                            "kicad_format_version", "generator_version",
                                                            "mechanical_fingerprint")},
                   "fingerprint_categories": b.fingerprint()},
        "frame": FRAME,
        "board": {"thickness_mm": b.thickness, "thickness_basis": b.thickness_basis, "outline": b.outline.as_dict(),
                  "holes": [h.as_dict() for h in b.holes]},
        "components": comps,
        "requirements": list(requirements or []),
        "findings": [],
    }
    return doc


def findings_from_result(result: dict) -> dict:
    """The mechanical findings of an mcecad result, keyed to ECAD identities."""
    b = result.get("board", {}).get("identity", {})
    inp = next((i for i in result.get("inputs", []) if i["role"] == "board"), {})
    out = {"kind": KIND, "schema": SCHEMA, "producer": {"tool": TOOL, "version": __version__}, "created_utc": _now(),
           "design": {"design_revision": result.get("project", {}).get("design_revision"),
                      "files": [{"path": inp.get("path"), "sha256": inp.get("sha256"), "bytes": inp.get("bytes"),
                                 "role": "board"}],
                      "board_identity": {k: b.get(k) for k in ("title", "revision", "kicad_series", "mechanical_fingerprint")}},
           "frame": FRAME, "requirements": [], "components": [],
           "result_ref": {"verdict": result.get("verdict"), "status": result.get("status"),
                          "project": result.get("project", {}).get("file"), "created_utc": result.get("created_utc")},
           "findings": []}
    for c in result.get("checks", []):
        for f in c["findings"]:
            loc = f.get("location") or {}
            bxy = loc.get("board_xy_frame")
            out["findings"].append({
                "id": f["id"], "check": f["check"], "verdict": f["verdict"], "title": f["title"],
                "refs": (f.get("subjects") or {}).get("components", []), "holes": (f.get("subjects") or {}).get("holes", []),
                "kicad_xy": None if not bxy else [bxy[0], -bxy[1]], "margin_mm": f.get("margin_mm"),
                "reasons": [r["code"] for r in f["reasons"]], "evidence": (f.get("evidence") or {}).get("class"),
                "action": f.get("action", ""), "missing": f["information"].get("missing", [])})
    return out


def validate(doc: dict) -> list:
    """Structural validation (no external dependency); docs/INTEROP.md and schema/ecad_interchange.schema.json."""
    errs = []
    if doc.get("kind") != KIND:
        errs.append(f"kind must be {KIND!r}")
    if doc.get("schema") != SCHEMA:
        errs.append(f"schema must be {SCHEMA}")
    des = doc.get("design")
    if not isinstance(des, dict):
        errs.append("design is required")
    else:
        files = des.get("files")
        if not isinstance(files, list) or not files:
            errs.append("design.files must list the board file")
        else:
            for i, f in enumerate(files):
                if not isinstance(f, dict) or not re.fullmatch(r"[0-9a-f]{64}", str(f.get("sha256", ""))):
                    errs.append(f"design.files[{i}].sha256 must be a 64-digit lowercase hex SHA-256")
                if f.get("role") not in ("board", "netlist", "schematic", "spec", "requirements", "project", None):
                    errs.append(f"design.files[{i}].role {f.get('role')!r} is not a known role")
    if doc.get("frame", {}).get("name") != FRAME["name"]:
        errs.append(f"frame.name must be {FRAME['name']!r}")
    for i, r in enumerate(doc.get("requirements", [])):
        if r.get("kind") not in REQUIREMENT_KINDS:
            errs.append(f"requirements[{i}].kind {r.get('kind')!r} is not one of {REQUIREMENT_KINDS}")
        if "source" not in r:
            errs.append(f"requirements[{i}] has no source")
        if r.get("kind") in ("external_access", "not_populated", "body_outline", "max_height", "faces") and not r.get("ref"):
            errs.append(f"requirements[{i}] ({r.get('kind')}) needs ref")
    for i, f in enumerate(doc.get("findings", [])):
        if f.get("verdict") not in ("PASS", "FAIL", "INCONCLUSIVE"):
            errs.append(f"findings[{i}].verdict {f.get('verdict')!r}")
    return errs


def same_design(a: dict, b: dict) -> dict:
    """Do two interchange documents (or a document and a Circuitique identity manifest) refer to the same board?"""
    def board_sha(d):
        files = (d.get("design") or {}).get("files") or d.get("files") or []
        return next((f.get("sha256") for f in files if f.get("role") == "board"), None)
    sa, sb = board_sha(a), board_sha(b)
    out = {"board_sha256": [sa, sb], "same_board_file": bool(sa and sa == sb)}
    fa = ((a.get("design") or {}).get("board_identity") or {}).get("mechanical_fingerprint")
    fb = ((b.get("design") or {}).get("board_identity") or {}).get("mechanical_fingerprint")
    if fa and fb:
        out["same_mechanical_content"] = fa == fb
    return out


def to_project(doc: dict, board_rel: str, enclosure_rel: str) -> str:
    """A draft project file from the interchange requirements. Every generated declaration keeps its source; values
    the requirements do not state are left for the engineer (commented)."""
    lines = ["# Draft generated from an ECAD interchange document: review every value before use.",
             "[project]", f'name = "{(doc.get("design") or {}).get("board_identity", {}).get("title", "draft")}"',
             f'design_revision = "{(doc.get("design") or {}).get("design_revision", "")}"', "",
             "[inputs]", f'board = "{board_rel}"', f'enclosure = "{enclosure_rel}"', "", "[registration]",
             'method = "auto"', ""]
    for r in doc.get("requirements", []):
        if r["kind"] == "not_populated":
            lines += [f"[components.{r['ref']}]", "no_body = true", f'basis = "not populated ({r["source"]})"', ""]
    for r in doc.get("requirements", []):
        if r["kind"] == "max_height":
            lines += [f"# {r['ref']} must stay below {r['max_mm']} mm ({r['source']}): see available_height", ""]
    for r in doc.get("requirements", []):
        if r["kind"] == "external_access":
            lines += ["[[connector]]", f'ref = "{r["ref"]}"']
            if r.get("axis"):
                lines.append(f'axis = "{r["axis"]}"')
            else:
                lines.append("# axis = \"+x\"   # not stated: the connector's facing is inferred from the nearest edge")
            if r.get("profile"):
                p = r["profile"]
                lines.append("profile = {" + ", ".join(f'{k} = {json.dumps(v)}' for k, v in p.items()) + "}")
            lines += [f'min_mm = {r.get("min_mm", 0.25)}', f'basis = "{r["source"]}"', ""]
    for r in doc.get("requirements", []):
        if r["kind"] == "keepout":
            lines += ["[checks.keepouts]", "regions = [{name = " + json.dumps(r.get("name", "keepout")) + ", polygon = "
                      + json.dumps(r["polygon"]) + f', max_height_mm = {r.get("max_height_mm", 0.0)}' + "}]", ""]
    return "\n".join(lines) + "\n"


def cli(a) -> int:
    from . import circuitique
    if a.action == "export":
        reqs = []
        if a.requirements:
            src = a.requirements
            if src.endswith((".yaml", ".yml")):
                reqs = circuitique.requirements_from_yaml(src)
            else:
                with open(src) as fh:
                    reqs = json.load(fh).get("requirements", [])
        doc = export(a.path, requirements=reqs)
        errs = validate(doc)
        if errs:
            print("invalid document:", errs)
            return 3
        with open(a.out, "w") as fh:
            json.dump(doc, fh, indent=1)
        roles = {}
        for c in doc["components"]:
            roles.setdefault(c["mechanical_role"], []).append(c["ref"])
        print(f"wrote {a.out}: board {doc['design']['files'][0]['sha256'][:16]}, {len(doc['components'])} components, "
              f"{len(doc['requirements'])} requirements; inferred roles: "
              + "; ".join(f"{k}: {', '.join(v)}" for k, v in sorted(roles.items()) if k != "generic"))
        return 0
    if a.action == "validate":
        with open(a.path) as fh:
            doc = json.load(fh)
        errs = validate(doc)
        print("valid" if not errs else "\n".join(errs))
        return 0 if not errs else 3
    if a.action == "findings":
        with open(a.path) as fh:
            res = json.load(fh)
        doc = findings_from_result(res)
        with open(a.out, "w") as fh:
            json.dump(doc, fh, indent=1)
        n = len(doc["findings"])
        bad = sum(1 for f in doc["findings"] if f["verdict"] != "PASS")
        print(f"wrote {a.out}: {n} findings ({bad} not PASS) for board {doc['design']['files'][0]['sha256'][:16]}")
        return 0
    return 2


def file_sha256(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()
