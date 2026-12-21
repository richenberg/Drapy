"""Stage 5 - probes inside the faces, not only at the vertices.

Every other collision test in this addon asks the same question about a
**vertex**: how far is it from the skin, and on which side. That question has
a blind spot, and it is not a small one. A garment face is a flat sheet
stretched between three vertices, and nothing stops the body from coming
through the middle of that sheet while all three corners stay comfortably
outside. A wrist, a shin, a finger, the ridge of a shoulder blade: anything
narrower than the face it crosses goes through unnoticed, and no number of
extra iterations will find it, because the solver is never told to look.

The fix is to test points **inside** the face as well. The cost of testing
them everywhere would be absurd - a garment has roughly twice as many faces
as vertices, and a useful sampling of each is a dozen points or more - so the
work is spent only where it can pay:

* **Which faces.** A surface can only come through a sheet by crossing it, so
  the faces at risk are exactly the ones a body triangle intersects.
  `BVHTree.overlap` answers that for the whole mesh at once, and it is cheap:
  1.5 ms on a 48 thousand triangle garment against a body of the same size
  when nothing is crossing, 11 ms with 888 faces pierced.
* **How finely.** Each pierced face is subdivided in barycentric space, four
  children at a time, and a child is only opened if it is not already
  **proved** clear. A signed distance to a surface changes by at most one
  metre per metre travelled, so a probe that is clear by more than the child
  is wide proves the whole child is clear, and nothing else does. That bound
  is what makes the pruning safe rather than merely plausible.
* **Which faces deserve the search.** A pierced face with **every corner
  clear of the skin** is the blind spot itself, and finding how deep the
  thing in the middle goes is the whole job, so it is searched to the last
  level. A pierced face with **a corner already inside** is not hidden from
  anything: the vertex stages see it, ran first, and have pushed those
  corners out. All the probes add there is the push the middle of the face
  still wants, which four of them answer, so that face is not searched at
  all. Without that split, a face lying wholly within the skin has every cell
  of it reporting penetration, and the walk opens the entire tree on each to
  learn what its first probe already knew.

A probe that finds the body asks for one thing: *move me out to the margin,
along the body's normal*. Written against the three corners of the face that
is `n . (b . X) >= n . surface + want`, an ordinary one-sided position
constraint with barycentric coordinates `b` for its gradient, and the smallest
move that satisfies it gives each corner `b_k / (b . b)` of the correction.
At a centroid that is the whole correction for all three corners; at a probe
sitting in one corner it is the whole correction for that corner and nothing
for the other two, which is exactly right and is not what a plain barycentric
split would have done.

Where several probes want a say in the same vertex, the **largest** of their
corrections wins, not their average. Each is a floor and not a target - "at
least this far out" - so over-serving one is free, while averaging them serves
none. Averaging was measured and it is worse than useless here: on the fixture
in `test_probes.py` it stalls the solver, because a face that is mostly clear
drags the mean down below what its deepest spot asked for, every pass asks for
the same shortfall again, and the piece settles inside the skin for good.
"""

from __future__ import annotations

import numpy as np
from mathutils import Vector

from .meshdata import cached_bvh
from .project import face_backed


#: The whole triangle, as barycentric corners: three triples.
#:
#: Plain tuples of floats, and the walk below is plain arithmetic to match.
#: Every vector in here is three long, which is where numpy is all overhead and
#: no gain: written with `mean`, `@` and `norm` on 3-vectors this loop spent 60
#: of its 68 seconds on the fixture of `test_bust.py` inside numpy, against
#: 6 microseconds a probe of actual BVH query.
_WHOLE = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))

#: The midpoints of the three edges, each as a cell of no area at all.
#:
#: The subdivision below only ever samples the **centroid** of a cell, and a
#: centroid is strictly interior: no cell at any depth puts a probe on an edge
#: of the face. A bone crossing along an edge is therefore approached but
#: never reached, and the vertex stages are no help - they test the corners,
#: not the span between them. The midpoint is the one point of an edge that
#: both neighbouring faces agree on, so it is worth three probes to test it
#: outright. A cell of no area has radius zero and so never refines; it is
#: one probe and nothing more.
_EDGE_MIDS = tuple(
    (m, m, m)
    for m in ((0.5, 0.5, 0.0), (0.0, 0.5, 0.5), (0.5, 0.0, 0.5))
)


def _children(cell):
    """Split a barycentric triangle at its edge midpoints, into four.

    The middle child is handed back last so that a depth first walk opens the
    corners before it. Penetration that a centroid misses is usually near a
    corner, so that order finds it a probe or two sooner.
    """
    a, b, c = cell
    ab = ((a[0] + b[0]) * 0.5, (a[1] + b[1]) * 0.5, (a[2] + b[2]) * 0.5)
    bc = ((b[0] + c[0]) * 0.5, (b[1] + c[1]) * 0.5, (b[2] + c[2]) * 0.5)
    ca = ((c[0] + a[0]) * 0.5, (c[1] + a[1]) * 0.5, (c[2] + a[2]) * 0.5)
    return ((a, ab, ca), (ab, b, bc), (ca, bc, c), (ab, bc, ca))


def crossing_faces(positions: np.ndarray, tris: np.ndarray, bvh,
                   cache=None) -> np.ndarray:
    """Indices of the garment faces the body surface actually passes through.

    Exact for the case this module exists for. Two surfaces cannot pass
    through one another without their triangles intersecting, so a body that
    comes through the fabric always shows up here, however thin it is and
    however far its tip ends up from any garment vertex.

    What it does **not** report is a body that merely comes close to the
    inside of a face without crossing it. That is the same blind spot the
    vertex test has, and closing it would mean growing the body by the margin,
    which `overlap` cannot do. In practice the solver walks into the
    penetration over its iterations, the crossing is caught the moment it
    happens, and the face is pushed back out to the margin.
    """
    if len(tris) == 0 or len(positions) == 0:
        return np.zeros(0, dtype=np.int64)

    pairs = cached_bvh(cache, positions, tris).overlap(bvh)
    if not pairs:
        return np.zeros(0, dtype=np.int64)

    return np.unique(np.array([p[0] for p in pairs], dtype=np.int64))


def _corners_clear(bvh, positions, tri, margins, search_distance) -> bool:
    """Is every corner of this face clear of the skin?

    Three queries, against the dozens that hunting through a face costs, so it
    is worth asking before committing to the hunt.
    """
    for k in range(3):
        p = positions[tri[k]]
        loc, nrm, _, _ = bvh.find_nearest(Vector((p[0], p[1], p[2])), search_distance)
        if loc is None:
            continue
        signed = ((p[0] - loc[0]) * nrm[0] + (p[1] - loc[1]) * nrm[1]
                  + (p[2] - loc[2]) * nrm[2])
        if signed < margins[k]:
            return False
    return True


def probe_faces(
    positions: np.ndarray,
    tris: np.ndarray,
    bvh,
    margin,
    search_distance: float,
    strength: float = 1.0,
    levels: int = 3,
    require_face: bool = True,
    cache=None,
) -> tuple[np.ndarray, int, int]:
    """Push out the faces the body is coming through.

    `margin` may be a number or one value per vertex, exactly as in
    `depen.depenetrate`: a paired region - the bust - asks for more clearance
    than the rest of the piece, and the margin at a probe is the barycentric
    blend of the margins at the three corners.

    `levels` is how many times a pierced face may be split. 0 tests the
    centroid and the midpoints of the three edges and nothing else.

    **What a level buys is resolution.** The probes of level L sit about one
    face width over 2^L apart, so to find something of width w in a face of
    width W takes roughly `log2(W / w)` levels, and the solver's own
    iterations are worth about one more on top. Measured on the fixture in
    `test_probes.py`, a 20 mm bone end through a 100 mm face: levels 0 to 2
    all lift it 10.9 mm where 17 mm was needed and leave it coming through,
    level 3 lifts 14.2 mm and the pipeline clears it, level 4 clears it in a
    single pass at 17.3 mm, and level 5 adds 0.5 mm for three times the
    probes. Hence the default of 3.

    On a real garment the faces are usually smaller than the bones, and level
    0 would do; 3 is there for a coarse piece, and it is close to free because
    a level is only ever spent on a face that is pierced and not yet proved
    clear. On the 24 thousand vertex fixture of `test_perf.py` the whole fit
    takes 5.64 s with the stage off and 5.58 s at level 3, which is to say the
    difference is below the noise.

    `require_face` is the same open boundary guard the other stages use - see
    `project.face_backed`. A probe is a point like any other, and a body mesh
    cut off at the waist will happily report it as 30 cm deep.

    Returns `(positions, faces_corrected, probes_spent)`. The probe count is
    reported because it is the honest measure of what this stage cost.
    """
    out = positions.copy()
    if len(positions) == 0 or len(tris) == 0 or strength <= 0.0 or levels < 0:
        return out, 0, 0

    flagged = crossing_faces(positions, tris, bvh, cache=cache)
    if len(flagged) == 0:
        return out, 0, 0

    mg = np.broadcast_to(np.asarray(margin, dtype=np.float64), (len(positions),))

    # The winning correction per vertex, and how big it was.
    best = np.zeros_like(out)
    best_mag = np.zeros(len(out))
    corrected = 0
    probes = 0

    for face in flagged:
        i0, i1, i2 = (int(tris[face][0]), int(tris[face][1]), int(tris[face][2]))
        ax, ay, az = positions[i0]
        bx, by, bz = positions[i1]
        cx, cy, cz = positions[i2]
        m0, m1, m2 = float(mg[i0]), float(mg[i1]), float(mg[i2])

        # Which of the two jobs is this face? They want different effort.
        #
        # With **every corner clear of the skin** it is the blind spot, the
        # reason this module exists: something the vertex stages cannot see at
        # all is coming through the middle, and finding how deep it goes is
        # the whole point. Hunt for the deepest spot, however many levels that
        # takes. These faces are the rare ones.
        #
        # With **a corner already inside** there is nothing hidden left to
        # hunt for. The vertex stages can see this face perfectly well and
        # have already pushed those corners out; all the probes add is the
        # push the middle of the face still wants, and four probes say what
        # that is. Searching it as well finds nothing it did not already know.
        #
        # Measured on the bust fixture of `test_bust.py`, where the body
        # starts 97 mm through the cloth across the whole chest: the fit takes
        # 29.7 s with this split against 31.5 s without it, on a 7.0 s
        # baseline. A modest saving, and worth knowing why it is not a large
        # one. At the start of that fit not one crossed face has its corners
        # clear, so the split skips the search on all of them; but once the
        # vertex stages have pushed those corners out, the body is still
        # coming through between them, and four thousand faces an iteration
        # become genuine blind spot faces. Searching those is the work this
        # module exists to do, and it is most of the cost.
        deepen = _corners_clear(bvh, positions, (i0, i1, i2),
                                (m0, m1, m2), search_distance)

        hit = False

        # Starting a face that is not the blind spot at the last level leaves
        # it its four probes and no subdivision at all.
        stack = [(_WHOLE, 0 if deepen else levels)]
        stack.extend((mid, levels) for mid in _EDGE_MIDS)
        while stack:
            cell, level = stack.pop()
            t0, t1, t2 = cell
            u = (t0[0] + t1[0] + t2[0]) / 3.0
            v = (t0[1] + t1[1] + t2[1]) / 3.0
            w = (t0[2] + t1[2] + t2[2]) / 3.0
            px = u * ax + v * bx + w * cx
            py = u * ay + v * by + w * cy
            pz = u * az + v * bz + w * cz
            want = u * m0 + v * m1 + w * m2

            probes += 1
            loc, nrm, _, _ = bvh.find_nearest(Vector((px, py, pz)), search_distance)
            if loc is None:
                continue

            nx, ny, nz = nrm[0], nrm[1], nrm[2]
            signed = ((px - loc[0]) * nx + (py - loc[1]) * ny
                      + (pz - loc[2]) * nz)

            if level < levels:
                # Open this cell unless what it still has to say is smaller
                # than what it has already said. A signed distance moves by at
                # most one metre per metre, so nowhere in a cell of radius r
                # can it differ from the centre's reading by more than r, and
                # that one bound settles both directions:
                #
                # * **clear at the centre** by `gap`. Penetration can only be
                #   hiding in here if the body reaches closer than r, so a
                #   cell with `r <= gap` is *proved* clear and nothing weaker
                #   proves it.
                # * **penetrating at the centre.** Here the bound gives no
                #   proof worth having: refining can still find a spot up to r
                #   deeper, and r is often the same size as the depth already
                #   found. So keep looking, and let `deepen` above decide
                #   whether this face is worth looking through at all.
                #
                # Neither case is optional for a blind spot face. Drop the
                # first and the stage misses the thin bone it exists for; drop
                # the second and it finds the bone but stalls short of it,
                # because it asks for what its first probe saw, every
                # iteration, for ever.
                radius2 = 0.0
                for q0, q1, q2 in cell:
                    dx = q0 * ax + q1 * bx + q2 * cx - px
                    dy = q0 * ay + q1 * by + q2 * cy - py
                    dz = q0 * az + q1 * bz + q2 * cz - pz
                    d2 = dx * dx + dy * dy + dz * dz
                    if d2 > radius2:
                        radius2 = d2
                gap = signed - want
                if gap < 0.0 or gap * gap < radius2:
                    stack.extend((child, level + 1) for child in _children(cell))
                    continue

            if signed >= want:
                continue

            if require_face and not face_backed(
                bvh, np.array((px, py, pz)), np.array(loc),
                np.array((nx, ny, nz)), signed, search_distance,
            ):
                continue

            # Along the body's normal, the same direction and the same
            # target the vertex stages use, shared out as the smallest move
            # of the three corners that puts this probe at the margin.
            push = (want - signed) / (u * u + v * v + w * w)
            for k, share in ((i0, u), (i1, v), (i2, w)):
                mag = abs(share * push)
                if mag > best_mag[k]:
                    best_mag[k] = mag
                    best[k, 0] = share * push * nx
                    best[k, 1] = share * push * ny
                    best[k, 2] = share * push * nz
            hit = True

        if hit:
            corrected += 1

    moved = best_mag > 1e-12
    if moved.any():
        out[moved] += best[moved] * strength

    return out, corrected, probes
