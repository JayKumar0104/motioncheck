"""What is wrong with a file that the STEP reader got no shape from, in words that are true of it.

Browser review of rc3 (B6): a text file and a STEP file that was cut off at 60 % were both called "an empty STEP export". The reader does not say more than "no shape", so the file is
looked at here: does it begin as every STEP file does, does it end as every STEP file does, does it name a solid body. `install` puts this in front of the loader; what the loader
accepts and refuses stays the same, and so do its codes and its advice.

Standard library only (`install` needs the checker)."""
from __future__ import annotations

import mmap
import os

BEGIN, END = b"ISO-10303-21", b"END-ISO-10303-21"
BODIES = (b"MANIFOLD_SOLID_BREP", b"BREP_WITH_VOIDS", b"FACETED_BREP")
_on = False


def why(path):
    """One sentence about the file, or None when it cannot be read."""
    try:
        if os.path.getsize(path) == 0:
            return f"{path} is empty: it has 0 bytes"
        with open(path, "rb") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as m:
            if m[:2] == b"PK":
                return f"{path} is a ZIP archive, not a STEP file: unpack it first"
            at = m.find(BEGIN, 0, 4096)
            if at < 0 or m[max(at - 4, 0):at] == b"END-":
                return f"{path} is not a STEP file: it does not begin with {BEGIN.decode()}, as every STEP file does"
            if m.rfind(END) < 0:
                return f"{path} is not complete: its last line, {END.decode()}, is missing, so it was cut off when it was saved, copied or downloaded"
            if not any(m.find(b) >= 0 for b in BODIES):
                return f"{path} is a STEP file that holds no solid body"
            return f"{path} names solid bodies, but the STEP reader could build no shape from them"
    except (OSError, ValueError):
        return None


def install():
    """From now on the loader says that. Called before anything else of the checker takes the loader's functions."""
    global _on
    if _on:
        return
    from . import step_loader
    from .errors import SetupError
    load = step_loader.load_step

    def load_step(path, slot=1):
        try:
            return load(path, slot)
        except SetupError as e:
            said = why(path) if "holds no shape at all" in e.message or e.message.startswith("STEP import failed") else None
            if said is None:
                raise
            raise SetupError(said, next_step=e.next_step, candidates=e.candidates, code=e.reason_code, detail=e.detail) from None
    step_loader.load_step, _on = load_step, True
