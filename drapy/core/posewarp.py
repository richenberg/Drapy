"""Pose warp: grava a roupa ajustada de volta na pose de descanso.

Quando a pose de descanso do rig **já é** a A-pose e a roupa veio em T-pose,
ir para a pose de descanso não resolve nada: o descompasso está na malha, não
na pose. O caminho é o inverso — posar o corpo **temporariamente** na pose da
roupa, ajustar e transferir pesos ali, e então desfazer na malha a deformação
que o esqueleto aplicaria, de modo que a malha guardada seja a da pose de
descanso.

É esse último passo que falta no "quick rig" feito à mão: sem ele a peça
parece certa na tela, mas a malha guardada continua em T-pose — e assim que o
esqueleto volta ao descanso a roupa volta a abrir os braços.

Matemática, para uma deformação linear (LBS) como a do modificador Armature:

    v_deformada = ( Σ_j w_j · pose_j · descanso_j⁻¹ ) · v

Chamando a soma de `M`, queremos a malha `v'` que, deformada pela pose
temporária, resulte na peça já ajustada `v_fit`:

    M · v' = v_fit   ⟹   v' = M⁻¹ · v_fit
"""

from __future__ import annotations

import numpy as np

EPS = 1e-9


def skin_matrices(pose_mats: np.ndarray, rest_mats: np.ndarray) -> np.ndarray:
    """`M_j = pose_j @ descanso_j⁻¹`, no espaço do esqueleto.

    `pose_mats` e `rest_mats` são (B,4,4): `pose_bone.matrix` e
    `bone.matrix_local`, ambos em espaço do esqueleto.
    """
    return pose_mats @ np.linalg.inv(rest_mats)


def change_space(mats: np.ndarray, pre: np.ndarray, post: np.ndarray) -> np.ndarray:
    """Leva matrizes de um espaço para outro: `post @ M @ pre`.

    Para sair do espaço do esqueleto e entrar no espaço local da roupa:
    `pre = esqueleto⁻¹ @ roupa`, `post = roupa⁻¹ @ esqueleto`.
    """
    return post @ mats @ pre


def blend(weights: np.ndarray, mats: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Mistura linear por vértice: `Σ_j w_ij M_j`, com pesos normalizados.

    Devolve `(mats_por_vertice (N,4,4), validos (N,) bool)`. Um vértice sem
    peso nenhum não é deformado pelo modificador, então fica inválido — e
    quem chama deve deixá-lo parado, não aplicar uma matriz degenerada.
    """
    totals = weights.sum(axis=1)
    valid = totals > EPS
    norm = np.zeros_like(weights)
    norm[valid] = weights[valid] / totals[valid, None]
    return np.einsum("ij,jkl->ikl", norm, mats), valid


def unskin(verts: np.ndarray, mats: np.ndarray, valid: np.ndarray) -> tuple[np.ndarray, int]:
    """Aplica `M⁻¹` a cada vértice. Devolve `(posições, n_ignorados)`.

    Vértices inválidos — sem peso, ou com uma mistura degenerada (acontece
    quando pesos opostos se cancelam) — ficam onde estavam.
    """
    out = verts.copy()

    # Uma mistura de matrizes afins com pesos que somam 1 continua afim, então
    # basta o determinante do bloco 3x3 para achar as degeneradas.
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
    """Aplica `M` a cada vértice — o caminho direto, usado nos testes."""
    out = verts.copy()
    if valid.any():
        pts = np.concatenate([verts[valid], np.ones((int(valid.sum()), 1))], axis=1)
        out[valid] = np.einsum("nij,nj->ni", mats[valid], pts)[:, :3]
    return out
