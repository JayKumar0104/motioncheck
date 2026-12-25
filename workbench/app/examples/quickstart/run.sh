#!/bin/sh
# MotionCheck quick example (docs/INSTALL.md). About 10 seconds.
#   examples/quickstart/run.sh [OUT_DIR]
# Checks the tiny lid-and-card project, replays its witnesses from the STEP file, writes the HTML page, and compares
# the verdicts with expected.json. Exit 0 when everything is as expected.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
OUT="${1:-$(mktemp -d "${TMPDIR:-/tmp}/motioncheck-quickstart.XXXXXX")}"
mkdir -p "$OUT"
MC="$ROOT/bin/motioncheck"
"$MC" --version || exit 3
echo "== check (expected: exit 1, lift_lid PASS, insert_card FAIL)"
"$MC" project check "$HERE/quickstart.toml" --out "$OUT/result.json" > "$OUT/check.txt" 2>&1
code=$?
sed -n '/^procedure demo/,$p' "$OUT/check.txt" | head -8
echo "== replay (every witness re-measured from the STEP file)"
"$MC" replay "$OUT/result.json" --out "$OUT/replay.json" > "$OUT/replay.txt" 2>&1
rcode=$?
tail -2 "$OUT/replay.txt"
"$MC" report "$OUT/result.json" --out "$OUT/result.html" > /dev/null 2>&1 && echo "== page: $OUT/result.html"
echo "== compare with expected.json"
"$ROOT/bin/py" "$HERE/check_expected.py" "$OUT/result.json" "$OUT/replay.json" "$code" "$rcode"
