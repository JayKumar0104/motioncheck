#!/bin/sh
# MotionCheck sensor-cartridge example (examples/cartridge/README.md). About 30 seconds. Find the intermediate
# obstruction, make the one CAD edit, rerun, and see an honest borderline answer, with existing commands only:
#   examples/cartridge/run.sh [OUT_DIR]
# doctor -> pin -> check revision A (FAIL) -> replay -> check revision B (PASS) -> replay -> borderline (INCONCLUSIVE)
# -> expected.json. Writes only in OUT_DIR (default: a new temp folder): the project files and STEP files are COPIED
# there (no links), so the pin's lock file stays in OUT_DIR. Exit 0 when every outcome is as expected.json says.
# No comparison between the revisions is run: verified-fix claims are off in this preview; revision B is judged on
# its own result.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
OUT="${1:-$(mktemp -d "${TMPDIR:-/tmp}/motioncheck-cartridge.XXXXXX")}"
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
for f in cartridge_revA.step cartridge_revB.step cartridge.toml cartridge_borderline.toml; do
  [ -e "$OUT/$f" ] && { echo "$OUT/$f exists: use an empty OUT_DIR" >&2; exit 2; }
  cp "$HERE/$f" "$OUT/$f"
done
cd "$OUT" || exit 2

echo "== 1. is the export usable? (doctor)"
run doctor doctor cartridge_revA.step
tail -1 logs/doctor.log
run pin project pin cartridge.toml

echo "== 2. check revision A (expected: FAIL; the connector passes 0.20 mm under the latch boss, then the shield can hits it)"
run check_revA project check cartridge.toml --out revA.json --brief
sed -n '/^procedure service/,$p' logs/check_revA.log
echo "== 3. replay the witnesses from the STEP file"
run replay_revA replay revA.json --out revA.replay.json
tail -1 logs/replay_revA.log

echo "== 4. check revision B (one edit: latch boss height 3.20 -> 2.40 mm)"
run check_revB project check cartridge.toml --input a="$OUT/cartridge_revB.step" --out revB.json --brief
grep -E '^procedure service|^    extract|^part latch_boss' logs/check_revB.log
run replay_revB replay revB.json --out revB.replay.json
tail -1 logs/replay_revB.log

echo "== 5. the borderline rear gap (expected: INCONCLUSIVE, exit 3)"
run check_borderline project check cartridge_borderline.toml --out borderline.json --brief
grep -E '^rear_gap|reason:' logs/check_borderline.log

echo "== 6. compare with expected.json"
"$PY" "$HERE/check_expected.py" "$OUT"
