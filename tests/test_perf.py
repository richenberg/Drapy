"""Measures performance on meshes of a realistic size."""

import sys
import time
import numpy as np
import bpy

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
import drapy  # noqa: E402

bpy.ops.wm.read_factory_settings(use_empty=True)
drapy.register()


def build(body_rings, garment_rings):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=body_rings * 2, ring_count=body_rings)
    body = bpy.context.active_object
    body.name = "Body"
    body.scale = (0.6, 0.4, 1.0)
    bpy.ops.object.transform_apply(scale=True)
    vg = body.vertex_groups.new(name="Bone_A")
    vg2 = body.vertex_groups.new(name="Bone_B")
    for v in body.data.vertices:
        t = min(max((v.co.z + 1.0) * 0.5, 0.0), 1.0)
        vg.add([v.index], 1.0 - t, "REPLACE")
        vg2.add([v.index], t, "REPLACE")

    bpy.ops.mesh.primitive_uv_sphere_add(segments=garment_rings * 2, ring_count=garment_rings)
    g = bpy.context.active_object
    g.name = "Garment"
    g.scale = (0.75, 0.55, 0.9)
    bpy.ops.object.transform_apply(scale=True)
    return body, g


for body_rings, garment_rings in ((60, 60), (110, 110)):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    body, g = build(body_rings, garment_rings)

    nb = len(body.data.vertices)
    ng = len(g.data.vertices)

    s = bpy.context.scene.drapy
    s.body, s.garment = body, g
    s.offset = 0.01
    s.max_distance = 0.5
    s.iterations = 6
    s.use_evaluated_body = False
    s.weight_search = 0.3

    t0 = time.perf_counter()
    bpy.ops.drapy.fit()
    t_fit = time.perf_counter() - t0

    t0 = time.perf_counter()
    bpy.ops.drapy.transfer_weights()
    t_w = time.perf_counter() - t0

    print(f"PERF body={nb:>6} garment={ng:>6} | fit(6 iter)={t_fit:6.2f}s "
          f"| weights={t_w:6.2f}s | per iteration={t_fit/6:5.2f}s")

print("PERF_END")
