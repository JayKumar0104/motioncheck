#!/bin/sh
# MotionCheck Workbench (preview). Double-click in Finder, or run from Terminal from any folder:
#   "/path/to/MotionCheck Workbench.command" [--python /path/to/venv/bin/python] [--port 8765] [--no-open]
# Layout: this file sits next to app/ (the Workbench), modules/baseline/ and MODULES_PIN.sha256. Paths with spaces work.
# Python: CPython 3.13 with build123d 0.13.0 and OCP 8.0.1.1 (app/docs/INSTALL.md section 1). Choose it once with
# --python (or, on a double-click, paste or drag it into the window when asked); it is remembered in the preview's app
# home. MOTIONCHECK_PYTHON, when set, always wins.
# State (remembered Python, imports, working copies of examples, runs, recent files) lives in the preview's own app
# home, ~/.motioncheck-workbench-preview, never in ~/.motioncheck-app. Set MOTIONCHECK_APP_HOME to use another folder.
# The server listens on 127.0.0.1 only. Stop it with Ctrl-C in this window (or close the window).
here="$(cd "$(dirname "$0")" && pwd)" || exit 2
export MOTIONCHECK_APP_HOME="${MOTIONCHECK_APP_HOME:-$HOME/.motioncheck-workbench-preview}"
pause() { if [ -t 0 ]; then printf '%s' "${1:-Press Return to close.}"; read -r _; fi; }
app="$here/app/bin/motioncheck-app"
if [ ! -x "$app" ]; then
  echo "MotionCheck: app/bin/motioncheck-app was not found (or is not executable) next to this launcher:" >&2
  echo "  $here" >&2
  echo "Unzip the whole Workbench folder again; keep this file next to its app/ folder." >&2
  pause; exit 2
fi
if [ -z "${MOTIONCHECK_PYTHON:-}" ] && [ ! -f "$MOTIONCHECK_APP_HOME/python" ] && [ "${1:-}" != "--python" ] && [ -t 0 ]; then
  echo "MotionCheck Workbench: no Python is set up yet."
  echo "  The easiest way: close this window and double-click \"Install MotionCheck Workbench.command\" beside this file."
  echo "  Or choose a Python that has the packages already (once):"
  echo "  It needs CPython 3.13 with build123d 0.13.0 and OCP 8.0.1.1 (app/docs/INSTALL.md section 1)."
  printf 'Path to that python (drag it here), then Return: '
  read -r chosen
  chosen="$(printf '%s' "$chosen" | sed -e "s/^ *//" -e "s/ *$//" -e "s/^'\(.*\)'$/\1/" -e 's/\\ / /g')"
  if [ -z "$chosen" ]; then echo "No Python given; nothing started." >&2; pause; exit 3; fi
  set -- --python "$chosen" "$@"
fi
"$app" "$@"
code=$?
if [ $code -ne 0 ]; then pause "The Workbench stopped (exit $code). Press Return to close."; fi
exit $code
