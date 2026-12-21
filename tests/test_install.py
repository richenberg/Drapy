"""Verifica o addon como o usuário vai usá-lo: habilitado pelas preferências."""

import bpy

print("INSTALL_START")
try:
    bpy.ops.preferences.addon_enable(module="drapy")
    print("INSTALL enable: ok")
except Exception as e:
    print("INSTALL enable: FALHOU", e)
    raise SystemExit(1)

# Propriedades disponíveis na cena?
s = getattr(bpy.context.scene, "drapy", None)
print("INSTALL props:", "ok" if s is not None else "FALHOU")

FALHAS = []

# Operadores registrados?
for name in ("fit", "transfer_weights", "make_group", "set_mode",
             "assign_selection", "clear_rigidity", "pose_arms",
             "clear_temp_pose", "bake_rest_shape", "dress", "brush"):
    ok = hasattr(bpy.ops.drapy, name)
    if not ok:
        FALHAS.append(f"operador {name}")
    print(f"INSTALL op {name}:", "ok" if ok else "FALHOU")

# Propriedades novas chegaram junto?
for name in ("use_rest_pose", "pose_angle", "temp_pose", "preserve_looseness",
             "guided_rays", "brush_radius", "brush_rings", "brush_settle",
             "probe_faces", "probe_levels", "shape_match", "shape_strength",
             "relax_method", "arap_strength",
             "self_collide", "self_thickness"):
    ok = s is not None and hasattr(s, name)
    if not ok:
        FALHAS.append(f"propriedade {name}")
    print(f"INSTALL prop {name}:", "ok" if ok else "FALHOU")

# Painéis registrados?
panels = sorted(
    c.__name__
    for c in bpy.types.Panel.__subclasses__()
    if c.__name__.startswith("DR_PT_")
)
esperados = ["DR_PT_brush", "DR_PT_depen", "DR_PT_fit", "DR_PT_main",
             "DR_PT_pose", "DR_PT_relax", "DR_PT_rigidity", "DR_PT_shape",
             "DR_PT_selfcol", "DR_PT_weights"]
faltando = [p for p in esperados if p not in panels]
if faltando:
    FALHAS.append("paineis " + ",".join(faltando))
print("INSTALL paineis:", panels, "FALTANDO" if faltando else "ok")

# bl_info foi lido corretamente?
import addon_utils
mod = next((m for m in addon_utils.modules() if m.__name__ == "drapy"), None)
info = addon_utils.module_bl_info(mod) if mod else None
print("INSTALL bl_info nome:", info.get("name") if info else "FALHOU")
print("INSTALL bl_info categoria:", info.get("category") if info else "-")

# Desabilitar e reabilitar não pode quebrar (unregister limpo).
bpy.ops.preferences.addon_disable(module="drapy")
bpy.ops.preferences.addon_enable(module="drapy")
print("INSTALL ciclo desabilita/habilita: ok")

if FALHAS:
    print("INSTALL FALHARAM: " + ", ".join(FALHAS))
print("INSTALL_FIM")
