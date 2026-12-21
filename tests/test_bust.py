"""Regression: the paired bust region.

The real bug: the garment clips at the chest. The cause is not that the
solver cannot push the cloth, because it can, but the **matching**. The
nearest body point to a vertex sitting over the breast is usually the rib
just below it: the vertex settles there, comfortable by that measure, and
the breast ends up outside the cloth. For the same reason the garment
inherits the torso's weights instead of the breast bones', and then the
breast moves and the cloth does not follow.

The test builds a torso with two pronounced breasts, with bones of their
own, and a plain piece over it, the piece drawn for a smaller chest. Then it
compares the fit and the transfer **without** and **with** the explicit
pairing.
"""

import sys

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
import drapy  # noqa: E402,F401
from drapy.core import meshdata, pipeline, weights as wmod  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  OK   " if ok else "  FAIL ") + f" {name} {detail}")
    if not ok:
        FAILS.append(name)


# ------------------------------------------------------------------ fixture


#: Centres of the two breasts, on the torso's surface.
BREAST_C = {"l": Vector((0.13, -0.270, 0.18)), "r": Vector((-0.13, -0.270, 0.18))}
BULGE = 0.13   # how far the breast juts out
SIGMA = 0.105  # width of the bulge
R_TORSO = 0.30


def build():
    """A cylindrical torso with two breasts and a plain tube outside it.

    The breasts are a **bulge** in the torso's own wall, not spheres joined
    onto it. An early version of this fixture joined spheres to the cylinder
    with `join`, and the result was self intersecting: at the neckline and
    the sides there were interior faces left over, where "inside or outside"
    has no answer, and the test reported 7 vertices penetrating that were
    only the fixture confusing the query. A bulge is manifold, and it
    measures the algorithm.
    """
    bpy.ops.wm.read_factory_settings(use_empty=True)

    bpy.ops.mesh.primitive_cylinder_add(vertices=64, radius=R_TORSO, depth=1.0)
    body = bpy.context.active_object
    body.name = "Body"

    # Rings in between: a Blender cylinder has only the ones at the ends,
    # and without them there is nowhere for the bulge to happen.
    mod = body.modifiers.new(name="Simple", type="SUBSURF")
    mod.subdivision_type = "SIMPLE"
    mod.levels = 4
    bpy.ops.object.modifier_apply(modifier=mod.name)

    g_breast = {s: body.vertex_groups.new(name=f"breast.{s}") for s in BREAST_C}
    g_spine = body.vertex_groups.new(name="spine_02.x")

    for v in body.data.vertices:
        radial = Vector((v.co.x, v.co.y, 0.0))
        if radial.length < 1e-6:
            g_spine.add([v.index], 1.0, "REPLACE")
            continue
        radial.normalize()

        best = None
        for side, c in BREAST_C.items():
            d = (v.co - c).length
            amount = BULGE * np.exp(-(d * d) / (2.0 * SIGMA * SIGMA))
            if best is None or amount > best[1]:
                best = (side, amount)

        side, amount = best
        v.co += radial * amount
        # The breast bone has the say wherever the breast actually juts out.
        if amount > 0.02:
            g_breast[side].add([v.index], 1.0, "REPLACE")
        else:
            g_spine.add([v.index], 1.0, "REPLACE")

    body.data.update()

    # Garment: a plain tube, with no room at all for the breast. This is
    # the "top cut for a smaller chest", the case where the cloth really
    # does have to climb over the breast.
    bpy.ops.mesh.primitive_cylinder_add(vertices=64, radius=0.325, depth=0.9)
    garment = bpy.context.active_object
    garment.name = "Garment"
    mod = garment.modifiers.new(name="Simple", type="SUBSURF")
    mod.subdivision_type = "SIMPLE"
    mod.levels = 4
    bpy.ops.object.modifier_apply(modifier=mod.name)

    return body, garment


def arrays(obj):
    m = meshdata.matrix_to_np(obj.matrix_world)
    pos = meshdata.transform_points(meshdata.read_vertices(obj.data), m)
    tris = meshdata.read_triangles(obj.data)
    edges = meshdata.read_edges(obj.data)
    return pos, tris, edges


def bust_mask_body(body, mesh):
    """Mask of the bust on the body, from the breast groups."""
    want = {body.vertex_groups[n].index for n in ("breast.l", "breast.r")}
    out = np.zeros(len(mesh.vertices), dtype=bool)
    for vi, v in enumerate(mesh.vertices):
        out[vi] = sum(g.weight for g in v.groups if g.group in want) > 0.05
    return out


def uncovered(gpos, gtris, bpos, bnormals, body_mask):
    """How many BREAST vertices of the body ended up outside the cloth.

    This is the honest measure, and it looks from the body's side. The
    clearance from a garment vertex to the nearest body point **cannot see
    the bug**: a vertex tucked into the crease under the breast measures
    +10 mm and looks comfortable while the whole breast is outside the
    cloth.

    For each breast vertex, cast a ray along its normal and look for the
    garment. No hit means the breast came through the cloth.
    """
    gbvh = meshdata.build_bvh(gpos, gtris)
    miss = 0
    total = 0
    for vi in np.nonzero(body_mask)[0]:
        d = Vector(bnormals[vi])
        if d.length_squared < 1e-12:
            continue
        total += 1
        if gbvh.ray_cast(Vector(bpos[vi]), d, 0.5)[0] is None:
            miss += 1
    return miss, total


def penetration(pos, bvh):
    """(how many went inside, worst penetration in mm)."""
    worst = 0.0
    cnt = 0
    for p in pos:
        loc, nrm, _, _ = bvh.find_nearest(Vector(p), 1.0)
        if loc is None:
            continue
        s = float(np.dot(p - np.array(loc), np.array(nrm)))
        if s < 0.0:
            cnt += 1
            worst = max(worst, -s)
    return cnt, worst * 1000.0


def main():
    body, garment = build()

    bpos, btris, _ = arrays(body)
    bvh = meshdata.build_bvh(bpos, btris)
    bnormals = meshdata.vertex_normals(bpos, btris)

    gpos, gtris, gedges = arrays(garment)

    body_mask = bust_mask_body(body, body.data)
    check("body: the breasts are marked", body_mask.sum() > 50,
          f"({int(body_mask.sum())} vertices)")

    region_bvh, region_tris = meshdata.build_region_bvh(bpos, btris, body_mask)
    check("the bust's sub BVH was built", region_bvh is not None,
          f"({len(region_tris)} triangles)" if region_tris is not None else "")

    # The garment's region: the vertices at the front, at breast height.
    gmask = ((gpos[:, 1] < -0.05) & (np.abs(gpos[:, 2] - 0.18) < 0.22)).astype(np.float64)
    check("garment: the cup is marked", gmask.sum() > 50,
          f"({int(gmask.sum())} vertices)")

    before, worst_before = penetration(gpos, bvh)
    check("the piece starts inside the bust", before > 0,
          f"({before} v, {worst_before:.0f} mm)")

    # ---------------------------------------------------------------- fit
    cfg = pipeline.FitSettings(iterations=6)

    plain, _ = pipeline.fit(gpos.copy(), gtris, gedges, bvh, cfg)
    paired, rep = pipeline.fit(
        gpos.copy(), gtris, gedges, bvh, cfg,
        region_mask=gmask, region_bvh=region_bvh,
    )

    check("the report counts the region", rep.region_verts == int(gmask.sum()),
          f"({rep.region_verts})")

    # The clearance over the breast is what matters: with the pairing, the
    # target is the breast itself and the piece climbs over it.
    sel = gmask > 0.5
    gap_plain = []
    gap_paired = []
    for arr, acc in ((plain, gap_plain), (paired, gap_paired)):
        for p in arr[sel]:
            loc, nrm, _, _ = bvh.find_nearest(Vector(p), 1.0)
            if loc is not None:
                acc.append(float(np.dot(p - np.array(loc), np.array(nrm))))
    gap_plain = np.array(gap_plain)
    gap_paired = np.array(gap_paired)

    check(
        "pairing gives more clearance over the breast",
        gap_paired.mean() > gap_plain.mean(),
        f"(paired {gap_paired.mean() * 1000:.1f} mm against "
        f"{gap_plain.mean() * 1000:.1f} mm)",
    )
    check(
        "no vertex of the cup ends up inside",
        (gap_paired < 0).sum() == 0,
        f"({int((gap_paired < 0).sum())} inside)",
    )

    # ----------------------------------------------------- real coverage
    # The measure above is the garment vertex's, and on its own it misleads:
    # a vertex tucked into the crease under the breast measures a positive
    # clearance with the whole breast outside. This one looks from the
    # body's side, and it is the one that counts.
    miss_0, total = uncovered(gpos, gtris, bpos, bnormals, body_mask)
    miss_plain, _ = uncovered(plain, gtris, bpos, bnormals, body_mask)
    miss_paired, _ = uncovered(paired, gtris, bpos, bnormals, body_mask)
    # This measure used to compare how much more the PAIRING covered than
    # the plain projection: 835 uncovered against 129, back when the body
    # went through the cloth between two vertices and no stage saw it. The
    # probes inside the faces closed that hole for both sides, 1 and 0 out
    # of 2065, and there is no difference left to measure here. What the
    # pairing wins on its own is measured just above, in the clearance over
    # the breast, and just below, in the weights.
    check(
        "the breast stays covered, paired or not",
        miss_paired <= miss_plain and miss_paired < total * 0.01,
        f"(breasts through the cloth: at the start {miss_0}, plain "
        f"{miss_plain}, paired {miss_paired}, out of {total})",
    )
    check(
        "the pairing covers almost all of it",
        miss_paired < total * 0.10,
        f"({miss_paired / total * 100:.0f}% uncovered)",
    )

    # ------------------------------------------------------------ weights
    names = [g.name for g in body.vertex_groups]
    bw = wmod.body_weight_matrix(body.data, len(names))
    topo = meshdata.Topology(len(gpos), gedges)
    gnormals = meshdata.vertex_normals(paired, gtris)
    col = {n: i for i, n in enumerate(names)}
    breast_cols = [col["breast.l"], col["breast.r"]]

    w_plain = wmod.transfer(
        paired, gnormals, bpos, btris, bnormals, bw, bvh, topo,
        search_distance=0.5,
    )
    w_paired = wmod.transfer(
        paired, gnormals, bpos, btris, bnormals, bw, bvh, topo,
        search_distance=0.5,
        region_mask=gmask, region_bvh=region_bvh, region_tris=region_tris,
    )

    share_plain = w_plain[sel][:, breast_cols].sum(axis=1).mean()
    share_paired = w_paired[sel][:, breast_cols].sum(axis=1).mean()
    check(
        "pairing sends the weights to the breast bones",
        share_paired > share_plain + 0.10,
        f"(paired {share_paired * 100:.0f}% against "
        f"{share_plain * 100:.0f}%)",
    )
    check("the breast weight is the majority in the cup", share_paired > 0.5,
          f"({share_paired * 100:.0f}%)")

    # Outside the cup nothing changes: the pairing must not leak into the
    # rest of the piece.
    out = ~sel
    diff = float(np.abs(w_paired[out] - w_plain[out]).max())
    check("outside the cup the weights do not change", diff < 1e-9,
          f"(largest difference {diff:.1e})")

    # With no region, the result has to be identical to before.
    w_none = wmod.transfer(
        paired, gnormals, bpos, btris, bnormals, bw, bvh, topo, search_distance=0.5
    )
    check("with no region, nothing changes",
          float(np.abs(w_none - w_plain).max()) < 1e-12)

    print()
    if FAILS:
        print("FAILS:", ", ".join(FAILS))
        sys.exit(1)
    print("test_bust.py: all good")


# Only runs on its own. `test_band.py` imports this module to reuse the bust
# fixture and the `uncovered` measure; without this guard, importing it
# would set the whole suite going again.
if __name__ == "__main__":
    main()
