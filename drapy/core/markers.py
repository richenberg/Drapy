"""Marcadores de busto — dizer onde é a taça sem pintar nada.

Pintar um grupo de vértices funciona, mas é trabalhoso e dá errado fácil: o
pincel pega o avesso da peça, a máscara vaza para a barriga, e corrigir é mais
pintura. Um *Empty* no bico do peito diz a mesma coisa em dois cliques, e o
espelho dá o outro lado de graça.

**O marcador não é só uma máscara.** O pareamento de região (veja
`project.py`) troca o alvo da consulta, e só isso: um vértice de taça 10 cm
acima do peito mede "estou confortável" contra o seio e fica exatamente onde
está. É por isso que uma blusinha com a taça alta demais continua alta depois
de ajustar. O marcador resolve outra coisa — ele **move** a área marcada até o
peito, e só então o ajuste normal roda por cima e assenta.
"""

from __future__ import annotations

import numpy as np


def smooth_falloff(dist: np.ndarray, radius: float) -> np.ndarray:
    """Peso 1 no centro, 0 na borda, sem degrau no meio.

    O `smoothstep` (`3t² − 2t³`) tem derivada zero nas duas pontas, então a
    área puxada encosta no resto da peça sem deixar um vinco na borda do raio.
    Uma queda linear deixa marca visível; foi o primeiro desenho e não serviu.
    """
    if radius <= 0.0:
        return np.zeros_like(dist)
    t = np.clip(1.0 - dist / radius, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def region_weights(verts: np.ndarray, centers: np.ndarray, radius: float) -> np.ndarray:
    """Peso (N,) de cada vértice da roupa em relação aos marcadores.

    Vale o **maior** peso entre os marcadores, não a soma: onde as duas taças
    se encontram, no meio do peito, somar passaria de 1 e o tecido ali seria
    puxado com força dobrada.
    """
    n = len(verts)
    out = np.zeros(n, dtype=np.float64)
    if n == 0 or len(centers) == 0:
        return out

    for c in np.asarray(centers, dtype=np.float64).reshape(-1, 3):
        d = np.linalg.norm(verts - c, axis=1)
        out = np.maximum(out, smooth_falloff(d, radius))
    return out


def mirror_x(point: np.ndarray, plane_x: float) -> np.ndarray:
    """Reflete um ponto no plano `x = plane_x`.

    O espelho é no plano do **corpo**, não no x=0 do mundo: um personagem fora
    da origem teria o marcador espelhado para o outro lado da cena.
    """
    out = np.array(point, dtype=np.float64).copy()
    out[0] = 2.0 * plane_x - out[0]
    return out


def bust_apex(
    body_pos: np.ndarray,
    body_mask: np.ndarray,
    axis_xy: np.ndarray,
    side_sign: float,
    up: int = 2,
) -> int | None:
    """Índice do vértice de **bico do peito**, de um lado do corpo.

    Entre os vértices marcados como busto daquele lado, o bico é o que mais se
    afasta do eixo vertical do personagem. Não é a média da região: a média cai
    para dentro da mama e o alvo ficaria enterrado na pele.

    `axis_xy` é o eixo vertical do corpo no plano horizontal — na prática, o
    centro da malha. `side_sign` é +1 ou −1 em x, relativo a esse eixo.
    """
    sel = np.asarray(body_mask, dtype=bool)
    if not sel.any():
        return None

    rel = body_pos[:, 0] - axis_xy[0]
    sel = sel & ((rel * side_sign) > 0.0)
    if not sel.any():
        return None

    flat = [i for i in range(3) if i != up]
    radial = np.linalg.norm(body_pos[:, flat] - axis_xy[flat], axis=1)
    radial = np.where(sel, radial, -np.inf)
    return int(np.argmax(radial))


def bust_delta(
    body_pos: np.ndarray,
    body_normals: np.ndarray,
    body_mask: np.ndarray,
    axis_xy: np.ndarray,
    marker: np.ndarray,
    clearance: float,
    up: int = 2,
) -> tuple[np.ndarray, int] | None:
    """Para onde este marcador tem de ir: `(deslocamento, índice_do_bico)`.

    O alvo é o bico do peito afastado pela **folga de ajuste** — alguns
    milímetros — e não pela folga que o marcador tem hoje. Preservar a folga
    atual é o instinto certo em quase todo o resto do addon, e aqui é
    justamente o erro: a taça de uma blusinha alta demais está a 15 cm do
    corpo porque naquela altura **não há peito nenhum**, só ar. Medir essa
    distância e repeti-la joga a taça 18 cm para baixo em vez de 16.

    A forma da taça já carrega o volume do peito; o que falta é ela estar no
    lugar. Então o bico da taça vai para o bico do peito, rente.
    """
    side = np.sign(float(marker[0]) - float(axis_xy[0])) or 1.0
    apex_i = bust_apex(body_pos, body_mask, axis_xy, side, up=up)
    if apex_i is None:
        return None

    target = body_pos[apex_i] + body_normals[apex_i] * clearance
    return target - np.asarray(marker, dtype=np.float64), apex_i


def pull(
    verts: np.ndarray,
    centers: np.ndarray,
    deltas: np.ndarray,
    radius: float,
) -> tuple[np.ndarray, np.ndarray]:
    """Move a área de cada marcador pelo deslocamento daquele marcador.

    Devolve `(novas_posições, peso_total)`. O peso serve depois como máscara
    de região para o ajuste, então um único cálculo de distância atende aos
    dois usos.

    Onde dois marcadores se sobrepõem vale a **média** dos deslocamentos, não
    a soma: somar moveria o tecido do meio do peito pelo dobro da distância.
    """
    n = len(verts)
    out = verts.copy()
    total = np.zeros(n, dtype=np.float64)
    if n == 0:
        return out, total

    centers = np.asarray(centers, dtype=np.float64).reshape(-1, 3)
    deltas = np.asarray(deltas, dtype=np.float64).reshape(-1, 3)
    if len(centers) == 0:
        return out, total

    acc = np.zeros((n, 3), dtype=np.float64)
    for c, d in zip(centers, deltas):
        w = smooth_falloff(np.linalg.norm(verts - c, axis=1), radius)
        acc += w[:, None] * d
        total += w

    # Divisor nunca abaixo de 1: assim um marcador sozinho aplica `w × delta`
    # (a queda suave que o usuário pediu) e dois sobrepostos aplicam a média.
    out = verts + acc / np.maximum(total, 1.0)[:, None]
    return out, np.clip(total, 0.0, 1.0)
