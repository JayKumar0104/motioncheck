#!/usr/bin/env python3
"""Look for content that must not be in a public tree (standard library only).

  python3 tools/scan_public.py [FOLDER_OR_ZIP] [--terms FILE]        default: this repository

Every file is read; nothing is written. Exit 0 clean, 1 something was found, 2 usage. What is looked for:
  home-path      absolute paths of a home folder, and paths below ~/Developer, ~/Documents, ~/Desktop, ~/Downloads
  temp-path      a session's temporary folder on macOS (/private/var/folders/..., /private/tmp/NAME/...)
  email          e-mail addresses (not those of example domains)
  key            private keys and access tokens
  image-data     text or EXIF blocks in PNG and JPEG files
  step-author    a STEP file whose header names an author, an organisation or a folder
  archive        archives, by suffix and by content, and links
  local-file     environments, caches, compiled files, .DS_Store, .env
  conflict       markers of an unfinished merge
  term           the words of --terms FILE (one regular expression per line, `#` comments): names that only you know to be private. The file
                 itself stays outside the repository.
Accepted findings are listed in tools/scan_exceptions.txt, one per line: KIND | path pattern | text pattern | reason.
"""
from __future__ import annotations

import fnmatch
import os
import re
import struct
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXCEPTIONS = Path(__file__).resolve().with_name("scan_exceptions.txt")
TEXT = [
    ("home-path", re.compile(rb"(?:/Users/|/home/)(?!Shared\b)[A-Za-z0-9._-]+|[A-Za-z]:\\\\?Users\\\\?[A-Za-z0-9._-]+|"
                             rb"(?:~|\$HOME|\$\{HOME\})/(?:Developer|Documents|Desktop|Downloads)\b[^\s\"'`]*")),
    ("temp-path", re.compile(rb"/private/var/folders/[^\s\"'`<>]+|/private/tmp/[A-Za-z0-9._-]+/[^\s\"'`<>]*")),
    ("email", re.compile(rb"(?<![A-Za-z0-9._%+@/-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b")),
    ("key", re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|\bgh[pousr]_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{30,}|"
                       rb"\bxox[abpr]-[A-Za-z0-9-]{10,}|\bsk-[A-Za-z0-9_-]{24,}|\bnpm_[A-Za-z0-9]{30,}")),
    ("conflict", re.compile(rb"^(?:<{7}|>{7}|\|{7})(?: .*)?$", re.M)),
]
EXAMPLE_MAIL = re.compile(rb"@(?:[A-Za-z0-9-]+\.)*(?:example\.(?:com|org|net)|invalid|localhost)$", re.I)
ARCHIVE_SUFFIX = {".zip", ".whl", ".egg", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".zst", ".7z", ".rar", ".jar", ".dmg", ".pkg", ".iso", ".3mf"}
ARCHIVE_MAGIC = (b"PK\x03\x04", b"PK\x05\x06", b"\x1f\x8b", b"BZh", b"\xfd7zXZ\x00", b"7z\xbc\xaf\x27\x1c", b"\x28\xb5\x2f\xfd", b"Rar!\x1a\x07")
LOCAL = {"node_modules", ".venv", "venv", "site-packages", "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache", ".DS_Store", ".env", ".netrc",
         "pyvenv.cfg", ".npmrc", ".idea", ".vscode"}
STEP_NEUTRAL = {b"", b"a", b"o", b"author", b"open cascade", b"unknown", b"none"}


def exceptions():
    out = []
    for n, line in enumerate(EXCEPTIONS.read_text("utf-8").splitlines() if EXCEPTIONS.exists() else [], 1):
        if not line.strip() or line.startswith("#"):
            continue
        f = [x.strip() for x in line.split(" | ")]
        if len(f) != 4 or not f[3]:
            sys.exit(f"{EXCEPTIONS.name}, line {n}: KIND | path pattern | text pattern | reason")
        out.append((f[0], f[1], re.compile(f[2])))
    return out


def png_text(b):
    i = 8
    while i + 8 <= len(b):
        n, t = struct.unpack(">I4s", b[i:i + 8])
        if t in (b"tEXt", b"zTXt", b"iTXt", b"eXIf", b"tIME"):
            yield t.decode() + " " + repr(b[i + 8:i + 8 + min(n, 60)])
        i += 12 + n


def jpeg_text(b):
    i = 2
    while i + 4 <= len(b) and b[i] == 0xFF and b[i + 1] != 0xDA:
        n = struct.unpack(">H", b[i + 2:i + 4])[0]
        if b[i + 1] in (0xE1, 0xED, 0xFE):
            yield f"segment {b[i + 1]:02X} " + repr(b[i + 4:i + 4 + min(n, 60)])
        i += 2 + n


def step_names(b):
    m = re.search(rb"FILE_NAME\s*\(((?:[^;]|\n)*?)\)\s*;", b[:20000])
    if not m:
        return
    f = re.findall(rb"\(\s*((?:'(?:[^']|'')*'\s*,?\s*)*)\)", m[1])          # the two lists: authors, organisations
    for x in f[:2]:
        for w in re.findall(rb"'((?:[^']|'')*)'", x):
            if w.strip().lower() not in STEP_NEUTRAL:
                yield w.decode("latin-1")
    name = re.match(rb"\s*'((?:[^']|'')*)'", m[1])
    if name and (b"/" in name[1] or b"\\" in name[1]):
        yield name[1].decode("latin-1")


def findings(rel, data, terms):
    for part in rel.split("/"):
        if part in LOCAL or part.endswith((".pyc", ".pyo", ".egg-info")):
            yield "local-file", part
    if Path(rel).suffix.lower() in ARCHIVE_SUFFIX or data.startswith(ARCHIVE_MAGIC):
        yield "archive", Path(rel).name
    if data.startswith(b"\x89PNG"):
        for t in png_text(data):
            yield "image-data", t
    elif data.startswith(b"\xff\xd8"):
        for t in jpeg_text(data):
            yield "image-data", t
    if Path(rel).suffix.lower() in (".step", ".stp"):
        for t in step_names(data):
            yield "step-author", t
    for kind, rx in TEXT:
        for m in rx.finditer(data):
            t = m.group(0)
            if kind == "email" and (EXAMPLE_MAIL.search(t) or b"\0" in data[:4096]):
                continue
            yield kind, t.decode("latin-1")
    for rx in terms:
        for where in (rel, data.decode("latin-1")):
            for m in rx.finditer(where):
                yield "term", m.group(0)


def members(top):
    if top.is_file():
        with zipfile.ZipFile(top) as z:
            for i in z.infolist():
                if not i.is_dir():
                    yield i.filename.split("/", 1)[-1], z.read(i)
        return
    for dp, dns, fns in os.walk(top):
        dns[:] = sorted(d for d in dns if d != ".git")
        for d in dns:
            if (Path(dp) / d).is_symlink():
                yield (Path(dp) / d).relative_to(top).as_posix(), None
        for f in sorted(fns):
            p = Path(dp) / f
            yield p.relative_to(top).as_posix(), None if p.is_symlink() else p.read_bytes()


def main(argv):
    args = argv[1:]
    terms = []
    if "--terms" in args:
        i = args.index("--terms")
        terms = [re.compile(x, re.I) for x in Path(args[i + 1]).read_text("utf-8").splitlines() if x.strip() and not x.startswith("#")]
        del args[i:i + 2]
    if len(args) > 1 or any(a.startswith("-") for a in args):
        print(__doc__, file=sys.stderr)
        return 2
    top = Path(args[0]).resolve() if args else ROOT
    accepted, used = exceptions(), set()
    n = bad = 0
    for rel, data in members(top):
        n += 1
        if data is None:
            print(f"archive      {rel}: a link")
            bad += 1
            continue
        for kind, text in findings(rel, data, terms):
            hit = next((k for k, (a, p, t) in enumerate(accepted) if a == kind and fnmatch.fnmatchcase(rel, p) and t.search(text)), None)
            if hit is not None:
                used.add(hit)
                continue
            bad += 1
            if bad <= 100:
                print(f"{kind:12} {rel}: {text[:120]}")
    print(f"scan: {n} files, {bad} findings, {len(used)} of {len(accepted)} accepted exceptions used" + (f", {len(terms)} extra terms" if terms else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
