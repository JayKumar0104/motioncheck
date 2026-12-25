#!/bin/sh
# Regenerate the Workbench's example results with the checker's own example scripts (the Workbench's
# example list). Every file here is written by bin/motioncheck; the Workbench only reads them.
# About 2-3 minutes. Usage: workbench/examples/make_examples.sh
# The results name the folder they are written in: maintainers use tools/make_example_results.py, which runs this in a copy
# and puts a neutral folder in its place.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
status=0
for name in quickstart designer enclosure; do
  rm -rf "$HERE/$name"
done
echo "== quickstart";  "$ROOT/examples/quickstart/run.sh" "$HERE/quickstart" > "$HERE/quickstart.log" 2>&1 || status=1; tail -1 "$HERE/quickstart.log"
echo "== designer";    "$ROOT/examples/designer/run.sh"   "$HERE/designer"   > "$HERE/designer.log" 2>&1 || status=1; tail -1 "$HERE/designer.log"
echo "== enclosure";   "$ROOT/examples/phase10/run_demo.sh" "$HERE/enclosure" > "$HERE/enclosure.log" 2>&1 || status=1; tail -3 "$HERE/enclosure.log"
exit $status
