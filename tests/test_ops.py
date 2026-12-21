import bpy
bpy.ops.preferences.addon_enable(module="drapy")
for name in ("fit","transfer_weights","make_group","set_mode","assign_selection","clear_rigidity"):
    print(f"OP {name}:", "ok" if hasattr(bpy.ops.drapy, name) else "FAIL")
s = bpy.context.scene.drapy
for p in ("preserve_looseness","tighten","offset"):
    print(f"PROP {p}:", getattr(s, p, "FAIL"))
# the mode cycle on a real object
bpy.ops.mesh.primitive_cube_add()
g = bpy.context.active_object
s.garment = g
bpy.ops.drapy.set_mode(mode="EDIT");         print("MODE edit:", g.mode)
bpy.ops.mesh.select_all(action="SELECT")
bpy.ops.drapy.assign_selection(clear=False)
print("GROUP created:", "Drapy_Rigidity" in g.vertex_groups)
print("WEIGHT v0:", g.vertex_groups["Drapy_Rigidity"].weight(0) if g.mode!="EDIT" else "(in edit mode)")
bpy.ops.drapy.set_mode(mode="OBJECT");       print("MODE object:", g.mode)
print("WEIGHT v0 after leaving:", g.vertex_groups["Drapy_Rigidity"].weight(0))
bpy.ops.drapy.set_mode(mode="WEIGHT_PAINT"); print("MODE paint:", g.mode)
bpy.ops.drapy.set_mode(mode="OBJECT");       print("MODE left painting:", g.mode)
bpy.ops.drapy.clear_rigidity()
# Clearing keeps the group on purpose: removing it left the brush with no
# target, and the paint undo stack handed back what had been deleted.
vg = g.vertex_groups.get("Drapy_Rigidity")
painted = sum(1 for v in g.data.vertices
              if any(x.group == vg.index and x.weight > 0.01 for x in v.groups))
print("CLEARED:", vg is not None and painted == 0)
print("GROUP KEPT:", vg is not None)
# Compare by name, not with `is`: Blender returns a fresh Python wrapper on
# every RNA access, and the identity never matches even for the same group.
act = g.vertex_groups.active
print("GROUP STILL ACTIVE:", act is not None and act.name == "Drapy_Rigidity")
print("OPS_END")
