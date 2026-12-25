"""Optional use of KiCad's own command line (kicad-cli) as an independent reference.

kicad-cli writes files next to its input (a .kicad_prl) and a configuration, so it is only ever run on a copy of the
board in a temporary folder, with KICAD_CONFIG_HOME pointing into that folder. Nothing here is needed for basic
operation; ``mcecad crosscheck`` uses it to compare this package's model placement with KiCad's STEP export.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile

CANDIDATES = ["/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli", "/usr/bin/kicad-cli", "/usr/local/bin/kicad-cli",
              "C:/Program Files/KiCad/10.0/bin/kicad-cli.exe"]


def find():
    exe = os.environ.get("MCECAD_KICAD_CLI") or shutil.which("kicad-cli")
    if exe and os.path.isfile(exe):
        return exe
    return next((c for c in CANDIDATES if os.path.isfile(c)), None)


def version():
    exe = find()
    if not exe:
        return None
    try:
        with tempfile.TemporaryDirectory(prefix="mcecad-kicfg-") as cfg:
            r = subprocess.run([exe, "version"], capture_output=True, timeout=30,
                               env={**os.environ, "KICAD_CONFIG_HOME": cfg})
        return (r.stdout or b"").decode("utf-8", "replace").strip().splitlines()[0] if r.returncode == 0 else "unknown"
    except (OSError, subprocess.SubprocessError, IndexError):
        return "unknown"


def export_step(board_path, out_step, extra_args=()):
    """Export a STEP with kicad-cli from a temporary copy of the board (and its project file, for KIPRJMOD)."""
    exe = find()
    if not exe:
        raise RuntimeError("kicad-cli not found (set MCECAD_KICAD_CLI)")
    with tempfile.TemporaryDirectory(prefix="mcecad-kicad-") as tmp:
        base = os.path.splitext(os.path.basename(board_path))[0]
        dst = os.path.join(tmp, os.path.basename(board_path))
        shutil.copy2(board_path, dst)
        pro = os.path.splitext(board_path)[0] + ".kicad_pro"
        if os.path.isfile(pro):
            shutil.copy2(pro, os.path.join(tmp, base + ".kicad_pro"))
        cfg = os.path.join(tmp, "kicad-config")
        os.makedirs(cfg)
        out_tmp = os.path.join(tmp, "out.step")
        r = subprocess.run([exe, "pcb", "export", "step", "-f", "-o", out_tmp, *extra_args, dst], capture_output=True,
                           timeout=600, env={**os.environ, "KICAD_CONFIG_HOME": cfg})
        if r.returncode != 0 or not os.path.isfile(out_tmp):
            raise RuntimeError(f"kicad-cli failed ({r.returncode}): {(r.stderr or b'').decode('utf-8', 'replace')[-800:]}")
        shutil.move(out_tmp, out_step)
        log = (r.stdout or b"").decode("utf-8", "replace") + (r.stderr or b"").decode("utf-8", "replace")
    return [ln for ln in log.splitlines() if ln.strip() and "NSCocoaErrorDomain" not in ln]
