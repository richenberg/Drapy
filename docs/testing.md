# Tests

Eighteen headless Blender tests. They cover numerical stability, absence of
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

## Three results that look like failures and are not

* `test_detect.py` prints `Error: 'Rig' é um rig de controle...`. That is the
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
| `test_coat.py` | Open front coat with separate sleeves and breasts through the fabric. Catches the bug where measurement and correction used different queries and vertices teleported. |
| `test_pose.py` | T-pose garment on an A-pose body. The sleeve inherits **arm** weights (100%, against 96% without the fix), the skeleton's pose comes back untouched, and without rest pose some vertex ends up deformed twice (worst vertex 6.7 cm against 2.1 cm). |
| `test_warp.py` | Case 2, a rig **resting in A-pose** with a T-pose garment. Sleeve starts 36.9 cm from the lowered arm, worst vertex ends at 2.1 cm, the stored mesh is in A-pose (tip z=0.161 against 0.500), weights go 100% to the arm bone. Includes the isolated check that `unskin` undoes `skin` exactly, error 4e-16. |
| `test_bust.py` | The garment clipping at the chest. Weight going to chest bones rises from 63% to 100%, clearance over the breast from 10.1 mm to 13.8 mm, and outside the cup the weights do not change at all. Also coverage from the body's side: of 2065 breast vertices, 1795 start outside the fabric, 835 after a loose fit and 129 with pairing. |
| `test_band.py` | The free edge length band. Three configurations on the bust fixture. The band covers more breast than the old stiff spring (702 against 835 of 2065) and, in both peak and p99, distorts less than loosening the spring outright (3.25x and 1.74x against 3.87x and 2.60x). It measures p99 on purpose, since the maximum always lives on the fixture's shortest edge, 2.0 mm, where 3x is 4 mm of displacement. |
| `test_borda.py` | The open border on the body mesh. A tube with no caps, built by hand because Blender's cylinder comes with them. Locks the 303 mm teleport becoming 0 mm, and in the other direction that on a closed sphere the check changes **nothing**, difference 0.0 m rather than "small". |
| `test_dobra.py` | Triangle flipping during relaxation steps. Locks the gain where it exists (smallest area 13x better with 20 iterations), says out loud that at the default it is close to a tie, and locks the regression from the discarded variant: penetration has to stay at zero. |
| `test_marker.py` | The too-high top, by the maths. With region pairing the cup drops 0.0 cm, with the marker 13.4 cm, stopping at chest height. Also that the pulled area is local, that the mirror reflects across the body's axis and that nothing outside the radius moves. |
| `test_marker_ops.py` | The same through the user's path, with an Empty in the scene and the panel's buttons. Checks that the Empty is read in world space, that the mirror pulls the other side, that **Conferir** warns when the marker is in the air, that a rig **with no chest bone** is refused with an explanation and works again with *Marcador no corpo*, and that with no marker nothing is pulled. |
| `test_axila.py` | The sleeve between arm and torso. By nearest point it ends 19.3 mm from the arm, closer than it started. Matching along the garment's normal, 25.0 mm, exactly the clearance asked for. The fixture is hand built: two closed boxes facing each other and a patch of sleeve in the gap, nearer the torso. |
| `test_brush.py` | The pull brush. Nothing outside the brushed patch moves, by **exactly** zero and not by a small number; a stroke pushed into the body leaves the cloth 4.5 mm outside it; a stroke costs 4.3 ms on 8066 vertices, which is a frame to spare at 60 fps; and asking for more rings gives a bigger patch, which `Topology.dilate` silently did not. |
| `test_detect.py` | Arm bone detection, including the control rig refusal. |
| `test_ui.py` | Draws the panels in 128 combinations against a stand-in layout. A broken panel showed up in no other test: the addon registered, the operators ran, the suite stayed green, and the user got an `AttributeError` where the panel should be. |
| `test_ops.py` | The operators through `bpy.ops`, with the addon installed. |
| `test_install.py` | Smoke test of the installed addon. It enables, registers 9 panels and 12 operators, `scene.drapy` exists, `fit` plus `transfer_weights` run end to end, and the legacy `MT_Bust` group is recognised. |
| `test_perf.py` | Timing. Prints `PERF_FIM` on success. Treat its absolute numbers with suspicion, see below. |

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
`test_borda.py`. That one needs an open rim, so the tube is built by hand there
too.

## Measuring performance

Measure **in the same process and best of 3**. This machine varies a lot. The
same code measured 3.6 s one day and 5.3 s the next, and in one run the variant
with the extra ray came out faster than the one without it, which is impossible.
Comparing across runs made a 10% change look like 3x. Separate runs of
`test_perf.py` gave anywhere from 5.7 s to 7.6 s for identical code.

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
