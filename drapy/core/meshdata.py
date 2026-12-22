"""Mesh extraction into numpy, topology and BVH construction.

Everything works in **world space**, so that body and garment can have
different object transforms with no ambiguity.
"""

from __future__ import annotations

import numpy as np
from mathutils.bvhtree import BVHTree


# --------------------------------------------------------------------- matrix


def matrix_to_np(m) -> np.ndarray:
    """mathutils.Matrix 4x4 -> numpy (4,4) float64."""
    return np.array([[m[i][j] for j in range(4)] for i in range(4)], dtype=np.float64)


def transform_points(points: np.ndarray, m: np.ndarray) -> np.ndarray:
    """Applies a 4x4 matrix to (N,3) points."""
    return points @ m[:3, :3].T + m[:3, 3]


def transform_directions(dirs: np.ndarray, m: np.ndarray) -> np.ndarray:
    """Applies only the rotation part (for normals use the inverse
    transpose)."""
    return dirs @ m[:3, :3].T


# ---------------------------------------------------------------- bpy reading


def read_vertices(mesh) -> np.ndarray:
    """Local coordinates (N,3) float64."""
    n = len(mesh.vertices)
    co = np.empty(n * 3, dtype=np.float32)
    mesh.vertices.foreach_get("co", co)
    return co.reshape(n, 3).astype(np.float64)


def read_triangles(mesh) -> np.ndarray:
    """Triangles (T,3) int32, triangulating the mesh if needed."""
    mesh.calc_loop_triangles()
    t = len(mesh.loop_triangles)
    if t == 0:
        return np.zeros((0, 3), dtype=np.int32)
    idx = np.empty(t * 3, dtype=np.int32)
    mesh.loop_triangles.foreach_get("vertices", idx)
    return idx.reshape(t, 3)


def read_edges(mesh) -> np.ndarray:
    """Edges (E,2) int32."""
    e = len(mesh.edges)
    if e == 0:
        return np.zeros((0, 2), dtype=np.int32)
    idx = np.empty(e * 2, dtype=np.int32)
    mesh.edges.foreach_get("vertices", idx)
    return idx.reshape(e, 2)


# ------------------------------------------------------------------ geometry


def vertex_normals(verts: np.ndarray, tris: np.ndarray) -> np.ndarray:
    """Area weighted vertex normals, computed in numpy.

    Computing them here (instead of using `mesh.vertex_normals`) keeps the
    result identical whatever state the Blender mesh is in.
    """
    n = len(verts)
    normals = np.zeros((n, 3), dtype=np.float64)
    if len(tris) == 0:
        return normals

    a, b, c = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
    # The cross product already has a magnitude proportional to the area
    # (2x), which gives the area weighting for free.
    face_n = np.cross(b - a, c - a)

    # `bincount` instead of `np.add.at`: the same scatter add, taking the
    # buffered path instead of the unbuffered one. On 24 thousand vertices,
    # 9.9 ms against 4.0 ms. The sum lands in a different order, so the
    # normals can differ in the last bit before they are normalised, which
    # is far below anything the solver can see. This runs once per
    # projection pass of every stage, so it is worth the three extra lines.
    flat = tris.ravel()
    for axis in range(3):
        normals[:, axis] = np.bincount(
            flat, weights=np.repeat(face_n[:, axis], 3), minlength=n
        )

    return normalize(normals)


def normalize(v: np.ndarray, eps: float = 1e-12) -> np.ndarray:
    """Normalises rows of (N,3), leaving null vectors as zero."""
    length = np.linalg.norm(v, axis=1, keepdims=True)
    return np.divide(v, np.maximum(length, eps), out=np.zeros_like(v), where=length > eps)


def build_bvh(verts_world: np.ndarray, tris: np.ndarray) -> BVHTree:
    """World space BVH from numpy arrays.

    `tolist()` instead of a loop with `tuple()`: the loop builds one numpy
    scalar per coordinate, and that dominates the cost. On 24 thousand
    vertices, 92 ms against 19 ms, with the tree coming out identical (500
    queries checked, same point and same triangle). The difference shows up
    in every iteration of `probes.py`, which rebuilds the garment tree, and
    in the brush too.
    """
    return BVHTree.FromPolygons(
        verts_world.tolist(), tris.tolist(), all_triangles=True
    )


class TreeCache:
    """One garment BVH, handed to whichever stage asks for it next.

    `selfcol` and `probes` both want a tree over the garment's own
    triangles, and they run in the same cycle, so the second build is often
    the first one over again. They cannot simply share one: depenetration
    runs between them and usually moves something, and a tree over stale
    positions would report collisions that are no longer there.

    So the cache compares, rather than assumes. It keeps the positions the
    tree was built from and hands the tree back only when the positions it
    is asked about are equal to them, element for element. A copy and a
    comparison of 24 thousand vertices costs a few tenths of a millisecond
    against the 19 ms of a build, and the comparison is exact, so a stale
    tree cannot come back.

    The hit happens when nothing moved between the two stages, which is the
    end of every fit that converges and the whole of every cycle that had
    nothing to correct. `builds` and `hits` count both for the tests.
    """

    def __init__(self):
        self._verts = None
        self._tris = None
        self._tree = None
        self.builds = 0
        self.hits = 0

    def get(self, verts_world: np.ndarray, tris: np.ndarray) -> BVHTree:
        if (self._tree is not None
                and self._verts.shape == verts_world.shape
                and self._tris.shape == tris.shape
                and np.array_equal(self._verts, verts_world)
                and np.array_equal(self._tris, tris)):
            self.hits += 1
            return self._tree

        self._tree = build_bvh(verts_world, tris)
        self._verts = verts_world.copy()
        self._tris = tris.copy()
        self.builds += 1
        return self._tree


def cached_bvh(cache, verts_world: np.ndarray, tris: np.ndarray) -> BVHTree:
    """`cache.get` when there is a cache, a plain build when there is not."""
    if cache is None:
        return build_bvh(verts_world, tris)
    return cache.get(verts_world, tris)


def build_region_bvh(verts_world: np.ndarray, tris: np.ndarray, vert_mask: np.ndarray):
    """BVH of the triangles of one body region only.

    Returns `(bvh, tri_indices)`, where `tri_indices` takes the index the
    sub BVH returns back to the index in the full mesh. Without it the
    weights would be read from the wrong triangle. `(None, None)` when the
    region is empty.

    A triangle enters if **all** three vertices are in the region: at the
    border, including the ones that merely touch would let the sub mesh leak
    into the torso, which is exactly what we want to avoid.
    """
    if len(tris) == 0 or not vert_mask.any():
        return None, None

    keep = np.where(vert_mask[tris].all(axis=1))[0]
    if len(keep) == 0:
        return None, None

    return build_bvh(verts_world, tris[keep]), keep


# ------------------------------------------------------------------ topology


class Topology:
    """Edge neighbourhood, in CSR form, for smoothing and relaxation."""

    def __init__(self, n_verts: int, edges: np.ndarray):
        self.n_verts = n_verts
        self.edges = edges

        if len(edges) == 0:
            self.offsets = np.zeros(n_verts + 1, dtype=np.int64)
            self.neighbors = np.zeros(0, dtype=np.int32)
            self.valence = np.zeros(n_verts, dtype=np.float64)
            return

        # Each edge contributes in both directions.
        src = np.concatenate([edges[:, 0], edges[:, 1]])
        dst = np.concatenate([edges[:, 1], edges[:, 0]])

        order = np.argsort(src, kind="stable")
        src_sorted = src[order]
        self.neighbors = dst[order].astype(np.int32)

        counts = np.bincount(src_sorted, minlength=n_verts)
        self.offsets = np.zeros(n_verts + 1, dtype=np.int64)
        np.cumsum(counts, out=self.offsets[1:])
        self.valence = counts.astype(np.float64)

    def neighbor_sum(self, values: np.ndarray) -> np.ndarray:
        """Sums the values of each vertex's neighbours.

        `values` may be (N,) or (N,3).
        """
        if len(self.neighbors) == 0:
            return np.zeros_like(values)

        gathered = values[self.neighbors]
        out = np.zeros_like(values)
        # `src` rebuilt from the offsets with repeat is faster than a
        # Python loop.
        src = np.repeat(np.arange(self.n_verts), np.diff(self.offsets))
        np.add.at(out, src, gathered)
        return out

    def neighbor_average(self, values: np.ndarray) -> np.ndarray:
        """Neighbour average; isolated vertices keep their own value."""
        total = self.neighbor_sum(values)
        val = self.valence
        if values.ndim == 2:
            val = val[:, None]
        safe = np.maximum(val, 1.0)
        avg = total / safe
        isolated = self.valence == 0
        if np.any(isolated):
            avg[isolated] = values[isolated]
        return avg

    def neighbor_average_spread(self, values: np.ndarray) -> np.ndarray:
        """The transpose of `neighbor_average`: each vertex collects
        `values[u] / valence[u]` from every `u` that has it as a neighbour.

        Why a transpose is worth a method. `neighbor_average` gathers, and a
        constraint built on what it gathers moves only the vertex at the
        centre, never the neighbours it read. That constraint can translate
        and shrink a patch for free, because nothing pushes back. Scattering
        the equal and opposite reaction through this function is what makes
        the pair conserve the centroid. See `relax.relax`, `bend_mean_free`.
        """
        if len(self.neighbors) == 0:
            return np.zeros_like(values)

        val = self.valence
        if values.ndim == 2:
            val = val[:, None]
        share = values / np.maximum(val, 1.0)

        src = np.repeat(np.arange(self.n_verts), np.diff(self.offsets))
        out = np.zeros_like(values)
        np.add.at(out, self.neighbors, share[src])
        return out

    def smooth(self, values: np.ndarray, iterations: int, factor: float,
               mask: np.ndarray | None = None) -> np.ndarray:
        """Laplacian smoothing. `mask` (N,) in 0..1 limits how much each
        vertex may be smoothed."""
        out = values.copy()
        if iterations <= 0 or factor <= 0.0:
            return out

        for _ in range(iterations):
            avg = self.neighbor_average(out)
            delta = (avg - out) * factor
            if mask is not None:
                m = mask[:, None] if out.ndim == 2 else mask
                delta = delta * m
            out += delta
        return out

    def dilate(self, weights: np.ndarray, steps: int) -> np.ndarray:
        """Spreads weights over the surface (maximum among neighbours), with
        a linear falloff. Reproduces METATAILOR's `RigiditySpreadDistance`."""
        if steps <= 0 or len(self.neighbors) == 0:
            return weights.copy()

        out = weights.copy()
        falloff = 1.0 / (steps + 1)
        for s in range(steps):
            gathered = out[self.neighbors]
            src = np.repeat(np.arange(self.n_verts), np.diff(self.offsets))
            spread = np.zeros_like(out)
            np.maximum.at(spread, src, gathered)
            # Each step arrives a little weaker.
            out = np.maximum(out, spread - falloff * (s + 1))
        return np.clip(out, 0.0, 1.0)
