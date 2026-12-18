"""Etapa 2 — rigidez.

No METATAILOR (`ResolveRigidityGroupsAndVerticesJob`, `rigidityConglomerate`)
os vértices rígidos não são apenas "congelados": eles formam **conglomerados**
conectados que se movem como um corpo rígido. É isso que permite a uma fivela
ou placa de armadura acompanhar o corpo *sem deformar*.

Congelar os vértices faria a peça rígida ficar para trás; deixá-los livres a
derreteria. A resposta certa é um ajuste rígido (rotação + translação, sem
escala) por conglomerado — o problema clássico de Procrustes ortogonal,
resolvido por SVD (algoritmo de Kabsch).
"""

from __future__ import annotations

import numpy as np

from .meshdata import Topology


def find_groups(rigidity: np.ndarray, topo: Topology, threshold: float) -> list[np.ndarray]:
    """Componentes conectados entre os vértices rígidos.

    Busca em largura sobre a vizinhança CSR; cada componente é um
    conglomerado que se moverá como uma peça só.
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
    """Melhor transformação **rígida** que leva `src` até `dst`.

    Retorna `(R, t)` com `dst ≈ src @ R.T + t`. Sem escala, e com correção de
    reflexão: sem ela, uma configuração degenerada (pontos quase colineares ou
    coplanares) poderia produzir um espelhamento, virando a peça do avesso.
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
    """Mistura o resultado por vértice com o movimento rígido do conglomerado.

    `rest` é a forma original da roupa (a que define o formato a preservar) e
    `proposed` é o que a projeção sugeriu.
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

        # Onde a rigidez é 1 usa-se o movimento rígido puro; onde é menor,
        # mistura-se de volta com a proposta livre. Isso dá a transição suave
        # na borda do grupo (o `RigidityHardEdgeFactor`).
        blend = np.clip(w, 0.0, 1.0)[:, None]
        out[comp] = rigid_pos * blend + dst * (1.0 - blend)

    return out
