"""Stage 2, rigidity.

In METATAILOR (`ResolveRigidityGroupsAndVerticesJob`, `rigidityConglomerate`)
the rigid vertices are not merely "frozen": they form connected **clusters**
that move as a rigid body. That is what lets a buckle or a plate of armour
follow the body *without deforming*.

Freezing the vertices would leave the rigid piece behind; leaving them free
would melt it. The right answer is a rigid fit (rotation + translation, no
scale) per cluster, the classic orthogonal Procrustes problem, solved by SVD
(the Kabsch algorithm).
"""

from __future__ import annotations

import numpy as np

from .meshdata import Topology


def find_groups(rigidity: np.ndarray, topo: Topology, threshold: float) -> list[np.ndarray]:
    """Connected components among the rigid vertices.

    Breadth first search over the CSR neighbourhood; each component is a
    cluster that will move as a single piece.
    """
    rigid = rigidity > threshold
    n = topo.n_verts
    seen = np.zeros(n, dtype=bool)
    groups: list[np.ndarray] = []

    offsets, neighbors = topo.offsets, topo.neighbors

    for start in np.nonzero(rigid)[0]:
        if seen[start]:
            continue
        stack = [int(start)]
        seen[start] = True
        comp = []
        while stack:
            v = stack.pop()
            comp.append(v)
            for k in range(offsets[v], offsets[v + 1]):
                u = int(neighbors[k])
                if rigid[u] and not seen[u]:
                    seen[u] = True
                    stack.append(u)
        if len(comp) >= 2:
            groups.append(np.array(comp, dtype=np.int32))

    return groups


def kabsch(src: np.ndarray, dst: np.ndarray, weights: np.ndarray | None = None):
    """Best **rigid** transform taking `src` to `dst`.

    Returns `(R, t)` with `dst ≈ src @ R.T + t`. No scale, and with a
    reflection correction: without it a degenerate configuration (points
    nearly collinear or coplanar) could produce a mirroring, turning the piece
    inside out.
    """
    if weights is None:
        w = np.ones(len(src))
    else:
        w = np.maximum(weights, 0.0)

    total = w.sum()
    if total <= 1e-12:
        return np.eye(3), np.zeros(3)

    w = w / total
    src_c = (src * w[:, None]).sum(axis=0)
    dst_c = (dst * w[:, None]).sum(axis=0)

    p = src - src_c
    q = dst - dst_c

    h = (p * w[:, None]).T @ q
    u, _, vt = np.linalg.svd(h)

    d = np.sign(np.linalg.det(vt.T @ u.T))
    corr = np.diag([1.0, 1.0, d])
    r = vt.T @ corr @ u.T

    t = dst_c - r @ src_c
    return r, t


def apply_rigidity(
    rest: np.ndarray,
    proposed: np.ndarray,
    groups: list[np.ndarray],
    rigidity: np.ndarray,
) -> np.ndarray:
    """Blends the per vertex result with the cluster's rigid motion.

    `rest` is the garment's original shape (the one that defines the form to
    preserve) and `proposed` is what the projection suggested.
    """
    if not groups:
        return proposed

    out = proposed.copy()

    for comp in groups:
        src = rest[comp]
        dst = proposed[comp]
        w = rigidity[comp]

        r, t = kabsch(src, dst, w)
        rigid_pos = src @ r.T + t

        # Where rigidity is 1 the pure rigid motion is used; where it is less,
        # it is blended back with the free proposal. That gives the smooth
        # transition at the edge of the group (the `RigidityHardEdgeFactor`).
        blend = np.clip(w, 0.0, 1.0)[:, None]
        out[comp] = rigid_pos * blend + dst * (1.0 - blend)

    return out
