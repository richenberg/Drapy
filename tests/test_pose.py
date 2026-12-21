"""Regression: garment in T-pose, body in A-pose.

This is the case in the user's picture, a coat with horizontal sleeves over
a body with its arms down. With the pose left alone, the T-pose sleeve sits
far from the A-pose arm, `find_nearest` grabs the **torso**, and the sleeve
inherits the chest's weights: it stops following the arm.

The test checks that, working in the rest pose, the sleeve inherits the
ARM's weights, and that the skeleton's pose is handed back untouched.
"""

import sys
import numpy as np
import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
import drapy  # noqa: E402
from drapy.core import meshdata  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  OK   " if ok else "  FAIL ") + f" {name} {detail}")
    if not ok:
        FAILS.append(name)


def build_tube(x0, x1, radius, rings, segments, name="Tube"):
    """A tube open along +X, with rings spread along its length."""
    verts, faces = [], []
    for i in range(rings):
        x = x0 + (x1 - x0) * i / (rings - 1)
        for j in range(segments):
            a = 2 * np.pi * j / segments
            verts.append((x, radius * np.cos(a), 0.5 + radius * np.sin(a)))
    for i in range(rings - 1):
        for j in range(segments):
            k = (j + 1) % segments
            faces.append((i * segments + j, i * segments + k,
                          (i + 1) * segments + k, (i + 1) * segments + j))
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    return obj


def build():
    """Torso plus a horizontal arm (a T-pose at rest), and a garment to match."""
    bpy.ops.wm.read_factory_settings(use_empty=True)

    # --- skeleton: a T-pose at rest ---
    arm_data = bpy.data.armatures.new("Arm")
    arm = bpy.data.objects.new("Arm", arm_data)
    bpy.context.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    spine = arm_data.edit_bones.new("Spine")
    spine.head, spine.tail = (0, 0, 0), (0, 0, 0.6)
    upper = arm_data.edit_bones.new("ArmR")
    upper.head, upper.tail = (0.12, 0, 0.5), (0.75, 0, 0.5)   # horizontal
    upper.parent = spine
    bpy.ops.object.mode_set(mode="OBJECT")

    # --- body: torso plus arm, weighted by region ---
    bpy.ops.mesh.primitive_cube_add()
    body = bpy.context.active_object
    body.name = "Body"
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.subdivide(number_cuts=12)
    bpy.ops.object.mode_set(mode="OBJECT")

    for v in body.data.vertices:          # a flattened torso
        v.co.x *= 0.16
        v.co.y *= 0.11
        v.co.z = v.co.z * 0.32 + 0.30
    body.data.update()

    n_torso = len(body.data.vertices)

    # The arm: a tube built by hand, with rings along its length. A Blender
    # cylinder has only the two rings at the ends, and barycentric
    # interpolation between those two would mix the weights along the whole
    # arm.
    limb = build_tube(0.13, 0.75, radius=0.055, rings=9, segments=20)
    for o in bpy.context.selected_objects:
        o.select_set(False)
    body.select_set(True)
    limb.select_set(True)
    bpy.context.view_layer.objects.active = body
    bpy.ops.object.join()

    vg_spine = body.vertex_groups.new(name="Spine")
    vg_arm = body.vertex_groups.new(name="ArmR")
    for v in body.data.vertices:
        if v.index < n_torso:          # the whole torso on Spine
            a = 0.0
        else:                          # the arm: a short blend at the shoulder
            a = float(np.clip((v.co.x - 0.13) / 0.06, 0.0, 1.0))
        if a > 0.0:
            vg_arm.add([v.index], a, "REPLACE")
        if a < 1.0:
            vg_spine.add([v.index], 1.0 - a, "REPLACE")

    mod = body.modifiers.new(name="Armature", type="ARMATURE")
    mod.object = arm

    # --- garment: a tube sleeve over the arm, in the T-pose ---
    g = build_tube(0.23, 0.69, radius=0.075, rings=7, segments=16,
                   name="Garment")
    return body, g, arm


def pose_arm_down(arm, degrees=40.0):
    """Lower the arm: from the T-pose to the A-pose.

    The bone points along +X, so its own local Y axis runs along the arm:
    turning around that would be a twist and the end would not come down.
    The rotation is built in world space, around +Y, and converted into the
    bone's space.
    """
    bpy.context.view_layer.objects.active = arm
    bone = arm.pose.bones["ArmR"]
    rest = arm.data.bones["ArmR"].matrix_local.to_3x3()
    local = rest.inverted() @ Matrix.Rotation(np.deg2rad(degrees), 3, "Y") @ rest
    bone.rotation_mode = "QUATERNION"
    bone.rotation_quaternion = local.to_quaternion()
    bpy.context.view_layer.update()


def arm_tip_z(obj, tip_idx):
    """Mean height of the arm's end on the deformed mesh."""
    dg = bpy.context.evaluated_depsgraph_get()
    ev = obj.evaluated_get(dg)
    me = ev.to_mesh()
    pts = meshdata.transform_points(meshdata.read_vertices(me),
                                    meshdata.matrix_to_np(obj.matrix_world))
    ev.to_mesh_clear()
    return float(pts[tip_idx, 2].mean())


def arm_weight_share(garment, name="ArmR"):
    """Mean share of the weight that went to the arm bone."""
    idx = {vg.name: vg.index for vg in garment.vertex_groups}
    if name not in idx:
        return 0.0
    target = idx[name]
    vals = []
    for v in garment.data.vertices:
        total = sum(g.weight for g in v.groups)
        got = sum(g.weight for g in v.groups if g.group == target)
        vals.append(got / total if total > 1e-9 else 0.0)
    return float(np.mean(vals))


print("=== REGRESSION: GARMENT IN T-POSE, BODY IN A-POSE ===")
drapy.register()
body, g, arm = build()

tip_idx = np.where(meshdata.read_vertices(body.data)[:, 0] > 0.70)[0]
pose_arm_down(arm, 40.0)
tip_before = arm_tip_z(body, tip_idx)
print(f"arm lowered 40 degrees: arm end at z={tip_before:.3f} "
      f"(T-pose: 0.500), pose_position={arm.data.pose_position}")
check("the fixture really did lower the arm", tip_before < 0.45,
      f"(z={tip_before:.3f})")

def configure(body, g, use_rest):
    s = bpy.context.scene.drapy
    s.body, s.garment = body, g
    s.preserve_looseness = True
    s.offset = 0.004
    s.max_distance = 0.25
    s.iterations = 4
    s.weight_search = 0.5
    s.use_evaluated_body = True
    s.use_rest_pose = use_rest
    return s


def surface_gap(body, g):
    """Mean distance from the dressed, posed garment to the posed skin."""
    dg = bpy.context.evaluated_depsgraph_get()
    eb = body.evaluated_get(dg)
    bm = eb.to_mesh()
    bpos = meshdata.transform_points(meshdata.read_vertices(bm),
                                     meshdata.matrix_to_np(body.matrix_world))
    btris = meshdata.read_triangles(bm)
    eb.to_mesh_clear()
    bvh = meshdata.build_bvh(bpos, btris)

    eg = g.evaluated_get(dg)
    gm = eg.to_mesh()
    gpos = meshdata.transform_points(meshdata.read_vertices(gm),
                                     meshdata.matrix_to_np(g.matrix_world))
    eg.to_mesh_clear()

    d = []
    for p in gpos:
        hit = bvh.find_nearest(Vector(p))
        d.append(1e3 if hit[0] is None else (Vector(p) - hit[0]).length)
    return float(np.mean(d)), float(np.max(d))


s = configure(body, g, use_rest=True)

# ------------------------------------------------------ WITH the rest pose
res = bpy.ops.drapy.fit()
check("the fit ran", res == {"FINISHED"}, f"({res})")
res = bpy.ops.drapy.transfer_weights()
check("the transfer ran", res == {"FINISHED"}, f"({res})")

share_rest = arm_weight_share(g)
print(f"with the rest pose: weight on the arm = {share_rest*100:.0f}%")
check("the sleeve inherited the ARM's weights", share_rest > 0.85,
      f"({share_rest*100:.0f}% on the ArmR bone)")

check("the skeleton's pose was handed back",
      arm.data.pose_position == "POSE",
      f"({arm.data.pose_position})")
tip_after = arm_tip_z(body, tip_idx)
check("the bone's pose is still untouched",
      abs(tip_after - tip_before) < 1e-4,
      f"(end at z={tip_after:.3f})")

mod = next((m for m in g.modifiers if m.type == "ARMATURE"), None)
check("the Armature modifier was created", mod is not None and mod.object is arm)

# The sleeve, now weighted, has to FOLLOW the arm into the A-pose.
depsgraph = bpy.context.evaluated_depsgraph_get()
ev = g.evaluated_get(depsgraph)
me = ev.to_mesh()
posed_pts = meshdata.transform_points(meshdata.read_vertices(me),
                                      meshdata.matrix_to_np(g.matrix_world))
ev.to_mesh_clear()
rest_pts = meshdata.transform_points(meshdata.read_vertices(g.data),
                                     meshdata.matrix_to_np(g.matrix_world))
drop = float(rest_pts[:, 2].mean() - posed_pts[:, 2].mean())
print(f"the sleeve came down {drop*100:.1f} cm following the arm")
check("the sleeve follows the arm into the A-pose", drop > 0.05,
      f"(came down {drop*100:.1f} cm)")

gap_rest, far_rest = surface_gap(body, g)
print(f"with the rest pose: sleeve {gap_rest*100:.1f} cm off the skin "
      f"(worst vertex {far_rest*100:.1f} cm)")
check("the dressed sleeve sits against the arm", gap_rest < 0.05,
      f"(mean {gap_rest*100:.1f} cm)")

# ----------------------------------------------------- WITHOUT the rest pose
body2, g2, arm2 = build()
pose_arm_down(arm2, 40.0)
configure(body2, g2, use_rest=False)
bpy.ops.drapy.fit()
bpy.ops.drapy.transfer_weights()
gap_posed, far_posed = surface_gap(body2, g2)
share_posed = arm_weight_share(g2)
print(f"without the rest pose: sleeve {gap_posed*100:.1f} cm off the skin "
      f"(worst vertex {far_posed*100:.1f} cm), weight on the arm "
      f"{share_posed*100:.0f}%")
# The damage shows up in the WORST vertex, not in the mean: the conservative
# fit touches few points, but the ones it does pull onto the posed skin are
# then turned again by the modifier. That peak is what the user sees as a
# dent.
check("without the correction some vertex is deformed twice",
      far_posed > far_rest * 2.0,
      f"(worst vertex {far_posed*100:.1f} cm against {far_rest*100:.1f} cm)")

print("\n=== RESULT ===")
print("FAILED: " + ", ".join(FAILS) if FAILS else "ALL TESTS PASSED")
print("=== END ===")
