"""Checks the addon the way the user will have it: enabled from preferences."""

import bpy

print("INSTALL_START")
try:
    bpy.ops.preferences.addon_enable(module="drapy")
    print("INSTALL enable: ok")
except Exception as e:
    print("INSTALL enable: FAIL", e)
    raise SystemExit(1)

# Are the properties on the scene?
s = getattr(bpy.context.scene, "drapy", None)
print("INSTALL props:", "ok" if s is not None else "FAIL")

FAILS = []

# Are the operators registered?
for name in ("fit", "transfer_weights", "make_group", "set_mode",
             "assign_selection", "clear_rigidity", "pose_arms",
             "clear_temp_pose", "bake_rest_shape", "dress", "brush"):
    ok = hasattr(bpy.ops.drapy, name)
    if not ok:
        FAILS.append(f"operator {name}")
    print(f"INSTALL op {name}:", "ok" if ok else "FAIL")

# Did the new properties come along?
for name in ("use_rest_pose", "pose_angle", "temp_pose", "preserve_looseness",
             "guided_rays", "brush_radius", "brush_rings", "brush_settle",
             "probe_faces", "probe_levels", "shape_match", "shape_strength",
             "relax_method", "arap_strength",
             "self_collide", "self_thickness", "self_edges"):
    ok = s is not None and hasattr(s, name)
    if not ok:
        FAILS.append(f"property {name}")
    print(f"INSTALL prop {name}:", "ok" if ok else "FAIL")

# Are the panels registered?
panels = sorted(
    c.__name__
    for c in bpy.types.Panel.__subclasses__()
    if c.__name__.startswith("DR_PT_")
)
expected = ["DR_PT_brush", "DR_PT_depen", "DR_PT_fit", "DR_PT_main",
            "DR_PT_pose", "DR_PT_relax", "DR_PT_rigidity", "DR_PT_shape",
            "DR_PT_selfcol", "DR_PT_weights"]
missing = [p for p in expected if p not in panels]
if missing:
    FAILS.append("panels " + ",".join(missing))
print("INSTALL panels:", panels, "MISSING" if missing else "ok")

# Was bl_info read correctly?
import addon_utils
mod = next((m for m in addon_utils.modules() if m.__name__ == "drapy"), None)
info = addon_utils.module_bl_info(mod) if mod else None
print("INSTALL bl_info name:", info.get("name") if info else "FAIL")
print("INSTALL bl_info category:", info.get("category") if info else "-")

# Disabling and enabling again must not break anything (a clean unregister).
bpy.ops.preferences.addon_disable(module="drapy")
bpy.ops.preferences.addon_enable(module="drapy")
print("INSTALL disable/enable cycle: ok")

if FAILS:
    print("INSTALL FAILED: " + ", ".join(FAILS))
print("INSTALL_END")
