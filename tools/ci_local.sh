#!/bin/sh
# Every check of the hosted workflows, runnable on your own Mac. The workflows (.github/workflows) call nothing but this script.
#
#   sh tools/ci_local.sh [STEP ...]          without a step: all of the first two groups
#
#   group "offline": Python 3 only (3.13 for `tools`)
#     scan        no private paths, names, keys or metadata in the tree (tools/scan_public.py)
#     files       exactly the files of tools/public_files.txt (tools/public_files.py)
#     pins        module pins, example hash lists, one checker in both products (tools/update_pins.py --check)
#     build       both products built twice, byte for byte the same (tools/build_all.py)
#     tools       tests of the scripts and of the installers
#   group "cad": needs the Python of core/install.sh or workbench/install.sh (or MOTIONCHECK_PYTHON); macOS on Apple silicon
#     quickstart  the built core: self test, the quick example, its replay
#     smoke       the built Workbench: launcher, server, two real checks (tools/smoke_workbench.py)
#     core checker workbench modules ecad autoscan printability      the test suites (tools/run_tests.py)
#   group "network", only when named
#     web         the web client from its lock file: types, unit tests, two identical builds, equal to the committed one
#     install     workbench/install.sh into a temporary folder, for real (downloads about 220 MB)
#   group "heavy", only when named
#     core-full   core/tools/ci_local.sh: numerical controls and the sealed analytic suites (an hour or more)
#
# MC_CI_OUT names a folder for logs and builds (it must not exist; default: a temporary one that is removed). MC_JOBS: test modules at a time (2).
# A step that cannot run here (no CAD Python, no npm) is reported as NOT RUN and makes the exit code 3: it is never counted as passed.
# Exit: 0 every step passed; 1 one failed; 2 usage; 3 none failed, but some could not run.
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OFFLINE="scan files pins build tools"
CAD="quickstart smoke core checker workbench modules ecad autoscan printability"
OTHER="web install core-full"
for s in "$@"; do
  case " $OFFLINE $CAD $OTHER " in *" $s "*) ;; *) echo "ci_local: no step $s" >&2; sed -n '2,/^set -u/p' "$0" | sed -e '/^set -u/d' -e 's/^# \{0,1\}//' >&2; exit 2 ;; esac
done
[ $# -gt 0 ] || set -- $OFFLINE $CAD
P3="${MC_PYTHON3:-python3}"
if [ -n "${MC_CI_OUT:-}" ]; then
  [ ! -e "$MC_CI_OUT" ] || { echo "ci_local: $MC_CI_OUT exists" >&2; exit 2; }
  mkdir -p "$MC_CI_OUT" && OUT="$(cd "$MC_CI_OUT" && pwd)" || exit 2
else
  OUT="$(mktemp -d "${TMPDIR:-/tmp}/mcci.XXXXXX")" || exit 2
  trap 'rm -rf "$OUT"' EXIT
fi
cad=""
for p in "${MOTIONCHECK_PYTHON:-}" "${MCCORE_PYTHON:-}" "$HOME/.motioncheck-workbench-preview/venv/bin/python" "$HOME/.motioncheck-core/venv/bin/python"; do
  [ -n "$p" ] && [ -x "$p" ] && "$p" -I -B -c 'import importlib.util as u, sys; sys.exit(not (u.find_spec("build123d") and u.find_spec("OCP")))' 2>/dev/null && { cad="$p"; break; }
done
built() { [ -f "$OUT/build/core.zip" ] || "$P3" -I -B "$ROOT/tools/build_all.py" "$OUT/build"; }
unpack_core() { [ -d "$OUT/core" ] || { mkdir "$OUT/core" && unzip -q "$OUT/build/core.zip" -d "$OUT/core"; }; }
quickstart() {
  built && unpack_core || return 1
  c="$(ls -d "$OUT"/core/motioncheck-core-*)"; export MCCORE_PYTHON="$cad"; r="$OUT/quickstart.json"
  "$c/bin/mccore" selftest || return 1
  "$c/bin/mccore" check "$c/examples/quickstart/quickstart.core.toml" --json "$r"; [ $? = 1 ] || { echo "the quick example has to end with 1 (FAIL)"; return 1; }
  "$c/bin/mccore" replay "$r" --recheck
}
installer() {
  h="$OUT/install home"; mkdir -p "$h"
  HOME="$h" sh "$ROOT/workbench/install.sh" ${MC_BASE_PYTHON:+--python "$MC_BASE_PYTHON"} && HOME="$h" sh "$ROOT/workbench/install.sh" --check &&
    HOME="$h" sh "$ROOT/workbench/uninstall.sh" --yes && [ ! -e "$h/.motioncheck-workbench-preview/venv" ]
}
run() {
  case "$1" in
    scan) "$P3" -I -B "$ROOT/tools/scan_public.py" ;;
    files) "$P3" -I -B "$ROOT/tools/public_files.py" check ;;
    pins) "$P3" -I -B "$ROOT/tools/update_pins.py" --check ;;
    build) built ;;
    tools) "$P3" -B "$ROOT/tools/run_tests.py" tools ;;
    quickstart) quickstart ;;
    smoke) built && "$P3" -I -B "$ROOT/tools/smoke_workbench.py" "$OUT/build/workbench.zip" --python "$cad" --out "$OUT/smoke" ;;
    web) "$P3" -I -B "$ROOT/tools/web_build.py" --check ;;
    install) installer ;;
    core-full) built && unpack_core && sh "$(ls -d "$OUT"/core/motioncheck-core-*)/tools/ci_local.sh" "$cad" "$OUT/core-full" ;;
    *) "$P3" -I -B "$ROOT/tools/run_tests.py" "$1" --python "$cad" --jobs "${MC_JOBS:-2}" --out "$OUT/tests-$1" ;;
  esac
}
table="" failed=0 notrun=0
for s in "$@"; do
  group=offline
  case " $CAD core-full " in *" $s "*) group=cad ;; esac
  case "$s" in web|install) group=network ;; core-full) group=heavy ;; esac
  echo "== $s ($group)"
  t=$(date +%s); why=""
  case " $CAD core-full " in *" $s "*) [ -n "$cad" ] || why="no Python with build123d and OCP: run workbench/install.sh, or set MOTIONCHECK_PYTHON" ;; esac
  [ "$s" != web ] || command -v npm > /dev/null || why="npm was not found"
  if [ -n "$why" ]; then echo "NOT RUN: $why"; v="NOT RUN"; notrun=$((notrun + 1))
  elif ( run "$s" ); then v="passed"
  else v="FAILED"; failed=$((failed + 1)); fi
  table="$table
$(printf '%-9s %-13s %-8s %5s s' "$v" "$s" "$group" "$(( $(date +%s) - t ))")"
done
echo
echo "== result$table"
[ -z "${GITHUB_STEP_SUMMARY:-}" ] || printf '```%s\n```\n' "$table" >> "$GITHUB_STEP_SUMMARY"
[ $failed = 0 ] || { echo "$failed step(s) failed"; exit 1; }
[ $notrun = 0 ] || { echo "nothing failed, but $notrun step(s) did not run"; exit 3; }
echo "every step passed"
