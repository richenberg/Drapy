"""Run any fixture in `tests/` with different `FitSettings` defaults.

Why this exists: the question "what would happen if we changed a default" kept
being answered in a scratchpad script that was then thrown away, and the
numbers in `HANDOFF.md` had to be recorded as prose because the script that
produced them was gone. This is that script, kept.

    blender --background --factory-startup --python tools/with_defaults.py -- \
        test_bust.py bend_stiffness=0.0 relax_iterations=12

The whole suite, to see which fixtures object:

    for t in tests/test_*.py; do
      blender --background --factory-startup --python tools/with_defaults.py \
        -- "$(basename "$t")" bend_stiffness=0.0 relax_iterations=12 \
        2>&1 | grep -E '^  FAIL'
    done

Note when reading the result: `FAILS: 0` is the normal summary line of
`test_brush.py` and `test_reset.py`, not a failure. Grep for `^  FAIL`, which
is what `run_tests.sh` does, and not for `FAIL` anywhere in the line.

**What it does not change.** A fixture that names a field explicitly keeps what
it names: `FitSettings(tighten=1.0, bend_stiffness=0.05)` still gets 0.05. That
is deliberate, since those are the configurations the fixture is there to
measure, and it means the answer here is "what happens to everything the test
left to the defaults", which is the question worth asking.

Values are parsed as int when they have no decimal point and float when they
do, so write `relax_iterations=12` and `bend_stiffness=0.0`. A field that does
not exist on `FitSettings` raises rather than being silently ignored, because a
typo that quietly measures nothing is worse than no measurement.
"""

import dataclasses
import pathlib
import runpy
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
if not argv:
    print(__doc__)
    sys.exit(2)

target = argv[0]
overrides = {}
for item in argv[1:]:
    key, _, value = item.partition("=")
    overrides[key] = float(value) if "." in value else int(value)

from drapy.core import pipeline  # noqa: E402  (after sys.path)

# The third of these three is the one that actually does anything, and the
# first version of this tool shipped without it and measured nothing. A
# dataclass bakes its defaults into the signature of the `__init__` it
# generates, at class creation time. Setting the class attribute changes what
# `FitSettings.bend_stiffness` reads and nothing else; setting the field's
# `default` changes what inspects the class and nothing else. Every fixture in
# `tests/` builds `FitSettings(tighten=1.0, ...)`, so unless
# `__init__.__defaults__` is rewritten too, the patched default is never seen.
# It was caught by running `test_collar.py` through this tool and getting the
# same 65.0% area to the decimal.
init_defaults = list(pipeline.FitSettings.__init__.__defaults__)
init_fields = [f.name for f in dataclasses.fields(pipeline.FitSettings) if f.init]
if len(init_defaults) != len(init_fields):
    raise SystemExit("FitSettings has fields without defaults; this tool "
                     "assumes every field has one")

for key, value in overrides.items():
    if not hasattr(pipeline.FitSettings, key):
        raise SystemExit(f"FitSettings has no field {key!r}")
    setattr(pipeline.FitSettings, key, value)
    pipeline.FitSettings.__dataclass_fields__[key].default = value
    init_defaults[init_fields.index(key)] = value

pipeline.FitSettings.__init__.__defaults__ = tuple(init_defaults)

# And a check that it took, since the failure mode is silent by nature.
for key, value in overrides.items():
    got = getattr(pipeline.FitSettings(), key)
    if got != value:
        raise SystemExit(f"patching {key} did not take: got {got!r}")

print(f"--- {target} with "
      + ", ".join(f"{k}={v}" for k, v in overrides.items()), flush=True)
runpy.run_path(str(ROOT / "tests" / target), run_name="__main__")
