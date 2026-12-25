#!/bin/sh
# AutoScan test suite: unit tests on synthetic geometry and workflow tests (about 1 minute).
set -eu
here="$(cd "$(dirname "$0")/.." && pwd)"
repo="${MOTIONCHECK_REPO:-$here/../../../app}"
py="${MOTIONCHECK_PYTHON:-}"
if [ -z "$py" ]; then
  if [ -n "${MOTIONCHECK_APP_HOME:-}" ]; then set_in="$MOTIONCHECK_APP_HOME/python"; else
    set_in="$HOME/.motioncheck-app/python"; [ -f "$set_in" ] || set_in="$HOME/.motioncheck-workbench-preview/python"; fi
  [ ! -f "$set_in" ] || py="$(head -n 1 "$set_in")"
fi
if [ -z "$py" ] || [ ! -x "$py" ]; then
  echo "autoscan needs CPython 3.13 with build123d 0.13.0 and OCP 8.0.1.1; not usable: ${py:-no Python chosen}." >&2
  echo "Run the Workbench's install.sh, or point MOTIONCHECK_PYTHON at such a Python." >&2
  exit 3
fi
if [ ! -f "$repo/motioncheck/step_loader.py" ]; then
  echo "autoscan imports the MotionCheck checker read-only; not found at $repo (set MOTIONCHECK_REPO)." >&2
  exit 3
fi
repo="$(cd "$repo" && pwd)"
export PYTHONDONTWRITEBYTECODE=1
export MPLCONFIGDIR="${TMPDIR:-/tmp}/motioncheck-mpl" XDG_CACHE_HOME="${TMPDIR:-/tmp}/motioncheck-cache"
export AUTOSCAN_MOTIONCHECK_REPO="$repo"
export PYTHONPATH="$here:$here/tests:$repo"
cd "$here/tests"
exec "$py" -B -m unittest -v test_checks test_workflow "$@"
