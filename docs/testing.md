# Tests

Twenty eight headless Blender tests. They cover numerical stability, absence of
penetration, rigid shape preservation, edge stretch and weight correctness.
Most of them are regressions for bugs that actually happened, and each one says
in its own output what it is locking down.

## Running them

All of them, with a scoreboard:

```bash
bash tools/run_tests.sh
```

If Blender is somewhere else:

```bash
BLENDER="/c/Program Files/Blender Foundation/Blender 5.2/blender.exe" bash tools/run_tests.sh
```

One at a time, from the `tests/` folder:

```bash
blender --background --factory-startup --python test_fit.py
```

Three of them run **without** `--factory-startup`, because they need the addon
installed in Blender's addons folder, which is how a user actually has it:
`test_ops.py`, `test_install.py` and `test_ui.py`. Run `tools/install.ps1`
before them or they will test a stale copy.

The tests find the addon from their own location, so the repo can live anywhere.

## Running one with different defaults

To ask what a change to `FitSettings` would do to a fixture, without editing
`pipeline.py`:

```bash
blender --background --factory-startup --python tools/with_defaults.py -- \
    test_bust.py bend_stiffness=0.0 relax_iterations=12
```

A fixture that names a field explicitly keeps what it names, which is
deliberate: those are the configurations it is there to measure. What the tool
changes is everything the fixture left to the defaults.

Two things to know before believing a run. **`FAILS: 0` is the normal summary
line** of `test_brush.py` and `test_reset.py`, so grep for `^  FAIL` as
`run_tests.sh` does, not for `FAIL` anywhere. And a dataclass bakes its defaults
into its generated `__init__`, so patching the class attribute alone reaches
nothing; the tool writes `__init__.__defaults__` too and then asserts that
`FitSettings()` came back with the value, because the first version of it did
not and reported a whole clean suite that had measured nothing. Trap 20 in
`docs/development.md` has the story.

## Three results that look like failures and are not

* `test_detect.py` prints `Error: 'Rig' is a control rig...`. That is the
  deliberate refusal the test is checking for. Counting `Error:` lines as
  failures gives a false positive here.
* `test_install.py` exits with code **255**, from its own `quit_blender()` call.
  Judge it by its output (`INSTALL ...: ok`).
* Without `--factory-startup`, Blender prints a traceback from the third party
  addon uvpackmaster4 about GPU drawing in background mode. Not ours.

## What each test locks down

| Test | Case |
|---|---|
| `test_fit.py` | The whole pipeline on an ellipsoid body with a rig, a loose garment and a rigid plate. Also the guard on mesh quality. |
| `test_looseness.py` | Clearance. A loose garment keeps its drape, and tight mode still tightens when asked. |
| `test_coat.py` | Open front coat with separate sleeves and breasts through the fabric. Catches the bug where measurement and correction used different queries and vertices teleported. Also locks the blind spot on this fixture: the body crosses 38 faces at the start and without stage 5 **20 of them are still crossed after six iterations, for good**. Its locality check is a ratio, not a millimetre count, because how far the cloth travels near the contact depends on how deep the body went. |
| `test_pose.py` | T-pose garment on an A-pose body. The sleeve inherits **arm** weights (100%, against 96% without the fix), the skeleton's pose comes back untouched, and without rest pose some vertex ends up deformed twice (worst vertex 6.7 cm against 2.1 cm). |
| `test_warp.py` | Case 2, a rig **resting in A-pose** with a T-pose garment. Sleeve starts 36.9 cm from the lowered arm, worst vertex ends at 2.1 cm, the stored mesh is in A-pose (tip z=0.161 against 0.500), weights go 100% to the arm bone. Includes the isolated check that `unskin` undoes `skin` exactly, error 4e-16. |
| `test_bust.py` | The garment clipping at the chest. Weight going to chest bones rises from 63% to 100%, clearance over the breast from 10.1 mm to 13.8 mm, and outside the cup the weights do not change at all. Coverage from the body's side: of 2065 breast vertices, 1795 start outside the fabric, and since stage 5 both the loose fit and the paired one end at 1 and 0. Before stage 5 those were 835 and 129, which is what the pairing used to be worth here; what it is still worth on its own is the clearance and the weights. |
| `test_band.py` | The free edge length band, three configurations on the bust fixture. Its original case was coverage, 702 uncovered against the stiff spring's 835, and **stage 5 took all three to zero**, so what is left to lock there is that none of them loses coverage. What still separates them is distortion: the band holds p99 stretch to 1.89x against 2.11x for loosening the spring outright. The peak is a noisy tie (4.40x against 4.20x) and always was, since it lives on the fixture's shortest edge, 2.0 mm, where 4x is 8 mm of displacement, so the peak carries a tolerance and the p99 carries none. |
| `test_border.py` | The open border on the body mesh. A tube with no caps, built by hand because Blender's cylinder comes with them. Locks the 303 mm teleport becoming 0 mm, and in the other direction that on a closed sphere the check changes **nothing**, difference 0.0 m rather than "small". |
| `test_fold.py` | Triangle flipping during relaxation steps, measured on both sides of stage 5. **With the probes off** the guard still earns its keep, taking the smallest area from 1.7e-07 to 2.2e-06 at 20 relaxation iterations. **With them on** the gain is gone, because the cloth now covers the relief and the fold never forms: ungarded is already 5.7e-06. Also locks the regression from the discarded variant, penetration has to stay at zero. |
| `test_marker.py` | The too-high top, by the maths. With region pairing the cup drops 0.0 cm, with the marker 13.4 cm, stopping at chest height. Also that the pulled area is local, that the mirror reflects across the body's axis and that nothing outside the radius moves. The second lever, more clearance plus more iterations, used to halve what was left uncovered and now has nothing to fix, so the test holds it to not making coverage worse. |
| `test_marker_ops.py` | The same through the user's path, with an Empty in the scene and the panel's buttons. Checks that the Empty is read in world space, that the mirror pulls the other side, that **Check** warns when the marker is in the air, that a rig **with no chest bone** is refused with an explanation and works again with *Marker on the body*, and that with no marker nothing is pulled. |
| `test_armpit.py` | The sleeve between arm and torso. By nearest point it ends 19.3 mm from the arm, closer than it started. Matching along the garment's normal, 25.0 mm, exactly the clearance asked for. The fixture is hand built: two closed boxes facing each other and a patch of sleeve in the gap, nearer the torso. |
| `test_brush.py` | The pull brush. Nothing outside the brushed patch moves, by **exactly** zero and not by a small number; a stroke pushed into the body leaves the cloth 4.5 mm outside it; a stroke costs 4.3 ms on 8066 vertices, which is a frame to spare at 60 fps; and asking for more rings gives a bigger patch, which `Topology.dilate` silently did not. Also locks what the first two real sessions found: that an ordinary stroke, long or diagonal or pushed into the body, and a single jump wider than the brush, all end with **zero** faces turned inside out, counted against the body's outward direction and not against the original normal; that the drag never tightens and the release does, taking a patch pulled 8 cm out from 0.4502 back to 0.4062 with the skin at 0.4040 and nothing pushed through it; that the mirror reflects through the garment's own plane and not the world's, catching the same count on each side; and **trap 5 itself**, by proving `is` fails on a non ID struct before checking `_same_area` does not. Since 2026-12-21 it also locks that the panel's relaxation method reaches the brush: ARAP settles the patch to a different place than the springs do, 12.48 mm apart at the furthest, leaves the rest of the garment untouched by exactly zero, turns no face inside out on a long diagonal stroke, and costs 7.2 ms an event against 6.1 ms. |
| `test_probes.py` | The blind spot in the vertex test. A 20 mm bone end comes up through a 100 mm face and **no vertex reads as inside**, so vertex depenetration corrects nothing at all. Locks that `overlap` names the pierced face and only it, that the lift grows with the level count to the 17 mm the geometry asks for, that a crossing at a corner needs subdivision and one on an edge is caught at level 0, that a clean garment spends zero probes and is returned bit for bit, and that the whole pipeline ends with the bone covered where with the stage off it does not. |
| `test_reset.py` | Reset the garment. The snapshot is taken on the first touch and **never again**, so reset goes back to the original and not back one step; it comes back bit for bit; a fit takes it too, not just the brush; and a mesh whose vertex count changed since is refused with a message instead of restored into nonsense, which the vertex count stored beside the attribute is what catches. |
| `test_shapematch.py` | Overlapping shape matching. Locks the one invariant the stage must never break, that a rigid motion of the whole garment is a fixed point, to 2e-16. Then that shear falls with every pass where 20 passes of the edge springs on the same sheet do not answer for it at all, that the Newton rotations agree with a batched SVD to 8e-16 and every one of them is a rotation and not a reflection, and that off is **exactly** off at zero strength, zero passes and zero weight. It also reproduces the trap the stage is built around: a flat sheet's covariance has determinant exactly 0 over all 961 regions, and inverting it without the shell term raises. |
| `test_arap.py` | The alternative relaxation, measured against the springs it does not replace. Locks the fixed point first, to 1e-15 with no SVD fallbacks, then that the cotangent weights are scale invariant, blind to rigid motion and never negative, with 900 of 2760 caught by the clamp on the flat sheet. The comparison is the point: given the same sheet, the same twenty passes and the same pinned corner, ARAP leaves less shear and less edge error than the springs, and the table in algorithm.md records that it loses on the bust fixture anyway. Also that a mesh with no triangles still relaxes, since the shell term and the fold guard both want them, and that off is exactly off. |
| `test_selfcol.py` | The garment against itself. Locks that a garment with nothing crossing is returned bit for bit, since this runs on every cycle and that is the usual case, and that no reported pair shares a vertex. Then the resolution, 170 pairs to 0 in two passes with no vertex moving more than 1.33 mm, and **the broken version kept alongside it**: reading which side a corner belongs on off the current positions instead of the rest shape takes the same 170 pairs to 484. The pipeline fixture is two shells pulled onto one body, where the fit itself creates the crossings, and it locks that the stage costs no extra depenetration while removing a third of them. For edge against edge it adds two ribbons crossing like the bars of a cross, with no corner of either inside the other: the corner test moves not one vertex in six passes and the edge test clears them, while the fold comes out of a run with the edge test on **bit for bit** as it came out with it off. The closest point routine is checked against a 401 by 401 sweep on 200 random segment pairs. |
| `test_pleat.py` | **The shape fixture.** The only one in the folder whose question is not whether the cloth reaches the body: an accordion pleated band round a plain cylinder, already 6 mm clear at its valleys, so reach is free and every configuration ends at the same 2.00 mm. Asked to tighten, the springs keep 27.3% of the pleat and **67.6% of the garment's area** with the 99th percentile of edge strain at 1.053, which is no edge anywhere near the band's ceiling. Where the cloth actually went was **through the floor**: 67.1% of the edges end shorter than the 0.95 the band allows, the shortest at 0.566. The file originally read this as shear and says so; `test_sleeve.py` carries the correction. Shape matching takes the pleat to 34.5%, ARAP to 39.7%, the two together to 43.1% and the area to 71.7%, all at identical reach. It also locks that preserving looseness keeps the pleat on its own, so the stages have nothing to add there, which names the control that poses the problem. A denser band, 24 pleats 45 mm deep, drives 4004 crossings through itself under tightening: self collision leaves 245 at one pass, 23 at three, and the three stages together leave none while keeping 45.8% of the pleat against 29.7%. The honest negative is in the file too: untangling costs area, 55.9% against 63.5%, and the larger figure counts cloth lying through cloth. |
| `test_sleeve.py` | **The featureless fixture**, and the one that tells the pleat's two findings apart. The pleat's protocol exactly, `tighten=1.0` and five configurations at equal reach, on a garment with no feature of any kind: a plain tube of 75 mm radius over a 35 mm arm, 40 mm of air, 1800 vertices. The three stages gain **0.5 points of area**, where on the pleat they kept half the pleat again: their win comes from a crease and a tube has none, so there is nothing to grip. That is what keeps somebody from turning them on for the wrong reason. The area finding is worse here than on the pleat, and this fixture is where its explanation got corrected: the sleeve ends with **53.0% of its surface area**, and since a triangle's area is fixed by its three edge lengths that cannot happen with the edges at rest length. **67.0% of them end under the band's 0.95 floor**, the shortest at 0.515, while the 99th percentile of stretch is 1.038. The cloth left by compression, through a floor meant to be hard, and the percentile the pleat quoted measures the tail where nothing happened. Reach is the same in every configuration to within 0.58 mm out of 40 mm of travel, and nothing crosses itself in any of them, so none of it is an artefact of tangled cloth. |
| `test_collar.py` | **The flare fixture**, which settles what the pleat's gain needed. A cone flaring from 65 mm at the neck to 120 mm at a free edge, over a 60 mm neck, 936 vertices: a large feature, but a smooth one rather than a crease. The stages collect 1.0 point of area on it, the sleeve's answer again, so a feature is not enough and the pleat's win needs a *crease* specifically. The flare itself **dies in every configuration**: 120 mm of rest radius ends at 66.5 mm with nothing on and 67.8 mm at best, against a 60 mm neck. The area finding reproduces a third time and most starkly: **65.0% of the area, with 90.1% of the edges under the band's floor** and the shortest at 0.552, against a 99th percentile of stretch of 1.007. The file closes by answering the objection that covers all three fixtures, that a coarse mesh loses area because it has no freedom to do anything else: the same 936 vertices distributed the other way round, 36 around and 25 along, stretch to **1.420** at the 99th percentile, well inside the band, and land on the same area (65.7%) and the same flare (67.4 mm). The freedom is there, taking it changes nothing, because the area is not leaving through the edges. |
| `test_area.py` | **The area fixture, and the first body in this group with relief to follow.** The other three reach-free fixtures all sit on cylinders, which cannot be asked what the bend constraint is worth, since stopping a garment shrink-wrapping flat onto relief is what it is for. Here the body is a cylinder with a Gaussian swelling, 50 mm rising to 75 at the peak, under a plain 90 mm tube. The area loss reproduces, **74.0% kept with 78.1% of the edges under the band's floor**, which is the fourth shape to say the same thing. Then the measurement the file exists for, the two candidate changes to `relax.py`: bend stiffness at 0 with the relaxation given 12 iterations is worth **+1.9 points of area here against +13, +30 and +16 on the pleat, the sleeve and the collar**, and it puts one triangle through another where the default puts none. It does reach 2.00 mm, the depenetration margin, where the default stops 3.83 mm out, and it stays on the swelling rather than bridging, both checked. So relief is most of what the bend was holding, and the case for changing the default is a 1.9 point gain against a crossing. The file changes nothing; it is the measurement that has to come first. |
| `test_bvhcache.py` | The garment tree that self collision and the probes share. Locks that the same positions return the same tree **object** and that a moved vertex, a one bit nudge, a flipped triangle, a different triangle count and a different vertex count each force a rebuild, since a stale tree would report collisions that are no longer there. Then that the reused tree reports the same 314 overlapping pairs as a fresh one, that neither `selfcol.find_pairs` nor `probes.crossing_faces` changes its answer with a cache passed in, and that a four cycle fit on the two shell fixture builds 4 trees where it used to build 8. Proving a hit costs 0.03 ms against 6.6 ms for a build. |
| `test_detect.py` | Arm bone detection, including the control rig refusal. |
| `test_ui.py` | Draws the panels in 128 combinations against a stand-in layout. A broken panel showed up in no other test: the addon registered, the operators ran, the suite stayed green, and the user got an `AttributeError` where the panel should be. |
| `test_ops.py` | The operators through `bpy.ops`, with the addon installed. |
| `test_install.py` | Smoke test of the installed addon. It enables, registers 11 panels and 12 operators, `scene.drapy` exists, `fit` plus `transfer_weights` run end to end, and the legacy `MT_Bust` group is recognised. |
| `test_perf.py` | Timing. Prints `PERF_END` on success. Treat its absolute numbers with suspicion, see below. |

## Writing a new fixture

Four tripwires that each cost real time here.

**Rotating a bone on its local Y is a twist along the arm.** The tip does not go
down. It looked like the pose code was broken.

**A Blender cylinder only has rings at its ends.** Barycentric interpolation
between them mixes the weights along the whole limb, so a sleeve test measures
the fixture instead of the transfer. Build the tube by hand with intermediate
rings.

**Joining spheres onto a torso gives a self intersecting mesh.** The first
`test_bust.py` fixture did that, and around the chest and the flank it left
interior faces where "inside or outside" simply has no answer. The query
returned one face sometimes and another one other times, and the test reported 7
penetrating vertices that were only the fixture confusing itself. A breast is
now a bulge of the torso wall, which is manifold, so the test measures the
algorithm.

**A Blender cylinder comes with caps**, which is the opposite problem for
`test_border.py`. That one needs an open rim, so the tube is built by hand there
too.

## Measuring performance

Measure **in the same process and best of 3**. This machine varies a lot. The
same code measured 3.6 s one day and 5.3 s the next, and in one run the variant
with the extra ray came out faster than the one without it, which is impossible.
Comparing across runs made a 10% change look like 3x. Separate runs of
`test_perf.py` gave anywhere from 5.7 s to 7.6 s for identical code.

```bash
blender --background --factory-startup --python tools/perf_configs.py
```

Times several `FitSettings` configurations against each other the way that rule
requires: one process, the mesh built once, three runs each, best of three, at
7082 and 23982 garment vertices. `tools/with_defaults.py` cannot answer a
performance question at all, since it runs one configuration per Blender
launch, and comparing across launches is the mistake the rule is about. It was
how a candidate relaxation came to be written up as costing 1.76x when it
costs about a tenth.

## Which lines the suite never reaches

```bash
bash tools/coverage.sh
```

Runs every fixture under `tools/covtrace.py` and prints what each file in
`drapy/` executed and what it never did. No dependency outside Blender's own
Python: coverage.py is not in there, and installing into the user's Blender is
a change to their machine that a measurement does not get to make.

It counts lines with `sys.monitoring` and not `sys.settrace`, which is the
difference between a tool you use and one you abandon. A `settrace` tracer runs
on every line executed, so its cost follows how much work the code does:
`test_area.py` under one did not finish in fifteen minutes, because it runs
nine whole fits and the probes loop in Python. With `sys.monitoring`, whose
callback can return `DISABLE` to switch a single code location off for good, the
same fixture takes **6 seconds**. Coverage only ever asks whether a line ran,
never how often, so paying once per line is exactly right.

It is a map, not a gate. Nothing fails on a percentage and no number from it
goes in a badge: the set of lines it calls executable comes from `co_lines()`,
which does not agree with coverage.py's on docstrings, bare `else` branches and
multi line expressions. What it answers is the question the brush answered the
expensive way, when three of the four faults in its first real session sat in
the lines `--background` never runs: **which lines are those**.

It counts the **installed** copy as well as this one. `test_ops`,
`test_install` and `test_ui` run without `--factory-startup` and enable `drapy`
as an installed module, so the lines they execute are in Blender's addons
folder. Counting only this folder threw all three away and reported `ui.py` at
21.4%, with the one fixture written to exercise every panel contributing
nothing at all. Install before running it, the same as for the suite, or those
three measure a stale copy.

### What the first run of it found

81.8% of 3476 lines, which is higher than expected, and the holes are not
where they were assumed to be. `core/` is 87% to 100% everywhere except
`brush.py` at 77.1% and `depen.py` at 72.7%. Two of those holes are worth
naming, because neither is a modal operator and both are reachable from a
fixture:

* **The depenetration fade has never run.** `depen.py` lines 92 to 108, the
  whole of `lower_fade` and `upper_fade`, which are panel controls with
  tooltips. Both default to 0, no fixture sets either, and the branch is
  skipped before it starts. A shipped control with no test at all.
* **The brush's ARAP branch has never run**, `brush.py` 306 and 333 to 340,
  and `test_brush.py` believes otherwise. It builds `BrushSettings(relax_
  method="arap")`, calls `settle` with it, and checks that it "settles the
  patch too" and "lands somewhere else than the springs do". The cotangent
  weights are built only when `relax_method == "arap"` **and** `len(sub_tris)`,
  and the second half is false there, so the stroke relaxes with the springs
  and the assertions pass on the fallback. Whatever difference the test
  measures between its two calls, it is not ARAP against springs.

The rest is the interface: `ops.py` at 68.2% and `ui.py` at 75.5%, which is
the modal brush, the draw callbacks and the error paths. That part is the
list of what a person has to look at.

Read the result as two piles. Lines no fixture reaches because a fixture could
reach them are debt. Lines no fixture can reach, modal operators, the draw
callbacks, anything holding a cursor, are the list of what a person has to look
at before it is called done, and that list belongs in `HANDOFF.md`.

## What counts as done

For any change to the solver:

* the whole suite passes, `test_ui.py` included, since it is the only one that
  catches a broken panel;
* there is a **new** test that would fail without the change, with the before
  and after numbers recorded in [algorithm.md](algorithm.md). Run it **before**
  writing the code and confirm it fails. That is how the tangent plane change
  was found to move nothing;
* if the change moves no number, **say so** in the docstring and in the docs
  instead of describing it as a gain;
* the docs explain **why** the change was made, not only what it does;
* if any code was ported from another GPL addon, the credit is in the credits
  list in [algorithm.md](algorithm.md) and in the file itself;
* the source was copied to the addons folder and `test_install.py` passes.
