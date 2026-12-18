"""Transferência de pesos de skinning, do corpo para a roupa.

Reproduz a abordagem do METATAILOR, que é mais cuidadosa que o
"Data Transfer" comum do Blender:

* amostra o **ponto mais próximo sobre o triângulo** e interpola os pesos dos
  três vértices por coordenadas baricêntricas (`CompactedWeightTransferNearestJob`);
* aplica *distance fudging* (`WeightTransferDistanceFudging`), misturando
  amostras vizinhas conforme a distância, para não criar costuras;
* estima **incerteza** por divergência de normal
  (`AddWeightingUncertaintyByNormalDifferenceFromNearestJob`) e por
  discordância com os vizinhos (`AddWeightingUncertaintyByDifferenceFromOtherJob`);
* suaviza os pesos **apenas onde a incerteza é alta**
  (`BlendUncertainWeightsSmoothing`), preservando definição no resto.
"""

from __future__ import annotations

import numpy as np
from mathutils import Vector

from .meshdata import Topology, normalize


def body_weight_matrix(mesh, n_groups: int) -> np.ndarray:
    """Matriz densa (n_vértices, n_grupos) com os pesos do corpo.

    `v.groups` não tem acesso via `foreach_get`, então o laço é inevitável.
    """
    n = len(mesh.vertices)
    w = np.zeros((n, n_groups), dtype=np.float64)
    for vi, v in enumerate(mesh.vertices):
        for g in v.groups:
            if 0 <= g.group < n_groups:
                w[vi, g.group] = g.weight
    return w


def barycentric(p: np.ndarray, a: np.ndarray, b: np.ndarray, c: np.ndarray) -> np.ndarray:
    """Coordenadas baricêntricas de `p` no triângulo (a,b,c)."""
    v0, v1, v2 = b - a, c - a, p - a
    d00 = float(np.dot(v0, v0))
    d01 = float(np.dot(v0, v1))
    d11 = float(np.dot(v1, v1))
    d20 = float(np.dot(v2, v0))
    d21 = float(np.dot(v2, v1))

    denom = d00 * d11 - d01 * d01
    if abs(denom) < 1e-14:
        return np.array([1.0, 0.0, 0.0])

    v = (d11 * d20 - d01 * d21) / denom
    w = (d00 * d21 - d01 * d20) / denom
    u = 1.0 - v - w
    return np.clip(np.array([u, v, w]), 0.0, 1.0)


def transfer(
    garment_pos: np.ndarray,
    garment_normals: np.ndarray,
    body_pos: np.ndarray,
    body_tris: np.ndarray,
    body_normals: np.ndarray,
    body_weights: np.ndarray,
    bvh,
    topo: Topology,
    search_distance: float,
    smooth_iterations: int = 6,
    uncertainty_threshold: float = 0.35,
    region_mask: np.ndarray | None = None,
    region_bvh=None,
    region_tris: np.ndarray | None = None,
) -> np.ndarray:
    """Devolve (n_vértices_roupa, n_grupos) com os pesos transferidos.

    `region_mask` + `region_bvh` pareiam uma parte da roupa com a parte
    correspondente do corpo, pelo mesmo motivo do ajuste: sobre o seio, o
    ponto mais próximo é a costela, e a roupa herda os pesos do tronco em vez
    dos ossos de peito — aí a mama se move e o tecido fica parado.
    `region_tris` são os índices, na malha cheia, dos triângulos do sub-BVH.
    """
    n = len(garment_pos)
    n_groups = body_weights.shape[1]
    out = np.zeros((n, n_groups), dtype=np.float64)
    uncertainty = np.ones(n, dtype=np.float64)
    use_region = region_bvh is not None and region_mask is not None

    for i in range(n):
        loc = nrm = tri_index = None
        if use_region and region_mask[i] > 0.5:
            loc, nrm, ti, dist = region_bvh.find_nearest(
                Vector(garment_pos[i]), search_distance
            )
            if loc is not None and ti is not None:
                # O sub-BVH numera os próprios triângulos; traduz de volta.
                tri_index = int(region_tris[ti]) if region_tris is not None else int(ti)

        if loc is None or tri_index is None:
            loc, nrm, tri_index, dist = bvh.find_nearest(
                Vector(garment_pos[i]), search_distance
            )
        if loc is None or tri_index is None:
            continue

        tri = body_tris[tri_index]
        a, b, c = body_pos[tri[0]], body_pos[tri[1]], body_pos[tri[2]]
        bary = barycentric(np.array(loc), a, b, c)

        # Interpolação baricêntrica dos pesos dos três vértices.
        out[i] = (
            body_weights[tri[0]] * bary[0]
            + body_weights[tri[1]] * bary[1]
            + body_weights[tri[2]] * bary[2]
        )

        # --- incerteza por divergência de normal ---
        gn = garment_normals[i]
        bn = np.array(nrm)
        align = float(np.dot(gn, bn))
        # 1 quando as normais concordam, 0 quando são opostas.
        normal_conf = np.clip((align + 1.0) * 0.5, 0.0, 1.0)

        # --- incerteza por distância ---
        dist_conf = 1.0 - np.clip(dist / max(search_distance, 1e-9), 0.0, 1.0)

        uncertainty[i] = 1.0 - (normal_conf * 0.7 + dist_conf * 0.3)

    # --- incerteza por discordância com os vizinhos ---
    neighbor_avg = topo.neighbor_average(out)
    disagreement = np.linalg.norm(out - neighbor_avg, axis=1)
    if disagreement.max() > 1e-9:
        disagreement = disagreement / disagreement.max()
    uncertainty = np.clip(uncertainty * 0.6 + disagreement * 0.4, 0.0, 1.0)

    # --- suaviza só onde está duvidoso ---
    mask = np.clip(
        (uncertainty - uncertainty_threshold) / max(1.0 - uncertainty_threshold, 1e-9),
        0.0,
        1.0,
    )
    out = topo.smooth(out, smooth_iterations, factor=0.5, mask=mask)

    # Pesos não podem ser negativos nem somar diferente de 1.
    np.clip(out, 0.0, None, out=out)
    total = out.sum(axis=1, keepdims=True)
    np.divide(out, total, out=out, where=total > 1e-9)
    return out


def prune(weights: np.ndarray, max_influences: int) -> np.ndarray:
    """Mantém só as N maiores influências por vértice e renormaliza.

    Motores de jogo costumam aceitar 4 ossos por vértice; podar aqui evita
    surpresas na exportação e deixa a gravação dos grupos muito mais rápida.
    """
    if max_influences <= 0 or max_influences >= weights.shape[1]:
        return weights

    out = np.zeros_like(weights)
    keep = np.argpartition(-weights, max_influences - 1, axis=1)[:, :max_influences]
    rows = np.arange(weights.shape[0])[:, None]
    out[rows, keep] = weights[rows, keep]

    total = out.sum(axis=1, keepdims=True)
    np.divide(out, total, out=out, where=total > 1e-9)
    return out
