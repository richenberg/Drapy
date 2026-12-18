# Changelog

Dates are the day the work landed, not a release date. Nothing has been
released yet.

## Unreleased

### 2026-12-18, the interface in English

* **The whole interface is now in English**: every property name and tooltip,
  every panel label and message, every operator name, description and report,
  the two report notes in the pipeline, and `bl_info`. The addon used to run in
  Portuguese while its documentation was in English.
* The vertex group names stay as they are (`Drapy_Rigidity`,
  `Drapy_ShrinkWeight`, `Drapy_Bust`). Renaming them would orphan the painting
  in files that already exist.
* `test_marker_ops.py` matches four operator reports and was updated with them.
* The tutorial's label glossary is gone, since there is nothing left to
  translate, and the docs name the buttons directly.
* Comments and docstrings inside the code are still in Portuguese, apart from
  `core/brush.py`. They are not user visible.

### 2026-12-18, the pull brush

* **A brush that pulls the garment by hand**, requested by the user and the
  first item on the roadmap. `drapy.brush` is a modal operator in the viewport:
  drag the cloth with the left mouse button, wheel for radius, Esc to leave.
* The solver runs on a **patch**, the brushed vertices plus a few topological
  rings, with one more ring around it pinned. A whole stroke costs 4.3 ms on a
  garment of 8066 vertices, against 30 ms for one relaxation iteration over a
  24 thousand vertex garment, which is the cost this design exists to avoid.
* Everything the brush does lives in `core/brush.py` as plain numpy, so it is
  tested headless; the modal operator only converts mouse positions and writes
  the mesh back.
* Added `brush.grow`, a plain boolean ring dilation. `Topology.dilate` fades the
  weight as it spreads and stops growing after two steps, so a request for four
  rings quietly gave three.
* New panel section **Brush**, with *Brush radius*, *Slack rings* and
  *Settle on release*.
* New test: `test_brush.py`, 20 checks. The suite is 18 tests.

### 2026-12-18, repository

* Moved the tests out of `drapy/` into `tests/`, so the addon folder holds only
  addon code and the installed copy no longer ships the suite.
* Replaced the hardcoded absolute path in every test with one
  derived from `__file__`. The repo can now live anywhere.
* Added `tools/install.ps1` and `tools/run_tests.sh`.
* Rewrote the documentation in English and split it by topic under `docs/`. The
  original Portuguese write up is kept in full at `docs/README.pt-BR.md`.
* First git history. The project had none before this.

### 2026-12-18, solver

* **Free edge length band** in the relaxation. Edge length is free inside a band
  around rest, with a weak spring (0.08) inside it and a full strength
  correction outside it, independent of the user's stretch control. Limits are
  0.95 and 1.6, both set by measurement. Takes uncovered breast vertices from
  835 to 702 in the bust fixture.
* **Require a real face** before pushing a vertex, in projection and in
  depenetration. Fixes a 303 mm teleport on open body meshes, and on closed
  meshes changes nothing at all.
* **Prevent triangle flipping** during relaxation steps, by bisection on the
  guilty vertices only. Close to a tie at the default 4 iterations, 13x better
  smallest triangle area at 20 iterations.
* The bust region became a **marker**, an Empty on the garment, and bust
  painting was removed from the interface. Region pairing alone dropped a
  too-high cup 0.0 cm, the marker drops it 13.4 cm.
* **Match along the normal**, guided rays for correspondence. The sleeve in the
  armpit ends at 25.0 mm from the arm instead of 19.3 mm.
* **Plane inequality** instead of a point target in the projection. Measured as
  a no-op on every configuration tried, kept because it is the correct
  formulation.
* New tests: `test_band.py`, `test_borda.py`, `test_dobra.py`, `test_axila.py`,
  `test_marker.py`, `test_marker_ops.py`, `test_ui.py`.

### 2026-12-17

* Renamed the whole project from `metatailor_fit` to `drapy`, with read only
  fallbacks for the old `MT_` vertex group names.
* Fixed arm bone detection rotating a leg. The shoulder cut became
  `0.62 * height`, leg names are excluded, and control rigs are refused with an
  explanation instead of rotating a random controller.
* Fixed clearing the rigidity painting bringing the old painting back. The
  operator zeroes the group instead of removing it and steps out of paint mode.
* Region pairing for the bust, querying a BVH of the chest region only. Weight
  going to chest bones rose from 63% to 100%.
* Rewrote all 24 property tooltips to state what they do, the default, and when
  to change them.
* Licensed GPL-3.0-or-later.
