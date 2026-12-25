import sys

try:
    import build123d  # noqa: F401
    import OCP  # noqa: F401
except ImportError as e:
    print(f"autoscan needs build123d (tested 0.13.0) and OCP (tested 8.0.1.1, Python 3.13): {e}\n"
          f"Interpreter: {sys.executable}", file=sys.stderr)
    raise SystemExit(3)

sys.dont_write_bytecode = True
from .cli import main  # noqa: E402

EXIT_INTERNAL = 4
try:
    rc = main()
except (SystemExit, KeyboardInterrupt):
    raise
except BaseException:  # noqa: BLE001 - an internal error is never a clean scan
    import traceback
    traceback.print_exc()
    print("autoscan: internal error (exit 4): the scan did not complete and no result is valid.", file=sys.stderr)
    raise SystemExit(EXIT_INTERNAL)
raise SystemExit(rc)
