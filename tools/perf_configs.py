"""Times several `FitSettings` configurations against each other, honestly.

    blender --background --factory-startup --python tools/perf_configs.py

Trap 15 says to compare performance **in the same process, best of 3**: this
machine measured the same code at 3.6 s one day and 5.3 s the next, and across
separate runs a 10% change once looked like 3x. `tools/with_defaults.py` runs
one configuration per Blender launch, which is exactly the comparison trap 15
forbids. This builds the mesh once, times every configuration in one process,
three runs each, and reports the best of the three.

The mesh is the one `tests/test_perf.py` uses, a 60 ring body and garment and
then a 110 ring pair, so the figures are comparable with what that test prints.
It calls `pipeline.fit` rather than the operator, because the question is what
the solver costs and not what the interface adds.
"""

from __future__ import annotations

import pathlib
import sys
import time

import bpy
import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from drapy.core import meshdata, pipeline  # noqa: E402

CONFIGS = (
    ("defaults", {}),
    ("bend 0, 12 iterations", dict(bend_stiffness=0.0, relax_iterations=12)),
    ("stretch x3", dict(stretch_passes=3)),
    ("stretch x6", dict(stretch_passes=6)),
    ("stretch x6, 12 iterations",
     dict(stretch_passes=6, relax_iterations=12)),
)

RUNS = 3


def build(rings):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.mesh.primitive_uv_sphere_add(segments=rings * 2, ring_count=rings)
    body = bpy.context.active_object
    body.scale = (0.6, 0.4, 1.0)
    bpy.ops.object.transform_apply(scale=True)

    bpy.ops.mesh.primitive_uv_sphere_add(segments=rings * 2, ring_count=rings)
    g = bpy.context.active_object
    g.scale = (0.75, 0.55, 0.9)
    bpy.ops.object.transform_apply(scale=True)

    bverts = meshdata.read_vertices(body.data)
    btris = meshdata.read_triangles(body.data)
    bvh = meshdata.build_bvh(bverts, btris)
    return (meshdata.read_vertices(g.data), meshdata.read_triangles(g.data),
            meshdata.read_edges(g.data), bvh)


for rings in (60, 110):
    pos, tris, edges, bvh = build(rings)
    print(f"\n{len(pos)} garment vertices, {len(tris)} triangles, "
          f"best of {RUNS}")
    print("  %-28s %9s %8s" % ("", "best", "against"))

    base = None
    for name, kw in CONFIGS:
        cfg = pipeline.FitSettings(tighten=1.0, **kw)
        best = float("inf")
        for _ in range(RUNS):
            start = time.perf_counter()
            out, _ = pipeline.fit(pos.copy(), tris, edges, bvh, cfg)
            best = min(best, time.perf_counter() - start)
        if base is None:
            base = best
        print("  %-28s %8.2fs %7.2fx" % (name, best, best / base))
        if not np.isfinite(out).all():
            print("    WARNING: non finite output")

print("\nPERF_CONFIGS_END")
