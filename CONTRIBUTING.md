# Contributing

## Before you change the solver

Read [docs/development.md](docs/development.md), in particular the trap list.
Everything on it already happened once.

The short version of the house rule: **measure, do not conclude**. Four
plausible hypotheses about chest clipping were discarded by measurement before
the real cause turned up, and one change that looked like the biggest win in the
project turned out to move no number at all. The docs say so where that is the
case, and a pull request that describes a change as a gain without a number
behind it will get asked for the number.

## What a change needs

* The whole suite green, `test_ui.py` included. It is the only test that catches
  a broken panel. Run `bash tools/run_tests.sh`.
* A **new** test that fails without the change. Write it first and confirm it
  fails.
* The before and after numbers in [docs/algorithm.md](docs/algorithm.md), in the
  fixture they came from.
* If the change moves no number, say so in the docstring and in the docs.
* An explanation of **why**, not only what. That is the style of these documents
  and it is the part that keeps being useful a month later.

## Running the addon you just edited

Blender reads from its addons folder, never from this repo:

```powershell
powershell -ExecutionPolicy Bypass -File tools\install.ps1
```

Then restart Blender or press F3 and run Reload Scripts.

## Code layout

`core/` is pure numpy and testable with no interface. `ops.py` is the bridge to
Blender, `ui.py` the panels, `props.py` the scene properties. New logic goes in
`core/`, with the operator doing nothing but assembling pieces.

## License and ported code

The project is GPL-3.0-or-later, which means code can be reused from other GPL
Blender addons. If you port any, the GPL requires preserving the copyright
notice and stating what you changed, so note it both in the file and in the
credits list at the end of [docs/algorithm.md](docs/algorithm.md). Borrowing only
the idea carries no such obligation.
