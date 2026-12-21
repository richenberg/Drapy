"""Pose warp: write the fitted garment back into the rest pose.

When the rig's rest pose **already is** the A-pose and the garment came in
T-pose, going to the rest pose solves nothing: the mismatch is in the mesh,
not in the pose. The way round is the reverse: pose the body **temporarily**
in the garment's pose, fit and transfer weights there, and then undo in the
mesh the deformation the skeleton would apply, so that the stored mesh is the
rest pose one.

It is that last step that is missing from a "quick rig" done by hand: without
it the piece looks right on screen, but the stored mesh is still in T-pose,
and as soon as the skeleton goes back to rest the garment opens its arms
again.

The maths, for a linear deformation (LBS) like the Armature modifier's:

    v_deformed = ( Σ_j w_j · pose_j · rest_j⁻¹ ) · v

Calling that sum `M`, we want the mesh `v'` that, deformed by the temporary
pose, comes out as the already fitted piece `v_fit`:

    M · v' = v_fit   ⟹   v' = M⁻¹ · v_fit
"""

from __future__ import annotations

import numpy as np

EPS = 1e-9


def skin_matrices(pose_mats: np.ndarray, rest_mats: np.ndarray) -> np.ndarray:
    """`M_j = pose_j @ rest_j⁻¹`, in skeleton space.

    `pose_mats` and `rest_mats` are (B,4,4): `pose_bone.matrix` and
    `bone.matrix_local`, both in skeleton space.
    """
    return pose_mats @ np.linalg.inv(rest_mats)


def change_space(mats: np.ndarray, pre: np.ndarray, post: np.ndarray) -> np.ndarray:
    """Takes matrices from one space to another: `post @ M @ pre`.

    To leave skeleton space and enter the garment's local space:
    `pre = skeleton⁻¹ @ garment`, `post = garment⁻¹ @ skeleton`.
    """
    return post @ mats @ pre


def blend(weights: np.ndarray, mats: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Linear blend per vertex: `Σ_j w_ij M_j`, with normalised weights.

    Returns `(mats_per_vertex (N,4,4), valid (N,) bool)`. A vertex with no
    weight at all is not deformed by the modifier, so it comes out invalid,
    and the caller should leave it where it is instead of applying a
    degenerate matrix.
    """
    totals = weights.sum(axis=1)
    valid = totals > EPS
    norm = np.zeros_like(weights)
    norm[valid] = weights[valid] / totals[valid, None]
    return np.einsum("ij,jkl->ikl", norm, mats), valid


def unskin(verts: np.ndarray, mats: np.ndarray, valid: np.ndarray) -> tuple[np.ndarray, int]:
    """Applies `M⁻¹` to each vertex. Returns `(positions, n_ignored)`.

    Invalid vertices, with no weight, or with a degenerate blend (which
    happens when opposing weights cancel out), stay where they were.
    """
    out = verts.copy()

    # A blend of affine matrices with weights summing to 1 is still affine, so
    # the determinant of the 3x3 block is enough to find the degenerate ones.
    dets = np.linalg.det(mats[:, :3, :3])
    usable = valid & (np.abs(dets) > 1e-8)

    if usable.any():
        inv = np.linalg.inv(mats[usable])
        pts = np.concatenate(
            [verts[usable], np.ones((int(usable.sum()), 1))], axis=1
        )
        out[usable] = np.einsum("nij,nj->ni", inv, pts)[:, :3]

    return out, int((~usable).sum())


def skin(verts: np.ndarray, mats: np.ndarray, valid: np.ndarray) -> np.ndarray:
    """Applies `M` to each vertex, the forward path, used in the tests."""
    out = verts.copy()
    if valid.any():
        pts = np.concatenate([verts[valid], np.ones((int(valid.sum()), 1))], axis=1)
        out[valid] = np.einsum("nij,nj->ni", mats[valid], pts)[:, :3]
    return out
