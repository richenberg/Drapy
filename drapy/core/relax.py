"""Stage 3: cloth relaxation.

Equivalent to `RunClothRelaxation` / `stretchStiffness` / `_bendingStiffness`.
After the projection the mesh is left with triangles stretched and bunched
up; here it is redistributed preserving the original edge length (stretch
stiffness) and the local curvature (bend stiffness).

Uses *Position Based Dynamics* style constraint projection, in Jacobi form
(all the corrections are accumulated and applied at once), which vectorises in
numpy, unlike Gauss-Seidel, which would need a Python loop.
"""

from __future__ import annotations

import numpy as np

from .meshdata import Topology


#: How many bisections the fold limit tries before giving up. Each one pulls
#: the flipped face's vertices half of the way back, so 4 passes leave the
#: correction at 1/16 of itself, undone in practice. More than that is
#: spending face normals to move 6% of nothing.
_FOLD_PASSES = 4


def _face_normals(pos: np.ndarray, tris: np.ndarray) -> np.ndarray:
    """Face normals, **not** normalised. The sign is what matters here, and
    skipping the square root is free: the dot product between two
    unnormalised normals has the same sign as between the normalised ones."""
    return np.cross(pos[tris[:, 1]] - pos[tris[:, 0]],
                    pos[tris[:, 2]] - pos[tris[:, 0]])


def unflip(prev: np.ndarray, new: np.ndarray, tris: np.ndarray) -> np.ndarray:
    """Undoes, by bisection, the part of the step that flipped a triangle.

    Dividing the Jacobi corrections by valence keeps the solver stable
    overall (see the warning above), but it does not stop the **local** case
    where the sum of the corrections arriving at a vertex carries it to the
    other side of its own triangle. The face turns inside out, the normal
    flips, and the bend constraint starts defending the wrong shape from
    there on.

    Measured on the bust fixture, 6 cycles: 310 faces flip during the steps
    and 43 end up flipped with respect to rest; with 20 relaxation iterations
    it is 1910 and the smallest area goes down to 1.7e-07.

    The idea of limiting the fold per step comes from
    `fit_cloth.py::fold_constraints` of cvELD ShellFitBrush (Land-Y,
    GPL-3.0-or-later). The form here is deliberately simpler: instead of a
    dihedral constraint between neighbouring faces, which needs the table of
    face pairs and a slack angle, the step is **checked** after the fact and
    undone where it flipped. It attacks the symptom, needs no table at all,
    and touches only the guilty vertices.
    """
    if tris is None or len(tris) == 0:
        return new

    n_prev = _face_normals(prev, tris)
    out = new

    for _ in range(_FOLD_PASSES):
        bad = np.einsum("ij,ij->i", n_prev, _face_normals(out, tris)) < 0.0
        if not bad.any():
            break
        if out is new:
            out = new.copy()
        touched = np.unique(tris[bad])
        out[touched] = 0.5 * (out[touched] + prev[touched])

    return out


def relax(
    positions: np.ndarray,
    rest: np.ndarray,
    edges: np.ndarray,
    topo: Topology,
    iterations: int,
    stretch_stiffness: float,
    bend_stiffness: float,
    pinned: np.ndarray | None = None,
    stretch_min: float = 1.0,
    stretch_max: float = 1.0,
    stretch_inner: float = 0.0,
    tris: np.ndarray | None = None,
    limit_fold: bool = False,
    bend_by_valence: bool = False,
) -> np.ndarray:
    """Relaxes the mesh keeping its original shape as the reference.

    `pinned` (N,) in 0..1 says how much each vertex resists being moved: 1.0
    is immovable. The rigid vertices come in here, so the relaxation does not
    undo what the rigidity stage built.

    `stretch_min`/`stretch_max` are the **admissible band** for the length of
    each edge, in multiples of rest, and `stretch_inner` the weak spring that
    acts inside it. The idea comes from `fit_cloth.py::edge_project` of cvELD
    ShellFitBrush (Land-Y, GPL-3.0-or-later), the idea only; the Jacobi
    formulation with `inv_count` below is local.

    Why: pulling every edge back to its exact rest length, every iteration,
    makes the spring fight the projection exactly where the cloth NEEDS to
    stretch to climb over a relief. Inside the band the length is free;
    outside it the correction is full, and that is what gives a **hard
    ceiling** on stretch that the weak spring on its own never gave.

    With `stretch_min = stretch_max = 1.0` and `stretch_inner = 0.0` the
    target is exact rest and this function reproduces the earlier version:
    that is how `test_band.py` measures the "stiff spring" configuration
    against the band.

    `limit_fold` (needs `tris`) keeps a step from flipping a triangle, see
    `unflip`. Off by default **in this function** so as not to change the
    behaviour of a caller that does not know about it; the `pipeline` turns
    it on.

    `bend_by_valence` divides the bend correction by the same valence the
    stretch correction is divided by. **Off by default, and the reason it
    exists is an asymmetry that was measured rather than designed.** The
    stretch correction has to be divided by valence or the Jacobi iteration
    diverges, which leaves it worth about a sixth of its error per pass; the
    bend correction below is applied whole. On a garment the projection has
    compressed, the two are pulling against each other and the bend wins, so
    the band's floor is crossed by two thirds to nine tenths of the edges and
    the garment loses a third to a half of its surface area with no edge
    anywhere near the band's ceiling. See `tests/test_area.py` and
    `docs/development.md`, "The diagnosis was wrong".

    **It was expected to be the middle of three answers and it measured as the
    worst of them. Do not turn it on.** It is kept, off, because it is the
    obvious thing to try next from the diagnosis above, the next person will
    think of it, and a flag plus these numbers answers them in a minute where
    reimplementing it costs an afternoon. Reproduce any of this with
    `tools/with_defaults.py`.

    Surface area kept, against the default relaxation:

    * sleeve 52.9% against 53.0%, collar 65.4% against 65.0%, the relief
      fixture 74.3% against 74.0%. It buys no cloth anywhere.
    * the pleat 65.1% against 67.6%, and the pleat's **depth 13.0% against
      27.3%**: it loses half of what shape survived.
    * the bust 150.7% against 136.1%, which on that fixture means more
      stretch, with both tails worse: the longest edge 6.18x against 4.88x and
      the shortest 0.066 against 0.134.

    Dropping the bend outright keeps far more cloth than either (166.5% on the
    bust, and +13 to +30 points of area on the cylinders) and has its own
    costs, written up in `docs/development.md` and `tests/test_area.py`.
    """
    pos = positions.copy()
    if iterations <= 0 or len(edges) == 0:
        return pos

    # Mobility: the inverse of "mass" in PBD.
    if pinned is None:
        mobility = np.ones(len(pos))
    else:
        mobility = np.clip(1.0 - pinned, 0.0, 1.0)

    rest_len = np.linalg.norm(rest[edges[:, 1]] - rest[edges[:, 0]], axis=1)
    # Degenerate edges impose no constraint.
    live = rest_len > 1e-9
    e0, e1 = edges[live, 0], edges[live, 1]
    rest_len = rest_len[live]

    w0 = mobility[e0]
    w1 = mobility[e1]
    wsum = w0 + w1
    movable = wsum > 1e-9

    # Local curvature of the original shape, for the bend constraint.
    rest_lap = rest - topo.neighbor_average(rest)

    # How many constraints touch each vertex. In a Jacobi relaxation the
    # corrections from every edge arrive at the same time; summing them
    # without dividing makes a valence 6 vertex get 6x the correction it
    # needs, and the solver diverges. Dividing by the count is what makes it
    # stable.
    constraint_count = np.zeros(len(pos))
    np.add.at(constraint_count, e0, 1.0)
    np.add.at(constraint_count, e1, 1.0)
    inv_count = 1.0 / np.maximum(constraint_count, 1.0)

    share0 = (w0 / np.where(wsum > 1e-9, wsum, 1.0))[:, None]
    share1 = (w1 / np.where(wsum > 1e-9, wsum, 1.0))[:, None]

    # Admissible band, already in metres per edge. `np.clip` with a minimum
    # above the maximum returns the maximum without warning, so the order is
    # guaranteed here: an inverted band would become a silent target, hard to
    # track down.
    lo = float(min(stretch_min, stretch_max))
    hi = float(max(stretch_min, stretch_max))
    band_lo = rest_len * lo
    band_hi = rest_len * hi
    inner = float(np.clip(stretch_inner, 0.0, 1.0))
    degenerate = abs(hi - lo) < 1e-9 and abs(lo - 1.0) < 1e-9

    fold_guard = limit_fold and tris is not None and len(tris) > 0

    for _ in range(iterations):
        # The snapshot from before the step. Only taken when the fold guard
        # is on: it is one (N,3) copy per iteration, and you do not pay for
        # what you do not use.
        before = pos.copy() if fold_guard else None

        # ---- stretch constraint (edge length) ----
        # The band holds even with the spring at zero: the stretch ceiling is
        # the band's, not the spring's. Only the degenerate band depends on
        # `stretch_stiffness`.
        if stretch_stiffness > 0.0 or not degenerate:
            delta = pos[e1] - pos[e0]
            length = np.linalg.norm(delta, axis=1)
            ok = length > 1e-9

            direction = np.zeros_like(delta)
            direction[ok] = delta[ok] / length[ok, None]

            # Target: today's length, if it fits in the band; the edge of the
            # band, if it went past; and, in both cases, a small nudge back
            # towards rest. Without the band (lo = hi = 1) this is exactly
            # `rest_len`, and nothing changes.
            if degenerate:
                target = rest_len
                stiff = stretch_stiffness
            else:
                target = np.clip(length, band_lo, band_hi)
                if inner > 0.0:
                    target = target + (rest_len - target) * inner
                # Authority per edge: an edge that left the band comes back at
                # FULL strength; one inside it feels only the user's weak
                # spring. Measured: with the user's strength (0.5) on the
                # excess as well, the band limits nothing, and the 99th
                # percentile of stretch went up from 1.88x to 2.34x instead of
                # down, because dividing by valence on top of that leaves the
                # correction at ~8% of the error per iteration. That
                # distinction is what turns the band into a ceiling.
                outside = (length < band_lo) | (length > band_hi)
                stiff = np.where(outside, 1.0, stretch_stiffness)[:, None]

            error = (length - target)[:, None] * direction * stiff

            corr = np.zeros_like(pos)
            apply = ok & movable

            np.add.at(corr, e0[apply], (error * share0)[apply])
            np.add.at(corr, e1[apply], (-error * share1)[apply])

            # The strength already went into `error`, per edge. What is left
            # here is the division by valence, which is what keeps the Jacobi
            # stable.
            pos += corr * inv_count[:, None]

        # ---- bend constraint (preserves the original curvature) ----
        if bend_stiffness > 0.0:
            lap = pos - topo.neighbor_average(pos)
            corr = (rest_lap - lap) * bend_stiffness
            if bend_by_valence:
                # The same division the stretch correction gets, for the same
                # reason it gets it. See the docstring: without it the two
                # constraints are not weighed on the same scale, and on
                # compressed cloth the undivided one decides the result.
                corr = corr * inv_count[:, None]
            pos += corr * mobility[:, None]

        # ---- fold limit: a step may not turn a triangle inside out ----
        # After both constraints, not between them: what matters is the whole
        # step. The bend may well fix what the stretch twisted, and undoing it
        # half way through would be charging for a defect that never came to
        # exist.
        if fold_guard:
            pos = unflip(before, pos, tris)

    return pos
