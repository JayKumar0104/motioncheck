"""Certified lower bounds: the rules are the checker layer's, motioncheck/bounds.py, one file for the command line and the Workbench. The server does not import the checker
package (it would load the geometry kernel); it executes that file by its text, here, so that everything in it has its name in this module."""
from pathlib import Path as _Path

_FILE = _Path(__file__).resolve().parents[2] / "motioncheck" / "bounds.py"
exec(compile(_FILE.read_text("utf-8"), str(_FILE), "exec"), globals())  # noqa: S102 - a file of this installation, as evidence.by_text
