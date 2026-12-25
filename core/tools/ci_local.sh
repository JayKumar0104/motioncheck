#!/bin/sh
# Local CI-equivalent for motioncheck-core (POSIX sh). The interpreter is explicit; there is no fallback.
#
#   sh tools/ci_local.sh PYTHON OUT_DIR
#
# PYTHON   the qualified interpreter (CPython 3.13 arm64 on Darwin with requirements-lock.txt installed, e.g. a venv
#          made as in docs/INSTALL.md). OUT_DIR must not exist; nothing is written into the source tree.
# Steps (each one line in OUT_DIR/ci_steps.tsv, exit status and seconds):
#   build          tools/build_release.py OUT_DIR/build --zip (refusals: private paths, caches, archives)
#   rebuild        the same build from the extracted zip (self-hosting): same build id and zip SHA-256
#   manifest       bin/mccore version on the built tree (MANIFEST.json verified before every command)
#   selftest       runtime qualification, pinned native artifacts and numerical preflight
#   unit           python -m unittest discover -s tests (in the built tree)
#   examples       tests/run_examples.py (examples through bin/mccore, replay of every witness)
#   c4             tests/run_c4.py (numerical-consistency controls)
#   analytic       tests/analytic (when present): its run_*.py runner, else unittest discovery
#   analytic16*, analytic17   every runner of tests/analytic16 and tests/analytic17 (sealed answers)
# Exit 0 only if every step passes. Set MCCORE_WRONG_PYTHON to include the wrong-interpreter unit test.
set -u
[ $# -eq 2 ] || { sed -n '2,20p' "$0" >&2; exit 2; }
PY=$1
OUT=$2
[ -x "$PY" ] || { echo "ci_local: $PY is not an executable interpreter" >&2; exit 2; }
[ -e "$OUT" ] && { echo "ci_local: $OUT exists" >&2; exit 2; }
case "$OUT" in /*) ;; *) OUT="$(pwd)/$OUT" ;; esac
SRC="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p "$OUT/logs"
TSV="$OUT/ci_steps.tsv"
printf 'step\texit\tseconds\tverdict\n' > "$TSV"
FAILS=0
now() { /usr/bin/perl -MTime::HiRes=time -e 'printf "%.3f", time' 2>/dev/null || date +%s; }
step() {  # step NAME CMD...
  name=$1; shift
  t0=$(now); "$@" > "$OUT/logs/$name.log" 2>&1; rc=$?; t1=$(now)
  secs=$(awk -v a="$t0" -v b="$t1" 'BEGIN { printf "%.1f", b - a }')
  v=ok; [ "$rc" = 0 ] || { v=FAIL; FAILS=$((FAILS + 1)); }
  printf '%s\t%s\t%s\t%s\n' "$name" "$rc" "$secs" "$v" >> "$TSV"
  printf '%-10s exit %-3s %7ss  %s\n' "$name" "$rc" "$secs" "$v"
  [ "$rc" = 0 ]
}
zipsha() { shasum -a 256 "$1" | cut -d' ' -f1; }
bid() { sed -n 's/^ "build_id": "\([0-9a-f]*\)",*$/\1/p' "$1/MANIFEST.json"; }

step build "$PY" -B "$SRC/tools/build_release.py" "$OUT/build" --zip || { echo "build refused: see $OUT/logs/build.log"; exit 1; }
topdir() { for d in "$1"/motioncheck-core-*; do [ -d "$d" ] && { printf '%s' "$d"; return; }; done; }
DIST=$(topdir "$OUT/build")
ZIP="$DIST.zip"
mkdir -p "$OUT/rebuild-src"
step rebuild sh -c '/usr/bin/unzip -q "$1" -d "$2/rebuild-src" && d=$(ls -d "$2"/rebuild-src/*) &&
  "$3" -B "$d/tools/build_release.py" "$2/rebuild" --zip' sh "$ZIP" "$OUT" "$PY"
RB=$(topdir "$OUT/rebuild")
step same-build sh -c '[ -n "$2" ] && [ "$(sed -n "s/^ \"build_id\": \"\([0-9a-f]*\)\",*$/\1/p" "$1/MANIFEST.json")" = \
  "$(sed -n "s/^ \"build_id\": \"\([0-9a-f]*\)\",*$/\1/p" "$2/MANIFEST.json")" ] && \
  [ "$(shasum -a 256 "$1.zip" | cut -d" " -f1)" = "$(shasum -a 256 "$2.zip" | cut -d" " -f1)" ]' sh "$DIST" "$RB"
export MCCORE_PYTHON="$PY" PYTHONDONTWRITEBYTECODE=1
step manifest "$DIST/bin/mccore" version
step selftest "$DIST/bin/mccore" selftest
step unit sh -c 'cd "$1" && "$2" -B -m unittest discover -s "$3/tests"' sh "$OUT" "$PY" "$DIST"
step examples "$PY" -B "$DIST/tests/run_examples.py" "$OUT/examples"
step c4 "$PY" -B "$DIST/tests/run_c4.py" "$OUT/c4"
if [ -d "$DIST/tests/analytic" ]; then
  runner=$(ls "$DIST"/tests/analytic/run_*.py 2>/dev/null | head -1)
  if [ -n "$runner" ]; then
    step analytic "$PY" -B "$runner" "$OUT/analytic"
  else
    step analytic sh -c 'cd "$1" && "$2" -B -m unittest discover -s "$3/tests/analytic" -t "$3/tests"' sh "$OUT" "$PY" "$DIST"
  fi
fi
for runner in "$DIST"/tests/analytic1[0-9]/run_analytic*.py; do
  [ -f "$runner" ] || continue
  name=$(basename "$runner" .py); name=${name#run_}
  step "$name" "$PY" -B "$runner" "$OUT/$name"
done
step manifest-after "$DIST/bin/mccore" version
echo "build $(bid "$DIST") zip sha256 $(zipsha "$ZIP")"
echo "ci_local: $FAILS failing step(s); table: $TSV"
[ "$FAILS" = 0 ]
