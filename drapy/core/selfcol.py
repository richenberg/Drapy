"""Stage 3b: self collision, the garment against itself.

Every collision test before this one asks about the garment and the **body**.
Nothing has ever asked whether the garment passes through itself, and a fitter
produces exactly the situation where it does: a collar folded over, a sleeve
head gathered into an armpit, a wrap front laid across a chest. The projection
pulls both layers at the same body, so both layers arrive at the same place,
and the result is two sheets of cloth occupying one shell.

### Detection is nearly free, which is why this is affordable

`BVHTree.overlap(tree, tree)` on the garment's own tree returns every pair of
triangles that intersect, for the whole mesh at once, and it does **not**
report a triangle against its own neighbours: measured on a clean sphere it
returns zero pairs, and on the same sphere folded over itself 832 pairs, every
one of them between triangles sharing no vertex at all. That is the expensive
half of self collision handed over for the price of one tree build. Pairs
sharing a vertex are filtered anyway, because nothing promises that behaviour.

### Resolution is vertex against triangle, and only that

Each intersecting pair is tested the two ways round: each corner of one
triangle against the plane and the interior of the other. A corner that lies
within `thickness` of the other triangle's plane, and projects inside the
triangle, is moved to the thickness along that triangle's normal, and the
triangle's three corners take the opposite half of the move distributed
barycentrically, exactly as in `probes.py`: corner `k` takes `b_k / (b . b)` of
it, so the point under the probe moves by the whole amount and no more.

### Which side is the right side: the rest shape says

The first version of this stage pushed each corner further out on **the side it
was already on**, which is what ordinary cloth repulsion does, and it made
things worse: on a sphere folded through itself the intersecting pairs went
from 170 to 484 over six passes and then sat there. The reason is not subtle in
hindsight. Repulsion on a pair that is merely close keeps it from crossing;
applied to a pair that has **already** crossed it drives the corner the rest of
the way through and out the far side, which is a new intersection with whatever
is over there.

So the side is read from the **rest shape**, which every stage already
receives, and in which the garment was not crossing itself: the sign of the
corner against the triangle's plane in the rest mesh is the side that corner
belongs on, and a corner found on the other side now is moved back through,
`thickness + depth` rather than `thickness - depth`. A pair that has not
crossed gets the plain repulsion, which is then doing its real job of keeping
the crossing from happening in the first place.

The one thing that breaks the reading is a triangle that has **inverted**
relative to its rest shape, since the sign is taken in the triangle's own
winding. `relax.unflip` is the stage that exists to prevent exactly that, and
it runs before this one.

**Edge against edge is not handled.** Two sheets can cross with no vertex of
either inside the other, like the bars of a cross, and this stage sees nothing.
That is the honest limit of it. It is also the less common case in a fitter,
where interpenetration comes from two layers being pulled flat onto the same
patch of body and the vertices of both end up well inside each other.

### Corrections are averaged, not maxed

`probes.py` takes the **largest** of the corrections wanting a given vertex,
because every one of them is the same demand, "at least this far out of the
body", and over-serving one is free. Here they are not the same demand: two
folds can want one vertex pushed in two different directions, and taking the
larger would answer one and ignore the other for good. So the corrections are
summed and divided by how many touched each vertex, which is the same Jacobi
form the relaxation uses, and the stage leans on running once per fit cycle to
make up for a single pass being partial.

### Where it runs, and what has the last word

After the relaxation and **before** depenetration and the probes. The body is
the hard constraint and the garment's own thickness is the soft one, so when
the two disagree the body stages run afterwards and win. Resolving self
collision last would push cloth back into the skin to keep two layers apart,
which is the wrong trade for a garment fitter and is not a judgement call: the
body is what the user can see through the fabric.
"""

from __future__ import annotations

import numpy as np

from .meshdata import cached_bvh


def _barycentric(p: np.ndarray, q0: np.ndarray, q1: np.ndarray,
                 q2: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Barycentric coordinates of `p` projected onto each triangle's plane.

    Returns `(b, usable)` with `b` of shape (M, 3) in corner order, and
    `usable` False where the triangle has no area to speak of, since a
    degenerate triangle has no interior to be inside.
    """
    v0 = q1 - q0
    v1 = q2 - q0
    v2 = p - q0
    d00 = np.sum(v0 * v0, axis=1)
    d01 = np.sum(v0 * v1, axis=1)
    d11 = np.sum(v1 * v1, axis=1)
    d20 = np.sum(v2 * v0, axis=1)
    d21 = np.sum(v2 * v1, axis=1)
    denom = d00 * d11 - d01 * d01
    usable = np.abs(denom) > 1e-20
    safe = np.where(usable, denom, 1.0)
    second = (d11 * d20 - d01 * d21) / safe
    third = (d00 * d21 - d01 * d20) / safe
    return (np.stack([1.0 - second - third, second, third], axis=1),
            usable & np.isfinite(second) & np.isfinite(third))


def find_pairs(positions: np.ndarray, tris: np.ndarray, cache=None) -> np.ndarray:
    """Pairs of garment triangles that intersect, sharing no vertex.

    Shape (P, 2). The tree is rebuilt here because the positions change every
    pass, which is the bulk of what this stage costs. `cache` is an optional
    `meshdata.TreeCache`, shared with `probes`: it returns the stored tree
    when the positions have not moved since it was built, and builds a new
    one when they have.
    """
    if len(tris) == 0:
        return np.zeros((0, 2), dtype=np.int64)
    bvh = cached_bvh(cache, positions, tris)
    pairs = bvh.overlap(bvh)
    if not pairs:
        return np.zeros((0, 2), dtype=np.int64)
    pairs = np.asarray(pairs, dtype=np.int64)

    # A triangle against itself, and either order of the same pair, say nothing
    # new. Keeping one order halves the work below.
    pairs = pairs[pairs[:, 0] < pairs[:, 1]]
    if not len(pairs):
        return np.zeros((0, 2), dtype=np.int64)

    # Neighbours are not a collision. `overlap` was measured not to report
    # them, but a stage that corrects positions must not depend on that.
    a, b = tris[pairs[:, 0]], tris[pairs[:, 1]]
    shares = np.zeros(len(pairs), dtype=bool)
    for i in range(3):
        for j in range(3):
            shares |= a[:, i] == b[:, j]
    return pairs[~shares]


def resolve(
    positions: np.ndarray,
    rest: np.ndarray,
    tris: np.ndarray,
    thickness: float = 0.002,
    strength: float = 1.0,
    pinned: np.ndarray | None = None,
    iterations: int = 1,
    cache=None,
) -> tuple[np.ndarray, int, int]:
    """Push the garment's own layers apart to `thickness` metres.

    `rest` is the shape the garment arrived in, and it is read for one thing
    only: which side of a triangle each corner belongs on. See the module
    docstring for why that cannot be read off the current positions.

    Returns `(positions, pairs, corrected)`: the pairs found on the **first**
    pass, which is the number worth reporting, and how many vertices were moved
    across all passes.

    A garment with nothing crossing is returned bit for bit, which matters:
    this runs on every cycle of every fit, and the usual case is that there is
    nothing to do.
    """
    n = len(positions)
    if n == 0 or len(tris) == 0 or thickness <= 0.0 or strength <= 0.0:
        return positions, 0, 0

    pos = positions
    mobility = (np.ones(n) if pinned is None
                else np.clip(1.0 - pinned, 0.0, 1.0))

    first_pairs = 0
    corrected = 0
    for step in range(max(iterations, 0)):
        pairs = find_pairs(pos, tris, cache=cache)
        if step == 0:
            first_pairs = len(pairs)
        if not len(pairs):
            break

        # Both ways round: each triangle's corners against the other's face.
        vert_tri = np.concatenate([pairs[:, 1], pairs[:, 0]])
        own_tri = np.concatenate([pairs[:, 0], pairs[:, 1]])
        # Three corners each, so the candidate list is 6 per pair.
        face = np.repeat(vert_tri, 3)
        vert = tris[np.repeat(own_tri, 3), np.tile([0, 1, 2], len(vert_tri))]

        q0 = pos[tris[face, 0]]
        q1 = pos[tris[face, 1]]
        q2 = pos[tris[face, 2]]
        normal = np.cross(q1 - q0, q2 - q0)
        length = np.linalg.norm(normal, axis=1)
        alive = length > 1e-18
        normal = normal / np.maximum(length, 1e-18)[:, None]

        p = pos[vert]
        signed = np.sum((p - q0) * normal, axis=1)

        bary, usable = _barycentric(p, q0, q1, q2)
        inside = usable & (bary >= -1e-9).all(axis=1)

        # The side this corner is on in the rest shape, which is the side it
        # belongs on. See the note in the module docstring: reading the side
        # off the current positions instead is what made the first version of
        # this stage drive crossings deeper.
        r0 = rest[tris[face, 0]]
        rest_normal = np.cross(rest[tris[face, 1]] - r0,
                               rest[tris[face, 2]] - r0)
        rest_signed = np.sum((rest[vert] - r0) * rest_normal, axis=1)
        # A corner that sat exactly on the plane at rest has no side to name,
        # so the current side is taken instead: it is the only reading there
        # is, and a sign of zero would leave the corner stuck for good.
        side = np.where(rest_signed != 0.0, np.sign(rest_signed),
                        np.where(signed >= 0.0, 1.0, -1.0))

        # Back through the triangle when crossed, out to the thickness when
        # not. `want` is signed along `side`, so one expression covers both.
        want = thickness - signed * side
        hit = alive & inside & (want > 0.0)
        if not hit.any():
            break

        push = (0.5 * want[hit] * side[hit] * strength)[:, None] * normal[hit]

        acc = np.zeros((n, 3))
        count = np.zeros(n)
        np.add.at(acc, vert[hit], push)
        np.add.at(count, vert[hit], 1.0)

        # The triangle takes the other half, barycentrically, so that the
        # point under the corner travels the whole way and no further.
        b = bary[hit]
        share = b / np.maximum(np.sum(b * b, axis=1), 1e-12)[:, None]
        for k in range(3):
            np.add.at(acc, tris[face[hit], k], -share[:, k, None] * push)
            np.add.at(count, tris[face[hit], k], 1.0)

        moving = count > 0
        corrected += int(moving.sum())
        pos = pos.copy() if pos is positions else pos
        pos[moving] += (acc[moving] / count[moving, None]
                        * mobility[moving, None])

    if pos is positions:
        return positions, first_pairs, 0
    return pos, first_pairs, corrected
