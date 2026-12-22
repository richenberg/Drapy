#!/usr/bin/env bash
# Runs the whole suite under tools/covtrace.py and prints the coverage report.
#
#   bash tools/coverage.sh
#
# Same Blender override as run_tests.sh:
#   BLENDER="/c/Program Files/Blender Foundation/Blender 4.5/blender.exe" \
#     bash tools/coverage.sh
#
# Slower than run_tests.sh, since every line of drapy/ goes through a Python
# tracer. It is a map, not a gate: nothing here fails a build. What it answers
# is which lines no test has ever executed, which is the list that says what
# still needs a human in the viewport.

set -u
BLENDER="${BLENDER:-/c/Program Files/Blender Foundation/Blender 5.1/blender.exe}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [ ! -x "$BLENDER" ]; then
  echo "Blender not found at: $BLENDER"
  exit 1
fi

rm -rf "$ROOT/.covdata"

# test_install and test_ops quit Blender from inside, and test_ui needs the
# installed copy. They run here too: atexit writes the data before the quit.
for t in "$ROOT"/tests/test_*.py; do
  name="$(basename "$t")"
  case "$name" in
    test_ops.py|test_install.py|test_ui.py) flags="" ;;
    *) flags="--factory-startup" ;;
  esac
  printf '  %-20s' "${name%.py}"
  out=$("$BLENDER" --background $flags --python "$ROOT/tools/covtrace.py" \
        -- run "$name" 2>&1)
  printf '%s\n' "$out" | grep -E '^COVERAGE wrote' || echo "no data"
done

echo
"$BLENDER" --background --factory-startup --python "$ROOT/tools/covtrace.py" \
  -- report 2>&1 | sed -n '/test runs/,$p'
