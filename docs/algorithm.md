# How it works

Fitting a garment is not a plain shrinkwrap. The shrinkwrap is the first of
four stages, and on its own it would flatten the garment's thickness, melt the
rigid parts and stretch triangles until they fold over. The four stages run in
**short alternating cycles** rather than once in sequence. That is what makes
them converge.

Every number in this document was measured, in the fixture it names. Where a
change moved nothing, it says so.

## 1. Projection (`core/project.py`)

Rays inward and outward from the surface, with `find_nearest` as a safety net.
The target is not the skin, it is the skin pushed out by **that vertex's own
clearance**.

The clearance is per vertex, never global. This was the most expensive lesson in
the project, and `tests/test_looseness.py` locks the behaviour down. See
[tutorial.md section 2](tutorial.md#2-looseness-is-the-design-of-the-garment).

Search order matters too. The inward ray has priority, because it answers the
real question: what part of the body is under this vertex? Nearest point only
comes in as a last resort. Near the armpit it would grab the torso instead of
the arm, and the sleeve would collapse onto the chest. Hits whose normal
diverges too far are discarded.

### Match along the normal, the armpit

At the armpit and in the hollow of the neck, a garment vertex sits **between two
body surfaces facing each other**. The sleeve is between the arm and the torso.
The vertex belongs to the arm, but if the torso happens to be closer,
`find_nearest` returns the torso, and the correction then pushes the vertex away
from the torso, which means straight into the arm. The more the solver
"corrects", the worse it gets.

The garment's own normal knows the answer, since the body it dresses is on its
inner side. A ray in that direction finds the arm. It passes through up to 8
faces that are grazing or facing away before giving up, because in a crease the
ray scrapes several of them before reaching the one that actually faces the
vertex, and it rejects any hit whose normal makes less than `cos = 0.25` with
the ray, where the normal says nothing reliable about which side the body is on.

Nearest point still gets the last word when it reports **real penetration**. The
guide may be looking one way while a thin bone has already pierced the cloth
somewhere else.

Measured in `tests/test_armpit.py`, with the sleeve 10 mm from the torso and
20 mm from the arm, asking for 25 mm of clearance: by nearest point it ends up
**19.3 mm** from the arm, closer than it started, and with the guide ray it ends
at **25.0 mm**, exactly the clearance asked for.

The ray is only cast for vertices that **violate** their clearance, because
`find_nearest` returns the global minimum. If the closest neighbour is already
comfortable then no other surface is nearer, and the vertex would have stayed
put either way. That guard is pure optimisation, the result comes out **bit for
bit identical**, and it is what makes the ray cheap. Measured in one process,
best of 3, on 24 thousand vertices: **4.70 s** with no ray, **5.15 s** with ray
and guard (+10%), **6.53 s** without the guard (+39%).

### Plane inequality instead of a point target

The correction runs along the normal only, never sideways. The target is not the
point `surface + normal * clearance`, it is the inequality against the tangent
plane: `normal . point >= normal . surface + clearance`. The difference between
the two forms is exactly the tangential component, and dropping it leaves the
vertex free to slide along the skin, carried by the relaxation.

Honestly, measuring showed no gain at all. On the round torso of
`tests/test_bust.py` the swap gave an identical result in every configuration
tried: 10.1 against 10.2 mm of clearance, 835 against 835 breast vertices
outside the fabric. On a convex body the nearest point already sits nearly along
the normal and the tangential component is negligible, so it only shows up where
the body is concave. It is here because it is the correct formulation of a
shrinkwrap, not because of a number.

### Require a real face, the open border

Before pushing a vertex, the addon confirms with a ray that there is a **body
face** in the direction of the correction.

The reason is the open border. `find_nearest` returns the closest point on the
surface along with the normal of the triangle it landed on, and when that point
lands on the rim of an open mesh, the normal there says nothing about which side
the body is on. The minimal case is a tube with no caps. For a vertex 10 cm
above the mouth of the tube, on the axis, the closest point is the rim and the
rim's normal is radial, so `(vertex - rim) . normal` gives **-300 mm**. The
vertex is declared 30 cm inside the body and the correction sends it 303 mm
sideways. With the check it moves **0 mm**.

Open bodies are not an edge case: a torso cut at the waist, a head with no neck
cut, a prop standing in for a body. The risk of the change, one more ray
refusing a good contact, is measured too. On a closed sphere the result comes
out bit for bit identical, difference 0.0 m, the same 362 vertices moved, for 2%
more time on a 12 thousand vertex shell. On a closed mesh the ray always hits.

This applies to projection **and** to depenetration, which is the stage that
really teleports, and which runs last.

## 2. Rigidity (`core/rigidity.py`)

Vertices painted into the `Drapy_Rigidity` group form connected clusters. Each
cluster gets the best **rigid** transform (rotation plus translation, no scale)
via SVD, which is the Kabsch algorithm. Freezing the vertices would leave the
rigid part behind, and leaving them free would deform it. The reflection
correction in the SVD keeps a nearly coplanar group from turning inside out.

## 2b. Overlapping shape matching (`core/shapematch.py`)

Off by default, and the measurements below are why. Müller et al., *Meshless
Deformations Based on Shape Matching* (2005).

Stage 2 preserves the shape of what was painted. This preserves the local shape
of everything. Every vertex gets a **region**, itself plus its ring of
neighbours, every region gets the best rigid transform taking its rest shape to
where it sits now, and that transform predicts where each member ought to be. A
vertex belongs to as many regions as it has neighbours, so it collects that
many predictions and moves towards their average. The regions overlap by
construction, and that overlap is the coupling: one region alone could rotate
anywhere, a sheet of overlapping ones has to agree with itself.

What it answers for that nothing else does is **shear**. Edge length holds the
sides of a triangle, curvature holds the angle between two faces, and between
them they have no opinion at all about a square going out of square. A sheared
patch has every edge at its rest length and is the wrong shape.

### Three things that have to be right, and were each wrong first

* **The covariance of a surface region is singular.** A garment is a sheet, so
  a vertex and its ring lie in a plane, the covariance has rank 2 and its
  determinant is *exactly* zero. This is not a corner case, it is every vertex
  of every flat panel, and `np.linalg.inv` raises on the first step. An epsilon
  on the diagonal does not rescue it: at a garment's edge lengths the singular
  values are around 1e-6, so an epsilon large enough to matter is no longer a
  small perturbation. What works is giving the region the thickness it actually
  has, by adding the rest normal paired with the current one, which says the
  sheet's out of plane direction maps to the sheet's out of plane direction.
* **The iteration has to start in range.** With singular values around 1e-6,
  `R^-T` comes back around 1e+6 and the first Newton step overshoots by that
  much; eight steps are nowhere near walking it back, and the result is a
  matrix with an orthogonality error of 1e+14. Dividing the covariance by the
  region's own spread puts the singular values near 1 and it converges in the
  eight steps it should.
* **The polar factor is the transpose of the rotation wanted here.** The factor
  of `cov` is `U V^T`; Kabsch, and `rigidity.kabsch` with it, wants `V U^T`.
  This one is quiet: it returns a perfectly orthogonal, perfectly valid
  rotation that turns the wrong way, and the solver merely settles somewhere
  unhelpful.

### What the parts cost

On 24 thousand vertices with one ring regions, in Blender's own numpy, each
against the obvious way of writing it:

| part | this | the obvious way |
|---|---|---|
| rotations, warm started | **9.4 ms** | 55.2 ms, batched SVD |
| covariance sums | **6.8 ms**, nine column products | 42.4 ms, an outer product per pair |
| centroid and goal sums | **1.6 to 3.1 ms**, `bincount` | 6.8 ms, `np.add.at` |

Warm starting is the situation rather than a trick: the stage runs again on a
mesh that barely moved, so the previous rotation is nearly the answer, and one
step of a quadratic iteration from nearly the answer is the answer. It agrees
with the SVD to 1e-15. The covariance line is the same lesson twice: both the
outer product and `np.add.at` lay out a temporary per pair, 1.5 million floats
a pass, and doing the nine columns one at a time never allocates it.

Everything the rest shape fixes, the regions, the centroids, each member's
offset and each region's spread, is worked out once per fit rather than per
pass. That alone was 60 of the 85 ms a pass cost before it was hoisted.

### What it buys, and what it costs

On the bust fixture, 24578 vertices, six iterations. Shear is the RMS distance
of each region from its own best rigid fit, which is blind to rigid motion by
construction, so a garment that moved across the room scores zero.

| configuration | breast uncovered | shear | p99 stretch | most compressed edge |
|---|---|---|---|---|
| off | 1 / 2065 | 0.00416 | **1.89x** | **0.25x** |
| strength 0.5, 1 pass | 0 / 2065 | 0.00360 | 2.04x | 0.26x |
| strength 1.0, 1 pass | 0 / 2065 | **0.00351** | 2.25x | 0.16x |
| strength 0.5, 3 passes | 0 / 2065 | 0.00355 | 2.40x | 0.09x |
| two rings, 0.5, 1 pass | 0 / 2065 | **0.00351** | 2.26x | 0.10x |

Read that table honestly. Shear falls by 13 to 16%, and it is the only thing in
the pipeline that moves it at all. In exchange **the 99th percentile of stretch
gets worse**, from 1.89x to 2.04x at the mildest setting and 2.40x at three
passes, and the most compressed edge goes from 0.25x to 0.09x. Three passes
also left one vertex penetrating where the other configurations left none.

The reason is a disagreement worth understanding rather than tuning away. The
free edge length band exists because cloth **has** to stretch on its way up
over a bulge, and the band deliberately lets it. Shape matching asks for the
rest shape back, edge lengths included, so on a fixture whose whole subject is
a breast the two pull against each other and the stretch the band was spreading
out gets concentrated instead. That is why this stage is off by default, why
raising the strength is not an improvement, and why the control says what it
says: it is for a panel or a sleeve arriving **skewed**, with seams no longer
running where they were drawn, and not for a piece that will not reach a bulge.

A rigid motion of the whole garment is a fixed point to 2e-16, which is the one
invariant the stage must never break, and `test_shapematch.py` checks it first.

## 3. Relaxation (`core/relax.py`)

Position Based Dynamics style constraint projection: edge length for stretch and
local curvature for bending, with rigid vertices anchored.

> Careful here. The corrections accumulate in Jacobi form and **have** to be
> divided by the number of constraints touching each vertex (`inv_count`).
> Without that, a valence 6 vertex gets 6 times the correction it needs and the
> solver diverges. In practice the coordinates blow up to around 1e27. This
> happened for real during development.

### The free length band

Pulling every edge back to its exact rest length, on every iteration, makes the
spring fight the projection in exactly the place where the cloth **needs** to
stretch, which is on the way up over a bulge. The relaxation undoes part of what
the projection just gained.

Length is now free inside a **band** around rest. Inside the band only a weak
spring acts (*Spring inside the band*, 0.08). Outside it the correction comes back at
**full strength**, independent of the *Stretch* control, and that
distinction in authority is the whole feature. The first version applied the
user's strength to the excess as well, and then the band limited nothing: the
99th percentile of stretch went **up** from 1.88x to 2.34x instead of down,
because dividing by valence on top of that leaves the correction at around 8% of
the error per iteration.

The band is asymmetric, and that is measured. In the bust fixture, counted by
the honest measure (`test_bust.py::uncovered`, which looks from the body's side):

| configuration | breast uncovered | max stretch | p99 | most compressed edge |
|---|---|---|---|---|
| stiff spring (before) | 835 / 2065 | 3.43x | 1.88x | 0.32x |
| band 0.65 to 1.6 | 694 / 2065 | 3.26x | 2.32x | **0.10x** |
| **band 0.95 to 1.6** | **702 / 2065** | 3.25x | **1.74x** | **0.34x** |

> These uncovered counts were all measured **before stage 5 existed**, and they
> are kept as the record of what the band itself bought. With probes inside the
> faces, all three configurations now end at 0 uncovered on this fixture,
> including the stiff spring, so that column no longer separates anything. The
> body was leaving through the gaps between vertices, and no amount of give in
> the springs was ever going to be what closed that.
>
> What still justifies the band is the distortion columns: p99 stretch of 1.74x
> against 2.60x for loosening the spring outright. The peak column is a tie
> within noise and always was, because the maximum lives on the fixture's
> shortest edge, 2.0 mm, where a 4x ratio is 8 mm of movement.
| loose spring (*Stretch* = 0) | 678 / 2065 | 3.87x | 2.60x | n/a |

Two conclusions that cost measurement:

* **The ceiling is 1.6, not the reference's 1.35.** At 1.35 coverage improves by
  nothing, 836 uncovered against the stiff spring's 835. Above 1.6 it stops
  improving too, while distortion keeps growing.
* **The floor is 0.95, nearly shut.** Loosening the floor buys no coverage (0.65
  gives 694 against 702) and lets triangles collapse. In the `test_fit.py`
  fixture an edge shrank to **0.10x** its original length with the floor at
  0.65, against 0.34x at 0.95, which is better than yesterday's 0.32x. What
  stretches needs freedom, what shrinks does not.

What the band is not is an invariant of the final mesh. Projection and
depenetration run *after* the relaxation inside the same cycle and stretch
things again, which is where a maximum of 3.25x comes from under a nominal 1.6x
ceiling. The band is a solver constraint. What it guarantees is relative: on
every statistic it stretches less than simply loosening the spring, which is the
other way to buy the same slack.

And the price is stated. The p99 goes from 1.88x to 1.74x here, so it fell in
this case, but with the floor at 0.65 it rose to 2.32x. The asymmetry is what
pays for that.

### How often the floor gets to speak (`stretch_passes`)

The band's ceiling works and its floor does not, and the reason is not the
floor's value but how often it is enforced. Both corrections are applied once
per iteration, and only one of them is divided by valence: the stretch
correction has to be, or the solver diverges, which leaves it worth about a
sixth of its error per pass, while the bend correction is applied whole. On
cloth the projection has compressed, the two pull against each other and the
bend wins. Two thirds to nine tenths of the edges end under the 0.95 floor and
the garment loses a third to a half of its surface area with nothing anywhere
near the ceiling.

Four ways of weakening the bend were measured and none of them kept the cloth,
including making the bend conserve the centroid, which is in
[development.md](development.md#giving-the-floor-more-passes-instead-of-weakening-the-bend)
with the numbers. The reason they all fail is one line: **conserving the
centroid does not conserve arc length.** Pulling a zigzag towards the average
of its neighbours shortens the path whether or not the reaction is paid back.

`stretch_passes` runs the stretch constraint more than once per iteration, with
the bend applied once after them, so the floor is enforced at a rate the bend
cannot outvote. 1 is the behaviour described above. At 6, with everything else
at the defaults and the three optional stages still off:

| fixture | area kept | at the defaults | edges under the floor |
|---|---|---|---|
| sleeve, a plain tube | 80.2% | 53.0% | 60.9%, against 67.0% |
| collar, a smooth flare | 81.3% | 65.0% | 64.9%, against 89.2% |
| pleat band | 79.1% | 67.6% | 61.4%, against 67.1% |
| relief, a body that swells | 78.9% | 74.0% | 79.9%, against 78.1% |

The pleat keeps **35.0% of its depth against 27.3%**, so this is the first
remedy to the area loss that buys shape as well, and the dense pleat band
tangles less rather than more: 3061 crossings against 7395. The whole fit costs
1.29x on the relief fixture, 578 ms against 448.

The default has not moved, and the reason is in
[development.md](development.md#what-the-whole-suite-says-about-six-passes):
nineteen of twenty four fixtures are unaffected, four of the five that are not
are the fixtures that assert the loss, and what is missing is a person looking
at a real garment.

### Prevent triangle flipping

Dividing the Jacobi corrections by valence keeps the solver stable overall, as
the warning above says, but it does not stop the **local** case where the sum of
corrections arriving at one vertex carries it to the other side of its own
triangle. The face turns inside out, the normal flips, and bend stiffness starts
defending the wrong shape from there on.

It happens, and it is measured in the bust fixture: 310 faces flip during the
steps and 43 end up flipped, and with 20 relaxation iterations it is 1910 flips
with the smallest triangle area down at 1.7e-07.

The guard checks each relaxation step and undoes, by bisection and only on the
guilty vertices, the part of the correction that flipped a face. The result is
honest and uneven:

| configuration | flipped at the end | smallest area |
|---|---|---|
| default (4 iter), unguarded | 43 | 1.81e-06 |
| default, guarded | 37 | 1.75e-06 |
| 20 relax iter, unguarded | 24 | 1.66e-07 |
| 20 relax iter, guarded | 18 | **2.20e-06** |

At the default it is close to a tie, because the flips that remain **do not come
from the relaxation**, they come from the projection and the depenetration that
run after it. The gain lives where the problem is large: with many iterations
the smallest area improves **13 times**. And that is exactly the configuration
recommended when a garment fails to cover a bulge, so the guard protects the
lever the docs tell you to pull.

Cost measured in one process, best of 3, on 24 thousand vertices and 48 thousand
triangles: **+6%**, 3.36 s against 3.55 s. The snapshot taken before each step
is one (N,3) copy per iteration, and it is only taken when the guard is on.

One variant was tried and dropped: extending the guard to the end of each cycle,
to catch what projection and depenetration twist as well. Minimum area improved
(6.1e-06) but **137 vertices started penetrating the body**, up from zero. Half
of the way back from a flip is the way back into the body that depenetration
just pushed out of. `tests/test_fold.py` locks that zero in place.

### As rigid as possible, the alternative (`core/arap.py`)

Sorkine and Alexa, *As-Rigid-As-Possible Surface Modeling* (2007), with the
local rotations of Sumner et al. (2007), sitting behind the Method control as
an alternative to the springs rather than a replacement for them. The energy is

    E = sum_i sum_{j in N(i)} w_ij * || (p_i - p_j) - R_i (q_i - q_j) ||^2

with `q` the rest shape and one rotation `R_i` per vertex. Minimising it
alternates a local step, which is the same Procrustes problem and the same
covariance that shape matching already solves, and a global step for positions.

Three things it does differently from the springs:

1. **It holds one thing, not two.** Edge length and curvature both follow from
   the rest shape of a one ring under a rotation, instead of being two separate
   constraints, and **shear** follows as well, which the springs never hold.
2. **It has no band.** The free length band is why the springs let cloth
   stretch on its way up over a relief, deliberately and only where it has to.
   ARAP asks for the rest shape back everywhere at full strength, and the only
   give is how far one sweep travels.
3. **The global step is a Jacobi sweep, not a solve.** Written out per vertex
   the optimum is `sum_j w_ij (p_i - p_j) = sum_j (w_ij / 2)(R_i + R_j)
   (q_i - q_j)`, which rearranges into an update for `p_i`, and sweeping that is
   Jacobi iteration on the weighted Laplacian system. A direct solve would want
   a sparse factorisation and Blender ships numpy without scipy, so there is
   nothing here to factor with. A sweep kills a high frequency error in a few
   passes and a low frequency one in as many passes as the mesh is wide, which
   hurts less than it sounds because this stage runs inside the fit's own cycles
   and the projection keeps handing it a fresh, mostly local error.

The weights are cotangent weights from the rest shape, computed once per fit,
and they are **clamped at zero**. An obtuse triangle gives a negative cotangent,
and a negative weight in a Jacobi sweep is a vertex being pushed away from where
the energy wants it, which does not converge. Clamping loses the exact
discretisation on obtuse triangles and keeps the sweep stable, which is the
right way round for a fitter whose mesh is whatever the user modelled. On the
flat test sheet 900 of 2760 weights are clamped, all of them the right angle
corners of the grid.

The shell term from shape matching is here too, and for the same reason: a one
ring of a surface lies in a plane, so its covariance is exactly singular and no
rotation can be extracted from it until the sheet is given its own thickness.

#### What it buys, and what it costs

On the flat sheet, 961 vertices, twenty passes from a 0.35 shear, one corner
pinned so neither method can answer by sliding away:

| | shear | mean edge error | edge length |
|---|---|---|---|
| before | 0.00382 | | |
| springs | 0.00349 | 0.0740 | 0.890x to 1.220x |
| **ARAP** | **0.00330** | **0.0689** | 0.996x to 1.366x |

On that fixture ARAP wins on both counts, and never compresses an edge at all.

On the bust fixture, 24578 vertices, six iterations, it loses:

| | breast uncovered | shear | p99 stretch | most compressed | depenetrated |
|---|---|---|---|---|---|
| springs | 1 / 2065 | **0.00416** | **1.89x** | **0.25x** | **349** |
| ARAP, strength 1 | **0 / 2065** | 0.00526 | 2.16x | 0.15x | 824 |
| ARAP, strength 0.5 | **0 / 2065** | 0.00537 | 1.92x | 0.12x | 669 |

That reversal is the whole story of this stage, and it is the same
disagreement shape matching ran into. On a sheet being pushed out of square,
asking for the rest shape back is exactly right. On a garment climbing a
breast, asking for the rest shape back **everywhere** fights the projection:
ARAP drags the cloth off the relief, the projection puts it back, and the fit
ends up with more distortion and more than twice as many vertices needing
depenetration than the band's deliberate, spread out stretch produced. It
covers marginally better, by one vertex out of 2065, and pays for it
everywhere else.

So the springs stay the default, and the documentation's measurements are all
taken with them. ARAP is for a piece coming out the wrong **shape**, where the
rest shape genuinely is what you want back. It is not for a piece that will not
reach the body.

Cost at 14400 vertices: 13.2 ms for the cotangent weights once per fit, then
62.9 ms a cold pass and 35.9 ms warm, against 24.7 ms for the springs. The
rotations are warm started from the previous pass, exactly as in shape
matching, which is where most of that 27 ms goes.

A rigid motion of the whole mesh is a fixed point to 1e-15, with no SVD
fallbacks, and `test_arap.py` checks it first.

## 3b. Self collision (`core/selfcol.py`)

Every other collision test in this addon asks about the garment and the
**body**. Nothing asked whether the garment passes through the garment, and a
fitter produces exactly the situation where it does: Tighten asks two layers
for the same clearance, the projection gives it to both, and they end up
inside each other. A facing behind a front, a collar over a yoke, a sleeve head
gathered into an armpit.

### Detection is nearly free

`BVHTree.overlap(tree, tree)` on the garment's own tree returns every pair of
intersecting triangles for the whole mesh at once, and it does not report a
triangle against its own neighbours: measured on a clean sphere, zero pairs; on
the same sphere folded through itself, 832, every one of them between triangles
sharing no vertex. The expensive half of self collision comes for the price of
one tree build. Pairs sharing a vertex are filtered anyway, because nothing
documents that behaviour as a promise.

Cost at 10682 vertices and 21360 triangles: 22 ms to find nothing, 37 ms to
find 4135 pairs, 55 ms for a whole pass including the corrections. Finding
nothing is the usual case and it is the cheap one, which is what makes a stage
that runs on every cycle affordable at all.

### Resolution is vertex against triangle

Each pair is tested both ways round: each corner of one triangle against the
plane and the interior of the other. A corner within `thickness` of the plane,
projecting inside the triangle, is moved to the thickness along the normal, and
the triangle's three corners take the opposite half of the move distributed
barycentrically, corner `k` taking `b_k / (b . b)` of it, exactly as in
`probes.py`, so the point under the corner moves the whole way and no further.

Corrections are **averaged**, not maxed, which is the opposite of `probes.py`.
There every correction is the same demand, "at least this far out of the body",
so over-serving one is free and the largest wins. Here two folds can want one
vertex pushed in two different directions, and the larger would answer one and
abandon the other for good.

### And edge against edge, for what the corners cannot see

Two sheets can cross with no corner of either inside the other, like the bars
of a cross. `overlap` reports the pair, the test above looks at all six corners
and finds every one of them outside, and until 2026-12-21 that was the end of
it: the stage knew about the crossing and had nothing to say.

So each reported pair also has its nine edge pairs tested, closest point
against closest point, by Ericson's segment to segment routine written as
numpy. The push runs along the line joining the two closest points, splits half
and half between the two edges, and each edge hands its half to its two
endpoints weighted by where along it the contact sits, `1 - s` and `s` over
`(1 - s)^2 + s^2`, which is the same rule as the barycentric split above and
for the same reason. The side comes from the rest shape again, with the sign of
`(q0 - p0) . (d1 x d2)` in place of the sign against a plane: it says which way
round two edges pass each other, and a pair whose sign has flipped has crossed.
Parallel pairs have no such sign and are dropped; two parallel sheets that are
genuinely too close are a vertex against triangle case anyway.

**Each pair is given to one test or the other, never both.** Where a corner is
inside the other triangle the vertex correction is the better conditioned one,
and running both on the same pair overshoots:

| On the folded sphere, six passes | Pairs left | Largest move |
|---|---|---|
| vertex test alone | 0 | 0.66 mm |
| both tests on every pair | 8 | 2.53 mm |
| edge test only where the vertex test was silent | 0 | 0.66 mm |

The last row is what ships. On a fold almost every pair is spoken for by the
corners, so the edge test is handed very little and costs accordingly; on the
crossed bars it is handed everything, and it clears them where the vertex test
moves not one vertex in six passes. On the two shell pipeline fixture, where
the fit itself creates 456 crossings, the stage leaves 334 with the edge test
off and 325 with it on, for nine more vertices pushed out of the body. The
control is *Edge against edge*, on by default.

### Which side is the right side: the rest shape says

The first version pushed each corner further out on the side it was already on,
which is what ordinary cloth repulsion does, and it made things worse. On a
sphere folded through itself the intersecting pairs went **170 to 484** over
six passes and then sat there. Repulsion on a pair that is merely close keeps
it from crossing; applied to a pair that has **already** crossed it drives the
corner the rest of the way through and out the far side, into whatever is over
there.

So the side is read from the **rest shape**, which the garment arrived in and in
which it was not crossing itself. The sign of a corner against a triangle's
plane in the rest mesh is the side that corner belongs on, and a corner found on
the other side now is moved back through, `thickness + depth` rather than
`thickness - depth`. With that one change the same fixture goes **170 to 2 to
0** in two passes, moving no vertex more than 1.33 mm.

Two consequences worth stating. A garment that **arrives** tangled has its
tangle recorded as the way it is meant to be, and this stage will not undo it;
Reset the garment is the answer there. And a triangle that has inverted relative
to its rest shape has its sign read backwards, which is what `relax.unflip`
exists to prevent, and it runs before this.

### Where it runs, and what has the last word

After the relaxation and **before** depenetration and the probes. Two layers of
cloth are the soft constraint and the body is the hard one, so when they
disagree the body stages run afterwards and win. The cost of that choice is
visible, and so is the cost of the other choice. On two shells 5 mm and 15 mm
out from a 400 mm sphere with Tighten at 1, two fit iterations:

| configuration | crossings left | depenetrated | vertices inside the body |
|---|---|---|---|
| off | 456 | 96 | 86 |
| on, 1 pass | 315 | **83** | 79 |
| on, 3 passes | **291** | 91 | **70** |
| on, 8 mm thickness | 302 | 127 | 79 |
| on, then a last pass after the fit | **0** | 83 | 91 |

Inside the cycle the stage removes a third of the crossings and costs nothing
in body penetration: it slightly **improves** it, because layers that are not
inside each other depenetrate more cleanly. It does not reach zero, because the
projection and the depenetration run after it and press the layers back
together. Resolving after the whole fit does reach zero, and puts five more
vertices inside the body than not running it at all. A garment fitter trades
the other way round: the body is what the user can see through the fabric.

Doubling the thickness is not the lever it looks like either. At 8 mm the
crossings barely move and depenetration rises by a third, because the stage
starts pushing cloth that was never in trouble.

It ships **off**. A piece with no folds has nothing for it to find, and the
tree rebuild per pass is most of what a fit costs once it is on.

## 4. Depenetration (`core/depen.py`)

Vertices on the wrong side of the body's normal get pushed out, with a
configurable margin. Height falloff reduces the correction in the lower and
upper bands of the garment, which is where hems and cuffs are.

## 5. Probes inside the faces (`core/probes.py`)

Everything above asks the same question about a **vertex**: which side of the
skin is it on. That question has a blind spot. A face is a sheet stretched
between three vertices, and the body can come through the middle of that sheet
with all three corners comfortably outside. Anything narrower than the face it
crosses goes through unnoticed, and no number of extra iterations finds it,
because the solver is never told to look. A wrist, a shin, a finger, the ridge
of a shoulder blade.

Testing points inside every face would be absurd, so the work is spent only
where it can pay.

### Which faces: ask for the crossings, do not guess

Two surfaces cannot pass through one another without their triangles
intersecting, so `BVHTree.overlap` between the garment and the body names
exactly the faces at risk, however thin the bone and however far its tip ends
up from any garment vertex. It is cheap: on a 48 thousand triangle garment
against a body of the same size, 1.5 ms when nothing crosses and 11 ms with 888
faces pierced.

What it does **not** report is a body that merely comes close to the inside of
a face without crossing it, and closing that would mean growing the body by the
margin, which `overlap` cannot do. In practice it does not matter: the solver
walks into penetration over its iterations rather than jumping into it, so
every crossing is caught in the cycle it is born in, while it is still a
millimetre or two deep.

That last point is not a detail. The correction pushes along the body's normal,
and on a long needle that normal is almost horizontal, so the cloth slides
sideways around the needle instead of coming off it. **A deep puncture has no
small motion that undoes it.** What this stage resolves is shallow
penetration, which is the only kind the solver produces.

### How finely: a bound, not a guess

Each pierced face is subdivided in barycentric space, four children at a time,
and a child is opened unless it is **proved** clear. A signed distance to a
surface changes by at most one metre per metre travelled, so a probe that is
clear by more than its cell is wide proves the whole cell clear, and nothing
weaker does. A cell that is already penetrating gets opened too: stopping at
the first probe that reports penetration costs nothing on the pass but stalls
the solver, because the correction is then only as big as that one probe asked
for, the next iteration samples the very same centroid and asks for the very
same amount, and the piece settles short of the skin for good.

A cell's centroid is always strictly interior, so no cell at any depth puts a
probe on an **edge** of the face, and the vertex stages are no help there since
they test the corners and not the span between them. The midpoints of the three
edges are therefore probed outright, as cells of no area, which cost one probe
each and never refine.

What a level buys is resolution: probes of level L sit about one face width
over 2^L apart, so finding something of width w in a face of width W takes
roughly `log2(W / w)` levels, with the solver's own iterations worth about one
more. Measured on a 20 mm bone end through a 100 mm face, where 17 mm of lift
was needed:

| Levels | Probes | Lift | Still coming through |
|---|---|---|---|
| 0 | 4 | 10.9 mm | yes |
| 2 | 24 | 10.9 mm | yes |
| 3 | 76 | 14.2 mm | yes, but the pipeline clears it |
| 4 | 212 | **17.3 mm** | no |
| 5 | 644 | 17.8 mm | no |

Hence the default of 3. On a real garment the faces are usually smaller than
the bones and level 0 would do; 3 is there for a coarse piece, and it is close
to free because a level is only ever spent on a face that is pierced and not
yet proved clear.

### Handing the correction back to the corners

A probe asks for one thing: move me out to the margin, along the body's normal.
Against the three corners of the face that is

```
n . (b . X)  >=  n . surface + margin
```

an ordinary one-sided position constraint with the barycentric coordinates `b`
for its gradient, and the smallest move that satisfies it gives each corner
`b_k / (b . b)` of the correction. At a centroid that is the whole correction
for all three corners; at a probe sitting in a corner it is the whole
correction for that corner and nothing for the other two, which is right and is
not what a plain barycentric split would have done.

Where several probes want a say in the same vertex, the **largest** correction
wins, not their average. Each one is a floor and not a target, so over-serving
one is free while averaging them serves none. Averaging was tried and measured:
it is worse than useless, because a face that is mostly clear drags the mean
below what its deepest spot asked for. On the fixture it lifted 5.9 mm where
the maximum rule lifted 10.9 mm at the same depth, and the solver stalled
inside the skin.

### What it changed, and what it costs

On the bust fixture of `test_bust.py`, where the garment starts with the body
97 mm through the cloth across the whole chest:

| | Without stage 5 | With it |
|---|---|---|
| Breast vertices left outside the fabric, of 2065 | 697 | **0** |
| Smallest triangle area | 1.75e-06 | 6.47e-06 |
| Fit, 6 iterations | 7.0 s | 29.7 s |

The coverage column is the headline. It is the number the paired region, the
free length band and the bust marker were all built to push down, and it goes
to zero, because it was never only a question of pulling harder: the body was
coming through **between** the vertices, where nothing was looking.

The time is the honest price and it is not waste. Four thousand faces an
iteration are crossed there with every corner of them clear of the skin, so
four thousand faces an iteration genuinely need searching. On a garment that
starts outside the body the stage costs nothing measurable, which is the case
in `test_perf.py` above.

One consequence worth knowing: **`Prevent flipping` no longer earns its 6%**
when this stage is on. The guard was there for relaxation stretching cloth
over a relief it could not cover, which is where triangles folded. With the
relief covered, relaxation is not asked to do the impossible and the fold does
not form. Measured at 20 relaxation iterations: without the probes the guard
takes the smallest area from 1.7e-07 to 2.2e-06, a thirteenfold save; with the
probes, ungarded is already 5.7e-06. `test_fold.py` locks both halves of that,
so the guard's original justification stays tested.

## The bust: a marker, not painting

The *Bust* panel exists because of two different problems, and separating them
is worth it, because they need different solutions.

**Problem 1: correspondence is wrong where the body is convex.** The body point
nearest a vertex sitting on the breast is usually the **rib just below it**. The
vertex settles there, the measurement says it is comfortable, and the breast
ends up outside the fabric. For the same reason the garment inherits **torso**
weights there instead of chest bone weights, so the breast moves and the cloth
does not follow. The way out is pairing: cup vertices query a **BVH of the bust
region on the body only**, and then the target is the breast itself.

**Problem 2: the cup is in the wrong place.** Here is the part that is not
obvious: **pairing alone does not fix this**. It swaps the query target and
nothing else. A cup vertex 12 cm above the chest measures *positive* clearance
against the breast, concludes it is comfortable, and stays exactly where it is.
Measured in the `test_marker.py` fixture: with pairing, the cup drops **0.0 cm**.

Problem 2 needs the cloth to actually **move**, and that is what the marker
does. The usage walkthrough is in
[tutorial.md section 5](tutorial.md#5-the-top-that-sits-too-high-on-the-chest).

### The target is the tip, flush, not today's clearance

In nearly all the rest of the addon the rule is to preserve each vertex's
clearance, and here that rule is the bug. The cup of a too-high top sits 15 cm
from the body because at that height there is no chest at all, only air.
Measuring that distance and repeating it at the destination throws the cup
**18 cm** down when the right answer is 16. That was the first version, and the
test caught it.

The shape of the cup already carries the volume of the breast. What is missing
is for it to be in the right place. So the tip of the cup goes to the tip of the
chest plus the fit clearance, which is *Minimum clearance* plus *Bust clearance*,
around 10 mm. The pull comes out almost purely vertical: 16 mm sideways against
165 mm of drop, in the fixture.

### Two markers overlapping

Where the two cups meet, in the middle of the chest, the **average** of the two
displacements applies, never the sum. Summing would move the cloth there by
twice the distance. The divisor never drops below 1, so a single marker still
applies its full falloff (`weight * displacement`).

### Weight transfer searches from somewhere else

The transfer runs **after** the fit, when the cup has already come down, but the
Empty has not come down with it, because it is the user's object and the addon
does not touch the user's objects. Searching for the cup where the marker sits
would find the shoulder. Since after the fit the cup is, by construction, right
on top of the chest tip, that is where the search starts.

### What the marker fixes and what it does not

Measured in `tests/test_marker.py`, on a top with the cup 12 cm above the chest:

| | cup drops | breasts through the fabric |
|---|---|---|
| start | n/a | 738 of 1730 |
| pairing alone | **0.0 cm** | 302 |
| marker | **13.4 cm** | 302 |
| marker + *Folga* 20 mm + 20 iterations | 13.4 cm | **0** |

So the marker fixes position, and that is all it promises. Covering the tip of
the breast is a different problem. The ones still uncovered are all in the most
prominent ring, where the limit is clearance and iterations, not where the cloth
is aiming.

One detail that cost a fixture: a body triangle only enters the region sub mesh
if **all three** of its vertices are in the region. Accepting the ones that
merely touch would let the sub mesh leak into the torso, which is the exact thing
pairing is meant to avoid.

## The pull brush (`core/brush.py`)

The four stages above run on the whole garment. The brush runs the same three
of them, projection, relaxation and depenetration, on a patch of a few dozen
vertices, once per mouse event, while the user drags.

The reason it has to be a patch and not the garment is measured. Relaxation is
numpy over every edge in the mesh, around 30 ms per iteration on 24 thousand
vertices, which spends a 60 fps frame before the projection has started. The
cost of a stroke has to follow the size of the brush, not the size of the
garment, and that is what the patch gives: **4 ms per stroke** on a garment of
8066 vertices, measured over 20 strokes in `test_brush.py`, against 16 ms for
projection and depenetration alone on a 3 cm radius in a 24 thousand vertex
mesh.

### Core and halo

The patch is two layers:

* the **core**, everything the brush radius caught plus `rings` topological
  rings outward, which is what the solver may move;
* the **halo**, one more ring around the core, included in the sub mesh and
  **pinned** through every stage.

The halo is not padding. Without it the boundary of the patch has an incomplete
triangle fan, so its vertex normals point somewhere wrong, and with *Casar pela
normal* on those normals are what decides which part of the body a vertex
belongs to. Pinning the halo also keeps the edge of the patch from sliding away
from the cloth it is attached to, which would leave a seam exactly where the
user was not brushing.

Rings are counted in **edges**, not metres, so a dense mesh gets a thin ring and
a coarse one a wide ring. That is the right unit here: what the relaxation needs
is enough edges between the cloth being pulled and the pinned boundary to spread
the stretch over, and that is a count.

`Topology.dilate` was the obvious tool for growing the region and is the wrong
one. It carries a weight and fades it as it travels, which is what rigidity
painting wants; past two steps the weight has faded to zero and the region stops
growing, so asking for four rings quietly gave three. `brush.grow` is a plain
boolean dilation, and `test_brush.py` locks the difference by asking for more
rings and checking the core actually got bigger.

### The drag and the solve are separate

`brush.drag` moves the vertices under the cursor by the mouse delta with a
smoothstep falloff, the same falloff as the bust marker and for the same reason:
a linear one leaves a visible crease at the edge of the radius. It is one
distance computation and one add, so it is instant at any mesh size.

That split matters for how the brush feels. The drag is what the user's hand is
doing and it must happen on every event; the solve is what the cloth does about
it and can be rate limited without the brush feeling broken. The modal operator
currently runs one solver iteration per event and a configurable number on
release.

The pivot follows the **mouse**, not the cloth. Following the cloth sounds more
physical and is wrong: the cloth lags behind the cursor by whatever the solver
pulled back, so a pivot on the cloth falls further behind on every event and the
stroke crawls to a halt.

### Nothing outside the patch moves, and it is checked

Every stage masks to the free vertices, and `brush.settle` writes the halo back
from the input array afterwards even though each stage already pinned it. That
last line is redundant on purpose: one stage forgetting the mask would show up
to the user as a garment quietly drifting outside the brush, days later and
nowhere near the stroke that caused it.

`test_brush.py` checks displacement outside the core is exactly zero, not small.
A bit identical result is a promise the user can rely on after they have spent
an hour placing the rest of the garment.

### The brush travels, it does not teleport

The falloff is a smoothstep over the radius, so the steepest part of it rises
at `1.5 / radius`. Drag the brush sideways by `d` in one go and the cloth
under that part is sheared by `1.5 d / radius`: at `d = radius / 1.5` the
triangles there are squashed flat, and past it they turn inside out. The first
user of the brush saw exactly that, as patches of red in Blender's face
orientation overlay.

Measured on the sphere fixture with a 6 cm radius, one tangential drag: 3 cm
flips nothing, 5 cm flips 2 triangles, 8 cm flips 8. The predicted limit, 4
cm, sits where the measurement does.

So a mouse move is **split** rather than clamped, into pieces of at most a
quarter of the radius, with the brush centre advancing along with each piece,
which is the same thing as more mouse events arriving. Clamping was the
obvious alternative and it is the wrong one: the cloth would stop following
the cursor, and following the cursor is the entire gesture. The patch is then
the union of everything the brush swept over rather than where it started,
and the weights come from where the cloth is at that piece, so fabric that is
already following keeps following.

### Three different ways a stroke folds, and three different answers

The counting below is of faces whose normal ends up pointing **back at the
body**, not of faces whose normal rotated more than 90 degrees from where it
started. The second measure is wrong here, and tempting: cloth dragged a
third of the way round a sphere has every right to have turned round with it.

| What folds it | What fixes it | Why neither of the others does |
|---|---|---|
| One event moving further than the falloff can stretch | Sub-stepping, above | The relaxation is downstream of a fold that already happened |
| A long stroke building a fold a little at a time | `relax_iterations` 3 instead of 1 | No single event is guilty, so a per event guard sees nothing wrong |
| A single jump wider than the brush, a warped cursor or a zoom mid stroke | `relax.unflip` against the start of the event | Sub-stepping cannot undo a fold that arrives as one step, and each sub-step is innocent on its own |

The middle row, forty events of 1.2 cm diagonally across the sphere: **4**
faces inside out at one relaxation pass per event, 2 at two, **0** at three.
Three costs 0.7 ms an event, 6.1 ms against 6.8 ms on 8066 vertices. Four buys
almost nothing more.

The third row is why `relax.unflip` is checked against the positions at the
**start of the whole event** and not against the previous sub-step, and why it
is given only the patch's triangles: the cost then follows the brush and not
the mesh. One 15.6 cm diagonal jump goes from 8 faces inside out to zero.

What is left after all three, and it is in `test_brush.py` as a measurement
rather than as a promise: twenty consecutive events of 4 cm, which is a hand
flinging across the screen for 80 cm, still ends with 4 faces inside out. It
is on the roadmap, with self collision, because an everted dimple is a patch
of cloth agreeing with itself and only the body can say it is wrong.

### The drag is free, the release is a fit

The first person to use the brush said the cloth stayed where they left it,
and that this was not what a fitting brush should do. They were right, and the
cause was a single hard coded argument: `settle` called `project_preserve`
with `tighten=0.0`, which is the conservative mode that corrects only a vertex
violating the minimum clearance and leaves a comfortable one alone. A patch
dragged out into the air is comfortable. It has no reason to come back.

It is now a parameter, and the two phases of a stroke use different values.

| Phase | `tighten` | Why |
|---|---|---|
| During the drag | 0, always | The cloth has to follow the cursor. Anything else and the gesture does not read as a drag at all: you pull, and the fabric argues with you at 60 fps. |
| On release | `Settle onto the body`, 1 by default | The hand has said where the fabric goes. The body says how it sits there. |

Measured on the sphere fixture in `test_brush.py`, pulling a patch 8 cm
straight out from a body of radius 0.40 with a 4 mm clearance, then settling
it for 8 iterations: mean radius **0.4502** with the old behaviour against
**0.4062** with the new one, and the skin plus clearance is at 0.4040. The
closest vertex ends at 0.4037, so tightening does not push the cloth through
the skin on the way down.

The control is kept rather than hard wired to 1 because shaping a drape and
fitting a drape are different jobs, and the second one is not always the one
being done.

### Mirroring is one solve, not two

With **Mirror** on, the stroke is reflected through the garment's **local** YZ
plane, `M · diag(-1, 1, 1) · M⁻¹` where `M` is the garment's world matrix.
Through the object's own plane and not the world's, because a character
standing off the origin still has a left and a right and they are its own.

Both patches are then unioned into one core and one halo, and `settle` runs
**once** over the union. Running the two strokes in sequence would be simpler
and wrong near the middle: the second patch would see a mesh the first had
already moved, pin it as part of its halo, and leave a step down the centre
seam. The two drags add rather than compete, so on the centre line the
mirrored x components cancel exactly and a symmetric pull leaves the seam on
the seam.

### The stroke relaxes the way the fit does

A stroke used to run the springs whatever the panel said. On a piece fitted
with ARAP that leaves two different relaxations in one garment, and the seam
between the brushed patch and the rest of it shows, which is the same argument
that makes the brush read the fit's clearance and offset rather than keeping
its own. So `relax_method` and `arap_strength` come from the panel's own
*Relaxation* controls.

ARAP wants cotangent weights from the rest shape, and the patch is a different
sub mesh on every stroke, so they are rebuilt per `settle` call rather than
once per fit. On a brush sized patch that is small: 7.2 ms an event against
6.1 ms with the springs, on an 8066 vertex garment, both well inside a frame.
The rotations are warmed across the passes of one call and dropped between
calls, for the same reason: the sub mesh is new.

The three relaxation passes a stroke runs are still three whichever method is
chosen, and that number was measured against the springs. Whether ARAP wants
more is unmeasured.

### What runs where

Everything in `core/brush.py` is numpy plus BVH queries and has no interface, so
it runs under `--background` and is tested there. The modal operator in
`ops.py::DR_OT_brush` is the part that cannot be: it builds the body BVH once in
`invoke`, converts mouse positions into world space on the plane through the
grabbed point, and writes the result back into the mesh. The split is what makes
the brush testable at all.

## Weight transfer (`core/weights.py`)

More careful than Blender's Data Transfer. It interpolates weights by barycentric
coordinates on the nearest triangle, estimates **uncertainty** (normal
divergence, distance, disagreement with neighbours) and smooths **only where it
is in doubt**, which preserves definition everywhere else. Then it prunes to N
influences per vertex and renormalises.

## Performance

Measured on one machine, 6 iterations:

| Vertices | Fit | Fit without *Match along the normal* | Weights |
|---|---|---|---|
| 7,000 | 1.2 s | 1.1 s | 0.5 s |
| 24,000 | 5.2 s | 4.7 s | 1.9 s |

It scales linearly. The BVH queries are a Python loop, and that is where the
time goes.

Probing inside the faces is below the noise on a mesh of that size: 5.64 s with
the stage off against 5.58 s at level 3, on the 24 thousand vertex fixture of
`test_perf.py`. Two things pay for it. Only pierced faces are probed at all,
and `BVHTree.FromPolygons` got three times faster on the way in - the garment
tree is rebuilt every iteration for the `overlap` call, and building it from
`tolist()` instead of a Python loop over `tuple()` took 92 ms down to 19 ms on
24 thousand vertices, with the tree coming out identical.

Cost of the three robustness features, measured in one process, best of 3, on
24 thousand vertices:

| configuration | time | against the base |
|---|---|---|
| none of the three | 3.98 s | n/a |
| plus free length band | 4.00 s | 0% |
| plus require a real face | 3.90 s | 0% (inside the noise) |
| plus prevent flipping (today's default) | 4.23 s | **+6%** |

The band is free, the face check costs 2% when many vertices need moving and
nothing when they do not, and all 6% belong to the flip guard, which recomputes
face normals on every relaxation step. Separate runs of `test_perf.py` gave
anywhere from 5.7 s to 7.6 s for the same code, which is why the numbers above
come from a single process.

> Always measure **in the same process and best of 3**. This machine varies a
> lot. The same code measured 3.6 s one day and 5.3 s the next, and in one run
> the variant with the ray came out faster than the one without it, which is
> impossible. Comparing across runs made a 10% change look like 3x.

These are numpy numbers. A compiled implementation on the GPU would be orders
of magnitude faster, and that is the ceiling this approach is measured against.

## Credits and references

* **METATAILOR**, a third party commercial product. The four stage pipeline
  design and the parameter names come from analysing that tool. No code was
  copied. What is here was written from scratch from an understanding of the
  method.
* **cvELD ShellFitBrush** by Land-Y (GPL-3.0-or-later), a source of ideas for
  the solver. Five have been used so far, as ideas only, with no code ported:

  1. the constraint against the tangent plane instead of a point target
     (`fit_cloth.py::project_contact`);
  2. guided ray correspondence, with grazing hit rejection and backface
     traversal (`fit.py::contact`);
  3. the admissible band on edge length with a weak internal spring
     (`fit_cloth.py::edge_project`). The limits here are 0.95 and 1.6 rather
     than 0.65 and 1.35, by measurement, and the Jacobi formulation with
     `inv_count` is local;
  4. validating that the nearest point is on a real face and not on an open
     border (`fit.py::face_contact`);
  5. the per step fold limit (`fit_cloth.py::fold_constraints`). There it is a
     dihedral constraint between neighbouring faces, here it is a step check
     with bisection, which is simpler and needs no face pair table.

  Still queued: ARAP by SVD, overlapping shape matching and self collision. **If
  any code is ever ported from there, note it in this list and in the file
  itself.** The GPL requires preserving the copyright notice and stating what
  was changed.
* **Müller et al. (2005)**, *Meshless Deformations Based on Shape Matching*, and
  **Sumner et al. (2007)**, *Embedded Deformation*, the theory behind the shape
  matching and ARAP mentioned above.
