"""Overlapping shape matching: the stage that objects to shear.

A sheared patch of cloth has every edge at its rest length and is still the
wrong shape. Edge length holds the sides of a triangle and curvature holds the
angle between two faces, so between them the relaxation has no opinion at all
about a square going out of square. This stage is the only one that does.

What is measured here:

* that a rigid motion of the whole mesh is a fixed point, which is the one
  invariant the stage must never break: if moving a garment across the scene
  made it twitch, nothing else about it would matter;
* that shear is actually reduced, and by how much per pass;
* that the edge springs on their own do not reduce it, which is the comparison
  that justifies the stage existing;
* that the rotations found by Newton iteration agree with a batched SVD, and
  that every one of them is a rotation and not a reflection;
* that the shell term is not optional, by reproducing the failure without it;
* that strength 0, zero passes and zero weights are exact no-ops, so the
  control really turns the stage off rather than nearly off;
* that it runs inside the pipeline and reports what it did.

**The sheet is flat on purpose.** A garment is a surface, so a vertex and its
ring of neighbours lie in a plane, and the covariance of a plane has rank 2:
determinant exactly zero and no inverse. That is not a corner case here, it is
the ordinary case, and it is why the covariance is given the sheet's own
thickness before anything is inverted.
"""

import sys
import pathlib
import time
import numpy as np

ADDON_PARENT = str(pathlib.Path(__file__).resolve().parent.parent)
sys.path.insert(0, ADDON_PARENT)

from drapy.core import meshdata, pipeline, shapematch  # noqa: E402
from drapy.core.meshdata import Topology, vertex_normals  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  OK   " if ok else "  FAIL ") + f" {name} {detail}")
    if not ok:
        FAILS.append(name)


# ------------------------------------------------------------------ fixture


def sheet(n=31, size=0.6, bend=0.0):
    """A square sheet of triangles, flat unless `bend` says otherwise.

    Flat is the honest fixture for a garment panel. `bend` is there to show
    that the stage behaves the same on a curved one, where the covariance is
    merely nearly singular instead of exactly singular.
    """
    xs = np.linspace(0.0, size, n)
    verts = np.array([
        (xs[i], xs[j], bend * np.sin(3.0 * xs[i]))
        for j in range(n) for i in range(n)
    ])
    idx = lambda i, j: j * n + i  # noqa: E731
    edges, tris = [], []
    for j in range(n):
        for i in range(n):
            if i + 1 < n:
                edges.append((idx(i, j), idx(i + 1, j)))
            if j + 1 < n:
                edges.append((idx(i, j), idx(i, j + 1)))
            if i + 1 < n and j + 1 < n:
                edges.append((idx(i, j), idx(i + 1, j + 1)))
    for j in range(n - 1):
        for i in range(n - 1):
            tris.append((idx(i, j), idx(i + 1, j), idx(i + 1, j + 1)))
            tris.append((idx(i, j), idx(i + 1, j + 1), idx(i, j + 1)))
    return (verts, np.array(edges, dtype=np.int32),
            np.array(tris, dtype=np.int32))


def shape_error(rest, pos, region, member, n):
    """RMS distance from each region's own best rigid fit of its rest shape.

    This is the quantity the stage minimises, so it is the one to quote. It is
    blind to rigid motion by construction, which is what makes it usable: a
    garment that moved across the room scores zero.
    """
    counts = np.maximum(np.bincount(region, minlength=n), 1)[:, None]
    c0 = shapematch.segment_sums(region, rest[member], n) / counts
    c1 = shapematch.segment_sums(region, pos[member], n) / counts
    a = rest[member] - c0[region]
    b = pos[member] - c1[region]
    cov = shapematch.segment_sums(region, a[:, :, None] * b[:, None, :], n)
    rot = shapematch._svd_rotation(cov)
    predicted = c1[region] + np.einsum("rij,rj->ri", rot[region], a)
    return float(np.sqrt(np.mean(np.sum((predicted - pos[member]) ** 2, axis=1))))


def edge_springs(rest, pos, edges, passes, pinned):
    """The relaxation's stretch constraint on its own, for comparison.

    Deliberately the same Jacobi form and the same division by valence that
    `relax.relax` uses, so the comparison is between what the constraints know
    and not between two different solvers.
    """
    p = pos.copy()
    d0 = np.linalg.norm(rest[edges[:, 1]] - rest[edges[:, 0]], axis=1)
    counts = np.maximum(np.bincount(edges.ravel(), minlength=len(p)), 1)[:, None]
    for _ in range(passes):
        d = p[edges[:, 1]] - p[edges[:, 0]]
        length = np.linalg.norm(d, axis=1)
        unit = d / np.maximum(length, 1e-12)[:, None]
        corr = ((length - d0) * 0.5)[:, None] * unit
        acc = np.zeros_like(p)
        np.add.at(acc, edges[:, 0], corr)
        np.add.at(acc, edges[:, 1], -corr)
        p += acc / counts
        p[pinned] = pos[pinned]
    return p


def main():
    verts, edges, tris = sheet()
    n = len(verts)
    topo = Topology(n, edges)
    region, member = shapematch.build_regions(topo, 1)
    prep = shapematch.prepare(verts, topo, tris, 1)

    print(f"\nsheet: {n} vertices, {len(edges)} edges, {len(tris)} triangles")

    # 1. the regions themselves
    sizes = np.bincount(region, minlength=n)
    owns_itself = np.zeros(n, dtype=bool)
    owns_itself[region[region == member]] = True
    check("every region contains its own vertex", bool(owns_itself.all()))
    check("a region is the vertex plus its ring",
          bool(np.array_equal(sizes, topo.valence.astype(np.int64) + 1)),
          f"({sizes.min()} to {sizes.max()} members)")
    region2, _ = shapematch.build_regions(topo, 2)
    check("two rings reach further than one", len(region2) > len(region),
          f"({len(region)/n:.1f} then {len(region2)/n:.1f} members each)")

    # 2. the invariant: a rigid motion must not move anything
    ang = 0.7
    rot = np.array([[np.cos(ang), -np.sin(ang), 0.0],
                    [np.sin(ang), np.cos(ang), 0.0],
                    [0.0, 0.0, 1.0]])
    carried = verts @ rot.T + np.array([0.3, -0.2, 0.5])
    out, _, fell, _ = shapematch.match(prep, carried, tris,
                                       strength=1.0, iterations=3)
    drift = float(np.abs(out - carried).max())
    check("a rigid motion is a fixed point", drift < 1e-12,
          f"({drift:.1e} m, {fell} fallbacks)")

    # 3. shear, which is the whole point
    shear = np.array([[1.0, 0.35, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]])
    skewed = verts @ shear.T
    pinned = (np.arange(n) % 31 == 0)
    before = shape_error(verts, skewed, region, member, n)
    after = {}
    for passes in (1, 5, 20):
        got, _, fell, moved = shapematch.match(
            prep, skewed, tris, strength=1.0, iterations=passes
        )
        got[pinned] = skewed[pinned]
        after[passes] = shape_error(verts, got, region, member, n)
    check("shear falls with every pass",
          after[1] < before and after[5] < after[1] and after[20] < after[5],
          f"({before:.5f} then {after[1]:.5f}, {after[5]:.5f}, {after[20]:.5f})")

    # 4. the comparison that justifies the stage
    sprung = edge_springs(verts, skewed, edges, 20, pinned)
    check("the edge springs do not answer for shear",
          after[20] < shape_error(verts, sprung, region, member, n),
          f"(shape matching {after[20]:.5f}, springs "
          f"{shape_error(verts, sprung, region, member, n):.5f})")

    # 5. the rotations
    counts = np.maximum(np.bincount(region, minlength=n), 1)[:, None]
    c0 = shapematch.segment_sums(region, verts[member], n) / counts
    a = verts[member] - c0[region]
    spread = shapematch.segment_sums(
        region, np.sum(a * a, axis=1)[:, None], n)[:, 0] / counts[:, 0]
    c1 = shapematch.segment_sums(region, skewed[member], n) / counts
    b = skewed[member] - c1[region]
    cov = shapematch.segment_sums(region, a[:, :, None] * b[:, None, :], n)
    shell = (vertex_normals(verts, tris)[:, :, None]
             * vertex_normals(skewed, tris)[:, None, :])
    shelled = cov + (shapematch.SHELL_WEIGHT * spread)[:, None, None] * shell

    newton, fell = shapematch.rotations(shelled, spread)
    by_svd = shapematch._svd_rotation(shelled)
    check("Newton agrees with the SVD",
          float(np.abs(newton - by_svd).max()) < 1e-10,
          f"({np.abs(newton - by_svd).max():.1e}, {fell} fallbacks)")
    dets = np.linalg.det(newton)
    check("every one of them is a rotation, not a reflection",
          bool(np.all(dets > 0.999)), f"(determinant min {dets.min():.6f})")
    orth = np.abs(np.swapaxes(newton, 1, 2) @ newton - np.eye(3)).max()
    check("and orthogonal", float(orth) < 1e-10, f"({orth:.1e})")

    # 6. the shell term is not optional, which is the trap worth keeping
    flat_det = np.abs(np.linalg.det(cov))
    check("a flat sheet's covariance really is singular",
          float(flat_det.max()) < 1e-20,
          f"(largest determinant {flat_det.max():.1e} over {n} regions)")
    try:
        np.linalg.inv(np.swapaxes(cov, 1, 2) / np.maximum(spread, 1e-30)[:, None, None])
        raised = False
    except np.linalg.LinAlgError:
        raised = True
    check("and inverting it without the shell term fails", raised)

    # 7. the off switches have to be exactly off
    for name, kwargs in (
        ("strength 0", dict(strength=0.0, iterations=5)),
        ("zero passes", dict(strength=1.0, iterations=0)),
        ("zero weights", dict(strength=1.0, iterations=5,
                              weights=np.zeros(n))),
    ):
        got, _, _, moved = shapematch.match(prep, skewed, tris, **kwargs)
        check(f"{name} moves nothing",
              float(np.abs(got - skewed).max()) == 0.0 and moved == 0.0)

    # 8. weights let the rigidity stage keep what it decided
    half = np.zeros(n)
    half[: n // 2] = 1.0
    got, _, _, _ = shapematch.match(prep, skewed, tris,
                                    strength=1.0, iterations=3, weights=half)
    check("a zero weight vertex is left alone",
          float(np.abs(got[n // 2:] - skewed[n // 2:]).max()) == 0.0
          and float(np.abs(got[: n // 2] - skewed[: n // 2]).max()) > 0.0)

    # 9. a curved sheet behaves the same way
    cverts, cedges, ctris = sheet(bend=0.06)
    ctopo = Topology(len(cverts), cedges)
    cprep = shapematch.prepare(cverts, ctopo, ctris, 1)
    creg, cmem = cprep.region, cprep.member
    ccarried = cverts @ rot.T + np.array([0.1, 0.1, 0.1])
    cout, _, cfell, _ = shapematch.match(cprep, ccarried, ctris,
                                         strength=1.0, iterations=3)
    check("a curved sheet keeps the fixed point too",
          float(np.abs(cout - ccarried).max()) < 1e-12, f"({cfell} fallbacks)")

    # 10. through the pipeline
    bverts, _, btris_body = _ball(0.40)
    body = meshdata.build_bvh(bverts, btris_body)
    gverts, gedges, gtris = _ball(0.46)
    base = pipeline.FitSettings(iterations=2, shape_match=False)
    with_shape = pipeline.FitSettings(iterations=2, shape_match=True,
                                      shape_strength=0.5, shape_iterations=1)
    off_pos, off_rep = pipeline.fit(gverts, gtris, gedges, body, base)
    on_pos, on_rep = pipeline.fit(gverts, gtris, gedges, body, with_shape)
    check("the report is empty with the stage off",
          off_rep.shape_regions == 0 and off_rep.shape_fallbacks == 0)
    check("the report counts the patches with it on",
          on_rep.shape_regions == len(gverts) + 2 * len(gedges)
          or on_rep.shape_regions > len(gverts),
          f"({on_rep.shape_regions} pairs, {on_rep.shape_fallbacks} fallbacks, "
          f"moved {on_rep.shape_move * 1000:.2f} mm)")
    check("the stage changed the result",
          float(np.abs(on_pos - off_pos).max()) > 1e-9,
          f"({np.abs(on_pos - off_pos).max() * 1000:.3f} mm apart)")
    check("and nothing came out non finite",
          bool(np.all(np.isfinite(on_pos))))

    # 11. what it costs
    big, bedges, btris = sheet(n=120)
    btopo = Topology(len(big), bedges)
    t = time.perf_counter()
    bprep = shapematch.prepare(big, btopo, btris, 1)
    build_ms = (time.perf_counter() - t) * 1000
    bskew = big @ shear.T
    t = time.perf_counter()
    _, bwarm, _, _ = shapematch.match(bprep, bskew, btris, strength=0.5,
                                      iterations=1)
    cold_ms = (time.perf_counter() - t) * 1000
    t = time.perf_counter()
    shapematch.match(bprep, bskew, btris, strength=0.5, iterations=1,
                     warm=bwarm)
    warm_ms = (time.perf_counter() - t) * 1000
    print(f"  cost  {len(big)} vertices: {build_ms:.1f} ms to prepare, once; "
          f"{cold_ms:.1f} ms a cold pass, {warm_ms:.1f} ms warm")

    print("\n=== RESULT ===")
    print("FAILED: " + ", ".join(FAILS) if FAILS else "ALL TESTS PASSED")
    print("=== END ===")


def _ball(radius, rings=18, segs=24):
    """A UV sphere in numpy, so the test needs no scene."""
    verts = [(0.0, 0.0, radius)]
    for r in range(1, rings):
        phi = np.pi * r / rings
        for s in range(segs):
            th = 2.0 * np.pi * s / segs
            verts.append((radius * np.sin(phi) * np.cos(th),
                          radius * np.sin(phi) * np.sin(th),
                          radius * np.cos(phi)))
    verts.append((0.0, 0.0, -radius))
    verts = np.array(verts)
    bottom = len(verts) - 1
    tris, edges = [], set()

    def ring(r, s):
        return 1 + (r - 1) * segs + (s % segs)

    for s in range(segs):
        tris.append((0, ring(1, s), ring(1, s + 1)))
    for r in range(1, rings - 1):
        for s in range(segs):
            a, b = ring(r, s), ring(r, s + 1)
            c, d = ring(r + 1, s + 1), ring(r + 1, s)
            tris.append((a, b, c))
            tris.append((a, c, d))
    for s in range(segs):
        tris.append((bottom, ring(rings - 1, s + 1), ring(rings - 1, s)))
    for t in tris:
        for i in range(3):
            edges.add(tuple(sorted((t[i], t[(i + 1) % 3]))))
    return (verts, np.array(sorted(edges), dtype=np.int32),
            np.array(tris, dtype=np.int32))


main()
