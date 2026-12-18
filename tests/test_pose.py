"""Regressão: roupa em T-pose, corpo em A-pose.

É o caso da imagem do usuário — o casaco com mangas horizontais sobre um
corpo de braços caídos. Sem tratar a pose, a manga em T-pose fica longe do
braço em A-pose, o `find_nearest` agarra o **tronco**, e a manga herda os
pesos do peito: ela deixa de acompanhar o braço.

O teste verifica que, trabalhando na pose de descanso, a manga herda os
pesos do BRAÇO — e que a pose do esqueleto é devolvida intacta no fim.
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
    print(("  OK   " if ok else "  FALHA") + f" {name} {detail}")
    if not ok:
        FAILS.append(name)


def build_tube(x0, x1, radius, rings, segments, name="Tube"):
    """Tubo aberto ao longo de +X, com anéis distribuídos no comprimento."""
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
    """Tronco + braço horizontal (T-pose de descanso), roupa idem."""
    bpy.ops.wm.read_factory_settings(use_empty=True)

    # --- esqueleto: descanso em T-pose ---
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

    # --- corpo: tronco + braço, pesado por região ---
    bpy.ops.mesh.primitive_cube_add()
    body = bpy.context.active_object
    body.name = "Body"
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.subdivide(number_cuts=12)
    bpy.ops.object.mode_set(mode="OBJECT")

    for v in body.data.vertices:          # tronco achatado
        v.co.x *= 0.16
        v.co.y *= 0.11
        v.co.z = v.co.z * 0.32 + 0.30
    body.data.update()

    n_torso = len(body.data.vertices)

    # Braço: tubo construído à mão, com anéis ao longo do comprimento. Um
    # cilindro do Blender só tem os dois anéis das pontas, e a interpolação
    # baricêntrica entre eles misturaria os pesos ao longo de todo o braço.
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
        if v.index < n_torso:          # tronco inteiro no Spine
            a = 0.0
        else:                          # braço: mistura curta junto ao ombro
            a = float(np.clip((v.co.x - 0.13) / 0.06, 0.0, 1.0))
        if a > 0.0:
            vg_arm.add([v.index], a, "REPLACE")
        if a < 1.0:
            vg_spine.add([v.index], 1.0 - a, "REPLACE")

    mod = body.modifiers.new(name="Armature", type="ARMATURE")
    mod.object = arm

    # --- roupa: manga tubular sobre o braço, em T-pose ---
    g = build_tube(0.23, 0.69, radius=0.075, rings=7, segments=16,
                   name="Garment")
    return body, g, arm


def pose_arm_down(arm, degrees=40.0):
    """Baixa o braço: de T-pose para A-pose.

    O osso aponta para +X, então o seu eixo Y local corre ao longo do braço:
    girar nele seria uma torção, e a ponta não desceria. A rotação é montada
    no espaço do mundo (em torno de +Y) e convertida para o espaço do osso.
    """
    bpy.context.view_layer.objects.active = arm
    bone = arm.pose.bones["ArmR"]
    rest = arm.data.bones["ArmR"].matrix_local.to_3x3()
    local = rest.inverted() @ Matrix.Rotation(np.deg2rad(degrees), 3, "Y") @ rest
    bone.rotation_mode = "QUATERNION"
    bone.rotation_quaternion = local.to_quaternion()
    bpy.context.view_layer.update()


def arm_tip_z(obj, tip_idx):
    """Altura média da ponta do braço na malha já deformada."""
    dg = bpy.context.evaluated_depsgraph_get()
    ev = obj.evaluated_get(dg)
    me = ev.to_mesh()
    pts = meshdata.transform_points(meshdata.read_vertices(me),
                                    meshdata.matrix_to_np(obj.matrix_world))
    ev.to_mesh_clear()
    return float(pts[tip_idx, 2].mean())


def arm_weight_share(garment, name="ArmR"):
    """Fração média do peso que foi para o osso do braço."""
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


print("=== REGRESSÃO: ROUPA T-POSE, CORPO A-POSE ===")
drapy.register()
body, g, arm = build()

tip_idx = np.where(meshdata.read_vertices(body.data)[:, 0] > 0.70)[0]
pose_arm_down(arm, 40.0)
tip_before = arm_tip_z(body, tip_idx)
print(f"braço baixado 40°: ponta do braço em z={tip_before:.3f} "
      f"(T-pose: 0.500), pose_position={arm.data.pose_position}")
check("o fixture realmente baixou o braço", tip_before < 0.45,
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
    """Distância média da roupa já vestida (posada) à pele já posada."""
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

# ---------------------------------------------------- COM pose de descanso
res = bpy.ops.drapy.fit()
check("ajuste executou", res == {"FINISHED"}, f"({res})")
res = bpy.ops.drapy.transfer_weights()
check("transferência executou", res == {"FINISHED"}, f"({res})")

share_rest = arm_weight_share(g)
print(f"com pose de descanso: peso no braço = {share_rest*100:.0f}%")
check("manga herdou os pesos do BRAÇO", share_rest > 0.85,
      f"({share_rest*100:.0f}% no osso ArmR)")

check("pose do esqueleto foi devolvida",
      arm.data.pose_position == "POSE",
      f"({arm.data.pose_position})")
tip_after = arm_tip_z(body, tip_idx)
check("a pose do osso continua intacta",
      abs(tip_after - tip_before) < 1e-4,
      f"(ponta em z={tip_after:.3f})")

mod = next((m for m in g.modifiers if m.type == "ARMATURE"), None)
check("modificador Armature criado", mod is not None and mod.object is arm)

# A manga, já pesada, deve SEGUIR o braço para a A-pose.
depsgraph = bpy.context.evaluated_depsgraph_get()
ev = g.evaluated_get(depsgraph)
me = ev.to_mesh()
posed_pts = meshdata.transform_points(meshdata.read_vertices(me),
                                      meshdata.matrix_to_np(g.matrix_world))
ev.to_mesh_clear()
rest_pts = meshdata.transform_points(meshdata.read_vertices(g.data),
                                     meshdata.matrix_to_np(g.matrix_world))
drop = float(rest_pts[:, 2].mean() - posed_pts[:, 2].mean())
print(f"a manga desceu {drop*100:.1f} cm ao seguir o braço")
check("manga acompanha o braço para a A-pose", drop > 0.05,
      f"(desceu {drop*100:.1f} cm)")

gap_rest, far_rest = surface_gap(body, g)
print(f"com pose de descanso: manga a {gap_rest*100:.1f} cm da pele "
      f"(pior vértice {far_rest*100:.1f} cm)")
check("a manga vestida fica junto do braço", gap_rest < 0.05,
      f"(média {gap_rest*100:.1f} cm)")

# ---------------------------------------------------- SEM pose de descanso
body2, g2, arm2 = build()
pose_arm_down(arm2, 40.0)
configure(body2, g2, use_rest=False)
bpy.ops.drapy.fit()
bpy.ops.drapy.transfer_weights()
gap_posed, far_posed = surface_gap(body2, g2)
share_posed = arm_weight_share(g2)
print(f"sem pose de descanso: manga a {gap_posed*100:.1f} cm da pele "
      f"(pior vértice {far_posed*100:.1f} cm), peso no braço {share_posed*100:.0f}%")
# O dano aparece no PIOR vértice, não na média: o ajuste conservador mexe em
# poucos pontos, mas os que ele puxa para a pele posada são depois girados de
# novo pelo modificador — é esse pico que o usuário vê como um amassado.
check("sem a correção algum vértice é deformado duas vezes",
      far_posed > far_rest * 2.0,
      f"(pior vértice {far_posed*100:.1f} cm vs {far_rest*100:.1f} cm)")

print("\n=== RESULTADO ===")
print("FALHARAM: " + ", ".join(FAILS) if FAILS else "TODOS OS TESTES PASSARAM")
print("=== FIM ===")
