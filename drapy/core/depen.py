"""Etapa 4 — despenetração ("Auto Pull Out").

Equivale a `ClothDepenetrator` / `SolvePenetration` / `DepenetrateDistance`.
Depois da projeção e da relaxação sempre sobram vértices que ficaram *dentro*
do corpo — tipicamente em axilas, virilha e vincos, onde a superfície é
côncava e o raio atravessa para o outro lado.

O teste de "está dentro" usa o sinal da projeção sobre a normal do corpo no
ponto mais próximo: se o vértice está do lado oposto ao que a normal aponta,
ele está por dentro.
"""

from __future__ import annotations

import numpy as np
from mathutils import Vector

from .project import face_backed


def depenetrate(
    positions: np.ndarray,
    bvh,
    margin,
    search_distance: float,
    strength: float = 1.0,
    require_face: bool = True,
) -> tuple[np.ndarray, int]:
    """Empurra para fora os vértices que entraram no corpo.

    `margin` pode ser um número ou um array por vértice: uma região pareada —
    o busto — pede mais folga que o resto da peça, e de nada adiantaria a
    projeção dar essa folga se aqui ela fosse desfeita de volta à margem base.

    `require_face` exige face de verdade na direção da correção — veja
    `project.face_backed`. Aqui ela importa ainda mais que na projeção: esta
    etapa roda por último e é a que de fato teleporta o vértice quando o ponto
    mais próximo caiu numa borda aberta.

    Retorna `(posições, quantos_foram_corrigidos)`.
    """
    out = positions.copy()
    fixed = 0

    if len(out) == 0 or strength <= 0.0:
        return out, 0

    mg = np.broadcast_to(np.asarray(margin, dtype=np.float64), (len(out),))

    for i in range(len(out)):
        loc, nrm, _, dist = bvh.find_nearest(Vector(out[i]), search_distance)
        if loc is None:
            continue

        surface = np.array(loc)
        normal = np.array(nrm)

        # Distância com sinal ao longo da normal da superfície.
        signed = float(np.dot(out[i] - surface, normal))

        if signed < mg[i]:
            if require_face and not face_backed(
                bvh, out[i], surface, normal, signed, search_distance
            ):
                continue
            target = surface + normal * mg[i]
            out[i] += (target - out[i]) * strength
            fixed += 1

    return out, fixed


def height_attenuation(
    positions: np.ndarray,
    axis: int = 2,
    lower_fade: float = 0.0,
    upper_fade: float = 0.0,
) -> np.ndarray:
    """Atenuação por altura, em 0..1.

    O METATAILOR atenua a despenetração perto de tornozelos e acima das pernas
    (`PullOutAttenuationAtAnkles`, `...AboveLegs`) para não deformar punhos e
    barras. Aqui isso é generalizado: as faixas das extremidades do eixo
    recebem menos correção.
    """
    n = len(positions)
    att = np.ones(n)
    if n == 0 or (lower_fade <= 0.0 and upper_fade <= 0.0):
        return att

    coord = positions[:, axis]
    lo, hi = float(coord.min()), float(coord.max())
    span = hi - lo
    if span <= 1e-9:
        return att

    if lower_fade > 0.0:
        band = span * lower_fade
        t = np.clip((coord - lo) / max(band, 1e-9), 0.0, 1.0)
        att = np.minimum(att, t)

    if upper_fade > 0.0:
        band = span * upper_fade
        t = np.clip((hi - coord) / max(band, 1e-9), 0.0, 1.0)
        att = np.minimum(att, t)

    return att
