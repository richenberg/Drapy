#!/usr/bin/env bash
# Builds the installable extension zip out of drapy/, into dist/.
#
#   bash tools/build_extension.sh
#
# Override the Blender path if yours lives somewhere else:
#   BLENDER="/c/Program Files/Blender Foundation/Blender 4.5/blender.exe" \
#     bash tools/build_extension.sh
#
# Blender does the building, which is the point: `extension build` validates
# drapy/blender_manifest.toml the same way the extensions platform does, so a
# manifest that would be rejected on upload is rejected here instead. Needs
# Blender 4.2 or newer. The zip it writes is what a user drags onto Blender's
# window, or picks under Edit > Preferences > Add-ons > Install from Disk.

set -u
BLENDER="${BLENDER:-/c/Program Files/Blender Foundation/Blender 5.1/blender.exe}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [ ! -x "$BLENDER" ]; then
  echo "Blender not found at: $BLENDER"
  echo "Set BLENDER=/path/to/blender.exe and run again."
  exit 1
fi

mkdir -p "$ROOT/dist"

# Stale bytecode is excluded by the manifest's build section, but a leftover
# __pycache__ next to the source is still worth clearing: it has been served by
# Blender before and it keeps the zip honest if the exclude ever regresses.
find "$ROOT/drapy" -type d -name __pycache__ -prune -exec rm -rf {} + 2>/dev/null

"$BLENDER" --command extension build \
  --source-dir "$ROOT/drapy" \
  --output-dir "$ROOT/dist" || exit 1

echo
ls -la "$ROOT/dist"
