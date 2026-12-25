"""Stack files, editor model, authority policy and calculation records (phase13/SPEC.md S4-S6). Lead-owned.

A project folder holds its stacks in `stacks/<id>.stack.toml`; saves keep the previous text in `history/`; records go
to `results/<stamp>-stack-<id>.json` and are never overwritten. The screen always shows a recomputation of the file on
disk (J3); a record is compared with it and reported as matches / STALE / FOREIGN.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import secrets
import shutil
import tomllib
import uuid
from fractions import Fraction
from pathlib import Path

from . import grammar, solve, verify

PKG = Path(__file__).resolve().parent
POLICY_PATH = PKG.parent / "stack_status.json"
CALC_VERSION = "1.0.0"
RECORD_SCHEMA = "motioncheck.stack-record/1"
POLICY_SCHEMA = "motioncheck.stack-authority/1"
POLICY_KEYS = {"schema", "capability", "rc5_release_code", "authority", "reviewer", "reviewed_at",
               "calculator_source_sha256", "basis", "never", "note"}
SUFFIX = ".stack.toml"


class StackError(ValueError):
    def __init__(self, message, code="stack_error"):
        super().__init__(message)
        self.code = code


# ------------------------------------------------------------------------------------------------ identities

def _sha(b):
    return hashlib.sha256(b).hexdigest()


def source_sha256():
    """Hash of the calculator itself (every .py file of this package, by name and bytes)."""
    h = hashlib.sha256()
    for p in sorted(PKG.glob("*.py")):
        h.update(p.name.encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()


def authority():
    """Fail closed (SPEC S4): only an exact, well-formed ENABLED record bound to this calculator's hash enables."""
    out = {"enabled": False, "state": "DISABLED_PENDING_REVIEW", "policy_path": str(POLICY_PATH),
           "policy_sha256": None, "label": "Calculation only \u00b7 verification authority disabled pending review",
           "reason": None, "capability": "stack.affine"}
    try:
        raw = POLICY_PATH.read_bytes()
        out["policy_sha256"] = _sha(raw)
        pol = json.loads(raw)
    except (OSError, ValueError) as e:
        out["reason"] = f"policy unreadable: {e}"
        return out
    if not isinstance(pol, dict) or pol.get("schema") != POLICY_SCHEMA or set(pol) - POLICY_KEYS:
        out["reason"] = "policy malformed (schema or unknown keys)"
        return out
    state = pol.get("authority")
    out["state"] = state if state in ("ENABLED", "DISABLED_PENDING_REVIEW") else "DISABLED_UNRECOGNISED_VALUE"
    out["basis"] = pol.get("basis")
    out["never"] = pol.get("never") or []
    if pol.get("authority") != "ENABLED":
        out["reason"] = pol.get("basis") or "authority not enabled"
        return out
    if not (isinstance(pol.get("reviewer"), str) and pol["reviewer"].strip()
            and isinstance(pol.get("reviewed_at"), str) and pol["reviewed_at"].strip()):
        out["reason"] = "ENABLED without a reviewer and review date: treated as disabled"
        out["state"] = "DISABLED_INCOMPLETE_POLICY"
        return out
    if pol.get("calculator_source_sha256") != source_sha256():
        out["reason"] = "ENABLED for a different calculator build: treated as disabled"
        out["state"] = "DISABLED_HASH_MISMATCH"
        return out
    out.update(enabled=True, state="ENABLED", reason=None,
               label=f"Verified calculation (restricted scope) \u00b7 reviewed by {pol['reviewer']}")
    return out


# ------------------------------------------------------------------------------------------------ numbers to JSON

def dec(fr: Fraction):
    """Exact decimal text when the expansion terminates, else None."""
    n, d = fr.numerator, fr.denominator
    k2 = k5 = 0
    while d % 2 == 0:
        d //= 2
        k2 += 1
    while d % 5 == 0:
        d //= 5
        k5 += 1
    if d != 1:
        return None
    k = max(k2, k5)
    scaled = abs(n) * (10 ** k) // fr.denominator
    s = str(scaled).rjust(k + 1, "0")
    txt = (s[:-k] + "." + s[-k:]).rstrip("0").rstrip(".") if k else s
    return ("-" if n < 0 else "") + txt


def num(fr):
    if fr is None:
        return None
    d = dec(fr)
    approx = d if d is not None else f"{float(fr):.12g}"
    return {"exact": f"{fr.numerator}/{fr.denominator}", "decimal": approx, "terminating": d is not None}


def _src(s):
    return s.to_json() if s is not None else None


def result_json(r):
    dims = []
    for row in r["dimensions"]:
        dims.append({
            "name": row["name"], "title": row["title"], "net_coefficient": num(row["net"]),
            "nominal": num(row["nominal"]), "lower": num(row["lower"]), "upper": num(row["upper"]),
            "effective_lower": num(row["eff_lower"]), "effective_upper": num(row["eff_upper"]),
            "widened": row["widened"], "text": row["text"], "cancelled": row["cancelled"],
            "active": row["active"], "active_value": num(row["active_value"]),
            "contribution": num(row["contribution"]), "shift_from_nominal": num(row["shift"]),
            "span": num(row["span"]), "share": num(row["share"]), "margin_sensitivity": num(row["sensitivity"]),
            "source_lower": _src(row["source_lower"]), "source_upper": _src(row["source_upper"]),
            "shared_source": row["shared_source"],
            "active_source": _src(row.get("active_source")),
        })
    return {"id": r["id"], "kind": r["kind"], "limit": num(r["limit"]), "band": num(r["band"]),
            "constant": num(r["constant"]), "worst": num(r["worst"]), "best": num(r["best"]),
            "nominal": num(r["nominal"]), "margin": num(r["margin"]), "nominal_margin": num(r["nominal_margin"]),
            "outcome": r["outcome"], "band_outcome": r["band_outcome"], "assumptions": r["assumptions"],
            "witness": {k: num(v) for k, v in r["witness"].items()}, "dimensions": dims,
            "controlling": r["controlling"], "cancelled": r["cancelled"], "total_span": num(r["total_span"])}


OUTCOME_WORDS = {"clears": "Worst case clears the limit (margin \u2265 +\u03b4)",
                 "violates": "Worst case violates the limit (margin < \u2212\u03b4)",
                 "open_band": "Open: the worst-case margin is within \u00b1\u03b4 of the limit",
                 "open_assumption": "Open: the worst case depends on an unverified assumption"}


def compute(text, stem=None):
    """Read, evaluate and independently verify. The outcome is withheld unless the verifier agrees (S3)."""
    si, problems = grammar.read(text, stem=stem)
    out = {"problems": problems, "valid": si is not None, "result": None, "verification": None,
           "authority": authority(), "calculator": {"version": CALC_VERSION, "source_sha256": source_sha256()},
           "input_sha256": _sha(text.encode("utf-8")) if isinstance(text, str) else None,
           "expression": None, "outcome_text": None, "withheld": None}
    if si is None:
        return out
    r = solve.evaluate(si)
    v = verify.verify(text, r)
    out["verification"] = v
    out["expression"] = expression(si)
    rj = result_json(r)
    if v["status"] != "agrees":
        rj["outcome"] = None
        rj["band_outcome"] = None                 # lane Q D5: no outcome-bearing field survives a withheld result
        out["withheld"] = ("verifier disagreement: " if v["status"] == "disagrees" else "verification refused: ") \
            + (v.get("reason") or "")
        if v["status"] == "disagrees":            # a disagreement withholds the numbers too, not only the outcome
            for k in ("worst", "margin", "best", "nominal_margin"):
                rj[k] = None
            rj["witness"] = {}
            for d in rj["dimensions"]:
                for k in ("active_value", "contribution", "shift_from_nominal"):
                    d[k] = None
    else:
        out["outcome_text"] = OUTCOME_WORDS[rj["outcome"]]
    out["result"] = rj
    return out


def expression(si):
    parts = []
    for t in si.terms:
        if t.dimension is not None:
            c = t.coefficient
            sign = "-" if c < 0 else "+"
            mag = abs(c)
            cs = "" if mag == 1 else (f"{dec(mag)}\u00b7" if dec(mag) is not None else f"({mag})\u00b7")
            parts.append(f"{sign} {cs}{t.dimension}")
        else:
            k = t.constant_mm
            parts.append(f"{'-' if k < 0 else '+'} {dec(abs(k)) or abs(k)} mm")
    s = " ".join(parts)
    s = s[2:] if s.startswith("+ ") else ("\u2212" + s[2:] if s.startswith("- ") else s)
    rel = "\u2265" if si.kind == "min" else "\u2264"
    return f"{s} {rel} {si.limit_text.strip()}"


# ------------------------------------------------------------------------------------------------ model <-> text

_BARE = re.compile(r"^[A-Za-z0-9_-]+$")


def _q(s):
    t = json.dumps(str(s), ensure_ascii=False).replace("\x7f", "\\u007f")
    return t


def _key(k):
    return k if _BARE.match(k) else _q(k)


def _inline(src):
    items = []
    for k in ("kind", "ref", "revision", "uncertainty"):
        v = src.get(k)
        if v is not None and v != "":
            items.append(f"{k} = {_q(v)}")
    for k, v in src.items():
        if k not in ("kind", "ref", "revision", "uncertainty") and v is not None:
            items.append(f"{_key(k)} = {_q(v)}")
    return "{ " + ", ".join(items) + " }"


def _put(lines, key, v):
    if v is None or v == "":
        return
    if isinstance(v, dict):
        lines.append(f"{_key(key)} = {_inline(v)}")
    else:
        lines.append(f"{_key(key)} = {_q(v)}")


def render(model):
    """Editor model -> canonical stack TOML. Writes exactly the entered strings; never fills a value in."""
    if not isinstance(model, dict):
        raise StackError("model must be an object", "bad_model")
    L = ["# MotionCheck tolerance stack (restricted calculation). Written by the Workbench.",
         "# Every length is text with its unit. Edit in the Workbench or by hand; the calculator reads it strictly.",
         f"schema = {_q(model.get('schema') or grammar.SCHEMA)}", "", "[stack]"]
    st = model.get("stack") or {}
    for k in ("id", "title", "band", "variables", "note"):
        _put(L, k, st.get(k))
    L += ["", "[requirement]"]
    rq = model.get("requirement") or {}
    for k in ("kind", "limit", "source"):
        _put(L, k, rq.get(k))
    for d in model.get("dimensions") or []:
        name = d.get("name") or ""
        L += ["", f"[dimensions.{_key(name) if name else _q('')}]"]
        for k in ("title", "nominal", "lower", "upper", "source", "source_lower", "source_upper", "note"):
            _put(L, k, d.get(k))
    for t in model.get("terms") or []:
        L += ["", "[[term]]"]
        for k in ("dimension", "coefficient", "constant", "source", "note"):
            _put(L, k, t.get(k))
    return "\n".join(L) + "\n"


def _s(v):
    if v is None:
        return None
    if isinstance(v, str):
        return v
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


def _src_model(v):
    if not isinstance(v, dict):
        return None
    return {k: _s(x) for k, x in v.items()}


def model_from_text(text):
    """A lenient editor model of any TOML text (invalid stacks included, so their problems can be fixed)."""
    try:
        d = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return None
    st = d.get("stack") if isinstance(d.get("stack"), dict) else {}
    rq = d.get("requirement") if isinstance(d.get("requirement"), dict) else {}
    m = {"schema": _s(d.get("schema")),
         "stack": {k: _s(st.get(k)) for k in ("id", "title", "band", "variables", "note") if k in st},
         "requirement": {"kind": _s(rq.get("kind")), "limit": _s(rq.get("limit")),
                         "source": _src_model(rq.get("source"))},
         "dimensions": [], "terms": []}
    dd = d.get("dimensions") if isinstance(d.get("dimensions"), dict) else {}
    for name, v in dd.items():
        if not isinstance(v, dict):
            continue
        m["dimensions"].append({"name": name, **{k: (_src_model(v.get(k)) if k.startswith("source") else _s(v.get(k)))
                                                 for k in ("title", "nominal", "lower", "upper", "source",
                                                           "source_lower", "source_upper", "note") if k in v}})
    for t in d.get("term") or []:
        if isinstance(t, dict):
            m["terms"].append({k: (_src_model(x) if k == "source" else _s(x)) for k, x in t.items()})
    return m


def _norm(m):
    """Drop empty values (and UI-only keys starting with _) so a model and its re-read compare equal."""
    if isinstance(m, dict):
        return {k: _norm(v) for k, v in m.items()
                if v is not None and v != "" and v != {} and v != [] and not str(k).startswith("_")}
    if isinstance(m, list):
        return [_norm(x) for x in m]
    return m


# ------------------------------------------------------------------------------------------------ files

def _stamp():
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def _write_atomic(path, text):
    path = Path(path)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    os.replace(tmp, path)


def stack_path(folder, sid):
    if not grammar.NAME_RE.match(sid or ""):
        raise StackError("a stack id is lower-case letters, digits and _ (starting with a letter)", "bad_name")
    return Path(folder) / "stacks" / f"{sid}{SUFFIX}"


def _stem(path):
    n = Path(path).name
    return n[: -len(SUFFIX)] if n.endswith(SUFFIX) else None


def folder_of(path):
    p = Path(path).resolve()
    if p.parent.name != "stacks" or not p.name.endswith(SUFFIX):
        raise StackError(f"a stack file lives in <project folder>/stacks/<id>{SUFFIX}", "bad_path")
    return p.parent.parent


def has_comments(text):
    return any(line.lstrip().startswith("#") for line in text.splitlines()[2:])


def list_stacks(folder):
    folder = Path(folder)
    sd = folder / "stacks"
    out = {"folder": str(folder), "stacks_dir": str(sd), "exists": sd.is_dir(), "stacks": [],
           "authority": authority()}
    if not sd.is_dir():
        return out
    for p in sorted(sd.glob(f"*{SUFFIX}")):
        try:
            text = p.read_text("utf-8")
        except OSError as e:
            out["stacks"].append({"path": str(p), "id": _stem(p), "error": str(e)})
            continue
        c = compute(text, stem=_stem(p))
        r = c["result"]
        title = ((model_from_text(text) or {}).get("stack") or {}).get("title")
        out["stacks"].append({"path": str(p), "id": _stem(p), "title": title, "valid": c["valid"],
                              "problems": len(c["problems"]), "outcome": r["outcome"] if r and not c.get("withheld") else None,
                              # Phase 14 (rc6 corner budget): no number is listed when the outcome is withheld
                              "margin": r["margin"] if r and not c.get("withheld") else None, "verification":
                                  (c["verification"] or {}).get("status")})
    return out


def doc(path):
    p = Path(path)
    blob = p.read_bytes()
    text = blob.decode("utf-8")
    c = compute(text, stem=_stem(p))
    return {"path": str(p), "folder": str(folder_of(p)), "sha256": _sha(blob), "text": text,
            "model": model_from_text(text), "comments": has_comments(text), "compute": c,
            "record": latest_record(p, text)}


def compute_model(model, path=None):
    text = render(model)
    c = compute(text, stem=_stem(path) if path else (model.get("stack") or {}).get("id"))
    c["text"] = text
    return c


def _key_paths(obj, prefix=""):
    out = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            q = f"{prefix}.{k}" if prefix else str(k)
            out.add(q)
            out |= _key_paths(v, q)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out |= _key_paths(v, f"{prefix}[{i}]")
    return out


def _unparseable(text):
    import tomllib
    try:
        tomllib.loads(text)
        return False
    except (tomllib.TOMLDecodeError, ValueError):
        return True


def dropped_keys(old_text, new_text):
    """Key paths present in the file on disk that the text about to be written would lose (rc6 K4)."""
    import tomllib
    try:
        old = tomllib.loads(old_text)
    except (tomllib.TOMLDecodeError, ValueError):
        return []
    try:
        new = tomllib.loads(new_text)
    except (tomllib.TOMLDecodeError, ValueError):
        return sorted(_key_paths(old))
    return sorted(_key_paths(old) - _key_paths(new))


def save(path, model, base_sha256=None, repair_drop=None):
    p = Path(path)
    folder = folder_of(p)
    text = render(model)
    back = model_from_text(text)
    if _norm(back) != _norm({**model, "schema": model.get("schema") or grammar.SCHEMA}):
        raise StackError("the written text would not read back as the edited stack (refused, nothing written)",
                         "roundtrip")
    if p.exists():
        cur = p.read_bytes()
        if base_sha256 is None:
            raise StackError("the stack exists: send the hash of the version you edited (base_sha256) to overwrite it",
                             "conflict")                                          # lane Q D11
        if _sha(cur) != base_sha256:
            raise StackError("the file changed on disk since it was opened; reload it before saving", "conflict")
        # Phase 14 (rc6 K4): never drop content silently. Keys on disk that the edited model does not carry (for
        # example an unsupported `approved` field) are written away only when the request lists exactly those keys
        # as an explicit, visible repair.
        cur_text = cur.decode("utf-8", "replace")
        if _unparseable(cur_text) and list(repair_drop or []) != ["*"]:
            # audit B05: content the editor cannot even read is never rewritten silently
            raise StackError("the file on disk is not valid TOML: saving would replace it entirely (refused, nothing "
                             "written; review the repair and confirm a full rewrite explicitly)", "would_drop_keys")
        lost = dropped_keys(cur_text, text)
        if lost and sorted(repair_drop or []) != lost and list(repair_drop or []) != ["*"]:
            raise StackError("saving would remove content the editor does not support: " + ", ".join(lost) +
                             " (refused, nothing written; review the repair and confirm it explicitly)",
                             "would_drop_keys")
        h = folder / "history"
        h.mkdir(exist_ok=True)
        shutil.copy2(p, h / f"{p.name[: -len(SUFFIX)]}.{_stamp()}{SUFFIX}")
    elif base_sha256 is not None:
        raise StackError("the file no longer exists on disk", "conflict")
    p.parent.mkdir(parents=True, exist_ok=True)
    _write_atomic(p, text)
    return doc(p)


def new_stack(folder, sid, title, unit="mm"):
    p = stack_path(folder, sid)
    if p.exists():
        raise StackError(f"{p.name} already exists", "exists")
    if not isinstance(title, str) or not title.strip():
        raise StackError("a title is required", "missing_title")
    model = {"schema": grammar.SCHEMA,
             "stack": {"id": sid, "title": title.strip(), "band": f"0.005 {unit}" if unit == "mm" else None,
                       "variables": "independent"},
             "requirement": {"kind": "min", "limit": None, "source": None}, "dimensions": [], "terms": []}
    p.parent.mkdir(parents=True, exist_ok=True)
    _write_atomic(p, render(model))
    return doc(p)


def delete(path):
    p = Path(path)
    folder = folder_of(p)
    if not p.exists():
        raise StackError("no such stack file", "not_found")
    h = folder / "history"
    h.mkdir(exist_ok=True)
    dest = h / f"{p.name[: -len(SUFFIX)]}.deleted.{_stamp()}{SUFFIX}"
    shutil.move(str(p), dest)
    return {"deleted": str(p), "kept_as": str(dest)}


# ------------------------------------------------------------------------------------------------ records (S5)

def record(path):
    p = Path(path)
    folder = folder_of(p)
    blob = p.read_bytes()
    text = blob.decode("utf-8")
    c = compute(text, stem=_stem(p))
    if not c["valid"]:
        raise StackError("the stack has problems; fix them before recording a calculation", "invalid")
    res = folder / "results"
    res.mkdir(exist_ok=True)
    sid = _stem(p)
    rec = {"schema": RECORD_SCHEMA, "kind": "stack_calculation", "nonce": uuid.uuid4().hex,
           "created_at": _dt.datetime.now(_dt.timezone.utc).isoformat(),
           "input": {"path": str(p), "sha256": _sha(blob), "text": text},
           "calculator": c["calculator"],
           "policy": {"sha256": c["authority"]["policy_sha256"], "state": c["authority"]["state"],
                      "enabled": c["authority"]["enabled"]},
           "verification": c["verification"], "result": c["result"], "withheld": c["withheld"],
           "not_claimed": list(NOT_CLAIMED)}
    dest = res / f"{_stamp()}-stack-{sid}.json"
    with open(dest, "x", encoding="utf-8") as fh:
        json.dump(rec, fh, indent=1, ensure_ascii=False)
    _sign_record(dest, rec)                                          # Phase 14 (audit A08): any edit -> FOREIGN
    return {"record": str(dest), "status": latest_record(p, text)}


SIGNED_RECORD_SCHEMA = "motioncheck.workbench-stack-record/1"
RECORD_KEYS = {"schema", "kind", "nonce", "created_at", "input", "calculator", "policy", "verification", "result",
               "withheld", "not_claimed"}
NOT_CLAIMED = ["engineering verification (authority disabled pending review)", "project verdict", "verified fix",
               "purchasing", "manufacturing approval", "export authorization"]


def _canon(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _record_mac(rec):
    from .. import provenance
    return provenance._mac({"schema": SIGNED_RECORD_SCHEMA, "record_sha256": _sha(_canon(rec).encode("utf-8"))})


def _sign_record(dest, rec):
    """The record's canonical content (not its whitespace) is signed under this installation's key."""
    side = Path(str(dest) + ".sig.json")
    side.write_text(json.dumps({"schema": SIGNED_RECORD_SCHEMA, "hmac": _record_mac(rec)}))


def _verify_record(rp, rec):
    try:
        side = json.loads(Path(str(rp) + ".sig.json").read_text("utf-8"))
        import hmac as _hmac
        return (isinstance(side, dict) and side.get("schema") == SIGNED_RECORD_SCHEMA
                and isinstance(side.get("hmac"), str) and _hmac.compare_digest(side["hmac"], _record_mac(rec)))
    except (OSError, ValueError, TypeError):
        return False


def latest_record(path, text=None):
    p = Path(path)
    try:
        folder = folder_of(p)
    except StackError:
        return None
    sid = _stem(p)
    res = folder / "results"
    if not res.is_dir():
        return None
    recs = sorted(x for x in res.glob(f"*-stack-{sid}.json") if not x.name.endswith(".sig.json"))
    if not recs:
        return None
    rp = recs[-1]
    try:
        raw = rp.read_bytes()
        rec = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError) as e:
        return {"path": str(rp), "status": "FOREIGN", "why": f"unreadable record: {e}"}
    if not isinstance(rec, dict) or not all(isinstance(rec.get(k), dict) for k in ("input", "calculator", "policy")):
        return {"path": str(rp), "status": "FOREIGN", "why": "not a stack calculation record (wrong structure)"}
    if not _verify_record(rp, rec):
        return {"path": str(rp), "status": "FOREIGN", "why": "not recorded by this Workbench, or edited after it was "
                                                             "recorded (no valid signature)"}
    if set(rec) != RECORD_KEYS or rec.get("kind") != "stack_calculation" or rec.get("not_claimed") != NOT_CLAIMED:
        return {"path": str(rp), "status": "FOREIGN", "why": "the record's fields are not exactly a calculation record's"}
    if text is None:
        text = p.read_text("utf-8")
    cur = _sha(text.encode("utf-8"))
    why = []
    status = "matches"
    if not isinstance(rec, dict) or rec.get("schema") != RECORD_SCHEMA:
        return {"path": str(rp), "status": "FOREIGN", "why": "not a stack calculation record"}
    inp = rec.get("input") or {}
    if Path(str(inp.get("path"))).resolve() != p.resolve():
        status, why = "FOREIGN", why + ["recorded for another file"]
    if (rec.get("calculator") or {}).get("source_sha256") != source_sha256():
        status, why = "FOREIGN", why + ["recorded by another calculator build"]
    if (rec.get("policy") or {}).get("sha256") != authority()["policy_sha256"]:
        status, why = "FOREIGN", why + ["recorded under another authority policy"]
    if status == "matches" and inp.get("sha256") != cur:
        status, why = "STALE", ["the stack changed since this calculation was recorded"]
    if status == "matches" and _sha(str(inp.get("text", "")).encode("utf-8")) != inp.get("sha256"):
        status, why = "FOREIGN", ["the record's text does not match its own hash"]
    if status == "matches":
        # phase13/ERRATA.md P13-E4 and Phase 14 (rc6 K3): "matches" is a whole-record claim. Every meaningful field
        # (the complete result, verification, withheld outcome, calculator identity, the policy the record claims and
        # the input text) must equal a fresh recomputation of the same input under the current policy; any edited
        # field (a nominal, a claimed ENABLED policy) makes the record FOREIGN.
        cur_c = compute(text, stem=_stem(p))
        auth = authority()
        want = {"result": cur_c.get("result"), "verification": cur_c.get("verification"),
                "withheld": cur_c.get("withheld"), "calculator": cur_c.get("calculator"),
                "policy": {"sha256": auth["policy_sha256"], "state": auth["state"], "enabled": auth["enabled"]}}
        diff = [k for k, v in want.items() if _canon(rec.get(k)) != _canon(v)]      # type-strict (0 is not false)
        if str(inp.get("text", "")) != text:
            diff.append("input.text")
        if diff:
            status, why = "FOREIGN", ["the record differs from a recomputation of the same input in: " + ", ".join(diff)]
    return {"path": str(rp), "status": status, "why": "; ".join(why) or None, "created_at": rec.get("created_at"),
            "nonce": rec.get("nonce"), "recorded_margin": (rec.get("result") or {}).get("margin"),
            "recorded_outcome": (rec.get("result") or {}).get("outcome"), "count": len(recs)}
