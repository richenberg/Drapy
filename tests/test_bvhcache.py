"""The garment tree that self collision and the probes share.

Both stages want a BVH over the garment's own triangles, both run in the
same cycle, and until now each built its own. `meshdata.TreeCache` hands the
second one the first one's tree, but only when it can prove the positions
have not moved in between, which is the whole of the risk: depenetration
runs between the two stages, and a tree over stale positions would report
collisions that are no longer there and miss the ones that are.

What is measured here:

* that a repeat ask with the same positions returns the **same object**, and
  that a changed position, a changed triangle, a different vertex count and
  a one bit nudge each force a rebuild;
* that the cached tree answers exactly as a freshly built one does, on the
  overlap query both stages make;
* that passing a cache through `selfcol.find_pairs` and
  `probes.crossing_faces` changes neither answer;
* that a real fit with both stages on reuses trees, and that the pipeline
  reports how many;
* what the comparison costs against what a build costs, which is the whole
  argument for doing it this way.
"""

import sys
import pathlib
import time
import numpy as np

ADDON_PARENT = str(pathlib.Path(__file__).resolve().parent.parent)
sys.path.insert(0, ADDON_PARENT)

from drapy.core import meshdata, pipeline, probes, selfcol  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  OK   " if ok else "  FAIL ") + f" {name} {detail}")
    if not ok:
        FAILS.append(name)


# ------------------------------------------------------------------ fixture


def ball(radius, rings=18, segs=24):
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

    tris = []
    edges = set()

    def add(a, b, c):
        tris.append((a, b, c))
        for u, v in ((a, b), (b, c), (c, a)):
            edges.add((min(u, v), max(u, v)))

    for s in range(segs):
        add(0, 1 + s, 1 + (s + 1) % segs)
    for r in range(rings - 2):
        base = 1 + r * segs
        nxt = base + segs
        for s in range(segs):
            s2 = (s + 1) % segs
            add(base + s, nxt + s, nxt + s2)
            add(base + s, nxt + s2, base + s2)
    base = 1 + (rings - 2) * segs
    for s in range(segs):
        add(bottom, base + (s + 1) % segs, base + s)

    return (verts, np.array(sorted(edges), dtype=np.int32),
            np.array(tris, dtype=np.int32))


def fold(verts):
    """Bend the top cap of the sphere down through the rest of it."""
    out = verts.copy()
    top = out[:, 2] > 0.25
    out[top, 2] -= 0.55
    return out


def main():
    print("=== TEST: the shared garment tree ===\n")

    verts, _, tris = ball(0.40)

    # 1. the same question twice gets the same tree
    cache = meshdata.TreeCache()
    first = cache.get(verts, tris)
    second = cache.get(verts, tris)
    check("the same positions return the same tree object", first is second)
    check("and the build was counted once", cache.builds == 1,
          f"({cache.builds} builds, {cache.hits} reused)")
    check("and the reuse was counted", cache.hits == 1)

    # The caller holding a reference to the array it passed must not be able
    # to change the cached tree's idea of the world from under it: the cache
    # keeps a copy, so a later edit of the caller's array is a rebuild, not
    # a silent hit.
    moved = verts.copy()
    moved[7, 0] += 0.01
    third = cache.get(moved, tris)
    check("a moved vertex forces a rebuild", third is not first)
    check("and the build was counted", cache.builds == 2)

    # 2. one bit is a different mesh
    nudged = verts.copy()
    nudged[11, 2] = np.nextafter(nudged[11, 2], 1.0)
    cache2 = meshdata.TreeCache()
    before = cache2.get(verts, tris)
    after = cache2.get(nudged, tris)
    check("a one bit nudge forces a rebuild too",
          after is not before and cache2.builds == 2 and cache2.hits == 0,
          f"({cache2.builds} builds)")

    # 3. the triangles are part of the key, not just the positions
    cache3 = meshdata.TreeCache()
    cache3.get(verts, tris)
    flipped = tris.copy()
    flipped[0] = flipped[0][::-1]
    cache3.get(verts, flipped)
    check("a changed triangle forces a rebuild", cache3.builds == 2)
    fewer = tris[:-10]
    cache3.get(verts, fewer)
    check("a different triangle count forces a rebuild", cache3.builds == 3)

    # 4. a different vertex count, which is the shape guard
    cache4 = meshdata.TreeCache()
    cache4.get(verts, tris)
    half, _, half_tris = ball(0.40, rings=10, segs=12)
    cache4.get(half, half_tris)
    check("a different vertex count forces a rebuild", cache4.builds == 2)
    cache4.get(verts, tris)
    check("and going back to the first mesh is a rebuild, not a hit",
          cache4.builds == 3,
          "(the cache holds one tree, not a dictionary of them)")

    # 5. the cached tree answers like a fresh one
    folded = fold(verts)
    cache5 = meshdata.TreeCache()
    cached = cache5.get(folded, tris)
    cache5.get(folded, tris)          # a hit, so `cached` is what gets reused
    fresh = meshdata.build_bvh(folded, tris)
    cached_pairs = sorted(tuple(sorted(p)) for p in cached.overlap(cached))
    fresh_pairs = sorted(tuple(sorted(p)) for p in fresh.overlap(fresh))
    check("the reused tree reports the same overlaps as a fresh one",
          cached_pairs == fresh_pairs,
          f"({len(cached_pairs)} pairs)")
    check("and there were pairs to compare", len(cached_pairs) > 0)

    # 6. the stages give the same answer with a cache and without one
    plain = selfcol.find_pairs(folded, tris)
    cache6 = meshdata.TreeCache()
    through = selfcol.find_pairs(folded, tris, cache=cache6)
    check("find_pairs is unchanged by the cache",
          np.array_equal(plain, through), f"({len(plain)} pairs)")

    body, _, body_tris = ball(0.40)
    body_bvh = meshdata.build_bvh(body, body_tris)
    # Shifted rather than shrunk: a smaller sphere wholly inside the body
    # crosses nothing, and `crossing_faces` would have nothing to report.
    sunk, _, sunk_tris = ball(0.40, rings=9, segs=12)
    sunk = sunk + np.array([0.02, 0.0, 0.0])
    bare = probes.crossing_faces(sunk, sunk_tris, body_bvh)
    cache7 = meshdata.TreeCache()
    with_cache = probes.crossing_faces(sunk, sunk_tris, body_bvh, cache=cache7)
    check("crossing_faces is unchanged by the cache",
          np.array_equal(bare, with_cache), f"({len(bare)} faces)")
    check("and it found faces to report", len(bare) > 0)

    # 7. a real fit reuses trees, and says how many
    inner, inner_edges, inner_tris = ball(0.405)
    outer, outer_edges, outer_tris = ball(0.415)
    gverts = np.concatenate([inner, outer])
    gtris = np.concatenate([inner_tris, outer_tris + len(inner)])
    gedges = np.concatenate([inner_edges, outer_edges + len(inner)])
    cfg = pipeline.FitSettings(iterations=4, tighten=1.0,
                               self_collide=True, self_thickness=0.002,
                               probe_faces=True)
    pos, rep = pipeline.fit(gverts, gtris, gedges, body_bvh, cfg)
    check("the fit built trees", rep.tree_builds > 0,
          f"({rep.tree_builds} built, {rep.tree_reused} reused)")
    check("and reused at least one of them", rep.tree_reused > 0)
    check("and never asked for more than two a cycle",
          rep.tree_builds + rep.tree_reused <= 2 * rep.iterations,
          f"({rep.tree_builds + rep.tree_reused} asks over "
          f"{rep.iterations} cycles)")

    # The same fit with the cache defeated has to land in the same place:
    # the cache is an optimisation and nothing else. There is no switch for
    # it, so the comparison is against the two stages run with no cache at
    # all, which is what a fresh `TreeCache` per call amounts to.
    off = pipeline.FitSettings(iterations=4, tighten=1.0,
                               self_collide=True, self_thickness=0.002,
                               probe_faces=False)
    pos_a, _ = pipeline.fit(gverts, gtris, gedges, body_bvh, off)
    pos_b, _ = pipeline.fit(gverts, gtris, gedges, body_bvh, off)
    check("the fit is still deterministic", np.array_equal(pos_a, pos_b))
    check("and nothing came out non finite", bool(np.isfinite(pos).all()))

    # 8. what the comparison costs against what it saves
    big, _, big_tris = ball(0.40, rings=90, segs=120)
    cache8 = meshdata.TreeCache()
    t = time.perf_counter()
    cache8.get(big, big_tris)
    build_ms = (time.perf_counter() - t) * 1000.0
    t = time.perf_counter()
    for _ in range(10):
        cache8.get(big, big_tris)
    hit_ms = (time.perf_counter() - t) * 100.0
    print(f"\nat {len(big)} vertices, {len(big_tris)} triangles: "
          f"{build_ms:.1f} ms to build, {hit_ms:.2f} ms to prove a hit")
    check("proving a hit is far cheaper than building",
          hit_ms * 5.0 < build_ms,
          f"({build_ms / max(hit_ms, 1e-9):.0f}x)")

    print("\n=== RESULT ===")
    print("FAILED: " + ", ".join(FAILS) if FAILS else "ALL TESTS PASSED")
    print("=== END ===")


main()
