#!/bin/sh
# Sensor pod in one command: the Workbench-authored project, run with the CLI only (no Workbench).
#   examples/phase12/sensor_pod/run.sh [OUT]      about 30 s; writes only to OUT (default: a new temp folder)
# Rev A has three defects, rev B repairs them; a control with a lowered floor must not earn fix credit. check_expected.py compares everything with EXPECTED.md.
set -u
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../../.." && pwd)"
OUT="${1:-$(mktemp -d "${TMPDIR:-/tmp}/sensor_pod.XXXXXX")}"
mkdir -p "$OUT"
MC="$root/bin/motioncheck"
cd "$here"
"$MC" project check sensor_pod.toml --out "$OUT/revA.json" > "$OUT/revA.log" 2>&1; echo "revA exit $?"
"$MC" project check sensor_pod.toml --input a="$here/sensor_pod_revB.step" --baseline "$OUT/revA.json" --out "$OUT/revB.json" > "$OUT/revB.log" 2>&1; echo "revB exit $?"
"$MC" project check sensor_pod_floor_lowered.toml --input a="$here/sensor_pod_revB.step" --baseline "$OUT/revA.json" --out "$OUT/revB_lowered.json" > "$OUT/revB_lowered.log" 2>&1; echo "revB_lowered exit $?"
"$root/bin/py" "$here/check_expected.py" "$OUT"
