"""Regressão: a detecção automática pegava a PERNA em vez do braço.

Numa A-pose o quadril fica acima do meio da caixa delimitadora, as pernas
abrem o bastante para parecerem laterais, e a coxa é mais comprida que o
braço — ganhava o desempate por comprimento. O usuário clicou em "posar
braços" e a perna girou.

Três rigs: nomes normais, nomes genéricos (só a geometria decide) e um de
pernas muito abertas com o quadril alto (aí só o nome salva).
"""

import sys

import bpy
import numpy as np
from mathutils import Vector

# Sem isto, um crash duro do Blender (EXCEPTION_ACCESS_VIOLATION) leva junto
# tudo o que estava no buffer e não sobra pista nenhuma de onde foi.
sys.stdout.reconfigure(line_buffering=True)

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
import drapy  # noqa: E402
from drapy import ops as O  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  OK   " if ok else "  FALHA") + f" {name} {detail}")
    if not ok:
        FAILS.append(name)


HEIGHT = 1.70


def humanoid(names, arm_deg=40.0, leg_deg=10.0, hip_z=0.90, turned=False):
    """Esqueleto humanoide + um corpo cuja caixa delimitadora é humana.

    `detect_arm_bones` só lê `bound_box` e `matrix_world` do corpo, então um
    cubo com as proporções certas basta e mantém o teste rápido e legível.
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

    # Corpo: caixa com as proporções de uma personagem em A-pose.
    bpy.ops.mesh.primitive_cube_add()
    body = bpy.context.active_object
    body.name = "Body"
    for v in body.data.vertices:
        v.co.x *= 0.31          # envergadura em A-pose
        v.co.y *= 0.12          # profundidade
        v.co.z = v.co.z * (HEIGHT / 2) + HEIGHT / 2
    body.data.update()

    if turned:                  # personagem virada: o lado vira o eixo Y
        for o in (body, rig):
            o.rotation_euler = (0, 0, np.pi / 2)
        bpy.context.view_layer.update()

    # Os ossos precisam deformar o corpo de verdade para serem candidatos:
    # num rig de controle os de IK passavam no teste geométrico e eram
    # escolhidos, mesmo não movendo nada.
    for b in arm_data.bones:
        body.vertex_groups.new(name=b.name)

    mod = body.modifiers.new(name="Armature", type="ARMATURE")
    mod.object = rig
    return body, rig


print("=== REGRESSÃO: DETECÇÃO DOS OSSOS DO BRAÇO ===")
drapy.register()

NORMAL = {"spine": "Spine", "arm": "UpperArm_", "leg": "Thigh_"}
GENERIC = {"spine": "Bone", "arm": "Bone_a", "leg": "Bone_b"}

# ------------------------------------------- 1. rig normal, o caso do bug
body, rig = humanoid(NORMAL)
found, ax = O.detect_arm_bones(rig, body)
got = sorted(b.name for b in found)
print(f"nomes normais: achou {got}, eixo lateral = {'XY'[ax]}")
check("pegou os dois braços, nenhuma perna",
      got == ["UpperArm_l", "UpperArm_r"], f"({got})")

# ---------------------------------- 2. nomes genéricos: só a geometria vale
body, rig = humanoid(GENERIC)
found, _ = O.detect_arm_bones(rig, body)
got = sorted(b.name for b in found)
print(f"nomes genéricos: achou {got}")
check("sem pista de nome, a geometria ainda acerta",
      got == ["Bone_al", "Bone_ar"], f"({got})")

# ------------- 3. pernas muito abertas e quadril alto: aí o nome é que salva
body, rig = humanoid(NORMAL, leg_deg=45.0, hip_z=1.10)
found, _ = O.detect_arm_bones(rig, body)
got = sorted(b.name for b in found)
print(f"pernas abertas, quadril alto: achou {got}")
check("coxa longa e lateral não rouba o lugar do braço",
      got == ["UpperArm_l", "UpperArm_r"], f"({got})")

# --------------------------------------- 4. personagem virada 90° no mundo
body, rig = humanoid(NORMAL, turned=True)
found, ax = O.detect_arm_bones(rig, body)
got = sorted(b.name for b in found)
print(f"virada 90°: achou {got}, eixo lateral = {'XY'[ax]}")
check("acerta o eixo lateral com a personagem virada",
      got == ["UpperArm_l", "UpperArm_r"] and ax == 1, f"({got}, eixo {ax})")

# ---------------------------------------- 5. o operador mexe no que achou
body, rig = humanoid(NORMAL)
s = bpy.context.scene.drapy
s.body = body
s.pose_angle = 0.0
res = bpy.ops.drapy.pose_arms()
check("posar braços executou", res == {"FINISHED"}, f"({res})")

moved = [pb.name for pb in rig.pose.bones
         if pb.matrix_basis != pb.matrix_basis.Identity(4)]
print(f"ossos efetivamente mexidos: {sorted(moved)}")
check("só os braços se mexeram", sorted(moved) == ["UpperArm_l", "UpperArm_r"],
      f"({sorted(moved)})")

# E o alvo foi mesmo a horizontal.
tips = []
for name in ("UpperArm_l", "UpperArm_r"):
    pb = rig.pose.bones[name]
    tips.append((rig.matrix_world @ pb.tail).z)
print(f"pontas dos braços em z={tips[0]:.3f} e {tips[1]:.3f} (ombro = 1.400)")
check("os braços ficaram na horizontal",
      all(abs(z - 1.40) < 0.01 for z in tips), f"({tips})")

# ------------------- 6. rig de controle: tem que RECUSAR, não chutar um osso
body, rig = humanoid(NORMAL)
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode="EDIT")
eb = rig.data.edit_bones
# Ler tudo ANTES de criar: `edit_bones.new` realoca a coleção e invalida as
# referências a EditBone já obtidas — usar uma delas depois derruba o Blender
# com EXCEPTION_ACCESS_VIOLATION, não com uma exceção de Python.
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
    for n in range(14):      # enche de mecânicos, como um rig de verdade
        h = eb.new(f"mch_{side}{n}")
        h.head, h.tail = (0, 0, 0.1 * n), (0, 0, 0.1 * n + 0.05)
bpy.ops.object.mode_set(mode="OBJECT")
for b in rig.data.bones:
    if b.name not in {g.name for g in body.vertex_groups}:
        b.use_deform = False
# E o braço "de verdade" passa a ser dirigido por constraint, como no ARP.
for side in ("l", "r"):
    pb = rig.pose.bones[NORMAL["arm"] + side]
    c = pb.constraints.new("COPY_ROTATION")
    c.target = rig
    c.subtarget = NORMAL["arm"] + side + "_fk"

print(f"\nrig de controle: {len(rig.data.bones)} ossos, "
      f"{sum(1 for b in rig.data.bones if b.use_deform)} deformam")
check("reconhecido como rig de controle", O.is_control_rig(rig))
found, _ = O.detect_arm_bones(rig, body)
print(f"detecção no rig de controle: {[b.name for b in found]}")
check("recusa em vez de chutar um osso de IK", found == [],
      f"({[b.name for b in found]})")

# `read_factory_settings` troca a cena inteira: um `drapy` guardado
# da cena anterior vira ponteiro morto e derruba o Blender. Pegar de novo.
s = bpy.context.scene.drapy
s.body = body
try:
    res = bpy.ops.drapy.pose_arms()
except RuntimeError:
    res = {"CANCELLED"}
check("o operador recusa com erro claro", res == {"CANCELLED"}, f"({res})")

print("\n=== RESULTADO ===")
print("FALHARAM: " + ", ".join(FAILS) if FAILS else "TODOS OS TESTES PASSARAM")
print("=== FIM ===")
