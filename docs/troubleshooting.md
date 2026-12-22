# Troubleshooting

Symptom first, then the fix, then the measurement it rests on. Anything here
without a number is a guess, and there should not be any.

## The garment lost its shape and looks painted on

**Preserve looseness** got turned off. Turn it back on. Off sends every vertex to
the minimum clearance, which is only right for skin tight pieces. On a coat it
produces a catsuit, and the open front glues itself to the chest. Use
**Tighten** between 0 and 1 if you want to tighten gradually instead.

## A sleeve or a panel comes out skewed, with the seams off their line

Turn on **Local shape**, under its own section in the sidebar. Everything else
in the solver holds distances and angles: edge length keeps the sides of a
triangle, curvature keeps the angle between two faces, and between them they
have no opinion about a square going out of square. A skewed panel has every
edge at exactly its proper length and is still the wrong shape, so nothing
complains and nothing corrects it. This is the only control that does.

Start at **Strength** 0.5 and one pass, which is how it ships, and raise the
strength before you raise the passes.

**It is off by default because it is a trade.** On the bust fixture it cuts
skew by about 15% and pushes the 99th percentile of edge stretch from 1.89x up
to 2.04x, and at three passes to 2.40x. Cloth has to stretch on its way up over
a bulge, that is what the free edge length band is for, and this asks for the
original shape back instead, so on a piece whose problem is reaching a relief
the two pull against each other and you get more distortion rather than less.
Use it for a piece that is the wrong **shape**, not for one that is in the
wrong **place**.

If the stretch gets worse and the skew does not get better, turn it off again
and look at *Fit > Match along the normal* first: a panel can also arrive
skewed because its vertices matched the wrong part of the body.

The other control for the same complaint is *Relaxation > Method*, set to **as
rigid as possible**. It holds the rest shape of the cloth around every vertex
instead of holding edge lengths and angles separately, so skew is held along
with everything else. It is a bigger hammer than Local shape and it swings both
ways: it has no free length band at all, so it asks for the original shape back
everywhere at once. On a flat piece going out of square it does better than the
springs on both skew and edge length. On the bust fixture it does worse on
everything except coverage, and more than twice as many vertices end up needing
to be pushed back out of the body. Try it on a piece that is the wrong shape
and keep the springs on a piece that has to climb something.

## Two layers of the garment are inside each other

Turn on **Self collision**. A facing behind a front, a collar over a yoke, a
sleeve head in an armpit: Tighten asks both layers for the same clearance, the
fit gives it to both, and they end up in the same place. Nothing else in the
solver looks for that, because every other collision test asks about the
garment and the body.

Leave **Thickness** at 2 mm to start with and think of it as the thickness of
the fabric. Raising it is tempting and mostly does not help: at 8 mm on the
test fixture the crossings barely improved and a third more vertices had to be
pushed back out of the body, because the stage starts shoving cloth that was
never in trouble. Raise **Passes per cycle** instead, which is the lever that
measured as an improvement.

**It will not get to zero**, and that is deliberate. It runs before the
depenetration, so when the two layers and the body disagree the body wins and
the layers get pressed back together a little. Letting self collision have the
last word was measured: it removes every crossing and puts more vertices inside
the body than turning it off entirely, which is the wrong trade for a garment
you can see through.

**It also will not untangle a garment that arrived tangled.** The stage works
out which side of a face each vertex belongs on by looking at the shape the
garment came in with, so if the layers were already crossing then, that is
recorded as the way they are meant to be. Use *Reset the garment* first, then
fit again with the stage on.

## The sleeve will not leave the torso, or it ends up closer to the arm than it started

Turn on **Match along the normal** in *Fit*. It is the default, so this mostly
happens on an old scene or after a manual change.

At the armpit the sleeve vertex sits between two body surfaces facing each
other. If the torso is closer, `find_nearest` returns the torso and the
correction pushes the vertex away from the torso, which is straight into the arm.
Measured in `test_armpit.py` with 25 mm of clearance asked for: 19.3 mm from the
arm by nearest point, 25.0 mm with the normal match.

**Do not shorten Search range.** That used to be the advice in the tooltip and it was
wrong. Shortening the search range does not change which surface wins, it only
makes the solver give up earlier.

## Breasts poke through the fabric

Three separate things can cause this and they need different fixes. Click
**Check** in *Bust* first, which tells you which one you have.

**If the cup is in the wrong place**, 10 to 15 cm above the chest, that is
position. Put an Empty at the tip of the cup on the garment and pick it under
**Marker**. In the fixture the cup drops 13.4 cm. Region pairing alone drops
it 0.0 cm, so pairing will not fix this, see
[algorithm.md](algorithm.md#the-bust-a-marker-not-painting).

**If the cup is at the right height and the nipple still pokes out**, that is
coverage, and the marker does nothing for it. In the fixture the uncovered count
stays at 302 with or without the marker. Raise **Minimum clearance** to around 20 mm,
then **Iterations** to 20, which reaches zero. **Stretch up to** in *Relaxation* is
the second lever and works on the cloth rather than the clearance: 835 to 702 on
its own.

**If the garment inherits torso weights on the chest**, so the breast moves and
the cloth does not, that is correspondence. Region pairing is what fixes it, and
it takes the weight going to chest bones from 63% to 100%.

### Tell the three apart without guessing

```bash
blender --background --factory-startup --python tools/diag_chest.py -- \
    --blend "path/to/file.blend" --body Body --garment Cardigan --fit
```

`tools/diag_chest.py` measures the garment against the body in the pose on
screen and then again with the skeleton at rest, and says which of the three
you have. With `--fit` it does it after one click of *Fit to body*, which is
the question most people actually have: is this the fit, or is it what happens
afterwards.

The two answers mean different things and it is worth being plain about which:

* **Still going through at rest** is the fit. The clearance and the match are
  the levers, in that order, and the marker fixes position rather than
  coverage.
* **Nothing at rest, still going through in the pose** is not the fit at all.
  The garment is not following the body, either because it inherits torso
  weights, which pairing fixes, or because it has no vertex groups and no
  Armature modifier at all, in which case the body moves under a garment that
  stays where it is. Transfer the weights. No amount of refitting helps,
  because the fit was already right in the frame it was computed in.

## A bone comes through the fabric and no vertex is inside the body

A wrist, a shin, a finger, the edge of a shoulder blade: anything narrower than
the face it comes through passes between two garment vertices, with all three
corners of the face comfortably outside. The vertex test cannot see it, so
raising *Margin* or adding iterations changes nothing.

That is what *Depenetration > Probe inside the faces* is for, and it is on by
default. If it is on and something still shows through:

1. Raise **Probe detail**. Each level finds something half as wide as the last,
   and the default of 3 resolves about an eighth of the width of the face. A
   coarse garment with very large faces needs 4 or 5.
2. Check that **Depenetrate** itself is on. The probes are part of that stage
   and its checkbox turns them off with it.
3. If the bone is through the cloth by centimetres rather than millimetres, no
   depenetration will fix it, probes included: the push is along the body's
   normal, and on something long and thin that normal is nearly sideways, so
   the cloth slides around the bone instead of coming off it. Move the garment
   out by hand first, or use the brush, and fit again from there.

## I clicked the brush and nothing happened: no circle, no way out

Up to and including the first build of 2026-12-18, the brush drew no cursor at
all. The draw callback compared the viewport it was drawing into with the one
the brush started in using `is`, which is never true for a Blender area, so it
returned before drawing anything. Esc and right click did work the whole time;
nothing on screen said so.

Fixed the same day. If you still see it, you are running the old copy:
**restart Blender**, or press F3 and run *Reload Scripts*. Editing the source
is not enough, see
[the last entry on this page](#nothing-i-change-in-the-source-has-any-effect).

What it looks like now: a circle on the cursor, and a line in the bottom left
of the viewport reading *Drapy pull brush · Esc or right click to leave*.

## I pulled the cloth and it stayed in the air instead of fitting

Check **Settle onto the body** in the *Brush* section. At 1, the default, the
patch lies back down on the body when you let go: your stroke decides where
the fabric sits and the body decides how. At 0 it stays exactly where your
hand left it, which is the old behaviour and is deliberate for shaping a
drape.

During the drag itself the cloth always follows the cursor. The fitting
happens on release, so a stroke you are still holding is supposed to look
loose.

## Fit to body does nothing, whatever I change

If the report says nothing moved, nothing needed to move: the piece already
meets the minimum clearance everywhere, and the fit only corrects what is in
violation. It is not a button that failed.

Three ways on from there, in the order worth trying:

1. **Reset the garment**, under the fit button, and start the fit over from
   the shape the piece arrived in. Use this when the current result is wrong
   rather than merely unfinished.
2. Raise *Fit > Tighten* above 0 to take the slack in as well. At 0 a
   comfortable vertex is never touched, which is what makes coats keep their
   drape and what makes the fit look inert on a piece that is already fitted.
3. Raise *Fit > Minimum clearance* if the problem is skin showing through
   rather than the piece being loose.

Turning the section checkboxes off does not make the fit do more work. They
switch stages off, so an unchecked panel is a fit with fewer stages, not a
different one.

## Red patches appear where I brushed

That is Blender's **face orientation** overlay telling you the cloth there is
inside out: its normal points back at the body instead of away from it. Up to
the first builds of 2026-12-18 the brush produced them three different ways,
and all three are fixed. **Restart Blender** if you are still seeing them on
an ordinary stroke.

One case is deliberately still open: flinging the cursor across the screen for
the better part of a metre in one continuous stroke. Measured, twenty events
of 4 cm each still leave about four faces inside out. If you need that much
travel, let go and take it in two strokes, which also gives the solver the
settle pass it gets on release.

To clear a patch that is already inside out: brush it gently in the opposite
direction, or **Reset the garment** and fit again. There is no repair pass
that finds an everted dimple on its own, because an everted dimple agrees
with itself and only the body can say it is wrong.

## The brush does not pull the cloth as far as I drag

Expected. The cloth stops where the solver says the fabric cannot go any
further: the edges around the patch are at their stretch limit, or the body is
in the way. The gap between your cursor and the cloth is the amount the solver
pulled back.

If you want more travel, the levers are *Relaxation > Stretch up to*, which is how
far an edge may stretch, and **Slack rings** in the brush, which is how many
rings of cloth share that stretch. Dragging harder will not help.

## The brush will not grab anything

The first click has to land **on the garment**, not next to it and not on the
body. Clicking anywhere else passes the click through to Blender, so the view
responds as usual and the cloth does not move. Check also that *Garment* in the
panel is the object you are pointing at: the brush only ever touches the one
named there.

## A brush stroke moved cloth far from where I was brushing

It cannot, and if you can reproduce it, it is a bug worth reporting. The solver
only ever sees the brushed patch and a ring of pinned vertices around it, and
`test_brush.py` checks that everything outside moves by exactly zero.

What looks like this and is not: **Fit to body** clicked by accident while
the brush was open, which moves the whole garment.

## Check says there is no chest bone in the rig

The rig has no bone named like a breast (`breast`, `peito`, `seio`, `bust`,
`boob`). `chest` is excluded on purpose, since in many rigs it is the rib cage
bone and including it would make the region swallow the torso.

Add an Empty at the tip of the chest **on the body** and pick it under
**Marker on the body**. That is what the field is there for.

## Check says the marker is in the air

The Empty is not on the garment surface. The ray from it found no cloth within
**Radius**. Snap the Empty to the garment surface, or raise **Radius**.

The warning order matters: "marker in the air" comes before "the ray hit
nothing", because one is usually the cause of the other, and raising the radius
on a marker floating 20 cm off the mesh only makes things worse.

## Pose arms refuses to run and talks about a control rig

Expected behaviour, not a bug. With fewer than 60% of the bones deforming the
mesh, the rig is a control rig (Auto-Rig Pro, Rigify), and picking an arm bone
by geometry would rotate some controller at random. On the user's real rig: 577
bones, 169 of them deforming.

Pose the arms with the rig's own controllers, then click **Dress**.

## Posing an arm rotated a leg

This was a real bug and it is fixed. If it comes back, the installed addon is
stale. The fix lives in `detect_arm_bones`: the shoulder cut is `0.62 * height`,
leg names are excluded, and only bones that deform and have no constraint are
eligible. The broken version used `mid_z`, half the body height, and on a rig
whose hip sits above that line with a thigh longer than the arm, the thigh won.

Run `tools/install.ps1` and restart Blender.

## The garment looks right on screen but throws its arms out at rest

The mesh was never baked into rest pose. This is case 2 from
[tutorial.md section 4](tutorial.md#case-2-the-rig-already-rests-in-a-pose), and
it is the step a hand made quick rig is missing.

Use **Dress**, which fits, transfers and bakes in one go, or **Bake to rest
only** if the garment is already weighted. In `test_warp.py` the sleeve
starts 36.9 cm from the lowered arm and ends with its worst vertex 2.1 cm away,
with the stored mesh in A-pose (tip at z=0.161 against 0.500 for the T-pose).

## The garment is deformed twice, bending way too far

The fit ran against already posed skin and then the Armature modifier rotated it
again. Leave **Work in rest pose** on, which is case 1. Measured in
`test_pose.py`: worst vertex 2.1 cm with rest pose, 6.7 cm without it.

## Clearing the painting brings it back

Fixed, and worth knowing why, in case anything else ever touches vertex groups
while the user is in weight paint. Two problems added up in the old
`DR_OT_clear_rigidity`, which called `vertex_groups.remove()`:

1. It left zero groups and no active group, so the brush had no target.
2. Blender's paint mode has its own undo stack, which holds the weights from
   when the mode was entered and does not see what a script did to the groups.
   The next brush stroke restored that state.

The operator now zeroes the group instead of removing it, keeps
`vertex_groups.active_index`, and steps out to object mode for an instant, which
rebuilds the paint cache from the real mesh.

## A vertex 10 cm above an open mesh gets flung 30 cm sideways

Fixed by **Require a real face**, on by default. On a tube with no caps the closest
point to a vertex above the mouth is the rim, the rim's normal is radial, and
the signed distance comes out at -300 mm, so the vertex is declared 30 cm inside
the body. With the check it moves 0 mm. On a closed mesh the check changes
nothing at all, difference 0.0 m, for 2% more time.

## Everything exploded, coordinates are around 1e27

A Jacobi correction in `core/relax.py` is not being divided by `inv_count`. A
valence 6 vertex then receives 6 times the correction it needs. This happened
during development and it is the single most destructive mistake available in
that file.

## Nothing I change in the source has any effect

Blender reads the addon from its addons folder, never from this repo. Run
`tools/install.ps1` and restart Blender, or press F3 and run Reload Scripts.

To confirm which copy is which:

```bash
git diff --no-index "$APPDATA/Blender Foundation/Blender/5.1/scripts/addons/drapy/ops.py" drapy/ops.py
```

## A test prints Error: and I think it failed

`test_detect.py` prints a line reading `Error: 'Rig' is a control rig...`.
That is the deliberate refusal the test is checking for. Counting lines with
`Error:` as failures gives a false positive here.

`test_install.py` exits with code 255. That is its own `quit_blender()` call.
Judge it by its output (`INSTALL ...: ok`), not by the exit code.

Running Blender in `--background` **without** `--factory-startup` prints a
traceback from the third party addon uvpackmaster4 about GPU drawing not being
available in background mode. Not ours. Prefer `--factory-startup` except for
the three tests that need the installed addon.
