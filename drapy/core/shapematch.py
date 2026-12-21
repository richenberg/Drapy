"""Stage 2b, overlapping shape matching.

Müller et al., *Meshless Deformations Based on Shape Matching* (2005), applied
to the whole garment instead of to painted clusters.

The rigidity stage fits one rigid transform per painted cluster, which is the
right answer for a buckle or a plate of armour: the user has said that piece of
geometry must not deform, and a single rotation and translation for the lot is
exactly that instruction. It says nothing about the rest of the garment, and
the rest of the garment is where the projection does its damage. Projection
moves every vertex towards the skin on its own, with no idea what its
neighbours are doing, so a sleeve arrives stretched in one place and sheared in
another.

Shape matching gives every vertex a **region**, itself plus its ring of
neighbours, and gives every region the best rigid transform taking its rest
shape to where it sits now. That transform predicts where each member ought to
be. A vertex belongs to as many regions as it has neighbours, so it collects
that many predictions and moves towards their average. The regions overlap by
construction, and the overlap is the coupling: one region on its own is free to
rotate anywhere, a sheet of overlapping ones has to agree with itself.

What it objects to that nothing else in the pipeline does is **shear**. Edge
length holds the sides of a triangle, curvature holds the angle between two
faces, and neither holds a square to being square. A sheared region has every
edge at its rest length and is still the wrong shape.

It does not replace the rigidity stage and does not try to. That one is an
instruction about specific geometry; this is a weak preference everywhere, and
where rigidity is painted this stage stands down in proportion, so the two
never pull on the same vertex at once.

Cost per pass on 24 thousand vertices with one ring regions, measured in
Blender's own numpy, each against the obvious way of writing it:

| part | this | the obvious way |
|---|---|---|
| rotations, warm started | 9.4 ms | 55.2 ms, batched SVD |
| covariance sums | 6.8 ms, nine column products | 42.4 ms, an outer product per pair |
| centroid and goal sums | 1.6 to 3.1 ms, `bincount` | 6.8 ms, `np.add.at` |

The last two lines are the same lesson: what costs is laying out a temporary
per pair, not the arithmetic over it.

Everything the rest shape fixes is worked out once per fit rather than per
pass, which was 60 of the 85 ms a pass cost before `prepare` existed. Building
the regions is 0.6 ms of that at one ring on 24 thousand vertices and 136 ms at
two, where the cost is `np.unique` over a million pairs rather than the walk.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .meshdata import Topology, vertex_normals


def build_regions(topo: Topology, rings: int = 1) -> tuple[np.ndarray, np.ndarray]:
    """One region per vertex: itself plus everything within `rings` edges.

    Returns `(region, member)`, two flat arrays of equal length listing every
    (region, vertex) pair. Flat rather than a list of arrays because every sum
    in this module is a segment sum over those pairs, and a segment sum over a
    flat pair list is a handful of `bincount` calls instead of a Python loop
    over regions.

    A vertex of valence 6 is a member of 7 regions at one ring, so it ends up
    with 7 opinions about where it should be. The disagreement between them is
    what carries shape across the mesh.
    """
    n = topo.n_verts
    if n == 0 or len(topo.neighbors) == 0:
        ident = np.arange(n, dtype=np.int32)
        return ident, ident

    counts = np.diff(topo.offsets)
    region = np.concatenate([
        np.arange(n, dtype=np.int32),
        np.repeat(np.arange(n, dtype=np.int32), counts),
    ])
    member = np.concatenate([np.arange(n, dtype=np.int32), topo.neighbors])

    for _ in range(max(0, rings - 1)):
        region, member = _grow(topo, region, member, n)

    return region, member


def _grow(topo: Topology, region: np.ndarray, member: np.ndarray,
          n: int) -> tuple[np.ndarray, np.ndarray]:
    """Add every neighbour of every member to the region that holds it.

    The ranges `offsets[m] .. offsets[m + 1]` have different lengths per
    member, so they are laid out by arithmetic rather than by a loop: repeat
    each start by its own count, then subtract the running start of each run
    from a plain arange. Duplicates are unavoidable, since a composition visits
    the same vertex from several directions, and they are removed by sorting
    the pairs as single integers.
    """
    counts = np.diff(topo.offsets)[member]
    total = int(counts.sum())
    if total == 0:
        return region, member

    starts = np.repeat(topo.offsets[member], counts)
    run_start = np.repeat(np.cumsum(counts) - counts, counts)
    picked = topo.neighbors[starts + (np.arange(total) - run_start)]

    region = np.concatenate([region, np.repeat(region, counts)])
    member = np.concatenate([member, picked])

    key = np.unique(region.astype(np.int64) * n + member)
    return (key // n).astype(np.int32), (key % n).astype(np.int32)


def segment_sums(idx: np.ndarray, values: np.ndarray, n: int) -> np.ndarray:
    """Sum `values` into `n` buckets named by `idx`, one `bincount` a column.

    Measured against `np.add.at`, which is the obvious way to write it: 3.3 ms
    against 15.2 ms for (N,3,3) values over 24 thousand buckets with seven
    entries each, 0.9 against 6.8 for (N,3). The answers agree to the last bit.
    """
    flat = np.ascontiguousarray(values).reshape(len(values), -1)
    out = np.empty((flat.shape[1], n), dtype=np.float64)
    for c in range(flat.shape[1]):
        out[c] = np.bincount(idx, weights=flat[:, c], minlength=n)
    return out.T.reshape((n,) + values.shape[1:])


def covariances(region: np.ndarray, a: np.ndarray, b: np.ndarray,
                n: int) -> np.ndarray:
    """Per region sum of the outer products `a b^T`, without building them.

    Writing it the obvious way, `segment_sums(region, a[:, :, None] *
    b[:, None, :], n)`, allocates a 3x3 matrix per pair before summing any of
    them: on 24 thousand vertices that is 1.5 million floats laid out and
    thrown away every pass, and it measured 42.4 ms against 6.8 ms for doing
    the nine column products one at a time. Same answers to the last bit.
    """
    out = np.empty((9, n), dtype=np.float64)
    k = 0
    for i in range(3):
        for j in range(3):
            out[k] = np.bincount(region, weights=a[:, i] * b[:, j], minlength=n)
            k += 1
    return out.T.reshape(n, 3, 3)


#: Weight of the shell term, as a fraction of the region's in plane spread.
#: It only has to lift the covariance off being singular, so the value barely
#: matters: 0.25 and 2.0 give rotations agreeing to 1e-13 on a flat sheet.
SHELL_WEIGHT = 0.5

#: Newton steps from cold, and from a previous answer. Eight cold lands on the
#: SVD answer to 8e-16 on a flat sheet; five only gets to 4e-05 and is not much
#: cheaper, so there is no reason to stop early.
NEWTON_COLD = 8
NEWTON_WARM = 1


def rotations(cov: np.ndarray, spread: np.ndarray,
              warm: np.ndarray | None = None) -> tuple[np.ndarray, int]:
    """The rigid rotation of each region, by Newton iteration on the covariance.

    `R <- (R + R^-T) / 2` converges to the orthogonal factor of the polar
    decomposition. Three things have to be right or it does not work at all,
    and each one was got wrong first:

    * **The covariance of a surface region is singular.** A garment is a sheet,
      so a one ring sits in a plane and its covariance has rank 2, determinant
      exactly 0, and no inverse at all. An epsilon on the diagonal does not
      rescue it: at the scale of a garment's edge lengths the epsilon has to be
      so large to matter that it is no longer a small perturbation. What works
      is giving the region the thickness it actually has, by pairing the rest
      normal with the current one, which says the sheet's out of plane
      direction maps to the sheet's out of plane direction. That is the shell
      term, and without it `np.linalg.inv` raises on the first step for every
      vertex of a flat sheet and a curved one alike.
    * **The iteration has to start in range.** On a garment the singular values
      are the square of an edge length, around 1e-6, so `R^-T` comes back
      around 1e+6, the first step overshoots by that much, and eight steps are
      nowhere near enough to walk back. Dividing the covariance by the
      region's spread puts the singular values near 1 and the iteration
      converges in the eight steps it should.
    * **The polar factor is the transpose of the rotation wanted here.** The
      factor of `cov` is `U V^T`; Kabsch, and `rigidity.kabsch` with it, wants
      `V U^T`. Getting this wrong is not loud: it returns a perfectly
      orthogonal matrix that rotates the wrong way, and the solver merely
      settles somewhere unhelpful.

    Warm starting is the situation rather than a trick. The stage runs again on
    a mesh that barely moved, so the previous rotation is nearly the answer,
    and one step of a quadratically convergent iteration from nearly the answer
    is the answer: 1e-15 from the SVD, at 9.4 ms against 55.2 ms for the batched
    SVD on 24 thousand regions.

    Returns `(R, fallbacks)`. Anything the iteration cannot do, a region with
    no spread at all or a covariance that still went non finite, is handed to
    an SVD, and `fallbacks` counts them so that "rare" carries a number.
    """
    n = len(cov)
    if n == 0:
        return np.zeros((0, 3, 3)), 0

    scale = np.maximum(spread, 1e-30)
    start = np.swapaxes(cov, 1, 2) / scale[:, None, None]

    usable = np.isfinite(start).all(axis=(1, 2)) & (spread > 1e-24)
    out = np.empty((n, 3, 3), dtype=np.float64)

    if usable.any():
        r = start[usable] if warm is None else warm[usable]
        steps = NEWTON_COLD if warm is None else NEWTON_WARM
        for _ in range(steps):
            with np.errstate(all="ignore"):
                try:
                    inv = np.linalg.inv(np.swapaxes(r, 1, 2))
                except np.linalg.LinAlgError:
                    # One singular matrix in the batch takes the whole call
                    # down, so the batch is redone one at a time only here.
                    inv = _inv_each(np.swapaxes(r, 1, 2))
            r = 0.5 * (r + inv)
        out[usable] = r

    broke = ~usable | ~np.isfinite(out).all(axis=(1, 2))
    if broke.any():
        out[broke] = _svd_rotation(cov[broke])

    return out, int(broke.sum())


def _inv_each(mats: np.ndarray) -> np.ndarray:
    """Inverse per matrix, leaving a singular one as non finite to be caught."""
    out = np.empty_like(mats)
    for i in range(len(mats)):
        try:
            out[i] = np.linalg.inv(mats[i])
        except np.linalg.LinAlgError:
            out[i] = np.inf
    return out


def _svd_rotation(cov: np.ndarray) -> np.ndarray:
    """`V U^T` with the reflection corrected, the same convention as Kabsch.

    Without the correction a flattened or reflected region yields a matrix of
    determinant -1, which turns that patch of cloth inside out.
    """
    if len(cov) == 0:
        return cov
    u, _, vt = np.linalg.svd(cov)
    v = np.swapaxes(vt, 1, 2)
    d = np.sign(np.linalg.det(v @ np.swapaxes(u, 1, 2)))
    d[d == 0.0] = 1.0
    v = v.copy()
    v[:, :, 2] *= d[:, None]
    return v @ np.swapaxes(u, 1, 2)


@dataclass
class Regions:
    """Everything about the rest shape, worked out once and kept.

    The rest shape does not change during a fit, so its region membership, its
    centroids, the offset of each member from its own centroid, each region's
    spread and the rest normals are all constants. Recomputing them per call
    cost 60 of the 85 ms a pass took before this existed, on 14 thousand
    vertices, which was most of the stage.
    """

    region: np.ndarray
    member: np.ndarray
    counts_region: np.ndarray
    counts_member: np.ndarray
    offsets: np.ndarray
    spread: np.ndarray
    rest_normals: np.ndarray


def prepare(rest: np.ndarray, topo: Topology, tris: np.ndarray,
            rings: int = 1) -> Regions:
    """Build the regions and everything the rest shape fixes for good."""
    n = len(rest)
    region, member = build_regions(topo, rings)
    counts_region = np.maximum(np.bincount(region, minlength=n), 1)[:, None]
    counts_member = np.maximum(np.bincount(member, minlength=n), 1)[:, None]

    rest_centre = segment_sums(region, rest[member], n) / counts_region
    offsets = np.ascontiguousarray(rest[member] - rest_centre[region])
    spread = np.bincount(region, weights=np.sum(offsets * offsets, axis=1),
                         minlength=n) / counts_region[:, 0]

    return Regions(
        region=region,
        member=member,
        counts_region=counts_region,
        counts_member=counts_member,
        offsets=offsets,
        spread=spread,
        rest_normals=vertex_normals(rest, tris),
    )


def match(
    prepared: Regions,
    positions: np.ndarray,
    tris: np.ndarray,
    strength: float = 0.5,
    iterations: int = 1,
    weights: np.ndarray | None = None,
    warm: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray | None, int, float]:
    """Pull every region back towards its rest shape, and the mesh with it.

    `weights` scales how much each vertex listens, and is where rigidity gets
    out of the way: pass `1 - rigidity` and a painted cluster keeps whatever
    the rigidity stage decided for it.

    Returns `(positions, warm, fallbacks, max_move)`. `warm` is the rotation
    set, to be handed back on the next call.

    The current normals are computed once per call rather than once per pass.
    They only orient the shell term, which exists to keep a matrix invertible
    rather than to decide anything, and the mesh moves very little inside one
    call.
    """
    n = len(positions)
    if (n == 0 or len(prepared.region) == 0 or iterations <= 0
            or strength <= 0.0):
        return positions, warm, 0, 0.0

    region, member = prepared.region, prepared.member
    offsets, spread = prepared.offsets, prepared.spread

    shell = (prepared.rest_normals[:, :, None]
             * vertex_normals(positions, tris)[:, None, :])
    shell = shell * (SHELL_WEIGHT * spread)[:, None, None]

    out = positions.copy()
    start = positions
    fallbacks = 0

    for _ in range(iterations):
        now_centre = segment_sums(region, out[member], n) / prepared.counts_region
        moved = np.ascontiguousarray(out[member] - now_centre[region])

        cov = covariances(region, offsets, moved, n) + shell

        rot, broke = rotations(cov, spread, warm)
        warm = rot
        fallbacks += broke

        goal = now_centre[region] + np.einsum("rij,rj->ri", rot[region], offsets)
        average = segment_sums(member, goal, n) / prepared.counts_member

        delta = (average - out) * strength
        if weights is not None:
            delta = delta * np.clip(weights, 0.0, 1.0)[:, None]
        out += delta

    max_move = float(np.linalg.norm(out - start, axis=1).max()) if n else 0.0
    return out, warm, fallbacks, max_move
