#!/usr/bin/env bash
# Runs the whole Drapy suite and prints a scoreboard.
#
#   bash tools/run_tests.sh
#
# Override the Blender path if yours lives somewhere else:
#   BLENDER="/c/Program Files/Blender Foundation/Blender 5.1/blender.exe" bash tools/run_tests.sh
#
# Three tests need the addon installed in Blender's addons folder and so run
# without --factory-startup: test_ops, test_install and test_ui. Run
# tools/install.ps1 before them, or they will test a stale copy.

set -u
BLENDER="${BLENDER:-/c/Program Files/Blender Foundation/Blender 5.1/blender.exe}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT/tests" || exit 1

if [ ! -x "$BLENDER" ]; then
  echo "Blender not found at: $BLENDER"
  echo "Set BLENDER=/path/to/blender.exe and run again."
  exit 1
fi

CLEAN="test_detect test_warp test_pose test_fit test_looseness test_coat
       test_bust test_band test_border test_fold test_armpit test_marker
       test_marker_ops test_brush test_probes test_reset test_shapematch
       test_arap test_selfcol test_pleat test_sleeve test_collar
       test_area test_bvhcache"
INSTALLED="test_ops test_install test_ui"

ok=0; total=0; bad=""

for t in $CLEAN; do
  total=$((total + 1))
  out=$("$BLENDER" --background --factory-startup --python "$t.py" 2>&1); code=$?
  fails=$(printf '%s' "$out" | grep -cE '^  FAIL')
  if [ "$code" = 0 ] && [ "$fails" = 0 ]; then
    ok=$((ok + 1)); echo "  pass  $t"
  else
    bad="$bad $t"; echo "  FAIL  $t"
  fi
done

# These three ignore the exit code on purpose. test_install calls
# quit_blender() and leaves 255 behind, which is not a failure.
for t in $INSTALLED; do
  total=$((total + 1))
  out=$("$BLENDER" --background --python "$t.py" 2>&1)
  if [ "$(printf '%s' "$out" | grep -cE 'FAIL')" = 0 ]; then
    ok=$((ok + 1)); echo "  pass  $t"
  else
    bad="$bad $t"; echo "  FAIL  $t"
  fi
done

total=$((total + 1))
out=$("$BLENDER" --background --factory-startup --python test_perf.py 2>&1)
if printf '%s' "$out" | grep -q PERF_END; then
  ok=$((ok + 1)); echo "  pass  test_perf"
else
  bad="$bad test_perf"; echo "  FAIL  test_perf"
fi

echo
echo "green: $ok/$total"
[ -n "$bad" ] && { echo "failed:$bad"; exit 1; }
exit 0
