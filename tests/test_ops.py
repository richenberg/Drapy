import bpy
bpy.ops.preferences.addon_enable(module="drapy")
for name in ("fit","transfer_weights","make_group","set_mode","assign_selection","clear_rigidity"):
    print(f"OP {name}:", "ok" if hasattr(bpy.ops.drapy, name) else "FALHOU")
s = bpy.context.scene.drapy
for p in ("preserve_looseness","tighten","offset"):
    print(f"PROP {p}:", getattr(s, p, "FALHOU"))
# ciclo de modos num objeto real
bpy.ops.mesh.primitive_cube_add()
g = bpy.context.active_object
s.garment = g
bpy.ops.drapy.set_mode(mode="EDIT");         print("MODE edit:", g.mode)
bpy.ops.mesh.select_all(action="SELECT")
bpy.ops.drapy.assign_selection(clear=False)
print("GRUPO criado:", "Drapy_Rigidity" in g.vertex_groups)
print("PESO v0:", g.vertex_groups["Drapy_Rigidity"].weight(0) if g.mode!="EDIT" else "(em edicao)")
bpy.ops.drapy.set_mode(mode="OBJECT");       print("MODE object:", g.mode)
print("PESO v0 apos sair:", g.vertex_groups["Drapy_Rigidity"].weight(0))
bpy.ops.drapy.set_mode(mode="WEIGHT_PAINT"); print("MODE paint:", g.mode)
bpy.ops.drapy.set_mode(mode="OBJECT");       print("MODE saiu da pintura:", g.mode)
bpy.ops.drapy.clear_rigidity()
# Zerar mantém o grupo de propósito: removê-lo deixava o pincel sem alvo, e a
# pilha de desfazer da pintura devolvia o que tinha sido apagado.
vg = g.vertex_groups.get("Drapy_Rigidity")
pintados = sum(1 for v in g.data.vertices
               if any(x.group == vg.index and x.weight > 0.01 for x in v.groups))
print("LIMPOU:", vg is not None and pintados == 0)
print("GRUPO PRESERVADO:", vg is not None)
# Comparar por nome, não com `is`: o Blender devolve um wrapper Python novo a
# cada acesso ao RNA, e a identidade nunca bate mesmo sendo o mesmo grupo.
act = g.vertex_groups.active
print("GRUPO SEGUE ATIVO:", act is not None and act.name == "Drapy_Rigidity")
print("OPS_FIM")
