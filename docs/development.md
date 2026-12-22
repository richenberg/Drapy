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
    shapematch.py   stage 2b, overlapping shape matching, off by default
    relax.py        stage 3, PBD edge and curvature
    arap.py         stage 3, alternative, as rigid as possible
    selfcol.py      stage 3b, the garment against itself, off by default
    depen.py        stage 4, push out what got in
    probes.py       stage 5, probes inside the faces
    markers.py      the bust marker maths
    brush.py        the pull brush, patch solve with a pinned halo
    posewarp.py     skin and unskin, bake to rest pose
    weights.py      weight transfer with uncertainty
    pipeline.py     FitSettings, fit(), FitReport
tests/              25 headless tests, run through Blender
tools/
  install.ps1       copy drapy/ into Blender's addons folder
  run_tests.sh      run the suite, print a scoreboard
  with_defaults.py  run one fixture with different FitSettings defaults
  diag_chest.py     read only diagnostic for a live Blender session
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

## Packaging and CI

`drapy/blender_manifest.toml` is what Blender 4.2 and newer read to install the
addon as an extension. `bl_info` in `__init__.py` stays, and both have to say
the same version: Blender ignores `bl_info` for an extension, and it is all
Blender looks at for the copy `install.ps1` puts in `scripts/addons`. Bump the
two together.

```bash
bash tools/build_extension.sh
```

Blender builds the zip itself, with `--command extension build`, which
validates the manifest exactly as the extensions platform does. A tagline over
64 characters or a tag that is not on Blender's list fails here rather than on
upload.

`.github/workflows/tests.yml` runs the whole suite on each push and pull
request, on **5.1 and on 4.5 LTS**, resolving the latest patch release of each
from download.blender.org rather than pinning, so a new patch does not 404 the
workflow. It retries that listing and then falls back to a pinned patch:
download.blender.org answered one runner with 403 having served the same URL a
minute earlier, and somebody else's rate limit is not a reason to fail a
suite. The workflow copies `drapy/` into
`~/.config/blender/<series>/scripts/addons` for the three tests that run
without `--factory-startup`, which is the Linux half of what `install.ps1`
does. A second job builds the zip with 4.5, the oldest Blender the manifest
claims, and uploads it, so every commit has an installable artifact.

#### The suite on 4.5

**5.1 is required and 4.5 is not.** The first thing the 4.5 leg found was a
real bug, on the day it was added: `PoseBone.select` is Blender 5, a comment
in `ops.py` claimed it exists in 4.x as well, and on 4.5 it raises
`AttributeError`. It took out *Pose arms* and the panel drawn above it, where
a `draw()` that raises puts an error message where the sidebar should be. So
the addon was broken on the floor its own manifest promises, and had been
since the manifest was written. `ops.bone_selected` reads `PoseBone.select`
when it is there and falls back to `Bone.select`, and `test_detect.py` checks
both against stand-ins, so it is locked on a Blender that has only one of
them. Two fixtures were crashing on it, `test_detect` and `test_warp`, and
neither was reported as a failure until trap 22 was fixed in the same hour.

What is left on 4.5 is one fixture, `test_fold`, on the assertion that the
fold guard saves area:

| | smallest triangle area | |
|---|---|---|
| | with the guard | without it |
| Blender 5.1 | 2.2e-06 | 1.7e-07 |
| Blender 4.5 | 2.2e-06 | 1.6e-06 |

The guarded run is identical to two significant figures on both. What differs
is the run **without** the guard, which is the fixture deliberately letting
triangles flip, and a smallest triangle area under a chaotic process is not a
portable quantity: a difference in `BVHTree.find_nearest` at the last bits is
enough to change which triangles collapse. So the guard measures 13x on 5.1 and
1x on 4.5, and the other assertion in the same test, the count of triangles left
flipped, passes on both, 20 against 24 on 4.5 and 18 against 24 on 5.1.

Nothing here says the guard is worse on 4.5. It says that one assertion locks a
number that only holds on one version, which makes it the fixture's problem and
not the garment's. The 4.5 leg of the matrix stays, informational, so the floor
is watched rather than assumed, and rewriting that assertion around a portable
quantity is open work.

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
   access. Compare by `.name`, or by `==`, which compares the underlying
   pointer.

   This one was walked into a second time, months after it was written down
   here. The brush's draw callback held `op.area` from `invoke` and compared
   it with `bpy.context.area` using `is`, so it returned before drawing
   anything and the brush had no cursor at all for its whole first day. It is
   `ops._same_area` now, and `test_brush.py` proves `is` fails on a non ID
   struct before checking the fix, so the trap itself is in the suite.

   Worth knowing which way it falls: an **ID** datablock (Object, Mesh, Scene)
   does keep one Python instance, so `is` works there. Everything that is not
   an ID (Area, Region, VertexGroup, RenderSettings) does not. That is why the
   rule looks wrong half the time you test it.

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

16. **Do not measure a fold against the original normal.** Cloth dragged a
    third of the way round a body has every right to have rotated past 90
    degrees without being inside out, and a test that counts that as a flip
    reports failures that are not there. Count faces whose normal points
    **back at the body**. Both metrics were run side by side on the brush and
    they disagreed on exactly the triangles that mattered.

17. **One cause is rarely the cause.** The brush turned cloth inside out for
    three unrelated reasons at once: the drag jumping to the end of the mouse
    move, one relaxation pass per event being too few for a long stroke, and a
    single jump bigger than the brush. Each fix leaves the other two
    untouched, and the first one measured looked like the whole story.

18. **A percentile only sees the tail it is pointed at.** Every figure this
    project recorded about the area loss was a 99th percentile of edge strain,
    which measures edges that *stretched*, while the cloth was leaving by
    getting shorter. A whole wrong explanation, shear, was built on it and
    survived three fixtures. If a measurement says a quantity is fine and
    another measurement says the thing it governs is not, the first one is
    probably pointed the wrong way. Print both tails.

19. **Check that an edit landed, especially a backgrounded one.** A script
    writing three documentation files ran in a backgrounded shell, failed on a
    stale anchor string with an `AssertionError`, and only the tail of its
    output was read, which showed the test suite going green. The commit that
    followed described prose that did not exist in it. Two rules out of one
    hour: do not put file edits in a backgrounded command whose output you will
    only skim, and grep for the thing you just wrote before saying it is
    written.

20. **Patching a dataclass's defaults does not reach its `__init__`.** A
    dataclass bakes its field defaults into the signature of the constructor it
    generates, at class creation time. `setattr(FitSettings, "bend_stiffness",
    0.0)` changes what the attribute reads and nothing a caller gets, and so
    does rewriting `__dataclass_fields__[...].default`. Every fixture builds
    `FitSettings(tighten=1.0, ...)`, so a whole suite was run against patched
    defaults, reported as passing, and had measured nothing at all. The third
    thing, `__init__.__defaults__`, is the one that works, and
    `tools/with_defaults.py` now writes all three and then asserts that
    `FitSettings()` really came back with the value. It was caught only because
    one fixture returned a figure identical to the unpatched run **to the
    decimal**, which is the shape of a silent no-op.

21. **A tessellated body's surface is not the radius its vertices were built
    at.** `tools/diag_selfcol.py`, first version, asked how much cloth the self
    collision stage leaves inside a 400 mm ball by counting vertices with a
    radius under 0.400. The ball has 18 rings and 24 segments, so its faces sit
    up to 6 mm under that radius, and cloth lying correctly on a face counts as
    6 mm deep inside the body. It reported 816 vertices inside at the defaults
    with the stage switched off, which would have been a serious bug in the
    depenetration if it had been true, and was the tessellation. Measure inside
    the body the way the fixtures do, with `bvh.find_nearest` and the dot
    product against the body's normal. Third one of these in two days: the
    measurement is the part most likely to be wrong, not the cloth.

22. **A test that raises was counted as a pass.** `blender --background
    --python x.py` exits **0** when the script raises: the traceback goes to
    stderr and the exit code does not move. `run_tests.sh` asked for exit 0
    and no line starting with `  FAIL`, and a fixture that died on its first
    call printed neither, so the suite reported 28/28 with `test_brush`
    raising `AttributeError` before its first check. It was found by reading
    that test's own output for an unrelated reason, which is luck and not a
    process. The runner now greps for `Traceback (most recent call last)` as
    well and prints the exception line. Any runner written against Blender
    needs that check, because the exit code is not one. Within the hour it
    paid for itself twice: on 4.5 it turned up `test_detect` and `test_warp`
    crashing on `PoseBone.select`, a bug in the addon that the version matrix
    had been reporting as 27 of 28 with one unrelated failure. Scope it: the first
    version of the check greped for the word `Traceback` and failed the three
    tests that run without `--factory-startup`, on a traceback raised by an
    unrelated addon in the same Blender, which builds a GPU shader on import
    and cannot in background mode. A traceback counts only if Drapy is in it.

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

### Adaptive barycentric probes, done

Landed on 2026-12-18, chosen by the user from the four rewrites below. The
design is written up in [algorithm.md](algorithm.md#5-probes-inside-the-faces-coreprobespy)
and the measurements that decided every part of it are kept there, because they
are what any future change has to beat. The short version: `BVHTree.overlap`
names the faces the body actually crosses, each one is subdivided in barycentric
space until a probe is **proved** clear by the one-metre-per-metre bound on a
signed distance, and the correction goes back to the three corners as a
one-sided position constraint, combined by maximum rather than by mean.

Three things were got wrong on the way in and are worth not repeating:

* **Stopping at the first penetrating probe** stalls the solver. It samples the
  same centroid every iteration, asks for the same shortfall, and the piece
  settles short of the skin for good.
* **Averaging the corrections** is worse than useless. A face that is mostly
  clear drags the mean below what its deepest spot asked for: 5.9 mm of lift
  against 10.9 mm for the maximum rule, at the same depth.
* **A long needle cannot be un-pierced.** The push is along the body's normal,
  which on a needle is almost horizontal, so the cloth slides around it rather
  than off it. The stage resolves shallow penetration, which is the only kind
  the solver produces.

**`Prevent flipping` is now a safety net for a case that no longer arises**,
and that was measured on 2026-12-18 rather than assumed. On the bust fixture,
default relaxation, with the probes on: 536 inverted triangles with the guard
against 515 without, smallest area 6.15e-06 against 6.16e-06, and 9% of the
time. It neither helps nor hurts. With the probes **off** it is still worth
what it always was: at 20 relaxation iterations, smallest area 2.20e-06 with
it against 1.66e-07 without, a thirteenfold save.

It stays on by default, deliberately. The probes have a checkbox, so the
configuration where the guard matters is one click away, and removing a safety
net on the evidence of a single fixture is not a trade worth 9% of a stage that
costs 0.3 s on an ordinary fit. Tying the two controls together was considered
and dropped: a checkbox that quietly changes meaning because of another
checkbox is worse than the 9%.

What is still open on it:

* **Proximity is not covered, only crossing.** A face whose middle comes within
  the margin of the body without crossing it is not reported, because `overlap`
  cannot grow the body by the margin. The vertex test has the same gap, and the
  solver walking into penetration gradually is what makes it tolerable.
* **The brush does not probe.** `core/brush.py` solves a patch and would need a
  garment tree per stroke. Nobody has asked, and a stroke is a human saying
  where the cloth goes.
* **The garment tree is shared with self collision** since 2026-12-21, through
  `meshdata.TreeCache`. It is still rebuilt whenever the positions moved since
  the stored tree was built, which depenetration between the two stages
  usually makes them do; see the note under self collision below.

### The brush after its first real session, done

Landed on 2026-12-18, the same day the brush shipped, after the first person
used it. Four findings, all of them real, written up in
[algorithm.md](algorithm.md#the-drag-is-free-the-release-is-a-fit) and in the
changelog: the cursor was never drawn (trap 5 again), nothing said the brush
was running or how to leave, the cloth stayed where it was dropped, and there
was no mirror.

The lesson worth keeping is not any of the four. It is that a modal operator
cannot be tested headless, so **everything about it that can be pulled out
into plain numpy has to be**, and everything that cannot has to be looked at
by a human before it is called done. Three of the four findings were in the
twenty lines that `--background` never runs.

A second session the same day reported the brush turning cloth inside out:
patches of red in the face orientation overlay. Three separate causes, three
separate answers, all of them measured and written up in
[algorithm.md](algorithm.md#three-different-ways-a-stroke-folds-and-three-different-answers).
The lesson there is the table itself: the obvious single fix would have been
more relaxation, and more relaxation does nothing at all for two of the three.

What is still open on it:

* **No stroke by stroke undo**, unchanged. See the brush section above.
* **No smoothing or pinning mode**, unchanged. Nobody has asked yet.
* **A sustained sprint still folds the cloth.** Twenty consecutive events of
  4 cm, 80 cm of travel without letting go, leaves about four faces inside
  out. The number is in `test_brush.py` as a measurement, not as a promise.
  Fixing it properly means recognising an everted dimple, which is a patch of
  cloth that agrees with itself: only the body can say it is wrong, so it
  wants a body query per face and belongs with self collision below.
* **The banner is drawn at a fixed size.** `blf.size(0, 13)` ignores the
  interface scale, so on a high DPI screen it is small. It has not been seen
  on one yet.
* **Mirror doubles the patch and so doubles the cost of a stroke.** On the
  measurements above that puts a 10 cm brush at around 120 ms, which is below
  the useful frame rate. Nobody has brushed with mirror on a heavy mesh yet.

### Reset the garment, done

Landed on 2026-12-18, out of the same session: the user asked for a way to
start the piece over. The snapshot is a `FLOAT_VECTOR` point attribute written
on the first fit or the first brush stroke and never overwritten.

The part worth not getting wrong again: **a point attribute cannot tell you
the mesh changed**. Blender resizes it along with the mesh, so after deleting
a vertex the stored shape has exactly as many entries as the mesh and passes
every length check, while vertices added later arrive holding `(0, 0, 0)` and
restoring those collapses them onto the origin. The vertex count is stored
beside it in a mesh custom property, and that is what the refusal is based on.

What is still open on it:

* **It restores positions only.** A fit that also transferred weights or added
  an Armature modifier is not undone by it, and the button says so.
* **There is no way to drop the snapshot** short of deleting the attribute by
  hand in the spreadsheet. It costs 12 bytes a vertex and nobody has minded.

### Overlapping shape matching, done, and off by default

Landed on 2026-12-21, the first of the three larger rewrites. `core/shapematch.py`,
the *Local shape* panel, and `test_shapematch.py` with 21 checks. The design and
every measurement are in
[algorithm.md](algorithm.md#2b-overlapping-shape-matching-coreshapematchpy).

**It ships off, and the table in algorithm.md is the reason.** It reduces shear
by 13 to 16% on the bust fixture, and it is the only stage in the pipeline that
touches shear at all, but in exchange the 99th percentile of stretch rises from
1.89x to 2.04x and the most compressed edge goes from 0.25x to 0.09x. That is a
trade, not a win, and the honest thing was to ship it as a control with the
trade written down rather than to turn it on and quietly give back what the
free edge length band bought.

Three mistakes made on the way in, all three in `rotations`, and all three
worth not repeating:

* a surface region's covariance is **exactly** singular, because a one ring of
  a sheet lies in a plane. An epsilon does not fix it at a garment's scale;
  pairing the rest normal with the current one does;
* a Newton iteration on a matrix whose singular values are 1e-6 overshoots by
  1e+6 and does not come back. Scale the covariance first;
* the polar factor is the **transpose** of the Kabsch rotation. Getting this
  wrong returns a valid rotation that turns the wrong way, and nothing
  complains.

Two measurements worth reusing elsewhere, both the same lesson: allocating a
temporary per pair is what costs, not the arithmetic. Nine `bincount` calls
over the columns beat one `np.add.at` over an array of outer products 6.8 ms
against 42.4 ms on 24 thousand vertices, and `bincount` beat `np.add.at` 1.6 ms
against 6.8 ms on plain vectors. **`meshdata.vertex_normals` still uses
`np.add.at`**, and the same change there measured 9.9 ms against 4.0 ms with
identical results. It was deliberately left out of this commit: it runs in the
projection loop of every stage, so changing it could move numbers that other
tests lock, and it deserves its own commit and its own suite run.

What is still open on it:

* **It fights the free edge length band**, and the band wins on a bulge, which
  is the right outcome. The stage is for a skewed panel, not for a piece that
  will not reach a relief. Nobody has tried it on a garment that is actually
  skewed, because the fixtures here are all about reaching the body.
* **The regions are rebuilt per fit, not cached on the mesh.** 13 ms at one
  ring, 136 ms at two, where the cost is `np.unique` over a million pairs.
* **Two rings cost 19 members a region against 7 and bought nothing measurable**
  here, same shear as one ring at strength 1.0. It is kept because a dense
  mesh's one ring is a few millimetres across, and that case is not in any
  fixture.

### As rigid as possible, done, and also off by default

Landed on 2026-12-21, the second of the three larger rewrites. `core/arap.py`,
the *Method* control in the Relaxation panel, and `test_arap.py` with 21
checks. The design and every measurement are in
[algorithm.md](algorithm.md#as-rigid-as-possible-the-alternative-corearappy).

It was built as an alternative behind a control and **not** as a replacement
for `relax.py`, which is what the roadmap originally said, and the measurement
is why. On a flat sheet pushed out of square it beats the springs on shear
(0.00330 against 0.00349) and on mean edge error (0.0689 against 0.0740), and
never compresses an edge at all. On the bust fixture it loses on everything but
coverage: shear 0.00526 against 0.00416, p99 stretch 2.16x against 1.89x, and
824 vertices needing depenetration against 349. Ripping the springs out on the
strength of the sheet result would have given back everything the free edge
length band was measured to buy.

Four things worth not repeating:

* **No scipy, so no sparse solve.** The global step is a Jacobi sweep over the
  weighted Laplacian, which converges slowly by design. It is tolerable only
  because the stage runs inside the fit's own cycles and the projection keeps
  handing it a fresh, mostly local error.
* **Cotangent weights have to be clamped at zero.** An obtuse triangle gives a
  negative weight, and a negative weight in a Jacobi sweep pushes a vertex away
  from the energy's minimum. On the flat test sheet 900 of 2760 weights are
  clamped.
* The singular covariance of a flat one ring is the same trap as in shape
  matching, and the same shell term fixes it. Both are imported from
  `shapematch` rather than written twice.
* `relax.relax` takes its first arguments **positionally**
  (`positions, rest, edges, topo, iterations, stretch_stiffness,
  bend_stiffness`), which cost two failed attempts at the comparison.

What is still open on it:

* **The brush offers it since 2026-12-21.** `brush.BrushSettings` gained
  `relax_method` and `arap_strength`, filled from the same panel control the
  fit reads, so a piece cannot end up with the springs in one place and ARAP
  in another. The patch's cotangent weights are rebuilt per `settle` call,
  since the sub mesh is new every stroke: 7.2 ms an event against 6.1 ms with
  the springs, on 8066 vertices. What is still fixed is the three relaxation
  passes, which were tuned against the springs.
* **Nobody has tried it on a garment that is actually skewed**, which is the
  same gap shape matching has: every fixture here is about reaching the body.
* **The sweep count is the fit's own `relax_iterations`**, which was tuned for
  the springs. ARAP may well want more, and nothing has measured that.

### Self collision, done, and off by default

Landed on 2026-12-21, the last of the three larger rewrites. `core/selfcol.py`,
the *Self collision* panel, and `test_selfcol.py` with 23 checks. The design and
every measurement are in
[algorithm.md](algorithm.md#3b-self-collision-coreselfcolpy).

The one thing to carry away: **the side a vertex belongs on cannot be read off
the current positions.** Pushing each corner further out on the side it is
already on is what ordinary cloth repulsion does, and on a sphere folded
through itself it took the intersecting pairs from 170 to 484 and left them
there, because repulsion applied to a pair that has already crossed drives it
the rest of the way through. Reading the side from the rest shape instead takes
the same fixture to zero in two passes, moving no vertex more than 1.33 mm.
`test_selfcol.py` reproduces the broken version on purpose, so that nobody
removes the rest argument as an unnecessary extra.

What is still open on it:

* **Edge against edge, done on 2026-12-21.** Two sheets crossing with no vertex
  of either inside the other, like the bars of a cross, used to be invisible to
  this stage: `overlap` reported the pair and the corner test had nothing to
  say about it. Now each reported pair also has its nine edge
  pairs tested, and a pair goes to the edge test only when the corner test
  said nothing about it, since running both on one pair overshoots. The
  crossed bars fixture in `test_selfcol.py` is the case it opens up.
* **A garment that arrives tangled stays tangled**, because the rest shape is
  where the side is read from and the tangle is in it. Reset the garment is the
  answer, and nothing says so in the interface yet.
* **It does not reach zero inside the fit**, by design: it runs before the body
  stages and they press the layers back together. The table in algorithm.md has
  the number for giving it the last word instead, which is zero crossings and
  five more vertices inside the body than not running it at all.
* **The tree is rebuilt every pass**, which is most of what the stage costs,
  but it is no longer rebuilt twice a cycle. `meshdata.TreeCache`, added on
  2026-12-21, holds one tree over the garment's own triangles and hands it to
  whichever of this stage and `probes.py` asks next, comparing the positions
  rather than trusting them: the stored tree comes back only when the array it
  is asked about equals the one it was built from, element for element. On the
  two shell fixture a four cycle fit builds 4 trees and reuses 4, and proving
  a hit on 10 thousand vertices costs 0.03 ms against 6.6 ms for a build. What
  it does **not** do is make one pass of this stage cheaper: within the stage
  the positions change every pass, as they must.

### Larger rewrites, all three done

Overlapping shape matching, as rigid as possible, and self collision all landed
on 2026-12-21, and all three ship **off by default** with the trade written
down. That is not timidity, it is what the fixtures said: each one wins on the
problem it was built for and loses on the bust, which is the fixture the
defaults were tuned against.

### The shape fixture, done

The fixture those three were missing, written 2026-12-21: `tests/test_pleat.py`,
an accordion pleated band around a plain cylinder. Every other fixture in
`tests/` asks whether the cloth reaches the body, and on a question about reach
a stage about shape has nothing to win. This one starts 6 mm clear at the
pleat's valleys, so **reach is free**, and the file checks that before it
checks anything else: all four configurations end at the same 2.00 mm, to
within 0.0001 mm. What is left to measure is shape alone.

What it found is worth more than the stages it was built to judge. Asked to
tighten, the default solver keeps 27.3% of the pleat's depth and **67.6% of the
garment's surface area**, with the 99th percentile of edge strain at 1.053
against a band that does not close until 1.6. A third of the cloth left, and
not one edge came near the limit that is supposed to hold cloth. **The stretch
band guards edge length, which is not the same as guarding cloth**: area leaves
through shear, and edge length and curvature between them have no opinion about
shear at all. That is the same shape of blind spot as the one the probes close,
a test that is sound about what it measures and silent about what it does not.

At equal reach, shape matching takes the pleat to 34.5%, ARAP to 39.7%, and
the two together to 43.1% with the area at 71.7%, for 1.20x the time. A denser
band, 24 pleats 45 mm deep, drives 4004 crossings through itself under the same
tightening, which self collision takes to 245 in one pass and 23 in three, and
the three stages together to none.

Two things the file is careful about, and the next person should keep:

* **The honest negative.** Untangling the dense band costs area, 55.9% against
  63.5% with nothing on. The two are not comparable as they stand, because the
  larger figure counts cloth lying through cloth, but it is in the file anyway.
  Somebody will compute it and should not have to wonder whether it was
  noticed.
* **Preserving looseness keeps the pleat on its own**, so with `tighten` at 0
  the stages have nothing to add. That is checked, because it names the control
  that poses the problem. The answer to "when should I turn these on" is
  "when you tighten a garment that has shape of its own", and that sentence is
  worth more to a user than any of the percentages.

### The other two fixtures, done, and they change the answer

`tests/test_sleeve.py` and `tests/test_collar.py`, written 2026-12-22, are the
two the section above asked for, on the pleat's protocol exactly: `tighten=1.0`,
five configurations, reach checked across all of them before anything else is
compared.

**The sleeve** is a plain tube of 75 mm radius over a 35 mm arm, 40 mm of air,
1800 vertices, with no feature of any kind. **The collar** is a cone flaring
from 65 to 120 mm on a 60 mm neck, 936 vertices, with a free edge where the
flare is: a large feature, but a smooth one.

The three stages gain **0.5 points of area on the sleeve and 1.0 on the
collar**, against half the pleat again on the pleat. That is the verdict, and it
is narrower than the pleat alone suggested: the gain comes from a *crease*, a
feature with a sharp local shape that a stage preserving local shape can hold.
A tube has no local feature and a flare is smooth, so there is nothing to grip
and the stages do almost nothing. **The defaults do not change on this
evidence.** These stages are worth turning on for a garment with creased or
folded detail, and not otherwise.

What the two did corroborate is the bigger finding, and they corroborate it
hard. The sleeve keeps **53.0% of its area** at a 99th percentile strain of
1.038 and the collar **65.0% at 1.007**. Both lost cloth the way the pleat did,
neither moved an edge by a measurable amount, and the collar's flare does not
survive in any configuration: 120 mm of rest radius ends between 66.5 and
67.8 mm, which is the neck.

The collar also answers the objection that covers all three fixtures, that the
cloth loses area because a coarse mesh has no freedom to do anything else. The
same 936 vertices distributed the other way round, 36 segments around and 25
rings along instead of 72 and 12, stretch to **1.420** at the 99th percentile,
well inside the band, and land on the same area and the same flare. The freedom
is there and taking it changes nothing, because **the area is not leaving
through the edges**.

### The diagnosis was wrong, and here is the right one

Written 2026-12-22, same day, after the sleeve and the collar made the earlier
explanation impossible to keep.

The pleat concluded that the area left through **shear**, because the 99th
percentile of edge strain was 1.05 against a band that does not close until
1.6: no edge anywhere near its limit, so whatever was happening had to be the
one thing edge length cannot see. That reasoning has a hole in it. **A
triangle's area is fixed by its three edge lengths.** A garment cannot lose a
third of its area with its edges at rest length, so the edges were never at
rest length and the percentile was simply looking at the wrong tail.

The full distribution, measured on all three fixtures:

| Fixture | Area kept | Shortest edge | 1st pct | 99th pct | Edges under the 0.95 floor |
|---|---|---|---|---|---|
| Pleat | 67.6% | 0.566 | 0.566 | 1.053 | 67.1% |
| Sleeve | 53.0% | 0.515 | 0.516 | 1.038 | 67.0% |
| Collar | 65.0% | 0.552 | 0.554 | 1.007 | 90.1% |

Between two thirds and nine tenths of the edges end **shorter than the band's
floor allows**, some of them at little more than half their rest length. The
cloth left by compression, through a limit that is meant to be hard, and every
number the project had recorded about it was a measurement of the tail where
nothing happened. The three fixtures now print both tails and check the low one.

**The band's floor is not enforced in practice, and it is the bend constraint
that stops it.** Within one relaxation iteration the stretch correction is
divided by valence, around six on a quad grid, because a Jacobi solver diverges
without that division. The bend correction is not divided at all: it goes in as
`(rest_lap - lap) * bend_stiffness`, times mobility, whole. At the default 0.15
against a stretch correction worth about a sixth of its error, the bend wins,
and what it is defending is the original curvature of a garment that has since
been pulled onto a body it no longer has the circumference for.

Measured on the fitted collar, with nothing pulling back: 100 iterations of the
relaxation on its own take the area from 65.0% to 70.8%, and the same 100 with
the bend constraint off take it to **93.3%**, the shortest edge from 0.552 to
0.879. The guard is not the fold limit, which changes nothing here, and not the
inner spring; it is the bend.

Inside the pipeline the two cannot be separated, because the projection
reasserts itself every cycle. Neither change on its own does much, and together
they do a great deal:

| Fixture | Default | Bend 0 | 12 iterations | Bend 0 and 12 iterations |
|---|---|---|---|---|
| Pleat | 67.6% | 63.7% | 74.8% | **80.1%** |
| Sleeve | 53.0% | 53.0% | 54.1% | **83.0%** |
| Collar | 65.0% | 65.9% | 66.7% | **80.8%** |
| Bulge | 74.0% | 74.4% | 74.1% | **75.9%** |

The bulge is a cylinder with a Gaussian swelling, added so that "keeps its
area" could not be bought by refusing to follow the shape underneath. In the
last column every one of the four also ends at **exactly 2.00 mm**, which is
`depen_margin`, the closest the solver will put cloth to a body, where the
default leaves the sleeve 4.44 mm off the arm: the cloth is kept *and* the fit
is closer, which is the combination that makes this worth chasing rather than a
trade.

**None of this has been turned on, and the fixture written next says most of
why.** `tests/test_area.py`, same day, is the reach-free area fixture on a body
with relief that the paragraph above asked for: a cylinder with a Gaussian
swelling, 50 mm of radius rising to 75 at the peak, under a plain 90 mm tube.
The bulge in the table above was a scratchpad shape; this is the same question
written down as a test, with the cloth checked to be on the swelling rather
than bridging over it, which is what makes the rest of it mean anything.

On that fixture the candidate change is worth **+1.9 points of area**, against
+13, +30 and +16 on the three cylinders, and it puts one triangle through
another where the default puts none. Self collision clears the crossing, at the
cost of being switched on as well. What survives is the reach: 2.00 mm, the
depenetration margin, against 3.83 mm at the defaults.

So **relief is most of what the bend constraint was holding**, which is exactly
what it is for, and the cylinders could not have told anybody that.

### What the whole suite says about the candidate, which is more than expected

Measured with `tools/with_defaults.py`, which runs any fixture with patched
`FitSettings` defaults and exists because this kind of question kept being
answered in scratchpad scripts that were then lost. Read trap 20 before
trusting it: the first version of it patched the defaults in two of the three
places that matter and measured nothing, reported as a clean pass.

With `bend_stiffness=0.0` and `relax_iterations=12` as the defaults, **the
fixtures the defaults were tuned against hold**: `test_bust`, `test_coat`,
`test_band`, `test_fit`, `test_looseness`, `test_brush`, `test_armpit`,
`test_marker`, `test_marker_ops`, `test_border`, `test_warp`, `test_pose`,
`test_shapematch`, `test_arap` and `test_bvhcache` all pass unchanged. On the
bust in particular, coverage stays perfect, 0 of 2065 breast vertices
uncovered, with no vertex inside the body, in every configuration tried.

The four area fixtures fail, which is them doing their job: they assert the
loss, and the loss is what the change reduces. What is left is three real
objections and one real cost.

* **Self collision costs extra depenetration.** `test_selfcol` locks that
  turning the stage on does not push more vertices into the body; under the
  candidate it does, 74 against 63. ~~That is a genuine interaction and nobody
  has looked at why.~~ **Looked at on 2026-12-22, and it is the test rather
  than the garment**, which is the opposite of what this bullet claimed. See
  *What the extra depenetration turned out to be* below.
* **The reach-free protocol breaks on the sleeve.** The five configurations end
  4.51 mm apart instead of 0.58, so the comparison that makes those fixtures
  mean anything stops holding, and the fixtures would need rewriting around the
  new defaults before they could judge them.
* **`test_fold` and `test_probes` stop reproducing their own blind spots.** The
  fold guard saves no area (1x) and nothing is pierced for the probes to find.
  Neither is a regression in the garment; both mean a test that no longer
  measures what it was written for, which is its own kind of debt.
* **The bust stretches more.** Area 136% of rest at the defaults against 166%,
  and the 99th percentile of edge strain 2.10 against 2.37. The worst edge
  improves, 4.88 against 3.72, and the most compressed improves too, 0.134
  against 0.242, so this is a redistribution rather than a straight loss. It is
  still the quantity `test_band.py` was tuned to hold down.

**So the evidence is now mostly for the change and the defaults still should
not move yet.** What is missing is not another headless measurement. It is
somebody looking at a real garment on a real body, which is the top of the list
in `HANDOFF.md` for reasons that have nothing to do with this. What is settled
is that the thing to chase lives in `relax.py`, between the valence division
and the bend, and not in the three optional stages.

### The middle answer, tried, and it is the worst of the three

`relax.bend_by_valence`, added 2026-12-22, divides the bend correction by the
same valence the stretch correction is divided by, instead of dropping the bend
altogether. It is the asymmetry the diagnosis names, so it looked like the
sensible middle, and it is kept in the tree **off** for one reason: the next
person will think of it too.

It buys no cloth anywhere: the sleeve 52.9% against 53.0%, the collar 65.4%
against 65.0%, the relief fixture 74.3% against 74.0%. On the pleat it is worse
than the default on both counts, 65.1% of area against 67.6% and the pleat's
**depth 13.0% against 27.3%**, half of what shape survived. On the bust it
reaches 150.7% of rest area, which on that fixture means more stretch, with
both tails worse than the default: the longest edge 6.18x against 4.88x, the
shortest 0.066 against 0.134.

So the three answers are not a scale with a safe middle. Dropping the bend
keeps far more cloth and costs a crossing, keeping it keeps the least cloth,
and halving its authority collects the costs of both. The row is in
`tests/test_area.py`, the numbers are in the docstring of `relax.relax`, and
`tools/with_defaults.py` reproduces any of it.

### The order of the two constraints, tried and removed

The cheapest thing the diagnosis suggests, tried the same day and **not kept**:
run the stretch constraint *last* within each relaxation iteration instead of
first, so the one holding edge length is the one whose correction is not then
partly undone. No strength changes and no count changes, only which of the two
has the last word, and on cloth the projection has compressed that is the whole
argument between them.

It changes nothing measurable. Sleeve 53.0% of its area against 53.0%, collar
65.0% against 65.0%, the relief fixture 74.0% against 74.0%, pleat 68.2%
against 67.6% with its depth 28.0% against 27.3%. Three of the four identical
to three significant figures.

Why, as far as anybody can tell: the relaxation gets four iterations and then
the projection runs again, so whichever constraint finished last inside an
iteration has its result reconsidered immediately. The order would matter in a
solver that converged within the stage. This one does not converge within the
stage, by design, which is the same reason the stretch correction loses the
argument at all.

The flag was written, measured and removed, because a switch that changes
nothing is a liability in a solver and these two paragraphs carry everything it
knew. `bend_by_valence` was kept in the same session for the opposite reason:
its answer is surprising enough, worse at both ends than either extreme, that a
reader told about it without the evidence would reasonably not believe it.

### What the extra depenetration turned out to be

`tools/diag_selfcol.py` rebuilds section 8 of `test_selfcol.py`, two shells 5
and 15 mm out from a 400 mm ball, and wraps `selfcol.resolve` and
`depen.depenetrate` to catch the positions going into and coming out of every
call. Read only, saves nothing. What it found, in order:

* **The stage only fires in the last cycle.** Cycle 1 finds 0 pairs, because
  the layers are not tangled yet; cycle 2 finds 402 at the defaults and 458
  under the candidate.
* **About half of its corrections point at the body.** 167 of 326 at the
  defaults, 196 of 379 under the candidate, the furthest 2.3 and 2.7 mm. That
  is not a defect: two layers pressed together have to separate along their own
  normals, and on the inner layer that normal points at the skin.
* **So depenetration is handed work it would not otherwise see.** The last
  depenetration arrives with 0 vertices inside the body with the stage off, 31
  at the defaults with it on, 6 under the candidate.
* **And the number the test reads does not track that.** At the defaults the
  stage hands depenetration 31 vertices it would not have had and the count
  goes **down**, 84 against 96. Under the candidate it hands it 6 and the count
  goes **up**, 74 against 63. `report.depenetrated` is assigned rather than
  accumulated in `pipeline.fit`, so it is the last cycle's count, and it counts
  vertices moved rather than vertices inside or how deep. It is not monotone in
  anything the assertion is about.
* **The garment ends up fine either way.** After the whole fit, with the stage
  on against off: 81 vertices inside the body against 86 at the defaults, 68
  against 64 under the candidate, out of 7773, and the crossings the stage
  exists for fall from 456 to 307 and from 478 to 308. The worst case is four
  more vertices inside, one part in 1900, against 170 crossings cleared.

So the candidate does not break self collision. What it breaks is a proxy, and
the fix is in the fixture: lock the vertices still inside the body **after the
fit** and how deep they are, which is what a user sees, instead of a count from
one cycle of a stage that runs six times. That rewrite is not done, and it is
the honest next task on this fixture.

Read trap 21 before trusting the first version of any of this. The script's
first draft counted vertices with a radius under 400 mm as inside the body, on
a ball whose faces sit up to 6 mm under that radius, and reported 816 vertices
inside at the defaults with the stage switched off.

### Giving the floor more passes instead of weakening the bend

The fourth and fifth answers to the area loss, both from 2026-12-22, and the
fifth one works.

`relax.bend_mean_free` was the fourth. The bend correction reads a
neighbourhood through `neighbor_average` and then moves only the vertex at the
centre, so nothing pushes back and the constraint can translate and shrink a
patch for free. With the flag on, the equal and opposite reaction is scattered
over the neighbours through `Topology.neighbor_average_spread` and the pair
conserves the centroid. **It buys nothing**: the sleeve 52.9% against 53.0%,
the collar 65.2% against 65.0%, the relief fixture 74.2% against 74.0%, and on
the pleat 68.1% of area against 67.6% while the pleat's depth falls to 18.9%
from 27.3%. It is in the tree, off, for the reason `bend_by_valence` is.

Its value is what it rules out, and it is worth stating plainly because it is
why four remedies in a row failed: **conserving the centroid does not conserve
arc length.** Pulling a zigzag towards the average of its neighbours shortens
the path whether or not the reaction is paid back. The shrinkage is the
smoothing itself, not a free translation, and no reweighting of a smoothing
term keeps the cloth.

Which leaves the asymmetry as the diagnosis actually states it: the floor's
correction is divided by valence and the bend's is not, so the floor is worth
about a sixth of its error per pass against the bend's whole. The fifth answer
raises the floor's authority instead of lowering the bend's.
`relax.stretch_passes` runs the stretch constraint more than once per
iteration, with the bend applied once after them. 1 is today's behaviour
exactly.

| | area kept | the default | floor% | 99th strain |
|---|---|---|---|---|
| sleeve, 6 passes | 80.2% | 53.0% | 60.9% against 67.0% | 1.23 |
| collar, 6 passes | 81.3% | 65.0% | 64.9% against 89.2% | 1.12 |
| pleat, 6 passes | 79.1% | 67.6% | 61.4% against 67.1% | 1.07 |
| relief, 6 passes | 78.9% | 74.0% | 79.9% against 78.1% | |
| sleeve, 3 passes | 65.3% | 53.0% | 72.2% | 1.33 |
| collar, 3 passes | 69.9% | 65.0% | 91.0% | 1.32 |
| pleat, 3 passes | 75.6% | 67.6% | 65.3% | 1.08 |
| relief, 3 passes | 74.6% | 74.0% | 76.9% | |

**And the pleat keeps more of its shape, not less**: 35.0% of its depth at six
passes and 35.1% at three, against 27.3% at the defaults. Every earlier remedy
paid for area in shape, because every earlier remedy worked by weakening the
bend. This one does not touch the bend, which is the whole point of it, and the
fraction of edges crushed under the band's floor falls where the area is won,
which is the diagnosis showing up as the mechanism rather than as a story.

Cost on the relief fixture, whole fit: 448 ms at the defaults, 488 at three
passes, 578 at six, so 1.09x and 1.29x. Cheaper than it sounds because the
stretch block is a handful of vectorised numpy operations and the fit has four
other stages.

On a mesh of a realistic size it is cheaper still, and that answers a question
this file had left open about the earlier candidate too. `tools/perf_configs.py`
times every configuration in **one process, best of three**, which is what trap
15 demands and what `with_defaults.py` cannot do, since it runs one
configuration per Blender launch:

| | 7082 vertices | 23982 vertices |
|---|---|---|
| defaults | 1.65 s | 5.68 s |
| bend 0, 12 iterations | 1.09x | 1.12x |
| 3 passes | 1.08x | 1.08x |
| 6 passes | 1.20x | 1.21x |
| 6 passes, 12 iterations | 1.82x | 1.83x |

So **the earlier candidate costs about a tenth, not the 1.76x** the area fixture
suggested, and six passes about a fifth. The fixture's figure was the fixture:
1500 vertices, where the stages that do not scale with the relaxation are a
larger share of the fit. Neither candidate is expensive on a garment, and the
cost objection to moving the default is smaller than it looked.

#### What the whole suite says about six passes

Run the same way the earlier candidate was, every fixture through
`tools/with_defaults.py` with `stretch_passes=6` as the default. **Nineteen of
the twenty four pass unchanged**, and the three that the earlier candidate
broke are among them: `test_band`, which exists to hold stretch down, and
`test_probes` and `test_selfcol`, which it stopped reproducing. `test_bust`
holds too, 0 of 2065 breast vertices uncovered and nothing inside the body.

The five that do not:

* **The four area fixtures**, which assert the loss. `test_area`, `test_sleeve`,
  `test_collar` and `test_pleat` all fail on lines of the form "the default fit
  loses a third of the cloth", now reading 79.1%, 80.2%, 81.3% and 79.1%. That
  is them doing their job, and it is the same way they failed against the
  earlier candidate.
* **`test_fold` stops reproducing its own blind spot**, exactly as it did
  before: the guard saves no area, 1x, and leaves 38 triangles flipped against
  37 without it. Cloth that is not being crushed does not fold, so the fixture
  has nothing to catch. Not a regression in the garment, and still debt: a test
  that no longer measures what it was written for.
* **The sleeve's reach-free protocol loosens**, the five configurations ending
  3.02 mm apart instead of 0.58, out of 40 mm of travel. Better than the 4.51
  mm the earlier candidate gave and still past what makes that comparison mean
  anything.

Two things it does that the earlier candidate did not. The **dense pleat band
tangles far less**: 3061 crossings with nothing switched on, against 7395 at the
defaults, so more surviving cloth comes with less cloth through cloth, not
more. The two assertions about clearing them fail on thresholds written for
7395. And **the optional stages change places**: with the floor given its
authority, the springs alone keep more cloth than ARAP everywhere, the sleeve
80.2% against 53.2%, the collar 81.3% against 65.4%. ARAP still keeps more
pleat than the springs, 39.7% against 35.0%, and shape matching more still at
42.1%. None of that changes those stages shipping off, and all of it is
measured with them off except where the table says otherwise.

What is not done: **the defaults have not moved.** The rule in this project is
that a fit keeping 27 points more cloth is either visibly better or visibly
worse on a real garment and no percentage settles it, and that is as true of
this remedy as of the one before it. The reach-free fixtures would also need
rewriting around it before they could judge it, since one of them has already
stopped holding. What has changed is which change is worth putting in front of
a person first: this one keeps the bend, keeps more cloth than dropping the
bend did, keeps more of the pleat than the defaults do, and tangles less.

### Documentation and interface

* The interface was translated to English on 2026-12-18: property names and
  tooltips, panel strings, operator labels, descriptions and reports, the two
  report notes in `core/pipeline.py`, and `bl_info`. The vertex group names
  (`Drapy_Rigidity`, `Drapy_ShrinkWeight`, `Drapy_Bust`) were left alone on
  purpose, because renaming them would orphan painting in files that already
  exist. Four report strings are matched by `test_marker_ops.py`: change one
  and that test has to change with it.
* Comments and docstrings in `ops.py` and in `core/` were translated on
  2026-12-21, so the whole addon reads in one language. The tests followed the
  same day, docstrings, comments and the failure label the runner greps for,
  which is `FAIL` now and was `FALHA`. Six files were renamed with their
  subject: `test_axila`, `test_borda`, `test_dobra`, `test_busto`, `test_faixa`
  and `test_marcador` became `test_armpit`, `test_border`, `test_fold`,
  `test_bust`, `test_band` and `test_marker`. `run_tests.sh` names every test,
  and two comments in `core/` quote a test by name, so a rename there is three
  places and not one. `tools/diag_peito.py` became `tools/diag_chest.py` on the
  same pass, referred to from `development.md` and `tutorial.md`.
* What is deliberately still Portuguese: the bone name keywords in `ops.py`
  (`braço`, `clavícula`, `fêmur`, `pé`) and the vertex group search in
  `diag_chest.py`, which match rigs built in Portuguese and would stop matching
  if translated. `docs/README.pt-BR.md` and `docs/HANDOFF.pt-BR.md` are the
  original write up, kept as it was.
* The tutorial has no screenshots yet. The panel sections and the Empty
  placement for the bust marker are the two places where a picture would save
  the most words.
* **Media for the README, planned 2026-12-18.** The logo went in at the top
  (`docs/Logo/drapy-badge.svg`). Still to come, once the user has recorded it:
  a short clip of a fit running, directly under the logo, and stills through
  the rest of the page. Notes for whoever places them:
  * A clip uploaded by dragging it into a GitHub comment gets a
    `user-attachments` URL that renders as a real player when pasted on a line
    of its own. That keeps it out of the repository, which matters: a video
    committed here is cloned by everyone who only wants the addon.
  * A short GIF plays without a click and survives on mobile, so it reads
    faster than a player for a before-and-after of *Dress*. No sound, and the
    file grows quickly, so keep it to a few seconds.
  * Stills belong in `docs/`, next to the tutorial that refers to them.
  * **A still does not need anybody at a screen.**
    `tools/render_fit.py` opens a file, frames the garment, renders a before,
    runs *Fit to body*, and renders an after, in background mode. Workbench by
    default, since it is the engine that always works headless and needs no
    lamps; `--engine eevee` or `--engine cycles` when the picture is going
    somewhere that deserves one. It never writes to the .blend it opens. What
    still needs a person is a screenshot of the panel and the clip, because
    the interface and the cursor do not exist in background mode.
