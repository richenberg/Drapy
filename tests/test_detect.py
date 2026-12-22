"""Regression: the automatic detection picked the LEG instead of the arm.

In an A-pose the hip sits above the middle of the bounding box, the legs
spread far enough to read as sideways, and the thigh is longer than the arm,
so it won the tie break on length. The user clicked "pose the arms" and the
leg turned.

Three rigs: ordinary names, generic names (where only the geometry decides)
and one with very wide legs and a high hip, where only the name saves it.
"""

import sys

import bpy
import numpy as np
from mathutils import Vector

# Without this, a hard Blender crash (EXCEPTION_ACCESS_VIOLATION) takes
# everything still in the buffer with it and leaves no trace of where it got
# to.
sys.stdout.reconfigure(line_buffering=True)

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
import drapy  # noqa: E402
from drapy import ops as O  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  OK   " if ok else "  FAIL ") + f" {name} {detail}")
    if not ok:
        FAILS.append(name)


HEIGHT = 1.70


def humanoid(names, arm_deg=40.0, leg_deg=10.0, hip_z=0.90, turned=False):
    """A humanoid skeleton plus a body whose bounding box is human.

    `detect_arm_bones` reads only the body's `bound_box` and `matrix_world`,
    so a cube with the right proportions is enough, and it keeps the test
    fast and readable.
    """
    bpy.ops.wm.read_factory_settings(use_empty=True)

    arm_data = bpy.data.armatures.new("Rig")
    rig = bpy.data.objects.new("Rig", arm_data)
    bpy.context.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")

    eb = arm_data.edit_bones
    spine = eb.new(names["spine"])
    spine.head, spine.tail = (0, 0, hip_z), (0, 0, 1.45)

    a = np.deg2rad(arm_deg)
    lg = np.deg2rad(leg_deg)
    for side, sign in (("l", 1.0), ("r", -1.0)):
        shoulder = Vector((sign * 0.17, 0, 1.40))
        elbow = shoulder + Vector((sign * np.cos(a), 0, -np.sin(a))) * 0.28
        upper = eb.new(names["arm"] + side)
        upper.head, upper.tail = tuple(shoulder), tuple(elbow)
        upper.parent = spine

        hip = Vector((sign * 0.10, 0, hip_z))
        knee = hip + Vector((sign * np.sin(lg), 0, -np.cos(lg))) * 0.45
        thigh = eb.new(names["leg"] + side)
        thigh.head, thigh.tail = tuple(hip), tuple(knee)
        thigh.parent = spine

    bpy.ops.object.mode_set(mode="OBJECT")

    # Body: a box with the proportions of a character in an A-pose.
    bpy.ops.mesh.primitive_cube_add()
    body = bpy.context.active_object
    body.name = "Body"
    for v in body.data.vertices:
        v.co.x *= 0.31          # span in an A-pose
        v.co.y *= 0.12          # depth
        v.co.z = v.co.z * (HEIGHT / 2) + HEIGHT / 2
    body.data.update()

    if turned:                  # character turned: sideways becomes the Y axis
        for o in (body, rig):
            o.rotation_euler = (0, 0, np.pi / 2)
        bpy.context.view_layer.update()

    # A bone has to actually deform the body to be a candidate: in a control
    # rig the IK bones passed the geometric test and were picked, even though
    # they move nothing.
    for b in arm_data.bones:
        body.vertex_groups.new(name=b.name)

    mod = body.modifiers.new(name="Armature", type="ARMATURE")
    mod.object = rig
    return body, rig


print("=== REGRESSION: FINDING THE ARM BONES ===")
drapy.register()

NORMAL = {"spine": "Spine", "arm": "UpperArm_", "leg": "Thigh_"}
GENERIC = {"spine": "Bone", "arm": "Bone_a", "leg": "Bone_b"}

# ------------------------------------- 1. an ordinary rig, the bug's own case
body, rig = humanoid(NORMAL)
found, ax = O.detect_arm_bones(rig, body)
got = sorted(b.name for b in found)
print(f"ordinary names: found {got}, sideways axis = {'XY'[ax]}")
check("both arms picked, no leg",
      got == ["UpperArm_l", "UpperArm_r"], f"({got})")

# ------------------------------- 2. generic names: only the geometry counts
body, rig = humanoid(GENERIC)
found, _ = O.detect_arm_bones(rig, body)
got = sorted(b.name for b in found)
print(f"generic names: found {got}")
check("with no clue in the name, the geometry still gets it right",
      got == ["Bone_al", "Bone_ar"], f"({got})")

# ----------- 3. very wide legs and a high hip: here the name is what saves it
body, rig = humanoid(NORMAL, leg_deg=45.0, hip_z=1.10)
found, _ = O.detect_arm_bones(rig, body)
got = sorted(b.name for b in found)
print(f"wide legs, high hip: found {got}")
check("a long sideways thigh does not take the arm's place",
      got == ["UpperArm_l", "UpperArm_r"], f"({got})")

# ------------------------------- 4. the character turned 90 degrees in world
body, rig = humanoid(NORMAL, turned=True)
found, ax = O.detect_arm_bones(rig, body)
got = sorted(b.name for b in found)
print(f"turned 90 degrees: found {got}, sideways axis = {'XY'[ax]}")
check("the sideways axis is right with the character turned",
      got == ["UpperArm_l", "UpperArm_r"] and ax == 1, f"({got}, axis {ax})")

# ------------------------------- 5. the operator moves what it found
body, rig = humanoid(NORMAL)
s = bpy.context.scene.drapy
s.body = body
s.pose_angle = 0.0
res = bpy.ops.drapy.pose_arms()
check("posing the arms ran", res == {"FINISHED"}, f"({res})")

moved = [pb.name for pb in rig.pose.bones
         if pb.matrix_basis != pb.matrix_basis.Identity(4)]
print(f"bones actually moved: {sorted(moved)}")
check("only the arms moved", sorted(moved) == ["UpperArm_l", "UpperArm_r"],
      f"({sorted(moved)})")

# And the target really was the horizontal.
tips = []
for name in ("UpperArm_l", "UpperArm_r"):
    pb = rig.pose.bones[name]
    tips.append((rig.matrix_world @ pb.tail).z)
print(f"arm ends at z={tips[0]:.3f} and {tips[1]:.3f} (shoulder = 1.400)")
check("the arms ended up horizontal",
      all(abs(z - 1.40) < 0.01 for z in tips), f"({tips})")

# ----------- 6. a control rig: it has to REFUSE, not guess at a bone
body, rig = humanoid(NORMAL)
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode="EDIT")
eb = rig.data.edit_bones
# Read everything BEFORE creating anything: `edit_bones.new` reallocates the
# collection and invalidates the EditBone references already taken. Using one
# of them afterwards brings Blender down with EXCEPTION_ACCESS_VIOLATION, not
# with a Python exception.
geom = {}
for side in ("l", "r"):
    base = eb[NORMAL["arm"] + side]
    geom[side] = (tuple(base.head), tuple(base.tail),
                  base.parent.name if base.parent else None)

for side in ("l", "r"):
    head, tail, parent_name = geom[side]
    for suffix in ("_ik", "_fk", "_twist", "_stretch", "_pole", "_ref"):
        helper = eb.new(NORMAL["arm"] + side + suffix)
        helper.head, helper.tail = head, tail
        if parent_name:
            helper.parent = eb[parent_name]
    for n in range(14):      # fill it with mechanism bones, like a real rig
        h = eb.new(f"mch_{side}{n}")
        h.head, h.tail = (0, 0, 0.1 * n), (0, 0, 0.1 * n + 0.05)
bpy.ops.object.mode_set(mode="OBJECT")
for b in rig.data.bones:
    if b.name not in {g.name for g in body.vertex_groups}:
        b.use_deform = False
# And the "real" arm is driven by a constraint from here on, as in ARP.
for side in ("l", "r"):
    pb = rig.pose.bones[NORMAL["arm"] + side]
    c = pb.constraints.new("COPY_ROTATION")
    c.target = rig
    c.subtarget = NORMAL["arm"] + side + "_fk"

print(f"\ncontrol rig: {len(rig.data.bones)} bones, "
      f"{sum(1 for b in rig.data.bones if b.use_deform)} of them deform")
check("recognised as a control rig", O.is_control_rig(rig))
found, _ = O.detect_arm_bones(rig, body)
print(f"detection on the control rig: {[b.name for b in found]}")
check("it refuses instead of guessing at an IK bone", found == [],
      f"({[b.name for b in found]})")

# `read_factory_settings` swaps the whole scene: a `drapy` held from the
# previous one becomes a dead pointer and brings Blender down. Fetch it
# again.
s = bpy.context.scene.drapy
s.body = body
try:
    res = bpy.ops.drapy.pose_arms()
except RuntimeError:
    res = {"CANCELLED"}
check("the operator refuses with a clear error", res == {"CANCELLED"},
      f"({res})")

# --- which bone is selected, on a Blender that is not this one ------------
#
# `PoseBone.select` is Blender 5. On 4.5 it does not exist, and reading it
# took out Pose arms and the panel above it, where a draw that raises shows an
# error instead of the sidebar. The suite could not see it: it only ever ran
# on 5.1, where the attribute is there. These three run everywhere, because
# they ask `ops.bone_selected` about objects that are not Blender's.


class _Bone:
    def __init__(self, select):
        self.select = select


class _Pose5:
    """A pose bone of Blender 5: selection on the pose bone itself."""
    def __init__(self, select, bone_select):
        self.select = select
        self.bone = _Bone(bone_select)


class _Pose4:
    """A pose bone of 4.x: no `select` at all, only on the bone."""
    def __init__(self, bone_select):
        self.bone = _Bone(bone_select)


check("a selected bone reads as selected on 5",
      O.bone_selected(_Pose5(True, False)) is True)
check("and on 4.x, where only the bone knows",
      O.bone_selected(_Pose4(True)) is True)
check("an unselected one reads as unselected on both",
      O.bone_selected(_Pose5(False, True)) is False
      and O.bone_selected(_Pose4(False)) is False)

print("\n=== RESULT ===")
print("FAILED: " + ", ".join(FAILS) if FAILS else "ALL TESTS PASSED")
print("=== END ===")
