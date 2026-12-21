# Tutorial

Everything below was written against Blender 5.1. Button names are given
exactly as they appear in the panel.

## 1. The plain case

The garment was modelled around a body in roughly the same pose, and it floats
near the character rather than through them.

1. Open the sidebar in the 3D viewport with **N** and go to the **Drapy** tab.
2. In *Garment Fit*, set **Body** to the character mesh and **Garment** to
   the garment.
3. Click **Fit to body**.
4. Open *Weights* and click **Transfer weights**.

The garment now follows the skeleton. If the body has a rig and the garment had
no Armature modifier, the weight transfer adds one.

Two things to check before blaming the solver for a bad result. The body must be
the mesh, not the armature object. And if the body uses shape keys for the
chest, leave *Work in rest pose* at its default, since the fit reads
the evaluated mesh.

## 2. Looseness is the design of the garment

A garment's clearance is not slack to be squeezed out. The open front of a coat,
the flare of a skirt and the width of a sleeve are all clearance. So the
original clearance of every single vertex is measured before the fit and used as
that vertex's target, instead of one distance for the whole mesh.

* **Preserve looseness** on, which is the default, keeps the drape. The fit still
  resolves penetration and still follows the body, it just will not tighten the
  garment.
* Off sends every vertex to the minimum clearance. This only makes sense for
  skin tight pieces. On a coat it produces a catsuit.
* **Tighten**, from 0 to 1, tightens gradually toward the minimum clearance when
  you do want that, without the cliff.

The first version of the addon used one global `offset`. It looked fine on a
test sphere and destroyed a real coat: the open front glued itself to the chest,
the sleeves became collapsed tubes and the pockets flattened into the thighs.
`tests/test_looseness.py` exists to keep that from coming back.

## 3. Rigid parts

Buttons, buckles, plates and pocket flaps should move with the garment without
deforming. Mark them under *Rigidity*, which writes the `Drapy_Rigidity` vertex
group. There are two ways in:

* **Select (L)** enters edit mode. Hover over the hard island, press **L**
  to grab the whole connected piece, then click **Assign selection**. This is the
  fast and exact route, and it is the one to use for a separate mesh island.
* **Paint** opens weight paint, for regions that need a soft transition into
  the surrounding cloth.

**Clear all painting** empties the group and lets you start over. It zeroes
the group rather than deleting it, and it steps out to object mode for an
instant. Both details matter: without them the brush is left with no active
group, and weight paint's own undo stack hands back the painting you just
deleted. That was a real bug, see
[troubleshooting.md](troubleshooting.md#clearing-the-painting-brings-it-back).

Each connected cluster gets the best rigid transform (rotation and translation,
no scale) by SVD. Freezing the vertices instead would leave the rigid part
behind as the garment moves, and leaving them free would deform it.

## 4. Garment in T-pose, body in A-pose

Do not hand fit the garment first. If the body is posed and the garment arrived
in T-pose, the sleeve sits far from the arm, the nearest body point becomes the
torso, and the sleeve inherits chest weights and stops following the arm. Worse,
anything fitted against already posed skin gets rotated a second time by the
Armature modifier, so the garment is deformed twice.

There are two different situations here and the fix for one does nothing for the
other. Check which one you have by looking at the rig's rest pose.

### Case 1: the rig rests in T-pose, the body is posed into A-pose

**Work in rest pose**, on by default, handles this alone. During the
fit and the transfer the skeleton goes back to `REST`, garment and body line up
in T-pose, and the original pose is handed back untouched at the end. From there
the Armature modifier is what carries the garment into the A-pose.

Nothing to do beyond the plain case in section 1.

### Case 2: the rig already rests in A-pose

Going to rest pose helps with nothing here, because that is where the body
already is. The mismatch is in the garment's mesh, not in the pose, so the route
runs the other way. That is what the *Pose (garment in T-pose)* panel does:

1. **Pose arms** brings the body temporarily out to meet the garment, where
   0 degrees means T-pose. The bones are found by geometry rather than by name,
   and the chosen names appear in the report. If you would rather pick them
   yourself, select bones in pose mode first. The previous pose is saved.
2. **Dress** fits, transfers the weights, bakes the mesh into rest pose and
   restores the skeleton's previous pose.

Step 2 is the one missing from a hand made quick rig. Without it the garment
looks right on screen while the stored mesh is still in T-pose, so the moment
the skeleton returns to rest the garment throws its arms out again. **Bake to rest
only** exposes that step on its own, for a garment already weighted by
other means.

If the body uses a control rig (Auto-Rig Pro, Rigify), **Pose arms** refuses
to run and says so. Pose the arms with the rig's own controllers, then click
**Dress**. The refusal is deliberate: with fewer than 60% of the bones
deforming, picking a bone by geometry would rotate a controller at random.

The maths is in `drapy/core/posewarp.py`. For a linear blend skin,

```
v_deformed = ( sum_j  w_j * pose_j * rest_j^-1 ) * v  =  M * v
```

and what you want is the mesh `v'` that, once deformed by the temporary pose,
gives the already fitted garment. So `M * v' = v_fit`, which means
`v' = M^-1 * v_fit`. Vertices with no weight at all, or with a degenerate blend,
stay where they are and get counted in the warning.

## 5. The top that sits too high on the chest

A top designed for another body has its cup 10 or 15 cm above the character's
chest. No amount of clearance fixes this, because the cup is not too close to
the body, it is in the wrong place.

1. Add an **Empty** at the tip of the cup **on the garment**, where the cup is
   right now. Snap it to the surface if you can.
2. Open *Bust* and pick that Empty under **Marker**. Leave **Mirror** on
   and the other side is handled for you, mirrored across the body's own axis
   rather than the scene's `x = 0`, so the character can sit away from the
   origin.
3. **Radius** controls how much of the garment the marker takes with it, 8 cm by
   default, with a smoothstep falloff so the moved area blends into the rest
   instead of leaving a crease at the edge.
4. Click **Check** before fitting. It reports how many vertices the radius
   caught, where it found the chest on the body, and how far the pull will be.
5. Fit as usual.

In the `test_marker.py` fixture, with the cup 12 cm too high, region pairing on
its own moves the cup **0.0 cm** while the marker moves it **13.4 cm** and stops
at chest height.

The marker fixes position. That is all it promises. Breasts still poking through
the fabric after the marker are a coverage problem, handled in section 6.

There is no bust painting any more. It was tedious and easy to get wrong, since
the brush would catch the back of the garment and the mask would leak onto the
belly. A `Drapy_Bust` group painted **on the body** is still read, so nobody
loses old work, but nothing writes that group now.

### Where the addon looks for the chest on the body

In order, with no per character setup:

1. **Chest bones in the rig** (`breast.*`, `peito`, `seio`, `bust`, `boob` and
   friends). This is the normal path and almost every character already carries
   the information. `chest` is excluded on purpose: in many rigs it is the rib
   cage bone, and including it would make the region swallow the whole torso.
2. A `Drapy_Bust` group painted on the body, if one exists. Legacy path.
3. **Marker on the body**, optional, an Empty at the tip of the chest, for a rig
   with no chest bone. **Check** warns when this is the case and the fit does
   too.

The tip is the vertex of the region that sits furthest from the character's
vertical axis. Not the average of the region, which would fall inside the breast
and leave the target buried in the skin.

## 6. Breasts, knees or shoulders poking through the fabric

This is coverage, and coverage has its own levers. Position and coverage are
different problems, and the marker from section 5 only solves the first one.

In the bust fixture the uncovered vertices go to zero in this order. Try them in
the same order, since each one costs more than the last:

1. **Minimum clearance** up to around 20 mm. On its own this takes uncovered breast
   vertices from 835 to 84.
2. **Iterations** in *Fit* up to 20. Together with the clearance above, that
   reaches zero.
3. **Stretch up to** in *Relaxation*, the upper edge of the free length band. This
   acts on the cloth instead of inflating the clearance, which keeps the garment
   from looking puffy everywhere. On its own it took uncovered vertices from 835
   to 702, and raising relaxation *Iterations* alongside it reached 614.

Do not shorten **Search range** to fix a sleeve that grabs the torso. That used to be
the advice and it was wrong. Turn on **Match along the normal** instead, which is the
default now, and read
[algorithm.md](algorithm.md#match-along-the-normal-the-armpit).

## 7. Pulling a spot into place by hand

The automatic fit treats the whole garment the same way. Sometimes one place
needs a decision only you can make: a cuff that should sit above the wrist
rather than below it, a hem caught on a hip, a collar that wants to be a
little further from the neck. That is the brush.

Open **Brush** in the sidebar and click **Pull brush**. Three things tell you
it is running: the button stays lit, a circle follows the cursor, which is the
size of the area one stroke will grab, and a line in the bottom left corner of
the viewport says so and says how to leave. The viewport stays interactive: you can orbit with the
middle mouse button and zoom while the brush is running, which matters on a
closed garment, where no single angle shows the problem.

1. Point at the cloth and hold the left mouse button.
2. Drag. The cloth inside the circle follows the mouse, falling off to nothing
   at the edge of the circle, and the solver runs behind the drag: it keeps the
   cloth off the body, keeps the edges from stretching past their limit and
   pushes back out anything you push in.
3. Release. The patch gets a few more solver iterations to settle, and this
   is where it lies back down onto the body. See *Settle onto the body* below
   if you want it to stay exactly where you dropped it instead.
4. **Esc** or right click leaves the brush. **Ctrl+Z** after that undoes the
   whole session of strokes, not one stroke at a time.

The mouse wheel changes the radius while the brush is running, between strokes,
and the circle shows the new size immediately. Scrolling during a drag zooms the
viewport instead, which is what you want mid stroke.

### What the brush will not do

**It does not move anything outside the circle.** That is the point of it, and
it is enforced rather than hoped for: the solver only ever sees the patch, and
the ring of vertices around the patch is pinned. If you need the whole garment
to move, that is **Fit to body**, not the brush.

**It does not drag cloth through the body.** Push the cursor into the
character and the cloth goes as far as the clearance in *Fit > Minimum clearance*
allows and then stops. This is deliberate: pulling a sleeve through an arm and
having it stay there would be a fit you cannot use.

**It does not pull the cloth all the way to the cursor.** The cloth lags behind
your hand a little, by exactly as much as the solver pulled back. That gap is
the solver telling you the fabric does not reach: the edges are at their stretch
limit, or the body is in the way.

### Both sides at once

**Mirror** applies every stroke on the other side as well, reflected through
the garment's own middle and not the world's, so a piece on a character
standing off the origin still mirrors onto itself. Both sides settle in the
same solve, which is why a stroke across the middle leaves the seam on the
middle instead of dragging it sideways.

### The settings worth touching

**Settle onto the body** decides what happens when you let go. At 1, the
default, the patch lies back down on the body at *Minimum clearance*: your
stroke says **where** the fabric sits and the body says **how** it sits, which
is what a fitting brush is for. At 0 the cloth stays exactly where your hand
left it, floating in the air if that is where you dropped it, which is what you
want when you are shaping a drape rather than fitting it. In between keeps part
of the slack. During the drag it is always 0, otherwise the cloth would not
follow the cursor.

**Brush radius** is the size of the area one stroke grabs, in metres, and the
wheel changes it anyway. The cost of a stroke follows this number and not the
size of the garment, so a small radius stays smooth on a dense mesh.

One thing worth knowing about long strokes: let go now and then. A stroke of
half a metre or more without releasing the button is where the solver falls
behind the hand and the cloth can fold over on itself. Releasing gives it the
settle pass, and two strokes do the job of one long one.

**Slack rings** is how many rings of vertices beyond the circle take part in
the solve. They are where the stretch from the stroke goes. At zero the stretch
stops dead at the edge of the circle and leaves a visible crease; two is enough
for most meshes, and raising it makes the stroke softer and slightly slower.

**Settle on release** is how many iterations run when you let go. Raise it if
the cloth still looks unsettled when a stroke ends, lower it if letting go feels
sluggish on a heavy mesh.

## 8. Starting over

The first time Drapy changes a piece, whether by **Fit to body** or by the
first brush stroke, it keeps a copy of the shape the garment arrived in. It
lives on the mesh itself, so it survives saving, closing and reopening the
file, and it is copied along with the object.

**Reset the garment**, under the fit button, puts every vertex back to that
copy. Weights, modifiers and the skeleton are not touched: it only moves
vertices. Use it when a fit went somewhere you do not want and you would rather
start from the piece as it was modelled than keep correcting the result.

Two things it will not do. It does not go back one step: there is one copy, the
original, and it is never overwritten by a later fit. And if you edited the
mesh after the snapshot, added or removed vertices, it refuses and says why,
because there is no honest way to map the old positions onto the new vertices.

## 9. Reading a fit report

After **Fit to body** the status bar carries a one line summary and the Info
editor keeps the whole thing. Worth knowing:

* The bust note is assembled before the region BVH is built and holds even when
  there is no chest region, because the pull already happened by then. Hiding it
  would make you think the marker was ignored right after the garment moved
  10 cm.
* "Marker in the air" comes before "the ray hit nothing". One is usually the
  cause of the other, and saying only "raise the radius" would send you the
  wrong way.
* A vertex count that stayed at zero for a region means the radius missed the
  garment entirely. Check that the Empty is on the garment and not inside the
  body.

## 10. A diagnostic for a session that is already going wrong

`tools/diag_peito.py` is read only. It changes nothing and saves nothing. Open
it in the Scripting workspace and hit Run, with Body and Garment already picked in
the panel. It measures penetration in the current pose, repeats the measurement
with the skeleton at rest, and gives a verdict: is this the fit, the weights, or
only shading?
