#!/bin/sh
# The hinged enclosure door in one command.
#   1. source: the door swings from the closed CAD pose to its 105 deg service angle about a modelled pin hinge (the
#      door's bore on the pin is the one declared interface); state door_open poses it there, checked by the swing; a
#      driver then reaches the earth screw behind the door, with the open door among the obstacles;
#      control: the same approach with the door closed fails against the door;
#   2. a TEST revision whose misplaced stop lug collides only at interior angles (both ends clear);
#   3. the repaired revision, and compare interior -> repaired (FAIL before, PASS after);
#   4. a shortened swing (to 60 deg): clear, but the 105 deg service pose is not credited;
#   5. declaration controls: the hinge interface omitted; a declared axis 1 mm off the modelled hinge;
#   6. report pages and witness replays; a summary; the intended outcomes (check_intended_outcomes.py).
#
#   examples/phase10/run_demo.sh [OUT_DIR]
#
# Writes only in OUT_DIR (default: a new temp folder). STEP inputs are symlinked and project files copied, so locks stay
# in OUT_DIR (nothing pinned). Every dimension, floor and
# angle in the model and projects is a declared test value; the case files are frozen (examples/phase10/MANIFEST.sha256).
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
PY="$ROOT/bin/py"
OUT="${1:-$(mktemp -d "${TMPDIR:-/tmp}/motioncheck-enclosure.XXXXXX")}"
mkdir -p "$OUT/logs"
OUT="$(cd "$OUT" && pwd)"
MC() { (cd "$ROOT" && "$PY" -m motioncheck "$@"); }
BAD=0
run() {
  name="$1"; want="$2"; shift 2
  s=$(date +%s)
  MC "$@" > "$OUT/logs/$name.log" 2>&1
  rc=$?
  echo "$rc" > "$OUT/logs/$name.exit"
  echo "$(( $(date +%s) - s ))" > "$OUT/logs/$name.seconds"
  printf '  %-28s exit %s  %4s s\n' "$name" "$rc" "$(cat "$OUT/logs/$name.seconds")"
  if [ "$want" != "-" ] && [ ! -s "$want" ]; then echo "    !! $name wrote no $want"; BAD=1; fi
  case "$rc" in 0|1|3) ;; *) echo "    !! $name exit $rc (see logs/$name.log)"; BAD=1 ;; esac
}
step() { printf '\n================ %s\n' "$1"; }
T0=$(date +%s)

step "fixture hashes (examples/phase10/MANIFEST.sha256)"
(cd "$ROOT" && shasum -a 256 -c examples/phase10/MANIFEST.sha256 > "$OUT/logs/manifest.txt" 2>&1) || { grep -v ': OK$' "$OUT/logs/manifest.txt"; exit 2; }
echo "  all case files match ($(grep -c ': OK$' "$OUT/logs/manifest.txt") files)"

E="$OUT/enclosure"; ARCH="$OUT/archive"
mkdir -p "$E"
for f in enclosure_source enclosure_interior enclosure_repaired; do ln -sf "$HERE/enclosure/$f.step" "$E/$f.step"; done
cp "$HERE"/enclosure/*.toml "$E/"
chmod u+w "$E"/*.toml

step "1. source: swing to the service angle, the door posed open, the driver reaches the earth screw"
run source        "$E/enclosure_source.json"     project check "$E/enclosure.toml" --out "$E/enclosure_source.json" --brief \
                                                 --design-revision enclosure-source --archive "$ARCH"
run door-closed   "$E/enclosure_door_closed.json" project check "$E/enclosure_door_closed.toml" \
                                                 --out "$E/enclosure_door_closed.json" --brief

step "2-3. a stop lug that collides only at interior angles, and its repair"
run interior      "$E/enclosure_interior.json"   project check "$E/enclosure.toml" --input a="$E/enclosure_interior.step" \
                                                 --baseline "$E/enclosure_source.json" --out "$E/enclosure_interior.json" --brief \
                                                 --design-revision enclosure-test-interior --archive "$ARCH"
run repaired      "$E/enclosure_repaired.json"   project check "$E/enclosure.toml" --input a="$E/enclosure_repaired.step" \
                                                 --baseline "$E/enclosure_interior.json" --out "$E/enclosure_repaired.json" --brief \
                                                 --design-revision enclosure-test-repaired --archive "$ARCH"
run compare       "$E/enclosure_interior_to_repaired.json" compare "$E/enclosure_interior.json" "$E/enclosure_repaired.json" \
                                                 --out "$E/enclosure_interior_to_repaired.json" \
                                                 --html "$E/enclosure_interior_to_repaired.html"

step "4-5. a shortened swing, and the declaration controls"
run short-swing   "$E/enclosure_short_swing.json"  project check "$E/enclosure_short_swing.toml" \
                                                   --out "$E/enclosure_short_swing.json" --brief
run no-interface  "$E/enclosure_no_interface.json" project check "$E/enclosure_no_interface.toml" \
                                                   --out "$E/enclosure_no_interface.json" --brief
run axis-off      "$E/enclosure_axis_off.json"     project check "$E/enclosure_axis_off.toml" \
                                                   --out "$E/enclosure_axis_off.json" --brief

step "6. report pages and witness replay"
for c in source door_closed interior repaired short_swing no_interface axis_off; do
  r="$E/enclosure_$c"
  [ -f "$r.json" ] || continue
  run "report-$c" "$r.html"        report "$r.json" --out "$r.html"
  run "replay-$c" "$r.replay.json" replay "$r.json" --out "$r.replay.json"
done

step "summary (verdicts as reported)"
"$PY" "$HERE/summarize.py" "$OUT"

step "intended outcomes"
"$PY" "$HERE/check_intended_outcomes.py" "$OUT" > "$OUT/intended_outcomes.txt" 2>&1
ic=$?
cat "$OUT/intended_outcomes.txt"
[ "$ic" = 0 ] || BAD=1
echo
echo "elapsed $(( $(date +%s) - T0 )) s; results, pages, replays, archive and logs: $OUT"
[ "$BAD" = 0 ] || { echo "a command crashed, wrote no output, or an intended outcome does not hold (see $OUT/logs and $OUT/intended_outcomes.txt)"; exit 1; }
exit 0
