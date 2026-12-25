import sys

try:
    import build123d  # noqa: F401
    import OCP  # noqa: F401
except ImportError as e:
    print(f"motioncheck needs build123d (tested 0.13.0) and OCP (tested 8.0.1.1, Python 3.13): {e}\n"
          f"Interpreter: {sys.executable}\n"
          "Point MOTIONCHECK_PYTHON at a Python that has them.", file=sys.stderr)
    raise SystemExit(3)

from . import stepfile, words
from .cli import main

stepfile.install()                                  # what is wrong with a file that holds no shape
if sys.argv[1:2] in (["check"], ["compare"], ["report"], ["pair"], ["replay"], ["reexport"]) or sys.argv[1:3] == ["project", "check"]:
    words.watch()                                   # nothing in a run that the Workbench started (words.py)

words.print_low()                                   # no bound is printed above what was proven, whichever module prints it

# phase12/SPEC.md 1 I2, 8: an unhandled exception is an internal error, exit 4, never exit 1 (the FAIL code). No result
# file is written by this path; callers must treat exit 4 as "no verdict". SystemExit and KeyboardInterrupt pass through.
EXIT_INTERNAL = 4

try:
    rc = main()
except (SystemExit, KeyboardInterrupt):
    raise
except BaseException:  # noqa: BLE001 - reported as an internal error, never as a verdict
    import traceback
    traceback.print_exc()
    print("motioncheck: internal error (exit 4): the check did not complete and no verdict was reached. "
          "This is a defect in motioncheck, not a property of the design.", file=sys.stderr)
    raise SystemExit(EXIT_INTERNAL)
raise SystemExit(rc)
