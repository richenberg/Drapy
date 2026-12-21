"""Headless test of the Drapy addon.

Builds an ellipsoid body with a skeleton and weights, a loose "garment"
around it with a rigid plate in front, runs the pipeline and measures the
result.
"""

import sys
import pathlib
import numpy as np
import bpy
from mathutils import Vector

ADDON_PARENT = str(pathlib.Path(__file__).resolve().parent.parent)
sys.path.insert(0, ADDON_PARENT)

import drapy  # noqa: E402
from drapy.core import meshdata  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  OK   " if ok else "  FAIL ") + f" {name} {detail}")
    if not ok:
        FAILS.append(name)


def clear():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def make_body():
    """A torso shaped ellipsoid, with two weight groups and a skeleton."""
    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=1.0)
    body = bpy.context.active_object
    body.name = "Body"
    body.scale = (0.6, 0.4, 1.0)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)

    # Deterministic weights: a linear blend by height between two bones.
    vg_low = body.vertex_groups.new(name="Bone_Low")
    vg_high = body.vertex_groups.new(name="Bone_High")
    for v in body.data.vertices:
        t = (v.co.z + 1.0) * 0.5  # 0 at the bottom, 1 at the top
        t = min(max(t, 0.0), 1.0)
        vg_low.add([v.index], 1.0 - t, "REPLACE")
        vg_high.add([v.index], t, "REPLACE")

    # A skeleton with the same bone names.
    arm_data = bpy.data.armatures.new("Arm")
    arm = bpy.data.objects.new("Arm", arm_data)
    bpy.context.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    b1 = arm_data.edit_bones.new("Bone_Low")
    b1.head, b1.tail = (0, 0, -1), (0, 0, 0)
    b2 = arm_data.edit_bones.new("Bone_High")
    b2.head, b2.tail = (0, 0, 0), (0, 0, 1)
    bpy.ops.object.mode_set(mode="OBJECT")

    mod = body.modifiers.new(name="Armature", type="ARMATURE")
    mod.object = arm
    return body, arm


def make_garment():
    """A larger sphere around the body, with one band marked rigid."""
    bpy.ops.mesh.primitive_uv_sphere_add(segments=40, ring_count=20, radius=1.0)
    g = bpy.context.active_object
    g.name = "Garment"
    # Good and loose, and off centre, so the fit has real work to do.
    g.scale = (1.15, 1.0, 0.85)
    g.location = (0.07, 0.0, 0.05)
    bpy.ops.object.transform_apply(location=True, rotation=False, scale=True)

    # The rigid plate: a band at the front, halfway up.
    vg = g.vertex_groups.new(name="Drapy_Rigidity")
    rigid_idx = []
    for v in g.data.vertices:
        if v.co.y < -0.45 and -0.25 < v.co.z < 0.25:
            rigid_idx.append(v.index)
            vg.add([v.index], 1.0, "REPLACE")
    return g, rigid_idx


def world_positions(obj):
    m = meshdata.matrix_to_np(obj.matrix_world)
    return meshdata.transform_points(meshdata.read_vertices(obj.data), m)


def body_bvh(body):
    m = meshdata.matrix_to_np(body.matrix_world)
    pos = meshdata.transform_points(meshdata.read_vertices(body.data), m)
    tris = meshdata.read_triangles(body.data)
    return meshdata.build_bvh(pos, tris)


def signed_distances(points, bvh, search=5.0):
    """Signed distance to the surface (negative means inside)."""
    out = np.zeros(len(points))
    for i, p in enumerate(points):
        loc, nrm, _, _ = bvh.find_nearest(Vector(p), search)
        if loc is None:
            out[i] = np.nan
            continue
        out[i] = float(np.dot(np.array(p) - np.array(loc), np.array(nrm)))
    return out


def pairwise_spread(points):
    """Distances to the centroid, a shape signature for a rigid group."""
    c = points.mean(axis=0)
    return np.linalg.norm(points - c, axis=1)


def main():
    print("=== DRAPY TEST ===")
    clear()
    drapy.register()

    body, arm = make_body()
    garment, rigid_idx = make_garment()
    print(f"body: {len(body.data.vertices)} verts | "
          f"garment: {len(garment.data.vertices)} verts | "
          f"rigid: {len(rigid_idx)}")

    s = bpy.context.scene.drapy
    s.body = body
    s.garment = garment
    s.offset = 0.02
    # This test covers the "down onto the skin" path; keeping the clearance
    # has a test of its own in test_looseness.py.
    s.preserve_looseness = False
    s.max_distance = 1.0
    s.iterations = 8
    s.use_rigidity = True
    s.depenetrate = True
    s.depen_margin = 0.01
    s.use_evaluated_body = False

    bvh = body_bvh(body)
    before = world_positions(garment)
    d_before = signed_distances(before, bvh)
    rigid_before = pairwise_spread(before[rigid_idx])

    print(f"before: mean distance {np.nanmean(d_before):+.4f} m, "
          f"min {np.nanmin(d_before):+.4f}, max {np.nanmax(d_before):+.4f}")

    import time
    t0 = time.perf_counter()
    res = bpy.ops.drapy.fit()
    dt = time.perf_counter() - t0
    check("the fit operator ran", res == {"FINISHED"}, f"({res}, {dt:.1f}s)")

    after = world_positions(garment)

    # Before any average: values that are not finite, or absurd, mean the
    # solver diverged. Without this check, vertices that fly off become NaN
    # in find_nearest and vanish from the nanmean below.
    finite = bool(np.all(np.isfinite(after)))
    extent = float(np.abs(after).max()) if finite else float("inf")
    check("positions finite and on a sane scale (a stable solver)",
          finite and extent < 100.0,
          f"(largest |coord| {extent:.3g})")
    if not finite or extent >= 100.0:
        print("\n=== RESULT ===")
        print("FAILED:", ", ".join(FAILS))
        print("=== END ===")
        return

    d_after = signed_distances(after, bvh)
    print(f"after: mean distance {np.nanmean(d_after):+.4f} m, "
          f"min {np.nanmin(d_after):+.4f}, max {np.nanmax(d_after):+.4f}")

    # 1. the garment has to be MUCH closer to the body
    spread_before = float(np.nanmax(d_before) - np.nanmin(d_before))
    spread_after = float(np.nanmax(d_after) - np.nanmin(d_after))
    check("the fit brought the garment in to the body",
          spread_after < spread_before * 0.6,
          f"(spread {spread_before:.3f} -> {spread_after:.3f} m)")

    # 2. no penetration: nothing past the margin, with numerical slack
    tol = s.depen_margin * 0.5
    penetrating = int(np.sum(d_after < -tol))
    check("no vertex ended up inside the body",
          penetrating == 0,
          f"({penetrating} vertices below {-tol:+.4f} m)")

    # 3. the rigid plate kept its shape
    rigid_after = pairwise_spread(after[rigid_idx])
    rel = float(np.abs(rigid_after - rigid_before).max() / max(rigid_before.max(), 1e-9))
    check("the rigid plate kept its shape", rel < 0.08,
          f"(largest deformation {rel*100:.1f}%)")

    # 4. the mesh did not blow up: the edge lengths are kept
    edges = meshdata.read_edges(garment.data)
    len_before = np.linalg.norm(before[edges[:, 1]] - before[edges[:, 0]], axis=1)
    len_after = np.linalg.norm(after[edges[:, 1]] - after[edges[:, 0]], axis=1)
    ratio = len_after / np.maximum(len_before, 1e-9)
    check("no edge stretched out of all proportion",
          float(ratio.max()) < 3.0 and float(ratio.min()) > 0.2,
          f"(ratio {ratio.min():.2f}..{ratio.max():.2f}, "
          f"mean {ratio.mean():.2f})")

    # --- weight transfer ---
    s.weight_search = 0.5
    s.max_influences = 4
    t0 = time.perf_counter()
    res = bpy.ops.drapy.transfer_weights()
    dt = time.perf_counter() - t0
    check("the weight operator ran", res == {"FINISHED"}, f"({res}, {dt:.1f}s)")

    names = [vg.name for vg in garment.vertex_groups if vg.name.startswith("Bone_")]
    check("the bone groups were created on the garment",
          set(names) == {"Bone_Low", "Bone_High"}, f"({names})")

    totals = np.zeros(len(garment.data.vertices))
    idx = {vg.name: vg.index for vg in garment.vertex_groups}
    bone_idx = {idx[n] for n in names}
    for v in garment.data.vertices:
        totals[v.index] = sum(g.weight for g in v.groups if g.group in bone_idx)
    check("the weights are normalised (they sum to 1)",
          bool(np.all(np.abs(totals - 1.0) < 0.02)),
          f"(min {totals.min():.3f}, max {totals.max():.3f})")

    # Coherence: the top should weigh towards Bone_High, the bottom towards
    # Bone_Low.
    high_i = idx["Bone_High"]
    w_high = np.zeros(len(garment.data.vertices))
    for v in garment.data.vertices:
        for g in v.groups:
            if g.group == high_i:
                w_high[v.index] = g.weight
    z = after[:, 2]
    top = w_high[z > z.max() * 0.6].mean()
    bottom = w_high[z < z.min() * 0.6].mean()
    check("the weights follow the body's anatomy", top > 0.75 and bottom < 0.25,
          f"(top {top:.2f} against base {bottom:.2f})")

    mod = next((m for m in garment.modifiers if m.type == "ARMATURE"), None)
    check("the Armature modifier was created",
          mod is not None and mod.object is arm,
          f"({mod.object.name if mod and mod.object else None})")

    print("\n=== RESULT ===")
    if FAILS:
        print("FAILED:", ", ".join(FAILS))
    else:
        print("ALL TESTS PASSED")
    print("=== END ===")


main()
