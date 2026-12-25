#!/bin/sh
# MotionCheck designer example (examples/designer/README.md). About 20 seconds. Inspect a FAIL, change the CAD, check
# again, with existing commands only:
#   examples/designer/run.sh [OUT_DIR]
# doctor -> pin -> check revision A (FAIL) -> its result lines -> report page -> replay the witnesses -> check
# revision B against A (PASS) -> compare (FAIL before, PASS after) -> replay -> expected.json. Writes only in OUT_DIR (default: a
# new temp folder): the project file is copied there and the STEP files linked, so the pin's lock stays in OUT_DIR.
# Exit 0 when every outcome is as expected.json says.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
OUT="${1:-$(mktemp -d "${TMPDIR:-/tmp}/motioncheck-designer.XXXXXX")}"
mkdir -p "$OUT/logs"
OUT="$(cd "$OUT" && pwd)"
MC="$ROOT/bin/motioncheck"
PY="$ROOT/bin/py"
run() {   # run NAME ARGS...: output in logs/NAME.log, exit code in logs/NAME.exit
  name="$1"; shift
  "$MC" "$@" > "$OUT/logs/$name.log" 2>&1
  echo $? > "$OUT/logs/$name.exit"
}
"$MC" --version || exit 3
"$PY" "$HERE/check_expected.py" --inputs > "$OUT/logs/inputs.log" 2>&1 || { cat "$OUT/logs/inputs.log"; exit 2; }
for f in designer_revA.step designer_revB.step; do ln -sf "$HERE/$f" "$OUT/$f"; done
cp "$HERE/designer.toml" "$OUT/designer.toml"
cd "$OUT" || exit 2

echo "== 1. is the export usable? (doctor)"
run doctor doctor designer_revA.step
tail -1 logs/doctor.log
run pin project pin designer.toml

echo "== 2. check revision A (expected: FAIL, the module hits the cable clip mid-stroke)"
run check_revA project check designer.toml --out revA.json --brief
sed -n '/^procedure fit_module/,$p' logs/check_revA.log
echo "== 3. what the result says (revA.json: procedures[0].operations[0].requirement.result.summary.lines)"
"$PY" -c '
import json, sys
o = json.load(open(sys.argv[1]))["procedures"][0]["operations"][0]["requirement"]["result"]["summary"]
for line in o["lines"][:5]: print("  " + line)
print("  " + o["inspect"]["how"])' revA.json
echo "   that change reaches the minimum alone; what a PASS takes (the same sentence is on the page):"
"$PY" -c '
import json, sys
from motioncheck import enough
for line in enough.sentences(json.load(open(sys.argv[1]))).values(): print("  " + line)' revA.json
run report_revA report revA.json --out revA.html && echo "== 4. page: $OUT/revA.html"
echo "== 5. replay the witnesses from the STEP file"
run replay_revA replay revA.json --out revA.replay.json
tail -4 logs/replay_revA.log

echo "== 6. check revision B (the clip trimmed) against revision A"
run check_revB project check designer.toml --input a="$OUT/designer_revB.step" --baseline revA.json --out revB.json --brief
grep -E '^procedure fit_module|^    lower_module|^part cable_clip|^against baseline' logs/check_revB.log
echo "== 7. compare A -> B"
run compare compare revA.json revB.json --out A_to_B.json --html A_to_B.html
grep -E '^  [0-9]+ new failure|^  Recorded verdicts|^  recorded as|^    - that ' logs/compare.log
run replay_revB replay revB.json --out revB.replay.json
tail -1 logs/replay_revB.log
run report_revB report revB.json --out revB.html
echo "== pages: $OUT/revB.html, $OUT/A_to_B.html"

echo "== 8. compare with expected.json"
"$PY" "$HERE/check_expected.py" "$OUT"
