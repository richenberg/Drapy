"""Regressão: rig cuja pose de DESCANSO já é A-pose, roupa em T-pose.

É o caso real do usuário. Aqui a opção "pose de descanso" não ajuda em nada:
o descanso é justamente onde o corpo já está. O descompasso está na malha.

O caminho testado aqui é o inverso: posar o corpo temporariamente na pose da
roupa, vestir, e gravar o resultado de volta na pose de descanso — o passo que
falta num quick rig feito à mão.
"""

import sys

import bpy
import numpy as np
from mathutils import Matrix, Vector

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
import drapy  # noqa: E402
from drapy.core import meshdata, posewarp  # noqa: E402

FAILS = []
A_POSE_DEG = 40.0


def check(name, ok, detail=""):
    print(("  OK   " if ok else "  FALHA") + f" {name} {detail}")
    if not ok:
        FAILS.append(name)


def tube(p0, p1, radius, rings, segments, name="Tube"):
    """Tubo entre dois pontos, com anéis ao longo do comprimento.

    Anéis intermediários são obrigatórios: um cilindro do Blender só tem os
    dois das pontas, e a interpolação baricêntrica entre eles misturaria os
    pesos ao longo do membro inteiro.
    """
    p0, p1 = Vector(p0), Vector(p1)
    axis = (p1 - p0).normalized()
    side = axis.cross(Vector((0, 1, 0)))
    if side.length < 1e-6:
        side = axis.cross(Vector((0, 0, 1)))
    side.normalize()
    other = axis.cross(side).normalized()

    verts, faces = [], []
    for i in range(rings):
        c = p0.lerp(p1, i / (rings - 1))
        for j in range(segments):
            a = 2 * np.pi * j / segments
            verts.append(c + side * (radius * np.cos(a))
                         + other * (radius * np.sin(a)))
    for i in range(rings - 1):
        for j in range(segments):
            k = (j + 1) % segments
            faces.append((i * segments + j, i * segments + k,
                          (i + 1) * segments + k, (i + 1) * segments + j))

    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([tuple(v) for v in verts], [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    return obj


SHOULDER = Vector((0.12, 0, 0.5))
A_DIR = Vector((np.cos(np.deg2rad(A_POSE_DEG)), 0,
                -np.sin(np.deg2rad(A_POSE_DEG))))
ELBOW_END = SHOULDER + A_DIR * 0.63


def build():
    """Corpo e rig com DESCANSO em A-pose; roupa tubular em T-pose."""
    bpy.ops.wm.read_factory_settings(use_empty=True)

    # --- esqueleto: o descanso já é A-pose ---
    arm_data = bpy.data.armatures.new("Arm")
    arm = bpy.data.objects.new("Arm", arm_data)
    bpy.context.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    spine = arm_data.edit_bones.new("Spine")
    spine.head, spine.tail = (0, 0, 0), (0, 0, 0.6)
    upper = arm_data.edit_bones.new("ArmR")
    upper.head, upper.tail = tuple(SHOULDER), tuple(ELBOW_END)
    upper.parent = spine
    bpy.ops.object.mode_set(mode="OBJECT")

    # --- corpo: tronco achatado + braço caído, igual ao descanso ---
    bpy.ops.mesh.primitive_cube_add()
    body = bpy.context.active_object
    body.name = "Body"
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.subdivide(number_cuts=12)
    bpy.ops.object.mode_set(mode="OBJECT")
    for v in body.data.vertices:
        v.co.x *= 0.16
        v.co.y *= 0.11
        v.co.z = v.co.z * 0.32 + 0.30
    body.data.update()
    n_torso = len(body.data.vertices)

    limb = tube(SHOULDER, ELBOW_END, radius=0.055, rings=9, segments=20)
    for o in bpy.context.selected_objects:
        o.select_set(False)
    body.select_set(True)
    limb.select_set(True)
    bpy.context.view_layer.objects.active = body
    bpy.ops.object.join()

    vg_spine = body.vertex_groups.new(name="Spine")
    vg_arm = body.vertex_groups.new(name="ArmR")
    for v in body.data.vertices:
        if v.index < n_torso:
            a = 0.0
        else:
            along = (Vector(v.co) - SHOULDER).dot(A_DIR)
            a = float(np.clip(along / 0.06, 0.0, 1.0))
        if a > 0.0:
            vg_arm.add([v.index], a, "REPLACE")
        if a < 1.0:
            vg_spine.add([v.index], 1.0 - a, "REPLACE")

    mod = body.modifiers.new(name="Armature", type="ARMATURE")
    mod.object = arm

    # --- roupa: manga HORIZONTAL (T-pose), fora do braço caído ---
    g = tube((0.23, 0, 0.5), (0.69, 0, 0.5), radius=0.075, rings=7,
             segments=16, name="Garment")
    return body, g, arm


def evaluated(obj):
    dg = bpy.context.evaluated_depsgraph_get()
    ev = obj.evaluated_get(dg)
    me = ev.to_mesh()
    pts = meshdata.transform_points(meshdata.read_vertices(me),
                                    meshdata.matrix_to_np(obj.matrix_world))
    tris = meshdata.read_triangles(me)
    ev.to_mesh_clear()
    return pts, tris


def gap_to_body(body, garment):
    bpos, btris = evaluated(body)
    bvh = meshdata.build_bvh(bpos, btris)
    gpos, _ = evaluated(garment)
    d = []
    for p in gpos:
        hit = bvh.find_nearest(Vector(p))
        d.append(1e3 if hit[0] is None else (Vector(p) - hit[0]).length)
    return float(np.mean(d)), float(np.max(d))


def far_end_z(obj, from_mesh=True):
    """Altura média da ponta distante da manga."""
    if from_mesh:
        pts = meshdata.transform_points(meshdata.read_vertices(obj.data),
                                        meshdata.matrix_to_np(obj.matrix_world))
    else:
        pts, _ = evaluated(obj)
    far = pts[pts[:, 0] > np.percentile(pts[:, 0], 80)]
    return float(far[:, 2].mean())


print("=== REGRESSÃO: DESCANSO EM A-POSE, ROUPA EM T-POSE ===")
drapy.register()

# --------------------------------------------------- a matemática, isolada
rng = np.random.default_rng(7)
v = rng.normal(size=(50, 3))
mats = np.stack([np.array(Matrix.Rotation(0.4, 4, "Y")),
                 np.array(Matrix.Translation((0.1, -0.2, 0.3)))])
w = rng.random((50, 2))
blended, valid = posewarp.blend(w, mats)
back, skipped = posewarp.unskin(posewarp.skin(v, blended, valid), blended, valid)
check("unskin desfaz skin exatamente",
      bool(valid.all()) and skipped == 0 and np.abs(back - v).max() < 1e-9,
      f"(erro {np.abs(back - v).max():.2e})")

# ------------------------------------------------------------- o caso real
body, g, arm = build()
s = bpy.context.scene.drapy
s.body, s.garment = body, g
s.preserve_looseness = True
s.offset = 0.004
s.max_distance = 0.25
s.iterations = 4
s.weight_search = 0.5
s.use_evaluated_body = True

check("o rig está em descanso (nada posado)",
      not drapy.ops.is_posed(arm))
gap0, far0 = gap_to_body(body, g)
print(f"antes: manga a {gap0*100:.1f} cm da pele (pior {far0*100:.1f} cm), "
      f"ponta da manga em z={far_end_z(g):.3f}")
check("a manga começa longe do braço caído", far0 > 0.15,
      f"(pior vértice {far0*100:.1f} cm)")

# --- 1. levar o corpo até a roupa ---
s.pose_angle = 0.0
res = bpy.ops.drapy.pose_arms()
check("posar braços executou", res == {"FINISHED"}, f"({res})")
check("a pose anterior foi guardada", bool(s.temp_pose))
check("só o osso do braço foi detectado",
      abs(arm.pose.bones["ArmR"].matrix_basis.to_quaternion().angle
          - np.deg2rad(A_POSE_DEG)) < 1e-3
      and arm.pose.bones["Spine"].matrix_basis == Matrix.Identity(4),
      f"(ArmR girou {np.rad2deg(arm.pose.bones['ArmR'].matrix_basis.to_quaternion().angle):.1f}°)")

bpy.context.view_layer.update()
bpos, _ = evaluated(body)
tip = bpos[bpos[:, 0] > 0.60]
print(f"corpo na pose temporária: ponta do braço em z={tip[:, 2].mean():.3f} "
      f"(T-pose = 0.500)")
check("o braço subiu até a horizontal", abs(tip[:, 2].mean() - 0.5) < 0.02,
      f"(z={tip[:, 2].mean():.3f})")

gap1, far1 = gap_to_body(body, g)
print(f"na pose temporária: manga a {gap1*100:.1f} cm da pele "
      f"(pior {far1*100:.1f} cm)")
check("agora a manga encosta no braço", far1 < 0.05,
      f"(pior vértice {far1*100:.1f} cm)")

# --- 2. vestir: ajustar + pesos + gravar no descanso ---
res = bpy.ops.drapy.dress()
check("vestir executou", res == {"FINISHED"}, f"({res})")

check("o esqueleto voltou ao descanso",
      not drapy.ops.is_posed(arm))
check("a pose guardada foi consumida", not s.temp_pose)

z_mesh = far_end_z(g, from_mesh=True)
print(f"depois: malha guardada com a ponta em z={z_mesh:.3f} "
      f"(A-pose esperada ≈ {0.5 - 0.57 * np.sin(np.deg2rad(A_POSE_DEG)):.3f})")
check("a MALHA guardada está em A-pose, não em T-pose", z_mesh < 0.25,
      f"(z={z_mesh:.3f})")

gap2, far2 = gap_to_body(body, g)
print(f"depois: manga a {gap2*100:.1f} cm da pele (pior {far2*100:.1f} cm)")
check("a manga veste o braço caído", far2 < 0.06,
      f"(pior vértice {far2*100:.1f} cm)")

share = 0.0
vg = g.vertex_groups.get("ArmR")
if vg is not None:
    vals = []
    for v in g.data.vertices:
        total = sum(x.weight for x in v.groups)
        got = sum(x.weight for x in v.groups if x.group == vg.index)
        vals.append(got / total if total > 1e-9 else 0.0)
    share = float(np.mean(vals))
print(f"depois: peso no osso do braço = {share*100:.0f}%")
check("a manga herdou os pesos do BRAÇO", share > 0.85, f"({share*100:.0f}%)")

# --- 3. ida e volta: posar de novo devolve a manga à horizontal ---
s.pose_angle = 0.0
bpy.ops.drapy.pose_arms()
z_back = far_end_z(g, from_mesh=False)
print(f"reposto em T-pose: ponta da manga em z={z_back:.3f}")
check("a manga acompanha o braço de volta", abs(z_back - 0.5) < 0.04,
      f"(z={z_back:.3f})")

print("\n=== RESULTADO ===")
print("FALHARAM: " + ", ".join(FAILS) if FAILS else "TODOS OS TESTES PASSARAM")
print("=== FIM ===")
