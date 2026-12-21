"""As rigid as possible relaxation, measured against the springs it replaces.

`arap.relax_arap` is an alternative to `relax.relax`, chosen by a control, so
the question this file answers is not "does it work" but "what does the trade
cost". Both stages are given the same mesh, the same number of passes and the
same pinned vertices, and three quantities are read off each: how far the shape
of every one ring is from its rest shape, how far the edges travelled from
their rest length, and how long a pass took.

What is measured here:

* that a rigid motion of the whole mesh is a fixed point, which is the one
  invariant the stage must never break;
* that the cotangent weights are scale invariant, blind to rigid motion, and
  never negative, with a count of how many the clamp caught;
* that ARAP reduces shear and the springs do not, which is the reason to have
  it at all;
* that ARAP holds edge length tighter than the band does, which is the reason
  not to switch to it by default;
* that strength 0, zero passes and a fully pinned mesh are exact no ops;
* that a mesh with no triangles still runs, since the shell term and the fold
  guard both need them;
* that it runs inside the pipeline and the fit reports what it did;
* what a pass costs at garment scale, cold and warm.

**The sheet is flat on purpose**, for the same reason as in
`test_shapematch.py`: a one ring of a surface lies in a plane and its
covariance is exactly singular, so flat is the ordinary case and not the
corner case.
"""

import sys
import pathlib
import time
import numpy as np

ADDON_PARENT = str(pathlib.Path(__file__).resolve().parent.parent)
sys.path.insert(0, ADDON_PARENT)

from drapy.core import arap, meshdata, pipeline, relax, shapematch  # noqa: E402
from drapy.core.meshdata import Topology  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  OK   " if ok else "  FAIL ") + f" {name} {detail}")
    if not ok:
        FAILS.append(name)


# ------------------------------------------------------------------ fixture


def sheet(n=31, size=0.6):
    """A square sheet of triangles, the same one `test_shapematch.py` uses."""
    xs = np.linspace(0.0, size, n)
    verts = np.array([(xs[i], xs[j], 0.0) for j in range(n) for i in range(n)])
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

    This is exactly what ARAP minimises, written out as a number, and it is
    blind to rigid motion by construction, so a mesh that merely moved across
    the scene scores zero.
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


def stretch(rest, pos, edges):
    """Every edge's length as a multiple of its rest length."""
    d0 = np.linalg.norm(rest[edges[:, 1]] - rest[edges[:, 0]], axis=1)
    d1 = np.linalg.norm(pos[edges[:, 1]] - pos[edges[:, 0]], axis=1)
    return d1 / np.maximum(d0, 1e-12)


def main():
    verts, edges, tris = sheet()
    n = len(verts)
    topo = Topology(n, edges)
    region, member = shapematch.build_regions(topo, 1)
    w = arap.cotangent_weights(verts, tris, edges, n)

    print(f"\nsheet: {n} vertices, {len(edges)} edges, {len(tris)} triangles")

    # 1. the invariant: a rigid motion must not move anything
    angle = 0.7
    rot = np.array([
        [np.cos(angle), -np.sin(angle), 0.0],
        [np.sin(angle), np.cos(angle), 0.0],
        [0.0, 0.0, 1.0],
    ])
    moved_rigid = verts @ rot.T + np.array([3.0, -1.5, 0.8])
    got, _, broke = arap.relax_arap(moved_rigid, verts, edges, topo, tris,
                                    iterations=4, weights=w)
    drift = float(np.abs(got - moved_rigid).max())
    check("a rigid motion of the whole mesh is a fixed point",
          drift < 1e-9, f"(drift {drift:.2e} m)")
    check("a rigid motion needs no SVD fallback", broke == 0,
          f"({broke} fallbacks)")

    # 2. the cotangent weights
    check("every cotangent weight is finite and not negative",
          bool(np.isfinite(w).all() and (w >= 0.0).all()),
          f"(min {w.min():.4f}, max {w.max():.4f}, mean {w.mean():.4f})")
    clamped = int((w == 0.0).sum())
    check("the clamp catches the right angle corners", clamped > 0,
          f"({clamped} of {len(w)} weights clamped to zero)")
    scaled = arap.cotangent_weights(verts * 7.3, tris, edges, n)
    check("the weights are scale invariant",
          bool(np.allclose(scaled, w, atol=1e-9)),
          f"(max difference {float(np.abs(scaled - w).max()):.2e})")
    turned = arap.cotangent_weights(moved_rigid, tris, edges, n)
    check("the weights are blind to rigid motion",
          bool(np.allclose(turned, w, atol=1e-9)),
          f"(max difference {float(np.abs(turned - w).max()):.2e})")

    # 3. shear, against the springs, with the same passes and the same pins
    shear = np.array([[1.0, 0.35, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]])
    skewed = verts @ shear.T
    pinned = np.zeros(n)
    pinned[:1] = 1.0  # one corner, so neither stage can answer by sliding away

    passes = 20
    arap_pos, _, _ = arap.relax_arap(skewed, verts, edges, topo, tris,
                                     iterations=passes, pinned=pinned,
                                     weights=w)
    sprung = relax.relax(skewed, verts, edges, topo, passes, 0.5, 0.15,
                         pinned=pinned, tris=tris)

    before = shape_error(verts, skewed, region, member, n)
    after_arap = shape_error(verts, arap_pos, region, member, n)
    after_springs = shape_error(verts, sprung, region, member, n)
    check("ARAP reduces shear", after_arap < before,
          f"({before:.5f} m to {after_arap:.5f} m in {passes} passes)")
    check("ARAP reduces it further than the springs do",
          after_arap < after_springs,
          f"(arap {after_arap:.5f} m, springs {after_springs:.5f} m)")

    falling = [shape_error(verts,
                           arap.relax_arap(skewed, verts, edges, topo, tris,
                                           iterations=k, pinned=pinned,
                                           weights=w)[0],
                           region, member, n)
               for k in (1, 2, 4, 8)]
    check("shear falls with every pass",
          all(b < a for a, b in zip(falling, falling[1:])),
          "(" + ", ".join(f"{v:.5f}" for v in falling) + " m)")

    # 4. edge length: the price of having no band
    sa, ss = stretch(verts, arap_pos, edges), stretch(verts, sprung, edges)
    check("ARAP holds edge length as tightly as the band or tighter",
          float(np.abs(sa - 1.0).mean()) <= float(np.abs(ss - 1.0).mean()),
          f"(mean error arap {float(np.abs(sa - 1.0).mean()):.4f}, "
          f"springs {float(np.abs(ss - 1.0).mean()):.4f})")
    print(f"       edge length: arap {sa.min():.3f}x to {sa.max():.3f}x, "
          f"springs {ss.min():.3f}x to {ss.max():.3f}x")

    # 5. the control really turns it off
    for name, kwargs in (
        ("strength 0 moves nothing", dict(strength=0.0, iterations=4)),
        ("zero passes move nothing", dict(iterations=0)),
        ("a fully pinned mesh moves nothing",
         dict(iterations=4, pinned=np.ones(n))),
    ):
        out, _, _ = arap.relax_arap(skewed, verts, edges, topo, tris,
                                   weights=w, **kwargs)
        check(name, float(np.abs(out - skewed).max()) == 0.0)

    half = np.zeros(n)
    half[: n // 2] = 1.0
    out, _, _ = arap.relax_arap(skewed, verts, edges, topo, tris,
                                iterations=4, pinned=half, weights=w)
    check("a pinned vertex stays exactly where it was",
          float(np.abs(out[: n // 2] - skewed[: n // 2]).max()) == 0.0
          and float(np.abs(out[n // 2:] - skewed[n // 2:]).max()) > 0.0)

    # 6. the degenerate inputs the stage is handed in real scenes
    out, _, _ = arap.relax_arap(skewed, verts, edges, topo,
                                np.zeros((0, 3), dtype=np.int32),
                                iterations=2, weights=w)
    check("a mesh with no triangles still relaxes",
          bool(np.isfinite(out).all())
          and float(np.abs(out - skewed).max()) > 0.0)
    out, _, _ = arap.relax_arap(skewed, verts, edges, topo, tris,
                                iterations=2, weights=None)
    check("uniform weights are an accepted substitute",
          bool(np.isfinite(out).all()))
    empty = np.zeros((0, 3))
    out, _, _ = arap.relax_arap(empty, empty, np.zeros((0, 2), dtype=np.int32),
                                Topology(0, np.zeros((0, 2), dtype=np.int32)),
                                tris, iterations=2)
    check("an empty mesh is not an error", len(out) == 0)

    # 7. inside the pipeline, on a garment over a body
    bverts, _, body_tris = _ball(0.40)
    body = meshdata.build_bvh(bverts, body_tris)
    gverts, gedges, gtris = _ball(0.46)
    springs_cfg = pipeline.FitSettings(iterations=2)
    arap_cfg = pipeline.FitSettings(iterations=2, relax_method="arap")
    sprung_pos, sprung_rep = pipeline.fit(gverts, gtris, gedges, body,
                                          springs_cfg)
    arap_fit, arap_rep = pipeline.fit(gverts, gtris, gedges, body, arap_cfg)
    check("the springs branch reports no ARAP fallbacks",
          sprung_rep.arap_fallbacks == 0)
    check("the pipeline runs the ARAP branch",
          bool(np.isfinite(arap_fit).all()),
          f"({arap_rep.arap_fallbacks} SVD fallbacks)")
    check("the two methods give different answers",
          float(np.abs(arap_fit - sprung_pos).max()) > 1e-9,
          f"({np.abs(arap_fit - sprung_pos).max() * 1000:.3f} mm apart)")
    check("ARAP still covers the body",
          arap_rep.projected > 0 and arap_rep.depenetrated >= 0,
          f"({arap_rep.projected} corrected, "
          f"{arap_rep.depenetrated} depenetrated)")

    # 8. what it costs at garment scale
    big, be, bt = sheet(120, 1.6)
    btopo = Topology(len(big), be)
    bw = arap.cotangent_weights(big, bt, be, len(big))
    bskew = big @ shear.T

    t = time.perf_counter()
    arap.cotangent_weights(big, bt, be, len(big))
    weights_ms = (time.perf_counter() - t) * 1000.0

    _, bwarm, _ = arap.relax_arap(bskew, big, be, btopo, bt, iterations=1,
                                  weights=bw)
    t = time.perf_counter()
    arap.relax_arap(bskew, big, be, btopo, bt, iterations=1, weights=bw)
    cold_ms = (time.perf_counter() - t) * 1000.0
    t = time.perf_counter()
    arap.relax_arap(bskew, big, be, btopo, bt, iterations=1, weights=bw,
                    warm=bwarm)
    warm_ms = (time.perf_counter() - t) * 1000.0
    t = time.perf_counter()
    relax.relax(bskew, big, be, btopo, 1, 0.5, 0.15, tris=bt)
    springs_ms = (time.perf_counter() - t) * 1000.0

    print(f"\ncost at {len(big)} vertices: {weights_ms:.1f} ms for the "
          f"weights once, then {cold_ms:.1f} ms a cold pass, {warm_ms:.1f} ms "
          f"warm, against {springs_ms:.1f} ms for the springs")
    check("a warm pass is cheaper than a cold one", warm_ms < cold_ms)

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
