#!/bin/sh
# Module adapter tests. Isolated HOME, app home and TMPDIR under MC_TEST_SCRATCH (an explicit, disposable folder outside the source
# tree). tools/run_tests.py modules calls this.
#   MC_TEST_SCRATCH=/path/to/empty/dir workbench/tests_modules/run_tests.sh [unittest args]
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
: "${MC_TEST_SCRATCH:?set MC_TEST_SCRATCH to a disposable folder outside the source tree}"
: "${MOTIONCHECK_PYTHON:?set MOTIONCHECK_PYTHON to the qualified CAD interpreter}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)-$$"
export HOME="$MC_TEST_SCRATCH/home" MOTIONCHECK_APP_HOME="$MC_TEST_SCRATCH/apphome/tests-$STAMP"
export TMPDIR="$MC_TEST_SCRATCH/tmp/tests-$STAMP/"
export MC_MODULES_ROOT="${MC_MODULES_ROOT:-$(cd "$REPO/../modules/baseline" && pwd)}"
export MOTIONCHECK_REPO="$REPO" PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1
mkdir -p "$HOME" "$MOTIONCHECK_APP_HOME" "$TMPDIR"
cd "$REPO"
if [ "$#" = 0 ]; then set -- discover -s workbench/tests_modules -t workbench/tests_modules -v; fi
rc=0
"$MOTIONCHECK_PYTHON" -B -m unittest "$@" || rc=$?
rm -rf "$TMPDIR"
exit $rc
