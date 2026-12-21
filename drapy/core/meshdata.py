"""Extração de malha para numpy, topologia e construção de BVH.

Tudo trabalha em **espaço de mundo**, para que corpo e roupa possam ter
transformações de objeto diferentes sem ambiguidade.
"""

from __future__ import annotations

import numpy as np
from mathutils.bvhtree import BVHTree


# --------------------------------------------------------------------- matriz


def matrix_to_np(m) -> np.ndarray:
    """mathutils.Matrix 4x4 -> numpy (4,4) float64."""
    return np.array([[m[i][j] for j in range(4)] for i in range(4)], dtype=np.float64)


def transform_points(points: np.ndarray, m: np.ndarray) -> np.ndarray:
    """Aplica uma matriz 4x4 a (N,3) pontos."""
    return points @ m[:3, :3].T + m[:3, 3]


def transform_directions(dirs: np.ndarray, m: np.ndarray) -> np.ndarray:
    """Aplica só a parte rotacional (para normais use a inversa transposta)."""
    return dirs @ m[:3, :3].T


# ---------------------------------------------------------------- leitura bpy


def read_vertices(mesh) -> np.ndarray:
    """Coordenadas locais (N,3) float64."""
    n = len(mesh.vertices)
    co = np.empty(n * 3, dtype=np.float32)
    mesh.vertices.foreach_get("co", co)
    return co.reshape(n, 3).astype(np.float64)


def read_triangles(mesh) -> np.ndarray:
    """Triângulos (T,3) int32, triangulando a malha se necessário."""
    mesh.calc_loop_triangles()
    t = len(mesh.loop_triangles)
    if t == 0:
        return np.zeros((0, 3), dtype=np.int32)
    idx = np.empty(t * 3, dtype=np.int32)
    mesh.loop_triangles.foreach_get("vertices", idx)
    return idx.reshape(t, 3)


def read_edges(mesh) -> np.ndarray:
    """Arestas (E,2) int32."""
    e = len(mesh.edges)
    if e == 0:
        return np.zeros((0, 2), dtype=np.int32)
    idx = np.empty(e * 2, dtype=np.int32)
    mesh.edges.foreach_get("vertices", idx)
    return idx.reshape(e, 2)


# ----------------------------------------------------------------- geometria


def vertex_normals(verts: np.ndarray, tris: np.ndarray) -> np.ndarray:
    """Normais por vértice ponderadas por área, calculadas em numpy.

    Calcular aqui (em vez de usar `mesh.vertex_normals`) mantém o resultado
    idêntico seja qual for o estado da malha no Blender.
    """
    n = len(verts)
    normals = np.zeros((n, 3), dtype=np.float64)
    if len(tris) == 0:
        return normals

    a, b, c = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
    # O produto vetorial já tem magnitude proporcional à área (2x), o que dá
    # a ponderação por área de graça.
    face_n = np.cross(b - a, c - a)

    for k in range(3):
        np.add.at(normals, tris[:, k], face_n)

    return normalize(normals)


def normalize(v: np.ndarray, eps: float = 1e-12) -> np.ndarray:
    """Normaliza linhas de (N,3), deixando vetores nulos como zero."""
    length = np.linalg.norm(v, axis=1, keepdims=True)
    return np.divide(v, np.maximum(length, eps), out=np.zeros_like(v), where=length > eps)


def build_bvh(verts_world: np.ndarray, tris: np.ndarray) -> BVHTree:
    """BVH em espaço de mundo a partir de arrays numpy.

    `tolist()` em vez de um laço com `tuple()`: o laço constrói um escalar
    numpy por coordenada, e isso domina o custo. Em 24 mil vértices, 92 ms
    contra 19 ms, com a árvore saindo idêntica (500 consultas conferidas,
    mesmo ponto e mesmo triângulo). A diferença aparece em cada iteração do
    `probes.py`, que reconstrói a árvore da roupa, e também no pincel.
    """
    return BVHTree.FromPolygons(
        verts_world.tolist(), tris.tolist(), all_triangles=True
    )


def build_region_bvh(verts_world: np.ndarray, tris: np.ndarray, vert_mask: np.ndarray):
    """BVH só dos triângulos de uma região do corpo.

    Devolve `(bvh, tri_indices)`, onde `tri_indices` leva o índice devolvido
    pelo sub-BVH de volta ao índice na malha cheia — sem isso os pesos seriam
    lidos do triângulo errado. `(None, None)` quando a região está vazia.

    Um triângulo entra se **todos** os três vértices estão na região: na
    borda, incluir os que só encostam deixaria a sub-malha vazar para o
    tronco, que é justamente o que se quer evitar.
    """
    if len(tris) == 0 or not vert_mask.any():
        return None, None

    keep = np.where(vert_mask[tris].all(axis=1))[0]
    if len(keep) == 0:
        return None, None

    return build_bvh(verts_world, tris[keep]), keep


# ----------------------------------------------------------------- topologia


class Topology:
    """Vizinhança por arestas, em formato CSR, para suavização e relaxação."""

    def __init__(self, n_verts: int, edges: np.ndarray):
        self.n_verts = n_verts
        self.edges = edges

        if len(edges) == 0:
            self.offsets = np.zeros(n_verts + 1, dtype=np.int64)
            self.neighbors = np.zeros(0, dtype=np.int32)
            self.valence = np.zeros(n_verts, dtype=np.float64)
            return

        # Cada aresta contribui nos dois sentidos.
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
        """Soma os valores dos vizinhos de cada vértice.

        `values` pode ser (N,) ou (N,3).
        """
        if len(self.neighbors) == 0:
            return np.zeros_like(values)

        gathered = values[self.neighbors]
        out = np.zeros_like(values)
        # `src` reconstruído a partir dos offsets via repeat é mais rápido que
        # um laço em Python.
        src = np.repeat(np.arange(self.n_verts), np.diff(self.offsets))
        np.add.at(out, src, gathered)
        return out

    def neighbor_average(self, values: np.ndarray) -> np.ndarray:
        """Média dos vizinhos; vértices isolados mantêm o próprio valor."""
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

    def smooth(self, values: np.ndarray, iterations: int, factor: float,
               mask: np.ndarray | None = None) -> np.ndarray:
        """Suavização laplaciana. `mask` (N,) em 0..1 limita quanto cada
        vértice pode ser suavizado."""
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
        """Espalha pesos pela superfície (máximo entre vizinhos), com queda
        linear. Reproduz o `RigiditySpreadDistance` do METATAILOR."""
        if steps <= 0 or len(self.neighbors) == 0:
            return weights.copy()

        out = weights.copy()
        falloff = 1.0 / (steps + 1)
        for s in range(steps):
            gathered = out[self.neighbors]
            src = np.repeat(np.arange(self.n_verts), np.diff(self.offsets))
            spread = np.zeros_like(out)
            np.maximum.at(spread, src, gathered)
            # Cada passo chega um pouco mais fraco.
            out = np.maximum(out, spread - falloff * (s + 1))
        return np.clip(out, 0.0, 1.0)
