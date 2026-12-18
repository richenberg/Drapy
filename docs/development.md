# Development

## Layout

```
drapy/              the addon, and the only folder Blender needs
  __init__.py       bl_info, register, reload shim
  props.py          scene properties and tooltips
  ops.py            operators, the bridge to Blender
  ui.py             the sidebar panels
  core/             pure numpy, no bpy beyond BVH construction
    meshdata.py     mesh extraction, BVH, region sub mesh
    project.py      stage 1, shrinkwrap with per vertex clearance
    rigidity.py     stage 2, Kabsch per cluster
    relax.py        stage 3, PBD edge and curvature
    depen.py        stage 4, push out what got in
    markers.py      the bust marker maths
    brush.py        the pull brush, patch solve with a pinned halo
    posewarp.py     skin and unskin, bake to rest pose
    weights.py      weight transfer with uncertainty
    pipeline.py     FitSettings, fit(), FitReport
tests/              18 headless tests, run through Blender
tools/
  install.ps1       copy drapy/ into Blender's addons folder
  run_tests.sh      run the suite, print a scoreboard
  diag_peito.py     read only diagnostic for a live Blender session
docs/               this folder
```

Everything in `core/` is pure numpy and testable with no interface. `ops.py` is
the bridge to Blender, `ui.py` is the panel, `props.py` holds the scene
properties. When adding logic, put it in `core/` and leave the operator doing
nothing but assembling pieces. That is how the bust marker could be measured
before it had any panel at all.

## The edit loop

Blender reads the addon from `%APPDATA%\Blender Foundation\Blender\5.1\scripts\addons\drapy`,
never from this repo.

```powershell
powershell -ExecutionPolicy Bypass -File tools\install.ps1
```

Then restart Blender, or press F3 and run Reload Scripts. Editing the source and
testing in an open Blender without installing first is the single most expensive
mistake available here. It is what caused the "posing an arm rotated a leg" bug
report: the installed copy was 20 minutes behind the source, and the version
actually running still had the old shoulder cut.

To check which copy is which:

```bash
git diff --no-index "$APPDATA/Blender Foundation/Blender/5.1/scripts/addons/drapy/ops.py" drapy/ops.py
```

`install.ps1` clears `__pycache__` under the target, because stale bytecode
survives a copy and Blender will serve it.

## Tooltips are a contract

The properties in `props.py` all say what they do, what the default is, and when
to raise or lower them with the symptom that calls for it. The sidebar truncates
names, so the tooltip is the only place a user finds out what a control means.
Follow that pattern for any new property.

## Naming and legacy data

The addon used to be called `metatailor_fit`. Everything was renamed: the
package, `context.scene.drapy`, `bpy.ops.drapy.*`, the `DR_OT_*` and `DR_PT_*`
classes, `DrapySettings`, the `Drapy` panel category, and the vertex groups
`Drapy_Rigidity`, `Drapy_ShrinkWeight` and `Drapy_Bust`.

Old data still loads. `props.py` has `LEGACY_GROUPS` and `ops.py` has
`_find_group(obj, name)`, which reads the new name and falls back to the old
`MT_` prefixed one. Old names are **read and never written again**. Anyone who
painted under the old names keeps their work.

The same rule covers `Drapy_Bust` painted on the body. Bust painting is gone
from the interface, but a painted group is still honoured.

## Traps

These all happened. Each one cost at least an hour.

1. **Edit the source, test in Blender, see nothing change.** Covered above. It
   is first on the list because it is first in frequency.

2. **`bound_box` is pre modifier.** It led to two wrong conclusions in one
   session about where a garment was. For the real position use
   `obj.evaluated_get(depsgraph).to_mesh()`.

3. **Do not conclude without measuring.** Four plausible hypotheses about chest
   clipping were discarded by measurement before the real cause turned up. Write
   the experiment, run it, read the number.

4. **Suspect your fixture before the algorithm.** `test_bust.py` reported 7
   penetrating vertices and it was the self intersecting fixture, not the
   solver.

5. **Do not compare Blender RNA with `is`.** `g.vertex_groups.active is vg` is
   always `False`, since Blender hands back a new Python wrapper on every
   access. Compare by `.name`.

6. **Square brackets in a path break PowerShell.** A folder with brackets in
   its name turns into a wildcard pattern. Use `-LiteralPath`, which is why
   `install.ps1` uses it everywhere.

7. **Clearance is a legitimate lever for coverage.** The old advice was never to
   raise `offset` for chest clipping. Measured, that was wrong: in the bust
   fixture raising clearance to 20 mm takes uncovered breast vertices from 835
   to 84, and with 20 iterations to zero, which beats pairing at 129. In the
   crease under the breast the constraint is **inactive**, not stuck. Pairing is
   still preferable because it acts only on the cup instead of inflating the
   whole garment, but clearance and iterations are a real second lever.

8. **Jacobi corrections in `relax.py` must be divided by `inv_count`.** Without
   it a valence 6 vertex gets 6 times the correction and the solver diverges to
   around 1e27. This really happened.

9. **Do not remove a vertex group while the user is in weight paint.** Zero the
   group and step out of and back into the mode. See
   [troubleshooting.md](troubleshooting.md#clearing-the-painting-brings-it-back).

10. **Never write to the user's `.blend`.** Every diagnostic script is read only.

11. **Do not judge coverage by the garment vertex's clearance.** It reads +10 mm
    with the whole breast outside the fabric. Use `test_bust.py::uncovered`,
    which looks from the body's side. Measuring it the wrong way is how the
    tangent plane change briefly looked like the biggest win in the project.

12. **`test_fit.py` is the mesh guard, not the new test.** It caught the edge
    shrinking to 0.10x when the band floor was at 0.65. `test_band.py`, written
    for the band, passed happily, because it measured coverage and stretch, not
    compression. Run the **whole** suite between steps, not just the test for
    the step you are on.

13. **A band with no authority is not a band.** If the correction outside the
    limits uses the user's strength instead of full strength, the limit is
    decorative. Measured: the p99 of stretch went up instead of down.

14. **Do not extend the flip guard to the end of the cycle.** Tested: minimum
    area improves and 137 vertices go back inside the body, up from zero.

15. **Compare performance in the same process, best of 3.** This machine varies
    enough that comparing across runs made a 10% change look like 3x.

## Roadmap

In the order it should be taken, one step at a time, with the whole suite run
between steps.

### The brush that pulls the garment, done

Landed on 2026-12-18. The design is written up in
[algorithm.md](algorithm.md#the-pull-brush-corebrushpy) and the usage in
[tutorial.md](tutorial.md#7-pulling-a-spot-into-place-by-hand). The measurements
that decided it are kept below, because they are what any future change to the
brush has to beat.

Body and garment at 24 thousand vertices, best of 5, whole garment solve:

| Radius | Vertices | Projection | Depenetration | Total |
|---|---|---|---|---|
| 3 cm | 221 | 7.8 ms | 8.4 ms | **16 ms** (60 fps) |
| 6 cm | 583 | 16.7 ms | 19.8 ms | **37 ms** (27 fps) |
| 10 cm | 1077 | 28.6 ms | 31.8 ms | **61 ms** (16 fps) |
| 15 cm | 1695 | 37.8 ms | 44.8 ms | **83 ms** (12 fps) |

Writing all 24 thousand vertices back with `foreach_set` costs **1.4 ms**, so
there was never a need to write only the affected slice. The relaxation was the
real threat: numpy over all edges, 30 ms per iteration regardless of brush size,
which is why it runs on the sub mesh and not on the garment. As shipped, a whole
stroke, drag plus projection plus relaxation plus depenetration, costs 4.3 ms on
8066 vertices.

What is still open on it:

* **No stroke by stroke undo.** Leaving the brush pushes one undo step for the
  whole session. Blender gives a modal operator no clean way to push an undo
  step per stroke without also pushing one per mouse move.
* **No smoothing or pinning mode.** Only pulling. A smooth mode would be a few
  lines, `Topology.smooth` restricted to the core, and nobody has asked for it.
* **The garment BVH is rebuilt on mouse release**, which is the pick accuracy
  the next stroke needs, and it is O(garment) rather than O(patch). On a very
  heavy mesh that shows up as a pause when you let go; it has not been measured
  as a problem yet.

### Larger rewrites, only after that

Each of these replaces a stage, so each needs its own decision.

* **Overlapping shape matching** (Müller et al. 2005), local shape preservation
  everywhere instead of only on painted regions. Replaces or complements the per
  cluster Kabsch.
* **ARAP by SVD** (Sumner et al. 2007) in place of the PBD edge plus curvature
  relaxation.
* **Self collision.** There is nothing at all right now.
* **Adaptive barycentric probes**, subdividing only the triangles that actually
  cross the body. Today the fit only tests **vertices**, so a thin bone can pass
  between two garment vertices unnoticed.

### Documentation and interface

* The interface was translated to English on 2026-12-18: property names and
  tooltips, panel strings, operator labels, descriptions and reports, the two
  report notes in `core/pipeline.py`, and `bl_info`. The vertex group names
  (`Drapy_Rigidity`, `Drapy_ShrinkWeight`, `Drapy_Bust`) were left alone on
  purpose, because renaming them would orphan painting in files that already
  exist. Four report strings are matched by `test_marker_ops.py`: change one
  and that test has to change with it.
* **Comments and docstrings in `ops.py` and in `core/` are still Portuguese**,
  `core/brush.py` aside. None of it is user visible, so it was left out of the
  translation. Doing it is mechanical, and worth a pass of its own rather than
  a line here and there, which would leave the files half and half.
* The tutorial has no screenshots yet. The panel sections and the Empty
  placement for the bust marker are the two places where a picture would save
  the most words.
