#!/bin/sh
# macOS: double-click to start the MotionCheck Workbench in your browser (Ctrl-C or closing this window stops it).
# Same as running bin/motioncheck-app from a terminal; see docs/INSTALL.md for the one-time Python setup
# (bin/motioncheck-app --python /path/to/venv/bin/python). State lives in MOTIONCHECK_APP_HOME (default ~/.motioncheck-app).
here="$(cd "$(dirname "$0")/.." && pwd)" || exit 2
"$here/bin/motioncheck-app" "$@"
code=$?
if [ $code -ne 0 ] && [ -t 0 ]; then printf 'The Workbench stopped (exit %s). Press Return to close.' "$code"; read -r _; fi
exit $code
