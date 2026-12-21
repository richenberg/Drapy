"""Stage 3, alternative: as rigid as possible relaxation.

Sorkine and Alexa, *As-Rigid-As-Possible Surface Modeling* (2007), with the
local rotations of Sumner et al. (2007). An alternative to `relax.relax`, not a
replacement for it: the two are chosen between by a control, because the
springs carry measured behaviour that is not given up on an argument.

The energy is

    E = sum_i sum_{j in N(i)} w_ij * || (p_i - p_j) - R_i (q_i - q_j) ||^2

with `q` the rest shape and `R_i` a rotation per vertex. Minimising it
alternates two steps. The **local** step fixes positions and finds each `R_i`,
which is a Procrustes problem per vertex and is the same covariance and the
same rotation extraction `shapematch` already does, so both are imported from
there rather than written twice. The **global** step fixes the rotations and
solves for positions.

### No sparse solver, so the global step is a sweep

The global step's optimum is a weighted Laplacian system, and Blender ships
numpy without scipy, so there is nothing here to factor a sparse matrix with.
Written out per vertex the optimum is

    sum_j w_ij (p_i - p_j) = sum_j (w_ij / 2) (R_i + R_j) (q_i - q_j)

which rearranges into an update for `p_i` given its neighbours, and sweeping
that is Jacobi iteration on the same system. It converges slowly compared with
a direct solve, in the usual way: a Jacobi sweep kills a high frequency error
in a few passes and a low frequency one in as many passes as the mesh is wide.
That is not as bad here as it sounds, because this stage runs inside the fit's
own cycles and the projection keeps handing it a fresh, mostly local error.

### What it does differently from the springs

The springs hold two things, edge length inside a band and local curvature.
ARAP holds one thing, the rest shape of each one ring under a rotation, and
edge length and curvature both follow from that. The practical differences:

* ARAP has **no band**. The band is why the springs let cloth stretch on its
  way up over a relief, deliberately and only where it has to. ARAP asks for
  the rest shape back everywhere, at full strength, with the only give being
  how far a sweep travels.
* ARAP answers for **shear**, which the springs do not. That is the same thing
  `shapematch` buys, by a different route.

Which of those matters more is a measurement and not an opinion, and it is in
`test_arap.py` and in algorithm.md.
"""

from __future__ import annotations

import numpy as np

from . import relax
from .meshdata import Topology, vertex_normals
from .shapematch import SHELL_WEIGHT, covariances, rotations, segment_sums


def cotangent_weights(rest: np.ndarray, tris: np.ndarray, edges: np.ndarray,
                      n: int) -> np.ndarray:
    """The cotangent weight of each edge, from the rest shape.

    `w_ij = (cot a + cot b) / 2` over the triangles either side of the edge,
    where `a` and `b` are the angles facing it. These are the weights that make
    the energy's discretisation independent of how the mesh happens to be
    triangulated, which uniform weights are not: a long thin triangle counts as
    much as a fat one under uniform weights, and the mesh pulls towards
    whichever direction it happens to be denser in.

    **Clamped at zero.** An obtuse triangle gives a negative cotangent, and a
    negative weight in a Jacobi sweep is a vertex being pushed away from where
    the energy wants it, which does not converge. Clamping loses the exact
    discretisation on obtuse triangles and keeps the sweep stable, which is the
    right way round: this is a garment fitter and the mesh is whatever the
    user modelled.

    Returned per edge in the order `edges` gives, so the caller can index it
    alongside its own edge arrays.
    """
    if len(tris) == 0 or len(edges) == 0:
        return np.ones(len(edges))

    # An undirected edge keyed as one integer, so triangle corners can be
    # matched to edge rows with a sorted lookup instead of a dict.
    def key(a, b):
        lo = np.minimum(a, b).astype(np.int64)
        hi = np.maximum(a, b).astype(np.int64)
        return lo * n + hi

    edge_key = key(edges[:, 0], edges[:, 1])
    order = np.argsort(edge_key, kind="stable")
    sorted_key = edge_key[order]

    weights = np.zeros(len(edges))

    a, b, c = rest[tris[:, 0]], rest[tris[:, 1]], rest[tris[:, 2]]
    # Twice the area, which is the denominator of every cotangent here.
    double_area = np.linalg.norm(np.cross(b - a, c - a), axis=1)
    safe = np.maximum(double_area, 1e-18)

    # The angle at a corner faces the opposite edge, so each corner's
    # cotangent is a contribution to one edge of the triangle.
    corners = (
        (0, 1, 2),
        (1, 2, 0),
        (2, 0, 1),
    )
    for at, far0, far1 in corners:
        u = rest[tris[:, far0]] - rest[tris[:, at]]
        v = rest[tris[:, far1]] - rest[tris[:, at]]
        cot = np.sum(u * v, axis=1) / safe
        target = key(tris[:, far0], tris[:, far1])
        where = np.searchsorted(sorted_key, target)
        where = np.clip(where, 0, len(sorted_key) - 1)
        found = sorted_key[where] == target
        np.add.at(weights, order[where[found]], 0.5 * cot[found])

    return np.maximum(weights, 0.0)


def relax_arap(
    positions: np.ndarray,
    rest: np.ndarray,
    edges: np.ndarray,
    topo: Topology,
    tris: np.ndarray,
    iterations: int = 4,
    strength: float = 1.0,
    pinned: np.ndarray | None = None,
    weights: np.ndarray | None = None,
    limit_fold: bool = False,
    warm: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray | None, int]:
    """Alternate local rotations and global sweeps, `iterations` times.

    `pinned` (N,) in 0..1 is the same contract as `relax.relax`: 1.0 is
    immovable, and the rigid vertices arrive here so that this stage does not
    undo what the rigidity stage built.

    `weights` are the cotangent weights from `cotangent_weights`, computed once
    per fit from the rest shape. Passing `None` means uniform weights, which is
    what a mesh of equilateral triangles would give anyway.

    Returns `(positions, warm, fallbacks)`, with `warm` the rotations to hand
    back on the next call.
    """
    n = len(positions)
    if n == 0 or len(edges) == 0 or iterations <= 0 or strength <= 0.0:
        return positions, warm, 0

    pos = positions.copy()

    mobility = (np.ones(n) if pinned is None
                else np.clip(1.0 - pinned, 0.0, 1.0))

    # Both directions of every edge, which is what both steps sum over.
    src = np.concatenate([edges[:, 0], edges[:, 1]]).astype(np.int64)
    dst = np.concatenate([edges[:, 1], edges[:, 0]]).astype(np.int64)
    if weights is None:
        w = np.ones(len(src))
    else:
        w = np.concatenate([weights, weights])

    rest_edge = np.ascontiguousarray(rest[src] - rest[dst])
    w_total = np.maximum(np.bincount(src, weights=w, minlength=n), 1e-12)

    # The same shell term as shapematch, and for the same reason: a one ring of
    # a surface lies in a plane, so its covariance is singular and the rotation
    # cannot be extracted from it at all until the sheet is given its own
    # thickness. See `shapematch.rotations`.
    rest_normals = vertex_normals(rest, tris) if len(tris) else None
    spread = np.bincount(src, weights=w * np.sum(rest_edge * rest_edge, axis=1),
                         minlength=n) / w_total

    fallbacks = 0
    for _ in range(iterations):
        before = pos.copy() if (limit_fold and len(tris)) else None

        # --- local step: one rotation per vertex ---
        now_edge = np.ascontiguousarray(pos[src] - pos[dst])
        cov = covariances(src, rest_edge * w[:, None], now_edge, n)
        if rest_normals is not None:
            shell = (rest_normals[:, :, None]
                     * vertex_normals(pos, tris)[:, None, :])
            cov = cov + (SHELL_WEIGHT * spread)[:, None, None] * shell
        rot, broke = rotations(cov, spread, warm)
        warm = rot
        fallbacks += broke

        # --- global step: one Jacobi sweep ---
        # 0.5 (R_i + R_j) q_ij, the term that makes the two ends of an edge
        # agree about how it turned.
        turned = 0.5 * (np.einsum("eij,ej->ei", rot[src], rest_edge)
                        + np.einsum("eij,ej->ei", rot[dst], rest_edge))
        target = segment_sums(src, w[:, None] * (pos[dst] + turned), n)
        target = target / w_total[:, None]

        pos = pos + (target - pos) * strength * mobility[:, None]

        if before is not None:
            pos = relax.unflip(before, pos, tris)

    return pos, warm, fallbacks
