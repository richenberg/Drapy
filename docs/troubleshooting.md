# Troubleshooting

Symptom first, then the fix, then the measurement it rests on. Anything here
without a number is a guess, and there should not be any.

## The garment lost its shape and looks painted on

**Preservar folga** got turned off. Turn it back on. Off sends every vertex to
the minimum clearance, which is only right for skin tight pieces. On a coat it
produces a catsuit, and the open front glues itself to the chest. Use
**Apertar** between 0 and 1 if you want to tighten gradually instead.

## The sleeve will not leave the torso, or it ends up closer to the arm than it started

Turn on **Casar pela normal** in *Ajuste*. It is the default, so this mostly
happens on an old scene or after a manual change.

At the armpit the sleeve vertex sits between two body surfaces facing each
other. If the torso is closer, `find_nearest` returns the torso and the
correction pushes the vertex away from the torso, which is straight into the arm.
Measured in `test_axila.py` with 25 mm of clearance asked for: 19.3 mm from the
arm by nearest point, 25.0 mm with the normal match.

**Do not shorten Alcance.** That used to be the advice in the tooltip and it was
wrong. Shortening the search range does not change which surface wins, it only
makes the solver give up earlier.

## Breasts poke through the fabric

Three separate things can cause this and they need different fixes. Click
**Conferir** in *Busto* first, which tells you which one you have.

**If the cup is in the wrong place**, 10 to 15 cm above the chest, that is
position. Put an Empty at the tip of the cup on the garment and pick it under
**Marcador**. In the fixture the cup drops 13.4 cm. Region pairing alone drops
it 0.0 cm, so pairing will not fix this, see
[algorithm.md](algorithm.md#the-bust-a-marker-not-painting).

**If the cup is at the right height and the nipple still pokes out**, that is
coverage, and the marker does nothing for it. In the fixture the uncovered count
stays at 302 with or without the marker. Raise **Folga mínima** to around 20 mm,
then **Iterações** to 20, which reaches zero. **Esticar até** in *Relaxação* is
the second lever and works on the cloth rather than the clearance: 835 to 702 on
its own.

**If the garment inherits torso weights on the chest**, so the breast moves and
the cloth does not, that is correspondence. Region pairing is what fixes it, and
it takes the weight going to chest bones from 63% to 100%.

## The brush does not pull the cloth as far as I drag

Expected. The cloth stops where the solver says the fabric cannot go any
further: the edges around the patch are at their stretch limit, or the body is
in the way. The gap between your cursor and the cloth is the amount the solver
pulled back.

If you want more travel, the levers are *Relaxação > Esticar até*, which is how
far an edge may stretch, and **Anéis de folga** in the brush, which is how many
rings of cloth share that stretch. Dragging harder will not help.

## The brush will not grab anything

The first click has to land **on the garment**, not next to it and not on the
body. Clicking anywhere else passes the click through to Blender, so the view
responds as usual and the cloth does not move. Check also that *Roupa* in the
panel is the object you are pointing at: the brush only ever touches the one
named there.

## A brush stroke moved cloth far from where I was brushing

It cannot, and if you can reproduce it, it is a bug worth reporting. The solver
only ever sees the brushed patch and a ring of pinned vertices around it, and
`test_brush.py` checks that everything outside moves by exactly zero.

What looks like this and is not: **Ajustar ao corpo** clicked by accident while
the brush was open, which moves the whole garment.

## Conferir says there is no chest bone in the rig

The rig has no bone named like a breast (`breast`, `peito`, `seio`, `bust`,
`boob`). `chest` is excluded on purpose, since in many rigs it is the rib cage
bone and including it would make the region swallow the torso.

Add an Empty at the tip of the chest **on the body** and pick it under
**Marcador no corpo**. That is what the field is there for.

## Conferir says the marker is in the air

The Empty is not on the garment surface. The ray from it found no cloth within
**Raio**. Snap the Empty to the garment surface, or raise **Raio**.

The warning order matters: "marker in the air" comes before "the ray hit
nothing", because one is usually the cause of the other, and raising the radius
on a marker floating 20 cm off the mesh only makes things worse.

## Posar braços refuses to run and talks about a control rig

Expected behaviour, not a bug. With fewer than 60% of the bones deforming the
mesh, the rig is a control rig (Auto-Rig Pro, Rigify), and picking an arm bone
by geometry would rotate some controller at random. On the user's real rig: 577
bones, 169 of them deforming.

Pose the arms with the rig's own controllers, then click **Vestir**.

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

Use **Vestir**, which fits, transfers and bakes in one go, or **Só gravar no
descanso** if the garment is already weighted. In `test_warp.py` the sleeve
starts 36.9 cm from the lowered arm and ends with its worst vertex 2.1 cm away,
with the stored mesh in A-pose (tip at z=0.161 against 0.500 for the T-pose).

## The garment is deformed twice, bending way too far

The fit ran against already posed skin and then the Armature modifier rotated it
again. Leave **Trabalhar na pose de descanso** on, which is case 1. Measured in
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

Fixed by **Exigir face real**, on by default. On a tube with no caps the closest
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

`test_detect.py` prints a line reading `Error: 'Rig' é um rig de controle...`.
That is the deliberate refusal the test is checking for. Counting lines with
`Error:` as failures gives a false positive here.

`test_install.py` exits with code 255. That is its own `quit_blender()` call.
Judge it by its output (`INSTALL ...: ok`), not by the exit code.

Running Blender in `--background` **without** `--factory-startup` prints a
traceback from the third party addon uvpackmaster4 about GPU drawing not being
available in background mode. Not ours. Prefer `--factory-startup` except for
the three tests that need the installed addon.
