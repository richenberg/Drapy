"""Regression: the bust marker pulls a cup that sits too high down to the chest.

The user's case: a top whose chest "sits much too high". They put a marker
on the tip of the cup, switch the mirror on and run the tool; the area
around the marker comes down to the character's chest.

Why this needed new code: the region pairing that already existed **moves
nothing**. It swaps the target of the query, so a cup vertex measures its
distance to the breast instead of to the rib, and a vertex 10 cm above the
chest measures a positive clearance against the breast, concludes it is
comfortable, and stays where it is. The test measures exactly that: with
the pairing alone, the cup does not come down.
"""

import sys

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
import drapy  # noqa: E402,F401
from drapy.core import markers, meshdata, pipeline  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  OK   " if ok else "  FAIL ") + f" {name} {detail}")
    if not ok:
        FAILS.append(name)


# ------------------------------------------------------------------ fixture

R_TORSO = 0.30
BULGE = 0.13
SIGMA = 0.105
#: Height of the breast's tip on the BODY.
BUST_Z = 0.18
#: Height of the cup on the TOP: 12 cm higher, the defect the user describes.
CUP_Z = BUST_Z + 0.12

BREAST_C = {
    "l": Vector((0.13, -0.270, BUST_Z)),
    "r": Vector((-0.13, -0.270, BUST_Z)),
}


def build():
    """A torso with two breasts and a top whose cup sits too high.

    The piece's cup is a bulge in the tube, the same as the body's but 12 cm
    higher up: it is the mould of a chest that is not there.
    """
    bpy.ops.wm.read_factory_settings(use_empty=True)

    # -------------------------------------------------------------- body
    bpy.ops.mesh.primitive_cylinder_add(vertices=64, radius=R_TORSO, depth=1.2)
    body = bpy.context.active_object
    body.name = "Body"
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
        best = max(
            (
                (s, BULGE * np.exp(-((v.co - c).length ** 2) / (2.0 * SIGMA**2)))
                for s, c in BREAST_C.items()
            ),
            key=lambda t: t[1],
        )
        side, amount = best
        v.co += radial * amount
        if amount > 0.02:
            g_breast[side].add([v.index], 1.0, "REPLACE")
        else:
            g_spine.add([v.index], 1.0, "REPLACE")
    body.data.update()

    # --------------------------------------------------------------- top
    bpy.ops.mesh.primitive_cylinder_add(vertices=64, radius=0.325, depth=1.0)
    garment = bpy.context.active_object
    garment.name = "Top"
    mod = garment.modifiers.new(name="Simple", type="SUBSURF")
    mod.subdivision_type = "SIMPLE"
    mod.levels = 4
    bpy.ops.object.modifier_apply(modifier=mod.name)

    high = {s: Vector((c.x, c.y, CUP_Z)) for s, c in BREAST_C.items()}
    for v in garment.data.vertices:
        radial = Vector((v.co.x, v.co.y, 0.0))
        if radial.length < 1e-6:
            continue
        radial.normalize()
        amount = max(
            BULGE * np.exp(-((v.co - c).length ** 2) / (2.0 * SIGMA**2))
            for c in high.values()
        )
        v.co += radial * amount
    garment.data.update()

    return body, garment


def arrays(obj):
    m = meshdata.matrix_to_np(obj.matrix_world)
    pos = meshdata.transform_points(meshdata.read_vertices(obj.data), m)
    return pos, meshdata.read_triangles(obj.data), meshdata.read_edges(obj.data)


def body_bust_mask(body, mesh):
    want = {body.vertex_groups[n].index for n in ("breast.l", "breast.r")}
    out = np.zeros(len(mesh.vertices), dtype=bool)
    for vi, v in enumerate(mesh.vertices):
        out[vi] = sum(g.weight for g in v.groups if g.group in want) > 0.05
    return out


def uncovered(gpos, gtris, bpos, bnormals, body_mask):
    """How many breast vertices of the body ended up outside the cloth."""
    gbvh = meshdata.build_bvh(gpos, gtris)
    miss = total = 0
    for vi in np.nonzero(body_mask)[0]:
        d = Vector(bnormals[vi])
        if d.length_squared < 1e-12:
            continue
        total += 1
        if gbvh.ray_cast(Vector(bpos[vi]), d, 0.5)[0] is None:
            miss += 1
    return miss, total


def main():
    body, garment = build()

    bpos, btris, _ = arrays(body)
    bvh = meshdata.build_bvh(bpos, btris)
    bnormals = meshdata.vertex_normals(bpos, btris)
    gpos, gtris, gedges = arrays(garment)

    body_mask = body_bust_mask(body, body.data)
    region_bvh, _ = meshdata.build_region_bvh(bpos, btris, body_mask)

    # ------------------------------------------------ the marker and mirror
    # The user puts ONE marker on the tip of the left cup, and they put it
    # **on the piece**, which is where there is something to click. Putting
    # the marker in the air, a few centimetres off the cloth, spoils the
    # arithmetic: the clearance measured comes out inflated and the pull
    # overshoots the chest. Here the marker is the cup's tip vertex itself,
    # as though it had been snapped into place.
    axis_xy = bpos.mean(axis=0)
    cup_hint = (
        (np.abs(gpos[:, 2] - CUP_Z) < 0.03)
        & (gpos[:, 1] < -0.05)
        & (gpos[:, 0] > axis_xy[0])
    )
    marker = gpos[markers.bust_apex(gpos, cup_hint, axis_xy, +1.0)]
    check(
        "the marker is on the piece's cup, not in the air",
        abs(marker[2] - CUP_Z) < 0.03,
        f"(z {marker[2]:.3f}, cup at {CUP_Z:.2f})",
    )
    mirrored = markers.mirror_x(marker, axis_xy[0])

    check(
        "the mirror reflects in the body's axis, not in the world's x=0",
        abs(mirrored[0] - (2 * axis_xy[0] - marker[0])) < 1e-12
        and abs(mirrored[1] - marker[1]) < 1e-12
        and abs(mirrored[2] - marker[2]) < 1e-12,
        f"({marker[0]:+.3f} -> {mirrored[0]:+.3f}, axis {axis_xy[0]:+.3f})",
    )

    centers = np.vstack([marker, mirrored])

    # --------------------------------------------- finding the body's chest
    deltas = []
    apexes = []
    for c in centers:
        d, ai = markers.bust_delta(bpos, bnormals, body_mask, axis_xy, c, 0.010)
        deltas.append(d)
        apexes.append(ai)
    deltas = np.array(deltas)

    # How far the cup has to come down, by the fixture's geometry: the cup's
    # tip is on one ring of the mesh and the chest's on another, so the
    # arithmetic does not land on the 12 cm of the design exactly.
    drop = marker[2] - bpos[apexes[0]][2]

    check("a breast tip was found on each side", len(set(apexes)) == 2,
          f"(z {bpos[apexes[0]][2]:.3f} and {bpos[apexes[1]][2]:.3f})")
    check(
        "the tip found is at the BODY's chest height",
        all(abs(bpos[a][2] - BUST_Z) < 0.05 for a in apexes),
        f"(z {bpos[apexes[0]][2]:.3f}, expected {BUST_Z:.2f})",
    )
    check(
        "the pull is DOWNWARDS, the size of the height difference",
        bool(np.all(deltas[:, 2] < -0.05))
        and abs(deltas[0][2] + drop) < 0.02,
        f"(dz {deltas[0][2] * 100:.1f} cm, height difference "
        f"{-drop * 100:.1f} cm)",
    )
    check(
        "the pull is almost purely vertical: it does not bury the cup",
        float(np.linalg.norm(deltas[0][:2])) < abs(deltas[0][2]) * 0.3,
        f"(sideways {np.linalg.norm(deltas[0][:2]) * 1000:.0f} mm against "
        f"{abs(deltas[0][2]) * 1000:.0f} mm of drop)",
    )

    # ------------------------------------------------------------ the drop
    w = markers.region_weights(gpos, centers, 0.08)
    check("the falloff never passes 1 nor goes negative",
          bool(w.min() >= 0.0 and w.max() <= 1.0),
          f"({w.min():.2f}..{w.max():.2f})")
    # The fixture's piece is a big tube; two cups of 8 cm radius are a small
    # slice of it. What matters is that they are a real handful of vertices
    # and that they stay local, not the fraction.
    check("the marked area has vertices to spare",
          int((w > 0.5).sum()) > 50,
          f"({int((w > 0.5).sum())} in the core, {int((w > 0).sum())} with "
          "some weight)")
    check("the marked area is local, not the whole piece",
          (w > 0).mean() < 0.35,
          f"({(w > 0).mean() * 100:.1f}% of the piece touched)")
    check("the top's hem is left out", w[gpos[:, 2] < -0.3].max() < 1e-9)

    # ------------------------------------------ the pairing alone does NOT move
    cfg = pipeline.FitSettings(iterations=6)
    gmask_painted = (w > 0.5).astype(np.float64)
    paired_only, _ = pipeline.fit(
        gpos.copy(), gtris, gedges, bvh, cfg,
        region_mask=gmask_painted, region_bvh=region_bvh,
    )
    cup = w > 0.5
    dropped_paired = float((gpos[cup][:, 2] - paired_only[cup][:, 2]).mean())
    check(
        "the pairing alone does NOT bring the cup down (the user's bug)",
        dropped_paired < 0.02,
        f"(came down {dropped_paired * 100:.1f} cm)",
    )

    # ------------------------------------------------------ with the marker
    pulled, weight = markers.pull(gpos.copy(), centers, deltas, 0.08)
    check("the weight the pull returns matches the falloff",
          float(np.abs(weight - w).max()) < 1e-12)

    dropped = float((gpos[cup][:, 2] - pulled[cup][:, 2]).mean())
    check(
        "the marker brings the cup down to the chest",
        abs(dropped - drop) < 0.03,
        f"(came down {dropped * 100:.1f} cm, against "
        f"{dropped_paired * 100:.1f} cm with the pairing alone)",
    )
    check(
        "outside the radius the piece does not move",
        float(np.abs(pulled[w < 1e-9] - gpos[w < 1e-9]).max()) < 1e-12,
        f"({int((w < 1e-9).sum())} vertices untouched)",
    )

    with_marker, rep = pipeline.fit(
        pulled, gtris, gedges, bvh, cfg,
        region_mask=weight, region_bvh=region_bvh,
    )
    check("the fit runs on top of the pull", bool(np.all(np.isfinite(with_marker))))

    # ------------------------------------------------------------- coverage
    miss_0, total = uncovered(gpos, gtris, bpos, bnormals, body_mask)
    miss_par, _ = uncovered(paired_only, gtris, bpos, bnormals, body_mask)
    miss_mark, _ = uncovered(with_marker, gtris, bpos, bnormals, body_mask)


    # What the marker promises is **position**, and that is already checked
    # above: the cup comes down to chest height. Covering the tip of the
    # breast is another problem, and measured it does not improve with the
    # marker: the uncovered vertices that are left are all on the breast's
    # most prominent ring, where the limit is clearance and iterations, not
    # where the cloth is aiming. Claiming here that the marker improves
    # coverage would be promising what it does not do; what it must not do
    # is make it WORSE.
    check(
        "the marker does not make the coverage worse",
        miss_mark <= miss_par,
        f"(breasts through the cloth: at the start {miss_0}, paired "
        f"{miss_par}, marker {miss_mark}, out of {total})",
    )

    # The second lever, for the record: clearance and iterations, on top of
    # the marker. That is what answers the ring at the tip.
    loose_fit, _ = pipeline.fit(
        pulled.copy(), gtris, gedges, bvh,
        pipeline.FitSettings(iterations=20, offset=0.020),
        region_mask=weight, region_bvh=region_bvh,
    )
    miss_loose, _ = uncovered(loose_fit, gtris, bpos, bnormals, body_mask)
    # It was the second lever against the ring at the tip, and it was worth
    # it: the uncovered count halved. Today the probes inside the faces
    # already deliver the whole chest covered at the defaults, so there is
    # nothing left for this lever to improve, only something it could spoil,
    # and that is what is locked here.
    check(
        "more clearance and more iterations do not spoil the coverage",
        miss_loose <= miss_mark and miss_loose < total * 0.01,
        f"({miss_loose} uncovered, against {miss_mark} at the defaults, "
        f"out of {total})",
    )
    check(
        "and the cup is still at chest height afterwards",
        abs(float(loose_fit[cup][:, 2].mean())
            - float(with_marker[cup][:, 2].mean())) < 0.03,
        f"(z {loose_fit[cup][:, 2].mean():.3f})",
    )

    print()
    if FAILS:
        print("FAILS:", ", ".join(FAILS))
        sys.exit(1)
    print("test_marker.py: all good")


main()
