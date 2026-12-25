"""Resolve KiCad 3D model references to files.

KiCad writes model paths with path variables (``${KICAD10_3DMODEL_DIR}/...``, ``${KIPRJMOD}/...``), as absolute paths, or
relative to the project. Resolution order, recorded with every result:

1. variables given in the project file (``[inputs.paths]``) or on the command line;
2. variables in the process environment;
3. variables configured in KiCad's ``kicad_common.json`` (read only);
4. KiCad's installed library for ``KICADn_3DMODEL_DIR`` / ``KISYS3DMOD`` (standard install locations);
5. ``KIPRJMOD`` = the board's folder; a relative path is tried against the board's folder.

A VRML (``.wrl``) reference is substituted by a STEP file of the same name when one exists (as KiCad's STEP exporter
does with ``--subst-models``); a VRML file alone gives no B-rep and is reported as ``vrml_only``. Embedded models
(``kicad-embed://``) are reported as ``embedded_unsupported``. None of these outcomes is ever treated as empty space.
"""
from __future__ import annotations

import glob
import json
import os
import platform
import re
from dataclasses import dataclass

VAR = re.compile(r"\$\{([A-Za-z0-9_]+)\}|\$\(([A-Za-z0-9_]+)\)")
STEP_EXT = (".step", ".stp", ".stpz", ".step.gz", ".stp.gz", ".igs", ".iges")

INSTALL_DIRS = [
    "/Applications/KiCad/KiCad.app/Contents/SharedSupport/3dmodels",
    "/usr/share/kicad/3dmodels",
    "/usr/local/share/kicad/3dmodels",
    "C:/Program Files/KiCad/10.0/share/kicad/3dmodels",
    "C:/Program Files/KiCad/9.0/share/kicad/3dmodels",
    "C:/Program Files/KiCad/8.0/share/kicad/3dmodels",
]


@dataclass
class Resolution:
    status: str            # resolved | substituted | vrml_only | not_found | unresolved_variable | embedded_unsupported
    file: str | None
    basis: str

    def as_dict(self):
        return {"status": self.status, "file": self.file, "basis": self.basis}


def kicad_config_vars() -> dict:
    """Path variables from KiCad's user configuration (newest version folder), read only."""
    home = os.path.expanduser("~")
    roots = [os.path.join(home, "Library", "Preferences", "kicad"), os.path.join(home, ".config", "kicad"),
             os.path.join(os.environ.get("APPDATA", ""), "kicad")]
    out = {}
    for root in roots:
        for cfg in sorted(glob.glob(os.path.join(root, "*", "kicad_common.json")),
                          key=lambda p: [int(x) if x.isdigit() else 0 for x in re.split(r"[./]", os.path.basename(os.path.dirname(p)))]):
            try:
                with open(cfg, encoding="utf-8") as fh:
                    data = json.load(fh)
            except (OSError, ValueError):
                continue
            env = (data.get("environment") or {}).get("vars") or {}
            if isinstance(env, dict):
                for k, v in env.items():
                    if isinstance(v, str) and v:
                        out[k] = v
    return out


class Resolver:
    def __init__(self, board_path: str, variables: dict | None = None, use_kicad_config=True, use_install=True):
        self.board_dir = os.path.dirname(os.path.abspath(board_path))
        self.vars = {}
        self.sources = {}
        if use_install:
            inst = next((d for d in INSTALL_DIRS if os.path.isdir(d)), None)
            if inst:
                for n in range(6, 12):
                    self._set(f"KICAD{n}_3DMODEL_DIR", inst, "KiCad installation")
                self._set("KISYS3DMOD", inst, "KiCad installation")
        if use_kicad_config:
            for k, v in kicad_config_vars().items():
                self._set(k, v, "kicad_common.json")
        for k, v in os.environ.items():
            if k.startswith("KICAD") or k in ("KISYS3DMOD", "KIPRJMOD"):
                self._set(k, v, "environment")
        self._set("KIPRJMOD", self.board_dir, "board folder")
        for k, v in (variables or {}).items():
            self._set(k, os.path.expanduser(v), "project file")

    def _set(self, k, v, src):
        self.vars[k] = v
        self.sources[k] = src

    def expand(self, path: str):
        missing = []

        def rep(m):
            name = m.group(1) or m.group(2)
            if name in self.vars:
                return self.vars[name]
            missing.append(name)
            return m.group(0)
        out = VAR.sub(rep, path)
        return out, missing

    def resolve(self, raw: str) -> Resolution:
        if not raw:
            return Resolution("not_found", None, "empty model path")
        if raw.startswith("kicad-embed://"):
            return Resolution("embedded_unsupported", None, "model embedded in the board file (not extracted)")
        path, missing = self.expand(raw)
        if missing:
            return Resolution("unresolved_variable", None, f"path variable(s) not defined: {', '.join(missing)}")
        path = path.replace("\\", "/")
        cands = [path] if os.path.isabs(path) else [os.path.join(self.board_dir, path)]
        used = [m.group(1) or m.group(2) for m in VAR.finditer(raw)]
        basis = "; ".join(f"${{{u}}} from {self.sources.get(u, '?')}" for u in used) or "path as written"
        for c in cands:
            low = c.lower()
            if low.endswith(STEP_EXT) and os.path.isfile(c):
                return Resolution("resolved", os.path.normpath(c), basis)
            stem = re.sub(r"\.(wrl|vrml|step|stp|stpz|igs|iges)$", "", c, flags=re.I)
            for ext in (".step", ".stp", ".STEP", ".STP", ".stpz"):
                alt = stem + ext
                if os.path.isfile(alt) and os.path.normpath(alt) != os.path.normpath(c):
                    how = "VRML reference substituted by the STEP file of the same name" if low.endswith((".wrl", ".vrml")) \
                        else "the named file is missing; a STEP file of the same name exists"
                    return Resolution("substituted", os.path.normpath(alt), f"{basis}; {how}")
            if low.endswith((".wrl", ".vrml")) and os.path.isfile(c):
                return Resolution("vrml_only", os.path.normpath(c), f"{basis}; only a VRML file exists (no B-rep)")
        return Resolution("not_found", None, f"{basis}; no file at {cands[0]}")

    def describe(self) -> dict:
        return {k: {"value": v, "source": self.sources[k]} for k, v in sorted(self.vars.items())
                if k.startswith(("KICAD", "KISYS", "KIPRJ")) or self.sources[k] == "project file"}


def host() -> str:
    return f"{platform.system()} {platform.release()}"
