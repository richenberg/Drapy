# Changelog

Dates are the day the work landed, not a release date.

## 0.1.1, 2026-12-22

**Pose arms and the panel above it were broken on Blender 4.5**, and so on
every version the manifest claims below 5. `PoseBone.select` is Blender 5 only. A
comment in `ops.py` said it exists in 4.x as well and it does not, so reading
it raised `AttributeError` in the operator and inside a `draw()`, which puts
an error message where the sidebar should be. `ops.bone_selected` now reads
the pose bone when it has a selection and the bone when it does not, and
`test_detect.py` checks both against stand-ins so it stays locked on a Blender
that only has one of them.

It was found by the 4.5 leg of CI on the day CI was added, and it could not
have been found before: the suite had only ever run on 5.1, and `run_tests.sh`
counted a crashed test as a pass, which is fixed in the same release.

0.1.0 is the same addon with that bug. Use this one on anything below Blender
5.

## 0.1.0, 2026-12-22

First tagged release, of everything below.

## Unreleased

### 2026-12-22, the constraint order, tried and removed

Running the stretch constraint last within each relaxation iteration instead of
first, so the one holding edge length is the one whose correction is not then
partly undone. The cheapest thing the diagnosis suggests: no strength changes,
no count changes, only which of the two has the last word.

It changes nothing measurable. Sleeve 53.0% of its area against 53.0%, collar
65.0% against 65.0%, the relief fixture 74.0% against 74.0%, pleat 68.2%
against 67.6% with its depth 28.0% against 27.3%.

Why: the relaxation gets four iterations and then the projection runs again, so
whichever constraint finished last has its result reconsidered immediately. The
order would matter in a solver that converged within the stage, and this one
does not, by design, which is the same reason the stretch correction loses the
argument at all. **The flag was written, measured and removed**: a switch that
changes nothing is a liability in a solver, and the measurement is what was
worth keeping.

### 2026-12-22, the middle answer, tried and worse than both ends

`relax.bend_by_valence`, off by default and staying off. It divides the bend
correction by the same valence the stretch correction is divided by, instead of
dropping the bend altogether, which is the asymmetry the diagnosis below names
and the obvious thing to try next.

It is the worst of the three. No cloth anywhere: sleeve 52.9% against 53.0%,
collar 65.4% against 65.0%, the relief fixture 74.3% against 74.0%. On the
pleat it is worse than the default twice over, 65.1% of area against 67.6% and
the pleat's **depth 13.0% against 27.3%**. On the bust it reaches 150.7% of
rest area with both strain tails worse than the default, the longest edge 6.18x
against 4.88x and the shortest 0.066 against 0.134.

It is kept, off, because the next person will think of it too, and a flag with
these numbers answers them in a minute where reimplementing it costs an
afternoon. `test_area.py` carries the row and `relax.relax`'s docstring the
rest, and `tools/with_defaults.py` reproduces any of it. The three answers are not a
scale with a safe middle: dropping the bend keeps far more cloth and costs a
crossing, keeping it keeps the least, and halving its authority collects the
costs of both.

### 2026-12-22, the whole suite against the candidate defaults

`tools/with_defaults.py`, kept in the repository because this question kept
being answered in scratchpad scripts that were then lost: it runs any fixture
in `tests/` with patched `FitSettings` defaults.

Its first version measured nothing. A dataclass bakes its field defaults into
the signature of the constructor it generates, so setting the class attribute
and the field's `default` reaches nobody: every fixture builds
`FitSettings(tighten=1.0, ...)`. A whole suite ran against patched defaults and
reported a clean pass having changed nothing at all, caught only because one
fixture came back identical to the unpatched run to the decimal. The tool now
writes `__init__.__defaults__` as well and asserts that `FitSettings()` really
came back with the value. Traps 18 and 19 in `docs/development.md` record this
and the percentile that pointed at the wrong tail.

Measured properly, with `bend_stiffness=0.0` and `relax_iterations=12`:
**fifteen fixtures pass unchanged, including every one the defaults were tuned
against**, the bust and the coat and the band among them. On the bust, coverage
stays perfect, 0 of 2065 breast vertices uncovered, nothing inside the body, in
every configuration. The four area fixtures fail, which is them doing their
job.

What is left against the change: self collision costs extra depenetration, 74
vertices against 63. The sleeve's five configurations stop reaching equally,
4.51 mm apart against 0.58, so the equal-reach protocol those fixtures rest on
breaks, `test_fold` and `test_probes` stop reproducing their own blind spots,
and the bust stretches more, 166% of rest area against 136% with the 99th
percentile of strain at 2.37 against 2.10, though its worst and most compressed
edges both improve.

**Nothing was changed.** The evidence is mostly for it and what is missing is
not another headless measurement: it is somebody looking at a real garment,
which was already the top of the list. The untried idea the diagnosis names is
dividing the bend correction by valence rather than dropping it, which on the
bust lands between the two at 148.7%.

### 2026-12-22, the area fixture, which mostly says no

`tests/test_area.py`, the fixture the entry below asks for: the first in the
reach-free group whose body is not a cylinder. A cylinder with a Gaussian
swelling, 50 mm of radius rising to 75 at the peak, under a plain 90 mm tube,
15 mm clear over the peak. A cylinder cannot be asked what the bend constraint
is worth, because stopping a garment shrink-wrapping flat onto relief is what
the bend is for.

The area loss reproduces, **74.0% of the area kept with 78.1% of the edges
under the band's floor**, the fourth shape in a row. The candidate change does
not. Bend stiffness at 0 with the relaxation given 12 iterations is worth
**+1.9 points of area here, against +13, +30 and +16 on the pleat, the sleeve
and the collar**, and it puts one triangle through another where the default
puts none. Self collision clears that, at the cost of being switched on as
well.

What it does keep is the reach: the combination ends at 2.00 mm, the
depenetration margin, where the default stops 3.83 mm out, and it stays down on
the swelling rather than bridging over it, which is checked both ways. So
relief is most of what the bend constraint was holding, the three cylinders
could not have shown that, and **the case for changing `bend_stiffness` by
default is now a 1.9 point gain against a crossing**. Nothing was changed. 17
checks, and the suite is 28 of 28.

### 2026-12-22, the area was never leaving through shear

The explanation this project had recorded for the area loss was wrong, and the
three fixtures that measured it now say so in their own output.

The pleat read it as **shear**, because the 99th percentile of edge strain was
1.053 against a band that does not close until 1.6: no edge near its limit, so
whatever was happening had to be the thing edge length cannot see. A triangle's
area is fixed by its three edge lengths, so that cannot be right. The edges
were never at rest length, and the percentile was looking at the tail where
nothing happened.

| Fixture | Area kept | Shortest edge | 99th pct | Edges under the 0.95 floor |
|---|---|---|---|---|
| Pleat | 67.6% | 0.566 | 1.053 | 67.1% |
| Sleeve | 53.0% | 0.515 | 1.038 | 67.0% |
| Collar | 65.0% | 0.552 | 1.007 | 90.1% |

The cloth left by **compression**, through a floor that is meant to be hard,
some edges at little more than half their rest length. `test_pleat.py`,
`test_sleeve.py` and `test_collar.py` now print both tails and check the low
one, and the pleat's file keeps the wrong reading alongside the correction
rather than quietly dropping it.

Why the floor does not hold: within one relaxation iteration the stretch
correction is divided by valence, around six, because a Jacobi solver diverges
without it, while the bend correction is not divided at all. At the default
0.15 the bend wins, and what it defends is the original curvature of a garment
that has since been pulled onto a body it no longer has the circumference for.
On the fitted collar with nothing pulling back, 100 relaxation iterations take
the area from 65.0% to 70.8%, and the same 100 with the bend off take it to
**93.3%**. Inside the pipeline neither change does much alone and together they
do a great deal: the pleat goes to 80.1%, the sleeve to 83.0%, the collar to
80.8% and a cylinder with a Gaussian bulge to 75.9%, with all four ending at
**exactly 2.00 mm**, which is the depenetration margin and the closest the
solver will put cloth to a body, where the default leaves the sleeve 4.44 mm
off the arm. Kept cloth and a closer fit, not a trade.

**Nothing was turned on.** The bust and the coat have not been measured against
it, and the bend constraint exists to stop a garment shrink-wrapping flat onto
relief, which is what the bust fixture measures and these four do not. The
order is in `docs/development.md`. Suite 27 of 27.

### 2026-12-22, the other two fixtures, and the answer they change

`tests/test_sleeve.py` and `tests/test_collar.py`, the two the pleat's entry
below asked for, on the pleat's protocol exactly: `tighten=1.0`, five
configurations, reach checked across all of them first. The sleeve is a plain
tube of 75 mm radius over a 35 mm arm, 40 mm of air, 1800 vertices, with no
feature of any kind. The collar is a cone flaring from 65 to 120 mm on a 60 mm
neck, 936 vertices, with a free edge where the flare is: a large feature, but a
smooth one rather than a crease.

**The three stages gain 0.5 points of area on the sleeve and 1.0 on the
collar**, against half the pleat again on the pleat. The pleat is not
representative: its gain comes from a *crease*, a feature with a sharp local
shape that a stage preserving local shape can hold. A tube has none and a flare
is smooth, so there is nothing to grip. **Nothing was turned on by default, and
on this evidence nothing should be.** These stages are for a garment with
creased or folded detail, and not otherwise.

* The sleeve keeps **53.0% of its area** at a 99th percentile edge strain of
  1.038, the collar **65.0% at 1.007**. Both lost more cloth than the pleat and
  neither moved an edge by a measurable amount, which is the finding below
  reproduced on a second and third shape.
* The collar's flare **does not survive in any configuration**: 120 mm of rest
  radius ends at 66.5 mm with nothing on and 67.8 mm at best, on a 60 mm neck.
* The collar answers the objection that covers all three fixtures, that a coarse
  mesh loses area because it has no freedom to do anything else. The same 936
  vertices distributed the other way round, 36 segments around and 25 rings
  along instead of 72 and 12, stretch to **1.420** at the 99th percentile, well
  inside the band, and land on the same area (65.7%) and the same flare
  (67.4 mm). The freedom is there, taking it changes nothing, because the area
  is not leaving through the edges.
* Nothing crosses itself in any configuration of either fixture, so none of the
  above is an artefact of tangled cloth.

Three shapes have now lost between a third and a half of a garment with every
edge reporting healthy, and there is still no test anywhere that a fit keeps
most of a garment's area. That is the next thing, and where a fix goes is
`relax.py`. 15 checks on the sleeve, 20 on the collar, and the suite is 27 of 27.

### 2026-12-21, the shape fixture, and what it found

`tests/test_pleat.py`, the fixture the three off-by-default stages were
missing. An accordion pleated band around a plain cylinder, 6 mm clear at its
valleys, so **reaching the body is free**: all four configurations end at the
same 2.00 mm, checked to 0.0001 mm before anything else is compared. Every
other fixture in `tests/` is about reach, which is why a stage about shape had
nowhere to win.

What it found is bigger than the stages it was built to judge. Asked to
tighten, the default solver keeps 27.3% of the pleat and **67.6% of the
garment's area**, with the 99th percentile of edge strain at 1.053 against a
band that does not close until 1.6. A third of the cloth left and not one edge
came near the limit meant to hold it. **The stretch band guards edge length,
not cloth.** Area leaves through shear, and edge length and curvature have no
opinion about shear between them.

* At equal reach, shape matching takes the pleat to 34.5%, ARAP to 39.7%, the
  two together to 43.1% and the area to 71.7%, for 1.20x the time.
* A denser band, 24 pleats 45 mm deep, drives **4004 crossings** through itself
  under the same tightening. Self collision leaves 245 at one pass, 23 at
  three. The three stages together leave none, and keep 45.8% of the pleat
  against 29.7%.
* With `tighten` at 0 the pleat survives untouched and the stages add nothing,
  which is checked, because it names the control that poses the problem.
* The negative is in the file too: untangling the dense band ends with 55.9% of
  the area against 63.5% with nothing on. The larger figure counts cloth lying
  through cloth, so the two are not comparable as they stand, but somebody will
  compute it and should not have to wonder whether it was noticed.

Nothing was turned on by default. One fixture is not enough for that, and the
two obvious next ones, a sleeve that should keep its tube and a collar that
should not flatten, are reach-free in the same way. 20 checks.

### 2026-12-21, the suite reads in English

The last of the Portuguese in the project, after the interface on 18/12 and
the addon's own comments earlier the same day. Every docstring, comment and
message in `tests/` is English, and so is the failure label `run_tests.sh`
greps for: `FAIL` where it used to be `FALHA`. Six test files were renamed
with their subject, `test_axila`, `test_borda`, `test_dobra`, `test_busto`,
`test_faixa` and `test_marcador` becoming `test_armpit`, `test_border`,
`test_fold`, `test_bust`, `test_band` and `test_marker`, which meant the
runner's list and two comments in `core/` that quote a test by name.
`tools/diag_peito.py` became `tools/diag_chest.py`, including the verdict it
prints, and the two docs that point at it followed.

Nothing in the behaviour moved. The suite is green on the same checks it was
green on before.

What stays Portuguese is what is not prose: the bone name keywords in `ops.py`
and the vertex group search in `diag_chest.py`, which exist to match rigs built
in Portuguese, and the two `.pt-BR` documents kept as they were written.

### 2026-12-21, the brush relaxes the way the fit does

`brush.BrushSettings` gained `relax_method` and `arap_strength`, filled from
the same *Relaxation* controls the automatic fit reads, so a stroke on a piece
fitted with ARAP no longer runs the springs behind the user's back and leaves
two clearances in one garment. The patch's cotangent weights are rebuilt per
`settle` call, because the sub mesh is new on every stroke: 7.2 ms an event
against 6.1 ms with the springs on 8066 vertices, both inside a frame. A long
diagonal stroke under ARAP leaves nothing inside out, same as the springs.
There is no new control. `tests/test_brush.py`, 11 more checks.

### 2026-12-21, self collision answers edge against edge

The hole the stage shipped with, closed the same day. Two sheets can cross
with no corner of either inside the other, like the bars of a cross:
`overlap` reports the pair, every one of the six corners is outside, and the
stage used to look at it and have nothing to say. Each reported pair now also
has its nine edge pairs tested, closest point against closest point, with the
push split half and half between the two edges and handed to their endpoints
by where along each the contact sits. The side comes from the rest shape
again, this time as the sign of `(q0 - p0) . (d1 x d2)`, which says which way
round two edges pass each other.

* **A pair goes to one test or the other, never both.** Running both on the
  same pair overshoots: on the folded sphere the two together leave 8
  crossings where the corner test alone reaches zero, and the largest move
  goes from 0.66 mm to 2.53 mm. Handing the edge test only the pairs the
  corner test was silent about leaves the sphere bit for bit as it was.
* On crossed bars the corner test moves **not one vertex in six passes** and
  the edge test clears them. On the two shell fixture the crossings left go
  from 334 to 325, for nine more vertices pushed out of the body.
* New control *Edge against edge* under *Self collision*, on by default, and
  it only ever looks at what the corner test could not see.
* `tests/test_selfcol.py` gained the crossed bars fixture and 10 checks, 36 in all,
  including the closest point routine against a 401 by 401 sweep on 200
  random segment pairs.

### 2026-12-21, one garment tree instead of two

`meshdata.TreeCache` holds a single BVH over the garment's own triangles and
hands it to whichever of self collision and the probes asks for it next, which
in a cycle where nothing moved between the two stages halves the tree builds.
It compares rather than assumes: the stored tree comes back only when the
positions it is asked about equal the ones it was built from, element for
element, because depenetration runs between the two stages and a tree over
stale positions would report collisions that are no longer there. A four cycle
fit on the two shell fixture builds 4 trees and reuses 4, where it used to
build 8. Proving a hit costs 0.03 ms at 10 thousand vertices against 6.6 ms
for a build. `FitReport` gained `tree_builds` and `tree_reused`.
`tests/test_bvhcache.py`, 21 checks.

### 2026-12-21, the face normals are summed with bincount

`meshdata.vertex_normals` runs once per projection pass of every stage.
`np.add.at` takes numpy's unbuffered path, while one `bincount` per axis does the
same scatter add on the buffered one, 9.9 ms against 4.0 ms on 24 thousand
vertices. The sum lands in a different order, so a normal can differ in the
last bit before it is normalised.

### 2026-12-21, self collision, the garment against itself

The last of the three larger rewrites. `core/selfcol.py`, new section *Self
collision* with a switch, Thickness (2 mm), Strength (1) and Passes per cycle
(1). Detection is `BVHTree.overlap` of the garment's tree against itself, which
returns every pair of intersecting triangles at once and does not report
neighbours. Resolution is vertex against triangle, with the triangle's corners
taking the opposite half barycentrically as in `probes.py`.

* **The side a vertex belongs on is read from the rest shape, and that is the
  whole trick.** The first version pushed each corner further out on the side
  it was already on, which is what cloth repulsion normally does, and on a
  sphere folded through itself it took the intersecting pairs from 170 to 484
  and left them there: repulsion applied to a pair that has already crossed
  drives it the rest of the way through. Reading the side from the rest shape
  takes the same fixture to zero in two passes, moving no vertex more than
  1.33 mm. `test_selfcol.py` keeps the broken version alongside the fixed one.
* **It runs before depenetration, so the body has the last word.** On two
  shells pulled onto one body it removes a third of the crossings (456 to 315)
  and costs nothing in body penetration, in fact slightly improving it, because
  layers that are not inside each other depenetrate more cleanly. Giving it the
  last word instead removes every crossing and puts five more vertices inside
  the body than not running it at all.
* **Edge against edge is not handled.** Two sheets crossing with no vertex of
  either inside the other are invisible to this.
* Costs 22 ms to find nothing and 37 ms to find 4135 pairs at 10682 vertices,
  plus one tree rebuild a pass. Finding nothing is the usual case and it is the
  cheap one, which is what makes it affordable per cycle.
* `tests/test_selfcol.py`, 23 checks.

### 2026-12-21, as rigid as possible, an alternative relaxation

The second of the three larger rewrites. `core/arap.py`, Sorkine and Alexa 2007
with the local rotations of Sumner et al. 2007: one rotation per vertex fitted
to its own one ring, then a sweep that moves every vertex towards what its
neighbours' rotations ask for. Chosen with *Relaxation > Method*, which now
offers **Springs** (the default, unchanged) and **As rigid as possible**.

* **It was built as an alternative, not as the replacement the roadmap called
  for.** The roadmap said ARAP in place of the PBD relaxation. The measurement
  said otherwise. On a flat sheet pushed out of square it beats the springs on
  shear (0.00330 against 0.00349) and on mean edge error (0.0689 against
  0.0740), and never compresses an edge. On the bust fixture it loses on
  everything but coverage: shear 0.00526 against 0.00416, p99 stretch 2.16x
  against 1.89x, and 824 vertices needing depenetration against 349. Removing
  the springs would have given back what the free edge length band was measured
  to buy.
* It holds one thing where the springs hold two. Edge length and curvature both
  follow from the rest shape of a one ring under a rotation, and so does
  **shear**, which the springs never held. It has no band, so it asks for the
  rest shape back everywhere at full strength.
* Blender ships numpy without scipy, so there is no sparse factorisation here.
  The global step is a Jacobi sweep over the weighted Laplacian, which
  converges slowly on purpose and is tolerable because the stage runs inside
  the fit's own cycles.
* Cotangent weights from the rest shape, computed once per fit and **clamped at
  zero**: a negative weight in a Jacobi sweep pushes a vertex away from the
  energy's minimum and does not converge. On the flat test sheet 900 of 2760
  weights are clamped, all of them the grid's right angle corners.
* Costs 13.2 ms for the weights once, then 62.9 ms a cold pass and 35.9 ms warm
  at 14400 vertices, against 24.7 ms for the springs. The rotations are warm
  started from the previous pass, as in shape matching.
* `tests/test_arap.py`, 21 checks, with the fixed point first.

### 2026-12-21, overlapping shape matching, off by default

The first of the three larger rewrites on the roadmap. `core/shapematch.py`,
Müller et al. 2005: every vertex gets a patch of its neighbours, every patch
gets the best rigid transform taking its rest shape to where it sits now, and
each vertex moves towards the average of what the patches it belongs to predict
for it. The patches overlap, and the overlap is what couples them.

* It is the only stage in the pipeline that answers for **shear**. Edge length
  holds the sides of a triangle and curvature holds the angle between two
  faces. Neither holds a square to being square, and a sheared patch has every
  edge at its rest length and is still the wrong shape.
* **It ships off, and the measurement is why.** On the bust fixture it cuts
  shear by 13 to 16%, and in exchange the 99th percentile of stretch rises from
  1.89x to 2.04x at the mildest setting, with the most compressed edge going
  from 0.25x to 0.09x at three passes. That is a trade, not a win. The free
  edge length band exists because cloth has to stretch on its way over a bulge,
  this asks for the rest shape back, and on a fixture whose subject is a breast
  the two pull against each other. It is for a panel or a sleeve arriving
  skewed, not for a piece that will not reach a relief.
* New section *Local shape* with four controls: the switch, Strength (0.5),
  Patch size in rings (1) and Passes per cycle (1). Where rigidity is painted
  the stage stands down in proportion, so the two never pull on one vertex.
* Three mistakes on the way in, all in the rotation. A surface region's
  covariance is **exactly** singular, since a one ring of a sheet lies in a
  plane, and an epsilon cannot fix that at a garment's scale: the rest normal
  paired with the current one can. A Newton iteration on singular values of
  1e-6 overshoots by 1e+6 and never returns, so the covariance is scaled first.
  And the polar factor is the **transpose** of the Kabsch rotation, which is
  the quiet one: it hands back a valid rotation that turns the wrong way.
* Warm starting the rotation from the previous cycle costs 9.4 ms against
  55.2 ms for a batched SVD on 24 thousand vertices, and agrees with it to
  1e-15. Summing the covariances as nine column products costs 6.8 ms against
  42.4 ms for an outer product per pair. Both are the same lesson: the
  temporary is the cost, not the arithmetic.
* `test_shapematch.py`, 21 checks, and the suite is 21 files.

### 2026-12-18, the brush turned cloth inside out

Reported from the second session with the brush: patches of red in Blender's
face orientation overlay after a few strokes, which is cloth whose normal has
ended up pointing back at the body. Three causes, all measured on the sphere
fixture, counting faces whose normal points at the body rather than away.

* **The drag jumped to the end of the mouse move.** The falloff is a
  smoothstep over the radius, so its steepest slope is `1.5 / radius`: move
  the brush sideways by more than `radius / 1.5` in one event and the
  triangles under that part of the falloff are squashed flat and then turned
  over. With a 6 cm radius, measured: 3 cm flips nothing, 5 cm flips 2, 8 cm
  flips 8, against a predicted limit of 4 cm. The brush now **travels with
  the hand**, in pieces of at most a quarter of the radius, and the patch is
  the union of everything it swept over. Splitting rather than clamping,
  because clamping would stop the cloth following the cursor.
* **One relaxation pass per event could not keep up with a long stroke.** A
  stroke sliding over a curved body builds a fold a little at a time, and no
  single event is guilty of anything. Forty events of 1.2 cm diagonally:
  **4** faces inside out at one pass, 2 at two, **0** at three. It is three
  now, which costs 0.7 ms an event, 6.1 against 6.8 ms on 8066 vertices.
* **A single jump bigger than the brush could still fold it**, and neither
  fix above helps: sub-stepping cannot undo a fold that arrives as one step,
  and each sub-step is innocent on its own. The drag is now checked against
  the **start of the event** with `relax.unflip`, over the patch triangles
  only so the cost follows the brush and not the mesh. One 15.6 cm diagonal
  jump: 8 faces inside out before, **0** after.

Where it stands after all three, with the shipped defaults: a 48 cm diagonal
stroke, a 48 cm tangential stroke, a stroke pushed straight into the body and
a single jump wider than the brush all end with **zero** faces inside out,
and `test_brush.py` holds each of them. Twenty consecutive events of 4 cm, a
hand flinging across the screen for 80 cm, still leaves 4. That one is on the
roadmap.

`relax._unflip` is now `relax.unflip`: it has a second caller.

### 2026-12-18, the brush button lights up while the brush is running

The panel is where the user clicked, so the panel is where they look for
whether anything happened. The *Pull brush* button is now drawn depressed
while the brush has the viewport, and the two lines under it change to say it
is running and how to leave. A `brush_running` flag carries it, cleared first
thing in `cleanup` so a teardown that throws cannot leave the button lit.

### 2026-12-18, the brush after the first person used it

The brush shipped earlier the same day and had never been used by a human.
The first session with it found four things, and all four were real.

* **The brush cursor was never drawn.** The draw callback compared
  `bpy.context.area` with the area stored in `invoke` using `is`. Blender
  builds a fresh Python wrapper around a non ID struct on every access, so
  that comparison is always `False` and the callback returned before drawing
  anything: no circle, no sign the brush was running at all. This is trap 5
  in `docs/development.md`, written down months ago about vertex groups, and
  it was walked into again. It compares by `==` now, and `test_brush.py`
  reproduces the trap before checking the fix.
* **There was no sign the brush was on and no sign of how to leave.** Esc and
  right click always worked, and nothing said so. The status bar did say so, at
  the bottom edge of the screen, away from where the hand is and hidden
  outright by some workspaces. There is now a line in the bottom left of the
  viewport: *Drapy pull brush · Esc or right click to leave*, with the
  controls under it and the mirror state when mirror is on.
* **The cloth stayed where it was dropped.** `settle` called
  `project_preserve` with `tighten=0.0` hard coded, the conservative mode that
  corrects only a vertex violating the clearance, and a patch dragged into the
  air violates nothing. New control, **Settle onto the body**, 1 by default:
  the stroke says where the fabric goes, the body says how it sits there. On
  the sphere fixture, a patch pulled 8 cm out settles at a mean radius of
  0.4062 against 0.4502 before, with the skin plus clearance at 0.4040, and
  the closest vertex at 0.4037, so it does not overshoot into the body. During
  the drag it is still 0: the cloth has to follow the cursor.
* **No mirror.** New **Mirror** switch. The stroke is reflected through the
  garment's own local YZ plane rather than the world's, and both patches
  settle in **one** solve over the union, so a stroke across the middle leaves
  the seam on the middle instead of dragging it sideways.

### 2026-12-18, a way back out

* **Reset the garment**, a new button under *Fit to body*. The first time
  Drapy changes a piece, by a fit or by the first brush stroke, it stores the
  shape the garment arrived in as a `FLOAT_VECTOR` point attribute on the
  mesh. The button puts every vertex back to it. On the mesh and not in the
  scene so it survives save and load and travels with a copy of the object.
* The snapshot is written once and never overwritten, so reset goes back to
  the original and not back one step.
* It refuses on a mesh whose vertex count changed since the snapshot, and says
  why. The count is stored beside the attribute because the attribute alone
  cannot tell: Blender resizes a point attribute along with the mesh, so after
  a deletion the stored shape looks healthy, and vertices added later arrive
  holding (0, 0, 0), which restoring would collapse onto the origin.
* **A fit that changes nothing now says so.** Clicking *Fit to body* on a
  piece that already meets the clearance everywhere looked like a button doing
  nothing. It reports that there was nothing left to correct, and points at
  Reset, Tighten and Minimum clearance.
* `test_reset.py`, fourteen checks, and the suite is 20 files.

### 2026-12-18, probes inside the faces

* **A thin bone no longer passes between two garment vertices unnoticed.** The
  fit used to ask its question about vertices only, and a face is a sheet
  stretched between three of them: a wrist, a shin, a finger or the edge of a
  shoulder blade narrower than the face it crosses went through with all three
  corners comfortably outside, and no number of iterations found it. New stage,
  `core/probes.py`, runs at the end of each cycle with the depenetration.
* `BVHTree.overlap` names the faces the body actually crosses, which is exact:
  two surfaces cannot pass through one another without their triangles meeting.
  1.5 ms on a 48 thousand triangle garment when nothing crosses.
* Each pierced face is subdivided in barycentric space and a cell is opened
  unless a probe **proves** it clear, by the one-metre-per-metre bound on a
  signed distance. The midpoints of the three edges are probed outright, since
  a cell centroid is always interior and never lands on an edge.
* Only a face whose three corners are all clear of the skin gets searched. One
  with a corner already inside is not hidden from anything: the vertex stages
  see it and ran first, so it gets four probes and no search. Worth 29.7 s
  against 31.5 s on the bust fixture. Most of the cost there is the real
  work, since once the corners are pushed out the body is still coming
  through between them.
* The correction is a one-sided position constraint handed back to the three
  corners, and where several probes touch a vertex the largest wins rather than
  the mean. Averaging was measured and it stalls the solver.
* Two new controls under *Depenetration*: **Probe inside the faces** (on) and
  **Probe detail** (3). Level L resolves about one face width over 2^L.
* `BVHTree.FromPolygons` is built from `tolist()` instead of a Python loop over
  `tuple()`: 92 ms down to **19 ms** on 24 thousand vertices, tree identical.
  The garment tree is rebuilt every iteration for `overlap`, so this is what
  keeps the whole stage below the noise: 5.64 s with it off against 5.58 s at
  level 3 on the 24 thousand vertex fixture.
* `test_probes.py`, ten checks, starting with the one that matters most: on the
  fixture **no vertex reads as inside the body**, and vertex depenetration
  corrects nothing at all.
* **What it is worth, on the bust fixture:** breast vertices left outside the
  fabric go from 697 of 2065 to **0**, and the smallest triangle area improves
  from 1.75e-06 to 6.47e-06. That fixture starts with the body 97 mm through
  the cloth, so the fit there goes from 7.0 s to 29.7 s, because four thousand faces an
  iteration are genuinely crossed with every corner outside. On a garment that
  starts outside the body the stage costs nothing measurable.
* On the coat fixture, without the stage the body is **still coming through 20
  faces after six iterations and stays there**. With it, zero from the first.
* Consequence: **`Prevent flipping` no longer earns its 6%** when the probes
  are on. It guarded relaxation stretching cloth over a relief it could not
  cover, and with the relief covered the fold does not form. `test_fold.py` now
  measures the guard on both sides of the stage, so its original justification
  stays tested. The default is unchanged.
* Four tests changed numbers, none of them a regression: `test_bust.py`,
  `test_marker.py` and `test_fold.py` were measuring improvements in a
  coverage figure that now sits at its floor, and `test_coat.py` defined "where
  the penetration is" by the vertices inside the body, which is the very blind
  spot this stage closes.

### 2026-12-18, the logo

* The logo landed in `docs/Logo/`, with a [README](docs/Logo/README.md) naming
  the font, the three brand colours and what each file is. `drapy-badge.svg` is
  now at the top of the project README.
* The wordmark in `drapy-badge.svg` and `drapy-wordmark.svg` was **converted to
  outlines**. It was live text in Poppins Bold, and GitHub has no Poppins, so
  it rendered in whatever the reader's browser fell back to. Checked against
  the original: same baseline, advance width 341.38 px against the 341.37 the
  text box reported. `drapy-logo.ai` keeps the editable text.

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
  tested headless. The modal operator only converts mouse positions and writes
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
* New tests: `test_band.py`, `test_border.py`, `test_fold.py`, `test_armpit.py`,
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
