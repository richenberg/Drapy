"""The hard regression: an open front coat with separate sleeves.

Reproduces the real case that broke twice. The crux is that on an open front
piece the **nearest point** on the body and the **ray inwards** land in
completely different places: the ray goes through the opening and hits the
far side of the torso. Measuring the clearance with one query and applying
the correction with the other teleported the vertex.

Here the body also **starts inside** the piece, as in the real coat, where
the bust came through the fabric.
"""

import sys
import numpy as np
import bpy
import bmesh
from mathutils import Vector

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
import drapy  # noqa: E402
from drapy.core import meshdata, probes  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  OK   " if ok else "  FAIL ") + f" {name} {detail}")
    if not ok:
        FAILS.append(name)


def build():
    """A body with a bust that sticks out, an open front coat, loose sleeves."""
    bpy.ops.wm.read_factory_settings(use_empty=True)

    # ---- body: a torso with two "breasts" that will come through ----
    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24)
    body = bpy.context.active_object
    body.name = "Body"
    body.scale = (0.30, 0.18, 0.75)
    bpy.ops.object.transform_apply(scale=True)

    bm = bmesh.new()
    bm.from_mesh(body.data)
    for (sx, sz) in ((-0.13, 0.28), (0.13, 0.28)):
        bmesh.ops.create_uvsphere(
            bm, u_segments=16, v_segments=10, radius=0.11,
            matrix=__import__("mathutils").Matrix.Translation((sx, -0.16, sz)),
        )
    bm.to_mesh(body.data)
    bm.free()
    body.data.update()

    # ---- coat: a cylinder open at the front, wider than the torso ----
    bm = bmesh.new()
    verts = {}
    rings_z = np.linspace(-0.55, 0.60, 14)
    # Angles covering almost the whole circle, leaving a GAP at the front (-Y).
    angles = np.linspace(np.deg2rad(255), np.deg2rad(645), 26)
    for i, z in enumerate(rings_z):
        flare = 1.0 + 0.55 * max(0.0, (-z + 0.1) / 0.65)  # a looser hem
        for j, a in enumerate(angles):
            x = np.cos(a) * 0.34 * flare
            y = np.sin(a) * 0.22 * flare
            verts[(i, j)] = bm.verts.new((x, y, z))
    bm.verts.ensure_lookup_table()
    for i in range(len(rings_z) - 1):
        for j in range(len(angles) - 1):
            bm.faces.new((verts[(i, j)], verts[(i, j + 1)],
                          verts[(i + 1, j + 1)], verts[(i + 1, j)]))

    # ---- sleeves: two separate tubes, well clear of the torso ----
    for side in (-1, 1):
        ring_prev = None
        for k in range(8):
            t = k / 7.0
            ring = []
            for j in range(12):
                a = 2 * np.pi * j / 12
                ring.append(bm.verts.new((
                    side * (0.34 + t * 0.42),
                    np.sin(a) * 0.085,
                    0.42 + np.cos(a) * 0.085 - t * 0.06,
                )))
            if ring_prev is not None:
                for j in range(12):
                    k2 = (j + 1) % 12
                    bm.faces.new((ring_prev[j], ring_prev[k2], ring[k2], ring[j]))
            ring_prev = ring

    me = bpy.data.meshes.new("Garment")
    bm.to_mesh(me)
    bm.free()
    g = bpy.data.objects.new("Garment", me)
    bpy.context.collection.objects.link(g)
    return body, g


def body_bvh(body):
    m = meshdata.matrix_to_np(body.matrix_world)
    pos = meshdata.transform_points(meshdata.read_vertices(body.data), m)
    return meshdata.build_bvh(pos, meshdata.read_triangles(body.data))


def world(obj):
    m = meshdata.matrix_to_np(obj.matrix_world)
    return meshdata.transform_points(meshdata.read_vertices(obj.data), m)


def standoff(points, bvh):
    out = np.full(len(points), np.nan)
    for i, p in enumerate(points):
        loc, nrm, _, _ = bvh.find_nearest(Vector(p), 5.0)
        if loc is not None:
            out[i] = float(np.dot(p - np.array(loc), np.array(nrm)))
    return out


print("=== REGRESSION: OPEN COAT WITH SLEEVES ===")
drapy.register()
body, g = build()
bvh = body_bvh(body)

p0 = world(g)
d0 = standoff(p0, bvh)
sleeve = np.abs(p0[:, 0]) > 0.36          # the sleeves' vertices
inside0 = int(np.sum(d0 < 0))
print(f"garment {len(p0)} verts | sleeves {int(sleeve.sum())} | "
      f"inside the body to start with: {inside0}")
check("a realistic scenario: the body came through the fabric", inside0 > 0,
      f"({inside0} vertices)")

s = bpy.context.scene.drapy
s.body, s.garment = body, g
s.preserve_looseness = True
s.tighten = 0.0
s.offset = 0.005
s.max_distance = 0.25
s.iterations = 6
s.use_evaluated_body = False

res = bpy.ops.drapy.fit()
check("the fit ran", res == {"FINISHED"}, f"({res})")

p1 = world(g)
d1 = standoff(p1, bvh)
moved = np.linalg.norm(p1 - p0, axis=1)

check("the positions are finite", bool(np.all(np.isfinite(p1))))

# 1. the penetration is resolved
inside1 = int(np.sum(d1 < -0.001))
check("the penetration is resolved", inside1 == 0,
      f"({inside0} -> {inside1} vertices inside)")

# 2. the SLEEVES must not have collapsed, which was the bug's symptom
sleeve_move = float(moved[sleeve].max())
check("the sleeves stayed where they were", sleeve_move < 0.03,
      f"(largest move {sleeve_move*1000:.1f} mm)")

# 3. the open front must not close
front = p0[:, 1] < -0.15
width0 = float(p0[front, 0].max() - p0[front, 0].min()) if front.any() else 0.0
width1 = float(p1[front, 0].max() - p1[front, 0].min()) if front.any() else 0.0
check("the open front did not close", width1 > width0 * 0.9,
      f"(width {width0:.3f} -> {width1:.3f} m)")

# 4. the correction has to be LOCAL.
# The neighbours of a vertex that was pushed should follow it, since that
# smooth transition is what keeps a step out of the fabric; what must not
# happen is the disturbance travelling across the piece.
#
# "Where the penetration is" cannot be defined by the vertices that ended up
# inside the body alone. It was, back when the solver could only look at
# vertices; with the probes it also corrects a body coming through the
# MIDDLE of a face, and that is penetration just the same, with no vertex
# touched. On this fixture 38 faces are crossed to start with, all of them
# within 6.8 cm of some vertex that is inside, and without the probes 20 of
# them stay crossed after 6 iterations, for good.
gtris = meshdata.read_triangles(g.data)
seed = [p0[d0 < 0]]
cross = probes.crossing_faces(p0, gtris, bvh)
if len(cross):
    seed.append(p0[gtris[cross]].reshape(-1, 3))
pen_pts = np.vstack(seed)
if len(pen_pts):
    dist_to_pen = np.min(
        np.linalg.norm(p0[:, None, :] - pen_pts[None, :, :], axis=2), axis=1
    )
    far = dist_to_pen > 0.15
    far_move = float(moved[far].max()) if far.any() else 0.0
    near = dist_to_pen <= 0.15
    near_move = float(moved[near].max()) if near.any() else 0.0

    # The limit is a RATIO, not a number of millimetres, because how far the
    # piece travels near the penetration depends on how deep the body went
    # in, and with the probes it really does go in: the bust comes out 76 mm
    # against 46 mm before. What the test means to say is that the
    # disturbance decays, not that it is under 5 mm. Far away has to be a
    # small fraction of near.
    check("the correction stayed local (the disturbance does not travel)",
          far_move < near_move * 0.25,
          f"({int(far.sum())} vertices over 15 cm away moved at most "
          f"{far_move*1000:.1f} mm, against {near_move*1000:.1f} mm near it)")

    print(f"       profile: near the penetration at most "
          f"{near_move*1000:.1f} mm, median "
          f"{np.median(moved[near])*1000:.1f} mm")

# 4b. and the body must not still be coming through the cloth at the end
left = len(probes.crossing_faces(p1, gtris, bvh))
check("no face is left with the body coming through it", left == 0,
      f"({len(cross)} faces crossed at the start, {left} at the end)")

# 5. the loose hem stays loose
hem = p0[:, 2] < -0.35
hem0 = float(np.nanmean(d0[hem]))
hem1 = float(np.nanmean(d1[hem]))
check("the hem kept its drape", hem1 > hem0 * 0.8,
      f"({hem0:.3f} -> {hem1:.3f} m)")

print("\n=== RESULT ===")
print("FAILED: " + ", ".join(FAILS) if FAILS else "ALL TESTS PASSED")
print("=== END ===")
