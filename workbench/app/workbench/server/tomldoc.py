"""TOML documents for requirement authoring (phase12/SPEC.md 1 I6, 2). Lead-owned.

The checker reads TOML with `tomllib` and refuses any key it does not know, so the editor works on the parsed document
(plain dicts and lists) and writes it back as TOML. Two guarantees:

1. **Nothing is dropped silently.** `render(original_text, target)` returns text that re-parses to exactly `target`
   (`tomllib.loads(text) == target`), or raises. Tables, keys and requirements the editor does not understand are part
   of `target` like everything else, so they are written back.
2. **Comments survive where nothing changed.** The original text is split into blocks at its table headers (`[x]`,
   `[[x]]`), each with the comment lines before it. A block of the new document whose header and own content equal an
   original block's is written with the original text, comments included. A changed block keeps the comment lines that
   preceded it when it can be matched by its `id` or `name`. Everything else is written canonically. If the result
   does not re-parse to `target`, the whole document is written canonically instead (and checked again).

Values are TOML 1.0 basic types: str, bool, int, float, list, dict. Dates are not used by either engine.
"""
from __future__ import annotations

import math
import re
import tomllib

from .custody import kind_of

__all__ = ["dumps", "render", "split_blocks", "format_value", "RenderError", "canonical_blocks"]

BARE = re.compile(r"^[A-Za-z0-9_-]+$")
HEADER = re.compile(r"^\s*(\[\[?)\s*([^\[\]#\n]+?)\s*(\]\]?)\s*(#.*)?$")

# Tables written as [section.NAME] headers (one level below these sections); every other nested dict is inline.
NAMED_SECTIONS = {"groups", "datums", "envelopes", "hinges", "seats", "guides", "variables", "derived",
                  "hardware", "joints", "captive_nuts", "cad", "fdm", "selection"}


# Deeper tables written as headers (mcdfma's layout, schema/PROJECT_FORMAT.md); "*" matches any key.
TABLE_PATTERNS = (("cad", "joints", "*"), ("cad", "access", "*"), ("cad", "joints", "*", "features"),
                  ("hardware", "*", "*"), ("joints", "*", "head_seat"), ("joints", "*", "female"),
                  ("joints", "*", "requirements"), ("joints", "*", "corrections"), ("captive_nuts", "*", "*"),
                  ("selection", "*"), ("fdm", "*"))


def _pattern(path):
    for pat in TABLE_PATTERNS:
        if len(pat) == len(path) and all(a == "*" or a == b for a, b in zip(pat, path)):
            return True
    return False


class RenderError(ValueError):
    """The document cannot be written as TOML that re-parses to itself."""


# ------------------------------------------------------------------------------------------------ values

def _key(k):
    if not isinstance(k, str):
        raise RenderError(f"TOML keys are strings, got {k!r}")
    return k if BARE.match(k) else _string(k)


def _string(s):
    out = ['"']
    for ch in s:
        o = ord(ch)
        if ch == '"':
            out.append('\\"')
        elif ch == "\\":
            out.append("\\\\")
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\t":
            out.append("\\t")
        elif ch == "\r":
            out.append("\\r")
        elif o < 0x20 or o == 0x7F:
            out.append(f"\\u{o:04x}")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def _float(x):
    if math.isnan(x) or math.isinf(x):
        raise RenderError(f"non-finite number {x!r} cannot be written (neither engine accepts it)")
    r = repr(float(x))
    if "e" in r or "E" in r:
        mant, exp = r.lower().split("e")
        if "." not in mant:
            mant += ".0"
        return f"{mant}e{exp}"
    return r


def format_value(v):
    """One TOML value on one line (inline tables and arrays)."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return _float(v)
    if isinstance(v, str):
        return _string(v)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(format_value(x) for x in v) + "]"
    if isinstance(v, dict):
        if not v:
            return "{}"
        return "{ " + ", ".join(f"{_key(k)} = {format_value(x)}" for k, x in v.items()) + " }"
    raise RenderError(f"the project file cannot hold {kind_of(v)} here")


# ------------------------------------------------------------------------------------------------ canonical layout

def _is_aot(v):
    return isinstance(v, list) and v and all(isinstance(x, dict) for x in v)


def _as_table(path, value, hint=frozenset()):
    """True when a dict value at `path` is written under its own [header] rather than inline. `hint` holds the paths
    the original text wrote as headers, so their style is kept."""
    if not isinstance(value, dict):
        return False
    if len(path) == 1 or path in hint or _pattern(path):
        return True
    if len(path) == 2 and path[0] in NAMED_SECTIONS:
        return True
    # a dict holding an array of tables or a sub-table must itself be a table
    return any(_is_aot(x) or (isinstance(x, dict) and _as_table(path + (k,), x, hint)) for k, x in value.items())


class Block:
    """One header and its own key/value lines. `path` has the plain keys; `aot` is True for [[...]]."""

    __slots__ = ("path", "aot", "own", "text", "lead", "body", "tail")

    def __init__(self, path, aot, own, text, lead="", body=""):
        self.path, self.aot, self.own, self.text, self.lead, self.body = tuple(path), aot, own, text, lead, body
        self.tail = ""                                                # of the first block: what stands after the last one

    def __repr__(self):
        return f"Block({'.'.join(self.path)}{'[]' if self.aot else ''})"


def canonical_blocks(doc, hint=frozenset()):
    """The target document as an ordered list of canonical Blocks (prelude first, path ())."""
    blocks = []
    top_own = {k: v for k, v in doc.items() if not _as_table((k,), v, hint) and not _is_aot(v)}
    blocks.append(Block((), False, top_own, "".join(f"{_key(k)} = {format_value(v)}\n" for k, v in top_own.items())))

    def emit(path, table, aot):
        own = {k: v for k, v in table.items() if not (_as_table(path + (k,), v, hint) or _is_aot(v))}
        hdr = ".".join(_key(p) for p in path)
        head = f"[[{hdr}]]\n" if aot else f"[{hdr}]\n"
        try:
            body = "".join(f"{_key(k)} = {format_value(v)}\n" for k, v in own.items())
        except RenderError:
            body = None
        # a plain table with no own keys and only sub-tables needs no header line of its own (TOML defines it
        # implicitly), unless it is empty or top-level
        implicit = (not aot and not own and bool(table) and
                    all(_as_table(path + (k,), v, hint) or _is_aot(v) for k, v in table.items()))
        if not implicit:
            blocks.append(Block(path, aot, own, None if body is None else head + body, body=body))
        for k, v in table.items():
            if _is_aot(v):
                for item in v:
                    emit(path + (k,), item, True)
            elif _as_table(path + (k,), v, hint):
                emit(path + (k,), v, False)

    for k, v in doc.items():
        if _is_aot(v):
            for item in v:
                emit((k,), item, True)
        elif _as_table((k,), v, hint):
            emit((k,), v, False)
    return blocks


def dumps(doc):
    """Canonical TOML for `doc`; verified to re-parse to it."""
    blocks = canonical_blocks(doc)
    parts = []
    for i, b in enumerate(blocks):
        if b.text is None:
            raise RenderError(f"a value in [{'.'.join(b.path)}] cannot be written as TOML (non-finite number?)")
        if not b.text:
            continue
        if parts and b.path:
            parts.append("\n")
        parts.append(b.text)
    text = "".join(parts)
    _verify(text, doc)
    return text


def _verify(text, doc):
    try:
        back = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise RenderError(f"internal: the written TOML does not parse ({e})")
    if back != doc:
        raise RenderError("internal: the written TOML does not re-parse to the document")


# ------------------------------------------------------------------------------------------------ original blocks

def _parse_header(line):
    m = HEADER.match(line)
    if not m:
        return None
    opn, raw, cls = m.group(1), m.group(2), m.group(3)
    if len(opn) != len(cls):
        return None
    try:
        probe = tomllib.loads(f"{opn}{raw}{cls}\n")
    except tomllib.TOMLDecodeError:
        return None
    path = []
    cur = probe
    while isinstance(cur, (dict, list)):
        if isinstance(cur, list):
            cur = cur[-1] if cur else None
            continue
        if not cur:
            break
        k = next(iter(cur))
        path.append(k)
        cur = cur[k]
    return tuple(path), len(opn) == 2


def split_blocks(text):
    """Original text -> [Block] (prelude first). Each block's `lead` is the run of comment and blank lines just before
    its header (they travel with it); `own` is its own content as parsed. Returns None when the text cannot be split
    safely (a header-like line inside a multi-line string or array)."""
    lines = text.splitlines(keepends=True)
    heads = []
    for i, ln in enumerate(lines):
        h = _parse_header(ln)
        if h is not None:
            heads.append((i, h))
    bounds = [0] + [i for i, _ in heads] + [len(lines)]
    chunks = ["".join(lines[bounds[j]:bounds[j + 1]]) for j in range(len(bounds) - 1)]
    # move trailing comment/blank lines of each chunk to the next block's lead
    leads = [""] * len(chunks)
    for j in range(len(chunks) - 1):
        cl = chunks[j].splitlines(keepends=True)
        k = len(cl)
        while k > (1 if j > 0 else 0) and (not cl[k - 1].strip() or cl[k - 1].lstrip().startswith("#")):
            k -= 1
        leads[j + 1] = "".join(cl[k:])
        chunks[j] = "".join(cl[:k])
    # the same run at the very end of the file belongs to no header: it is the tail of the document (`tail` of the first block), and stays there whatever happens to the last block
    cl = chunks[-1].splitlines(keepends=True)
    k = len(cl)
    while k > (1 if len(chunks) > 1 else 0) and (not cl[k - 1].strip() or cl[k - 1].lstrip().startswith("#")):
        k -= 1
    tail = "".join(cl[k:]) if k else ""                                # (a file of nothing but comments: they are its beginning)
    if tail:
        chunks[-1] = "".join(cl[:k])
    blocks = []
    try:
        pre = tomllib.loads(chunks[0])
    except tomllib.TOMLDecodeError:
        return None
    blocks.append(Block((), False, pre, chunks[0]))
    blocks[0].tail = tail
    for j, (_, (path, aot)) in enumerate(heads, start=1):
        body = chunks[j]
        try:
            parsed = tomllib.loads(body)
        except tomllib.TOMLDecodeError:
            return None
        cur = parsed
        for p in path:
            cur = cur[p]
            if isinstance(cur, list):
                cur = cur[-1]
        own = dict(cur)
        blocks.append(Block(path, aot, own, body, lead=leads[j],
                            body="".join(body.splitlines(keepends=True)[1:])))
    return blocks


def _ident(own):
    for k in ("id", "name"):
        v = own.get(k)
        if isinstance(v, str):
            return (k, v)
    return None


def render(original_text, doc):
    """TOML text for `doc`, keeping the original text and order of every unchanged block (see module docstring).
    Returns (text, mode) with mode "preserved" or "canonical". Raises RenderError if neither re-parses to `doc`."""
    if not original_text:
        return dumps(doc), "canonical"
    orig = split_blocks(original_text)
    if orig is None:
        return dumps(doc), "canonical"
    hint = frozenset(b.path for b in orig[1:] if not b.aot and len(b.path) >= 2)
    target = canonical_blocks(doc, hint)
    used = {0}
    match = [None] * len(target)          # target index -> (original index, "exact" | "ident")
    for i, tb in enumerate(target[1:], start=1):
        for j, ob in enumerate(orig):
            if j not in used and ob.path == tb.path and ob.aot == tb.aot and ob.own == tb.own:
                match[i] = (j, "exact")
                used.add(j)
                break
    for i, tb in enumerate(target[1:], start=1):
        if match[i] is not None:
            continue
        ident = _ident(tb.own)
        if ident is None:
            continue
        for j, ob in enumerate(orig):
            if j not in used and ob.path == tb.path and ob.aot == tb.aot and _ident(ob.own) == ident:
                match[i] = (j, "ident")
                used.add(j)
                break
    # order: matched blocks at their original position; a new block right after the block before it
    keys = []
    last = -1
    for i, tb in enumerate(target):
        if i == 0:
            keys.append((-2, 0, 0))
            continue
        if match[i] is not None:
            last = match[i][0]
            keys.append((last, 0, i))
        else:
            keys.append((last, 1, i))
    pre = orig[0]
    if pre.own == target[0].own:
        head = pre.text
    else:
        head = "".join(ln for ln in pre.text.splitlines(keepends=True)
                       if ln.lstrip().startswith("#") or not ln.strip()) + target[0].text
    out = [head]
    for _, i in sorted((k, i) for i, k in enumerate(keys) if i > 0):
        tb = target[i]
        m = match[i]
        if m is not None and m[1] == "exact":
            ob = orig[m[0]]
            out.append(ob.lead + ob.text)
        elif tb.text is None:
            raise RenderError(f"a value in [{'.'.join(tb.path)}] cannot be written as TOML (non-finite number?)")
        elif m is not None:
            out.append((orig[m[0]].lead or "\n") + tb.text)
        else:
            out.append("\n" + tb.text)
    text = "".join(out)
    if orig[0].tail:                                                   # the user's own words at the end of the file
        text += ("" if not text or text.endswith("\n") else "\n") + orig[0].tail
    if not text.endswith("\n"):
        text += "\n"
    try:
        _verify(text, doc)
        return text, "preserved"
    except RenderError:
        return dumps(doc), "canonical"
