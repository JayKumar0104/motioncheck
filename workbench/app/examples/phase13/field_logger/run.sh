#!/bin/sh
# Field logger without the Workbench: the GUI-authored project run with the CLI, rev A, rev B against the
# rev A baseline (comparison: what failed before and passes after), a floor-lowered control that must not count as one, and the two stacks.
#   examples/phase13/field_logger/run.sh [OUT]      about 30 s; writes only to OUT (default: a new temp folder)
set -u
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../../.." && pwd)"
OUT="${1:-$(mktemp -d "${TMPDIR:-/tmp}/field_logger.XXXXXX")}"
mkdir -p "$OUT"
MC="$root/bin/motioncheck"
cd "$here"
"$MC" project check field_logger.toml --out "$OUT/revA.json" > "$OUT/revA.log" 2>&1; echo "revA exit $?"
"$MC" project check field_logger.toml --input a="$here/field_logger_revB.step" --baseline "$OUT/revA.json" --out "$OUT/revB.json" > "$OUT/revB.log" 2>&1; echo "revB exit $?"
# control: the same rev B run with the c1_to_cover floor lowered to 0.1 must not be recorded as a fix
sed 's/^min_clearance_mm = 0.5$/min_clearance_mm = 0.1/' field_logger.toml > "$OUT/field_logger_floor_lowered.toml"
sed -i.bak "s#^a = \"field_logger_revA.step\"#a = \"$here/field_logger_revA.step\"#" "$OUT/field_logger_floor_lowered.toml"
"$MC" project check "$OUT/field_logger_floor_lowered.toml" --input a="$here/field_logger_revB.step" --baseline "$OUT/revA.json" --out "$OUT/revB_lowered.json" > "$OUT/revB_lowered.log" 2>&1; echo "revB_lowered exit $?"
"$root/bin/py" "$here/check_expected.py" "$OUT"
