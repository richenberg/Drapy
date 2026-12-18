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

Measured in `tests/test_axila.py`, with the sleeve 10 mm from the torso and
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
just pushed out of. `tests/test_dobra.py` locks that zero in place.

## 4. Depenetration (`core/depen.py`)

Vertices on the wrong side of the body's normal get pushed out, with a
configurable margin. Height falloff reduces the correction in the lower and
upper bands of the garment, which is where hems and cuffs are.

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
