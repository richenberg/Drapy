"""Regression: a LOOSE piece must not come out as a leotard.

This is the bug that destroyed the user's coat. The test builds a piece with
clearance that varies, close at the chest and very loose at the hem, like an
open coat, and checks that the fit keeps that drape.
"""

import sys
import numpy as np
import bpy
from mathutils import Vector

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
import drapy  # noqa: E402
from drapy.core import meshdata  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  OK   " if ok else "  FAIL ") + f" {name} {detail}")
    if not ok:
        FAILS.append(name)


def build():
    bpy.ops.wm.read_factory_settings(use_empty=True)

    # Body: an ellipsoid.
    bpy.ops.mesh.primitive_uv_sphere_add(segments=64, ring_count=32)
    body = bpy.context.active_object
    body.name = "Body"
    body.scale = (0.6, 0.4, 1.0)
    bpy.ops.object.transform_apply(scale=True)

    # Garment: close at the top, VERY loose at the bottom (a skirt, or a
    # coat's hem).
    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24)
    g = bpy.context.active_object
    g.name = "Garment"
    g.scale = (0.6, 0.4, 1.0)
    bpy.ops.object.transform_apply(scale=True)

    for v in g.data.vertices:
        t = min(max((0.4 - v.co.z) / 1.0, 0.0), 1.0)   # 0 at the top, 1 at the base
        flare = 1.0 + 0.9 * t                           # up to +90% clearance
        v.co.x *= flare
        v.co.y *= flare
        # Lift everything slightly, so it does not start inside the body.
        v.co.z *= 1.01
    g.data.update()
    return body, g


def standoff(obj, bvh):
    m = meshdata.matrix_to_np(obj.matrix_world)
    pts = meshdata.transform_points(meshdata.read_vertices(obj.data), m)
    out = np.full(len(pts), np.nan)
    for i, p in enumerate(pts):
        loc, nrm, _, _ = bvh.find_nearest(Vector(p), 5.0)
        if loc is not None:
            out[i] = float(np.dot(p - np.array(loc), np.array(nrm)))
    return out, pts


def body_bvh(body):
    m = meshdata.matrix_to_np(body.matrix_world)
    pos = meshdata.transform_points(meshdata.read_vertices(body.data), m)
    return meshdata.build_bvh(pos, meshdata.read_triangles(body.data))


print("=== REGRESSION: KEEPING THE CLEARANCE ===")
drapy.register()

# ------------------------------------------------------------- keeping it
body, g = build()
bvh = body_bvh(body)
d_before, p_before = standoff(g, bvh)
hem_before = float(np.nanmean(d_before[p_before[:, 2] < -0.3]))
print(f"before: mean clearance {np.nanmean(d_before):.4f} m | hem {hem_before:.4f} m")

s = bpy.context.scene.drapy
s.body, s.garment = body, g
s.offset = 0.005
s.preserve_looseness = True
s.tighten = 0.0
s.max_distance = 1.0
s.iterations = 6
s.use_evaluated_body = False

res = bpy.ops.drapy.fit()
check("the fit ran", res == {"FINISHED"}, f"({res})")

d_after, p_after = standoff(g, bvh)
hem_after = float(np.nanmean(d_after[p_after[:, 2] < -0.3]))
print(f"after: mean clearance {np.nanmean(d_after):.4f} m | hem {hem_after:.4f} m")

# A loose hem HAS to stay loose.
kept = hem_after / max(hem_before, 1e-9)
check("the loose hem kept its drape", kept > 0.75,
      f"(kept {kept*100:.0f}% of the clearance: {hem_before:.3f} -> "
      f"{hem_after:.3f} m)")

check("no vertex went into the body",
      int(np.sum(d_after < -0.001)) == 0,
      f"({int(np.sum(d_after < -0.001))} inside)")

# The piece's silhouette must not shrink.
width_before = float(np.abs(p_before[:, 0]).max())
width_after = float(np.abs(p_after[:, 0]).max())
check("the silhouette is kept", width_after > width_before * 0.85,
      f"(width {width_before:.3f} -> {width_after:.3f} m)")

# ------------------------------------------------------------- tightening
body2, g2 = build()
bvh2 = body_bvh(body2)
d2_before, _ = standoff(g2, bvh2)

s = bpy.context.scene.drapy
s.body, s.garment = body2, g2
s.offset = 0.005
s.preserve_looseness = False     # explicitly down onto the skin
s.max_distance = 1.0
s.iterations = 8
s.use_evaluated_body = False
bpy.ops.drapy.fit()

d2_after, _ = standoff(g2, bvh2)
print(f"onto the skin: clearance {np.nanmean(d2_before):.4f} -> "
      f"{np.nanmean(d2_after):.4f} m")
check("that mode really does tighten",
      float(np.nanmean(d2_after)) < float(np.nanmean(d2_before)) * 0.4,
      f"(mean {np.nanmean(d2_before):.3f} -> {np.nanmean(d2_after):.3f} m)")

print("\n=== RESULT ===")
print("FAILED: " + ", ".join(FAILS) if FAILS else "ALL TESTS PASSED")
print("=== END ===")
