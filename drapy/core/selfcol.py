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

### Edge against edge, for the crossings the vertex test cannot see

Two sheets can cross with no vertex of either inside the other, like the bars
of a cross, and the test above sees nothing at all there: every corner of both
triangles is outside the other one. `overlap` still reports the pair, so the
crossing is known, only unanswerable.

So each reported pair also gets its nine edge pairs tested, closest point
against closest point, and the push goes along the line joining them, split
half and half and handed to the four endpoints by how far along each edge the
contact sits. The side is read from the rest shape by the same argument as
above, with the sign of `(q0 - p0) . (d1 x d2)` in place of the sign against a
plane: it says which way round the two edges pass each other, and a pair whose
sign has flipped has crossed.

**A pair is given to one test or the other, never both.** Where a corner is
inside the other triangle the vertex correction is the better conditioned one,
and running both on the same pair overshoots: on the sphere folded through
itself the two together leave 8 crossings where the vertex test alone reaches
zero, and the largest move goes from 0.66 mm to 2.53 mm. Giving the edge test
only the pairs the vertex test said nothing about leaves the sphere exactly as
it was, clears a pair of crossed bars that used to be untouchable, and takes the two
shell fixture from 334 crossings left to 325. It costs very little, because on
a real fold almost every pair is spoken for by the corners.

The control is *Edge against edge*, on by default, under *Self collision*.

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


def _closest_segment_points(p0: np.ndarray, p1: np.ndarray,
                            q0: np.ndarray, q1: np.ndarray):
    """Closest points of two segments, vectorised over (M, 3) arrays.

    Returns `(s, t, alive)`: the parameters along each segment, both clamped
    to 0..1, and False where either segment has no length to speak of.

    This is Ericson's `ClosestPtSegmentSegment` with the branches written as
    `np.where`. The order matters and is the whole reason for not solving the
    2x2 system and stopping there: clamping `s` into range changes where the
    closest point on the other segment is, so `t` is recomputed from the
    clamped `s`, clamped in turn, and `s` recomputed from that. Solving once
    and clamping both answers puts the closest point in the wrong place on
    every pair whose closest approach is at an end, which near a mesh border
    is most of them.

    Parallel segments have no single closest pair. They fall out as `s = 0`
    with `t` taken from it, which is a point of the shared minimum and all
    the stage needs: the push below is along the line joining the two
    points, and for parallel edges any point of that minimum names the same
    direction.
    """
    d1 = p1 - p0
    d2 = q1 - q0
    r = p0 - q0
    a = np.sum(d1 * d1, axis=1)
    e = np.sum(d2 * d2, axis=1)
    f = np.sum(d2 * r, axis=1)
    c = np.sum(d1 * r, axis=1)
    b = np.sum(d1 * d2, axis=1)

    alive = (a > 1e-24) & (e > 1e-24)
    a_safe = np.where(alive, a, 1.0)
    e_safe = np.where(alive, e, 1.0)

    denom = a_safe * e_safe - b * b
    # Parallel, or near enough that the division is noise: pick an end and
    # let the recomputation below find its partner.
    par = denom <= 1e-18 * a_safe * e_safe
    denom_safe = np.where(par, 1.0, denom)
    s = np.clip(np.where(par, 0.0, (b * f - c * e_safe) / denom_safe),
                0.0, 1.0)

    t = (b * s + f) / e_safe
    t_clamped = np.clip(t, 0.0, 1.0)
    # Only a clamped `t` invalidates `s`; recomputing it unconditionally
    # would be the same value anyway, so there is no branch here.
    s = np.clip((b * t_clamped - c) / a_safe, 0.0, 1.0)
    return s, t_clamped, alive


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


def _accumulate_edges(acc: np.ndarray, count: np.ndarray,
                      pos: np.ndarray, rest: np.ndarray, tris: np.ndarray,
                      pairs: np.ndarray, thickness: float,
                      strength: float) -> None:
    """Add the edge against edge corrections to the pass accumulator.

    Nine edge pairs per intersecting triangle pair, all of them at once. The
    push is along the line joining the two closest points, split half and
    half between the two edges, and each edge hands its half to its two
    endpoints weighted by where along it the contact sits: endpoint weights
    `1 - s` and `s`, divided by `(1 - s)^2 + s^2`, so the contact point
    itself travels the whole way and no further. That is the same rule the
    vertex against triangle half uses barycentrically, for the same reason.

    **Which way is apart is read from the rest shape**, exactly as above.
    The sign of `(q0 - p0) . (d1 x d2)` says which way round the two edges
    pass each other, it is defined for any pair that is not parallel, and in
    the rest shape the garment was not crossing itself. An edge pair whose
    sign has flipped has crossed, and is pushed `thickness + depth` back the
    way it came rather than `thickness - depth` further on.

    Parallel pairs are dropped rather than guessed at: the triple product is
    zero for them, so there is no side to read, and two parallel edges that
    are genuinely too close are a vertex against triangle case as well.

    An edge shared by two triangles appears once per triangle pair it takes
    part in. Nothing is done about that beyond the averaging the caller
    already does, which is the Jacobi form the rest of the stage uses.
    """
    if len(pairs) == 0:
        return

    # The three edges of each triangle, as index pairs into `tris`.
    corner_a = np.array([0, 1, 2])
    corner_b = np.array([1, 2, 0])
    # Nine combinations per pair: edge i of the first against edge j of the
    # second.
    i = np.repeat(np.arange(3), 3)
    j = np.tile(np.arange(3), 3)
    left = np.repeat(pairs[:, 0], 9)
    right = np.repeat(pairs[:, 1], 9)
    ii = np.tile(i, len(pairs))
    jj = np.tile(j, len(pairs))

    p0i = tris[left, corner_a[ii]]
    p1i = tris[left, corner_b[ii]]
    q0i = tris[right, corner_a[jj]]
    q1i = tris[right, corner_b[jj]]

    p0, p1 = pos[p0i], pos[p1i]
    q0, q1 = pos[q0i], pos[q1i]

    s, t, alive = _closest_segment_points(p0, p1, q0, q1)

    d1 = p1 - p0
    d2 = q1 - q0
    axis = np.cross(d1, d2)
    axis_len = np.linalg.norm(axis, axis=1)
    # Parallel, in units of the two edge lengths, so a long edge and a short
    # one are judged the same way.
    scale = (np.linalg.norm(d1, axis=1) * np.linalg.norm(d2, axis=1))
    skew = axis_len > 1e-9 * np.maximum(scale, 1e-12)
    axis = axis / np.maximum(axis_len, 1e-18)[:, None]

    rest_axis = np.cross(rest[p1i] - rest[p0i], rest[q1i] - rest[q0i])
    rest_signed = np.sum((rest[q0i] - rest[p0i]) * rest_axis, axis=1)

    contact_p = p0 + s[:, None] * d1
    contact_q = q0 + t[:, None] * d2
    signed = np.sum((contact_q - contact_p) * axis, axis=1)

    # A pair that was already parallel at rest has no side recorded. The
    # current side is the only reading there is, as for a corner that sat on
    # the plane.
    side = np.where(rest_signed != 0.0, np.sign(rest_signed),
                    np.where(signed >= 0.0, 1.0, -1.0))

    want = thickness - signed * side
    hit = alive & skew & (want > 0.0)
    if not hit.any():
        return

    push = (0.5 * want[hit] * side[hit] * strength)[:, None] * axis[hit]

    sh = s[hit]
    th = t[hit]
    # Each edge's half, spread over its two endpoints.
    wp = np.stack([1.0 - sh, sh], axis=1)
    wq = np.stack([1.0 - th, th], axis=1)
    wp = wp / np.maximum(np.sum(wp * wp, axis=1), 1e-12)[:, None]
    wq = wq / np.maximum(np.sum(wq * wq, axis=1), 1e-12)[:, None]

    # The first edge moves against the push, the second along it, so that
    # the gap between the contact points opens by the whole of `want`.
    np.add.at(acc, p0i[hit], -wp[:, 0, None] * push)
    np.add.at(acc, p1i[hit], -wp[:, 1, None] * push)
    np.add.at(acc, q0i[hit], wq[:, 0, None] * push)
    np.add.at(acc, q1i[hit], wq[:, 1, None] * push)
    for idx in (p0i, p1i, q0i, q1i):
        np.add.at(count, idx[hit], 1.0)


def resolve(
    positions: np.ndarray,
    rest: np.ndarray,
    tris: np.ndarray,
    thickness: float = 0.002,
    strength: float = 1.0,
    pinned: np.ndarray | None = None,
    iterations: int = 1,
    edges: bool = True,
    cache=None,
) -> tuple[np.ndarray, int, int]:
    """Push the garment's own layers apart to `thickness` metres.

    `rest` is the shape the garment arrived in, and it is read for one thing
    only: which side of a triangle each corner belongs on. See the module
    docstring for why that cannot be read off the current positions.

    `edges` adds the edge against edge test to the vertex against triangle
    one. Two sheets can cross with no vertex of either inside the other,
    like the bars of a cross, and the vertex test sees nothing at all there.
    Both tests feed one accumulator and one Jacobi update a pass.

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

        acc = np.zeros((n, 3))
        count = np.zeros(n)

        if hit.any():
            push = ((0.5 * want[hit] * side[hit] * strength)[:, None]
                    * normal[hit])
            np.add.at(acc, vert[hit], push)
            np.add.at(count, vert[hit], 1.0)

            # The triangle takes the other half, barycentrically, so that the
            # point under the corner travels the whole way and no further.
            b = bary[hit]
            share = b / np.maximum(np.sum(b * b, axis=1), 1e-12)[:, None]
            for k in range(3):
                np.add.at(acc, tris[face[hit], k], -share[:, k, None] * push)
                np.add.at(count, tris[face[hit], k], 1.0)

        if edges:
            # Only the pairs the vertex test could not see. Where a corner
            # is inside the other triangle the vertex correction is the
            # better conditioned one, and letting both speak for the same
            # pair overshoots: on the folded sphere the two together leave 8
            # crossings where the vertex test alone reaches zero, and the
            # largest move goes from 0.66 to 2.53 mm. Handing each pair to
            # one test or the other leaves zero and costs 0.66 mm, and the
            # crossed bars that the vertex test is blind to are still
            # cleared.
            if hit.any():
                pair_of = (np.arange(len(hit)) // 3) % len(pairs)
                spoken_for = np.zeros(len(pairs), dtype=bool)
                spoken_for[pair_of[hit]] = True
                blind = pairs[~spoken_for]
            else:
                blind = pairs
            _accumulate_edges(acc, count, pos, rest, tris, blind,
                              thickness, strength)

        moving = count > 0
        if not moving.any():
            break

        corrected += int(moving.sum())
        pos = pos.copy() if pos is positions else pos
        pos[moving] += (acc[moving] / count[moving, None]
                        * mobility[moving, None])

    if pos is positions:
        return positions, first_pairs, 0
    return pos, first_pairs, corrected
