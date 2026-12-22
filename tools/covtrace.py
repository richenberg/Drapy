"""Line coverage for the suite, with no dependency outside Blender's Python.

The suite is green and green has already been shown not to be enough: three of
the four faults found the first time somebody used the brush were in lines
`--background` never runs. That was an anecdote. This turns it into a list.

    bash tools/coverage.sh

Or one test at a time, then the report:

    blender --background --factory-startup --python tools/covtrace.py -- \\
        run test_bust.py
    blender --background --factory-startup --python tools/covtrace.py -- report

`run` traces one test and writes what it touched to `.covdata/<test>.json`.
`report` reads every file in there, unions them, and prints what is left.

Why not coverage.py: it is not in Blender's Python, and installing into the
user's Blender is a change to their machine that a measurement does not get to
make. `sys.settrace` is in the standard library and this is sixty lines of it.

What counts as a line that could have run: every line number the compiler
attached bytecode to, from `co_lines()` over the module's code objects. That
is not exactly coverage.py's set (a docstring, a bare `else`, a line of a
multi line expression can differ) so read the percentages as a map of where
the holes are, not as a number to put in a badge.
"""

from __future__ import annotations

import atexit
import json
import pathlib
import runpy
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = ROOT / ".covdata"
PKG = ROOT / "drapy"

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
if not argv:
    print(__doc__)
    sys.exit(2)


def executable_lines(path: pathlib.Path) -> set[int]:
    """Every line the compiler put bytecode on, code objects included."""
    code = compile(path.read_text(encoding="utf-8"), str(path), "exec")
    seen: set[int] = set()
    stack = [code]
    while stack:
        c = stack.pop()
        for _start, _end, line in c.co_lines():
            if line:
                seen.add(line)
        for const in c.co_consts:
            if hasattr(const, "co_lines"):
                stack.append(const)
    return seen


def sources() -> list[pathlib.Path]:
    return sorted(p for p in PKG.rglob("*.py") if "__pycache__" not in p.parts)


if argv[0] == "report":
    hit: dict[str, set[int]] = {}
    files = sorted(DATA.glob("*.json"))
    if not files:
        sys.exit("no .covdata/*.json; run tools/coverage.sh first")
    for f in files:
        for name, lines in json.loads(f.read_text()).items():
            hit.setdefault(name, set()).update(lines)

    print(f"{len(files)} test runs\n")
    total_can = total_hit = 0
    holes: list[tuple[str, list[int]]] = []
    for src in sources():
        name = src.relative_to(ROOT).as_posix()
        can = executable_lines(src)
        got = hit.get(name, set()) & can
        total_can += len(can)
        total_hit += len(got)
        missed = sorted(can - got)
        pct = 100.0 * len(got) / len(can) if can else 100.0
        print(f"{pct:5.1f}%  {len(got):4d}/{len(can):<4d}  {name}")
        if missed:
            holes.append((name, missed))

    print(f"\ntotal: {total_hit}/{total_can} "
          f"({100.0 * total_hit / max(total_can, 1):.1f}%)\n")

    def ranges(nums: list[int]) -> str:
        out, start, prev = [], nums[0], nums[0]
        for n in nums[1:] + [None]:
            if n != prev + 1:
                out.append(f"{start}" if start == prev else f"{start}-{prev}")
                start = n
            prev = n
        return ", ".join(out)

    print("never run:")
    for name, missed in holes:
        print(f"  {name}: {ranges(missed)}")
    sys.exit(0)

if argv[0] != "run" or len(argv) < 2:
    print(__doc__)
    sys.exit(2)

target = argv[1]
hits: dict[str, set[int]] = {}


def tracer(frame, event, arg):
    path = frame.f_code.co_filename
    if not path.startswith(str(PKG)):
        return None
    name = pathlib.Path(path).resolve().relative_to(ROOT).as_posix()
    hits.setdefault(name, set()).add(frame.f_lineno)
    return tracer


def dump():
    DATA.mkdir(exist_ok=True)
    out = DATA / (pathlib.Path(target).stem + ".json")
    out.write_text(json.dumps({k: sorted(v) for k, v in hits.items()}),
                   encoding="utf-8")
    print(f"COVERAGE wrote {out.name}: "
          f"{sum(len(v) for v in hits.values())} lines in {len(hits)} files")


# Registered before the test runs: several tests end by quitting Blender, and
# a test that exits is still a test whose coverage counts.
atexit.register(dump)

sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
sys.settrace(tracer)
try:
    runpy.run_path(str(ROOT / "tests" / target), run_name="__main__")
finally:
    sys.settrace(None)
