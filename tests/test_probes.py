"""Probes inside the faces: what goes between two vertices.

The vertex test has a real blind spot. A garment face is cloth stretched
between three vertices, and nothing stops the body coming through the middle
of that cloth with all three corners outside. Anything narrower than the
face goes through unseen, and no number of extra iterations finds it: the
solver is never told to look.

What is built here is exactly that case, the rounded end of a bone, narrower
than the face, coming up through the middle of a sheet of quads, and what is
measured is:

* that the vertex test really does see nothing;
* that `crossing_faces` finds the pierced faces, and only those;
* that `probe_faces` takes the cloth off the bone, and how many levels that
  costs;
* that pruning by the cell's radius does not miss a hole near a corner,
  which is exactly where the centroid probe goes wrong;
* that a hole **on top of an edge** is caught, which is the point no cell
  centroid reaches at any depth at all;
* that on a clean piece the stage touches no vertex.

**The end is rounded on purpose, and that is not a fixture detail.** The
correction pushes along the body's normal, like everything else in the
addon. On a long needle that normal is nearly horizontal, and pushing the
cloth sideways does not get it off the needle: a deep hole cannot be undone
by a small movement. What this stage answers is **shallow** penetration, and
shallow is what the solver produces: the piece shrinks onto the body in
steps, so every hole is caught in the cycle it is born in, while it is still
a millimetre or two.
"""


import sys
import pathlib
import numpy as np
from mathutils import Vector

ADDON_PARENT = str(pathlib.Path(__file__).resolve().parent.parent)
sys.path.insert(0, ADDON_PARENT)

from drapy.core import meshdata, depen, pipeline, probes  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  OK   " if ok else "  FAIL ") + f" {name} {detail}")
    if not ok:
        FAILS.append(name)


# ----------------------------------------------------------------- geometry


def sheet(n=11, size=1.0, height=0.1):
    """A flat sheet of quads at z = `height`, each one split in two.

    Each quad's diagonal runs from the corner of smallest x and y to the
    largest, which is what decides which of the two triangles a point falls
    in.
    """
    xs = np.linspace(0.0, size, n)
    verts = np.array([(xs[i], xs[j], height) for j in range(n) for i in range(n)])
    tris = []
    for j in range(n - 1):
        for i in range(n - 1):
            a, b = j * n + i, j * n + i + 1
            c, d = (j + 1) * n + i + 1, (j + 1) * n + i
            tris.append((a, b, c))
            tris.append((a, c, d))
    return verts, np.array(tris, dtype=np.int32), xs


def knuckle(cx, cy, top, radius=0.02, segs=20, rings=10):
    """A bone's end: a sphere with its top at `top`.

    At 40 mm across against 100 mm faces, it fits comfortably between two
    garment vertices.
    """
    cz = top - radius
    verts = [(cx, cy, cz + radius)]
    for r in range(1, rings):
        phi = np.pi * r / rings
        z = cz + radius * np.cos(phi)
        rr = radius * np.sin(phi)
        for k in range(segs):
            a = 2.0 * np.pi * k / segs
            verts.append((cx + rr * np.cos(a), cy + rr * np.sin(a), z))
    verts.append((cx, cy, cz - radius))
    bottom = len(verts) - 1

    tris = []
    for k in range(segs):
        tris.append((0, 1 + k, 1 + (k + 1) % segs))
    for r in range(rings - 2):
        base, nxt = 1 + r * segs, 1 + (r + 1) * segs
        for k in range(segs):
            k2 = (k + 1) % segs
            tris.append((base + k, nxt + k, nxt + k2))
            tris.append((base + k, nxt + k2, base + k2))
    last = 1 + (rings - 2) * segs
    for k in range(segs):
        tris.append((bottom, last + (k + 1) % segs, last + k))

    return np.array(verts, dtype=np.float64), np.array(tris, dtype=np.int32)


def signed_at(points, bvh, search=5.0):
    out = np.full(len(points), np.nan)
    for i, p in enumerate(points):
        loc, nrm, _, _ = bvh.find_nearest(Vector(p), search)
        if loc is not None:
            out[i] = float(np.dot(np.asarray(p) - np.array(loc), np.array(nrm)))
    return out


def edges_of(tris):
    e = set()
    for t in tris:
        for a, b in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])):
            e.add((min(a, b), max(a, b)))
    return np.array(sorted(e), dtype=np.int32)


def main():
    print("=== TEST: PROBES INSIDE THE FACES ===")

    gv, gt, xs = sheet()
    cell = xs[1] - xs[0]
    # Inside a face, well away from the diagonal: the common case. The
    # diagonal runs from (xs[5], xs[5]) to (xs[6], xs[6]), so x much larger
    # than y falls in the middle of the lower triangle.
    cx, cy = xs[5] + cell * 0.65, xs[5] + cell * 0.30
    bv, bt = knuckle(cx, cy, top=0.115)
    bvh = meshdata.build_bvh(bv, bt)

    # 1. the blind spot really is there
    d = signed_at(gv, bvh)
    inside = int(np.nansum(d < 0.0))
    check("no vertex reports the bone (the blind spot is real)",
          inside == 0,
          f"({inside} inside, smallest clearance {np.nanmin(d):+.4f} m)")

    out_depen, fixed = depen.depenetrate(
        gv, bvh, margin=0.002, search_distance=1.0, require_face=False
    )
    check("vertex depenetration corrects nothing",
          fixed == 0 and np.array_equal(out_depen, gv), f"({fixed} corrected)")

    # 2. the pierced faces, and only those
    flagged = probes.crossing_faces(gv, gt, bvh)
    centres = gv[gt[flagged]].mean(axis=1) if len(flagged) else np.zeros((0, 3))
    near = all(abs(c[0] - cx) < cell and abs(c[1] - cy) < cell for c in centres)
    check("crossing_faces found the pierced face, and only it",
          len(flagged) == 1 and near,
          f"({len(flagged)} faces, {sorted(flagged.tolist())})")

    # 3. and the cloth comes off the bone. How many levels that costs is
    # the measure that matters: the probes of level L sit about one face
    # width over 2^L apart, so finding a 20 mm bone in a 100 mm face asks
    # for around log2(100/20) = 2.3 levels, and in practice 4 to settle it
    # in a single pass. The bone here is 15 mm above the cloth and the
    # margin is 2 mm, so the target is a lift of 17 mm.
    sweep = {}
    for level in range(6):
        m, c, n = probes.probe_faces(
            gv, gt, bvh, margin=0.002, search_distance=1.0,
            levels=level, require_face=False,
        )
        sweep[level] = (float(np.abs(m - gv).max()), c, n,
                        len(probes.crossing_faces(m, gt, bvh)))
        print(f"        level {level}: {n:3d} probes, lifted "
              f"{sweep[level][0]*1000:5.1f} mm, still pierced {sweep[level][3]}")

    check("the bone is found at every level",
          all(v[1] == 1 for v in sweep.values()),
          f"({[v[1] for v in sweep.values()]} faces corrected)")
    check("each level reaches deeper, up to the target",
          sweep[0][0] <= sweep[3][0] < sweep[4][0] and sweep[4][0] > 0.017,
          f"(0 -> {sweep[0][0]*1000:.1f} mm, 4 -> {sweep[4][0]*1000:.1f} mm)")
    check("by level 4 the cloth is off the bone in a single pass",
          sweep[4][3] == 0 and sweep[2][3] > 0,
          f"(pierced: level 2 -> {sweep[2][3]}, level 4 -> {sweep[4][3]})")

    moved, corrected, spent = probes.probe_faces(
        gv, gt, bvh, margin=0.002, search_distance=1.0, levels=4, require_face=False
    )
    lifted = float(np.abs(moved - gv).max())
    touched = int((np.linalg.norm(moved - gv, axis=1) > 1e-12).sum())
    check("only the pierced face's corners moved", touched == 3,
          f"({touched} vertices moved)")

    # 4. a hole near a corner: where the centroid probe goes wrong on its own
    qx, qy = xs[5] + cell * 0.88, xs[5] + cell * 0.06
    bv2, bt2 = knuckle(qx, qy, top=0.115, radius=0.012)
    bvh2 = meshdata.build_bvh(bv2, bt2)
    flat, c0, s0 = probes.probe_faces(
        gv, gt, bvh2, margin=0.002, search_distance=1.0, levels=0, require_face=False
    )
    deep, c2, s2 = probes.probe_faces(
        gv, gt, bvh2, margin=0.002, search_distance=1.0, levels=4, require_face=False
    )
    check("with no subdivision the hole at the corner escapes", c0 == 0,
          f"({c0} faces corrected with {s0} probes)")
    check("with subdivision the hole at the corner is caught", c2 > 0,
          f"({c2} faces corrected with {s2} probes)")

    # 5. a hole on top of an edge: no cell centroid ever reaches it
    mx = my = 0.5 * (xs[5] + xs[6])   # the exact middle of the diagonal
    bv3, bt3 = knuckle(mx, my, top=0.115, radius=0.012)
    bvh3 = meshdata.build_bvh(bv3, bt3)
    on_edge, c3, s3 = probes.probe_faces(
        gv, gt, bvh3, margin=0.002, search_distance=1.0, levels=0, require_face=False
    )
    check("a hole on the edge is caught at level 0 already", c3 == 2,
          f"({c3} faces corrected with {s3} probes)")

    # 6. a clean piece: the stage must cost nothing and touch nothing
    high = gv.copy()
    high[:, 2] = 0.5
    clean, cc, cs = probes.probe_faces(
        high, gt, bvh, margin=0.002, search_distance=1.0, levels=4
    )
    check("a clean piece comes out untouched, with no probe spent",
          cc == 0 and cs == 0 and np.array_equal(clean, high),
          f"({cc} faces, {cs} probes)")

    # 7. a per vertex margin is honoured
    margins = np.full(len(gv), 0.002)
    margins[gt[flagged].ravel()] = 0.05
    wide, _, _ = probes.probe_faces(
        gv, gt, bvh, margin=margins, search_distance=1.0, levels=4, require_face=False
    )
    lift_wide = float(np.abs(wide - gv).max())
    # At 50 mm of margin the face's own corners start breaking it, so the
    # face stops being a blind spot and becomes work the vertex test can
    # see; the stage probes shallow on purpose. It lifts less than the 65 mm
    # of a full refinement, and still a good deal more than at 2 mm.
    check("a per vertex margin lifts the cloth further",
          lift_wide > lifted * 2.0,
          f"(2 mm -> {lifted*1000:.1f} mm, 50 mm -> {lift_wide*1000:.1f} mm)")

    # 8. inside the whole pipeline, with the stage and without it
    ge = edges_of(gt)
    base = dict(
        offset=0.002, preserve_looseness=True, max_distance=1.0, iterations=6,
        relax_iterations=2, depenetrate=True, depen_margin=0.002,
        require_face=False, guided_rays=False,
    )
    off, rep_off = pipeline.fit(
        gv, gt, ge, bvh, pipeline.FitSettings(probe_faces=False, **base)
    )
    on, rep_on = pipeline.fit(
        gv, gt, ge, bvh, pipeline.FitSettings(probe_faces=True, **base)
    )  # probe_levels stays at its default, which is 3
    n_off = len(probes.crossing_faces(off, gt, bvh))
    n_on = len(probes.crossing_faces(on, gt, bvh))
    check("the pipeline without probes leaves the bone coming through",
          n_off > 0, f"({n_off} faces still pierced)")
    check("the pipeline with probes does not",
          n_on == 0 and rep_on.probed_faces > 0,
          f"({n_on} faces pierced, {rep_on.probed_faces} reported, "
          f"{rep_on.probes_spent} probes on the last iteration)")
    check("the report stays at zero when the stage is off",
          rep_off.probed_faces == 0 and rep_off.probes_spent == 0)

    # 9. the mesh was not mistreated to get there
    ratio = (np.linalg.norm(on[ge[:, 1]] - on[ge[:, 0]], axis=1)
             / np.linalg.norm(gv[ge[:, 1]] - gv[ge[:, 0]], axis=1))
    check("the edges survived",
          bool(np.all(np.isfinite(on))) and 0.5 < ratio.min() and ratio.max() < 2.0,
          f"(ratio {ratio.min():.2f}..{ratio.max():.2f})")

    print("\n=== RESULT ===")
    print("FAILED: " + ", ".join(FAILS) if FAILS else "ALL TESTS PASSED")
    print("=== END ===")


main()
