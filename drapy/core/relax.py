"""Etapa 3 — relaxação de tecido.

Equivale ao `RunClothRelaxation` / `stretchStiffness` / `_bendingStiffness`.
Depois da projeção, a malha fica com triângulos esticados e amassados; aqui
ela é redistribuída preservando o comprimento original das arestas (rigidez
de estiramento) e a curvatura local (rigidez de dobra).

Usa projeção de restrições estilo *Position Based Dynamics*, em forma de
Jacobi (todas as correções são acumuladas e aplicadas de uma vez), que é
vetorizável em numpy — diferente de Gauss-Seidel, que exigiria laço em Python.
"""

from __future__ import annotations

import numpy as np

from .meshdata import Topology


#: Quantas bisseções o limite de dobra tenta antes de desistir. Cada uma puxa
#: os vértices da face invertida à metade do caminho de volta, então 4 passes
#: deixam a correção em 1/16 dela — na prática, desfeita. Mais que isso é
#: gastar normal de face para mover 6% de coisa nenhuma.
_FOLD_PASSES = 4


def _face_normals(pos: np.ndarray, tris: np.ndarray) -> np.ndarray:
    """Normais de face **não** normalizadas. O sinal é o que interessa aqui, e
    evitar a raiz quadrada é de graça: o produto escalar entre duas normais
    não normalizadas tem o mesmo sinal que entre as normalizadas."""
    return np.cross(pos[tris[:, 1]] - pos[tris[:, 0]],
                    pos[tris[:, 2]] - pos[tris[:, 0]])


def _unflip(prev: np.ndarray, new: np.ndarray, tris: np.ndarray) -> np.ndarray:
    """Desfaz, por bisseção, a parte do passo que inverteu algum triângulo.

    Dividir as correções de Jacobi pela valência mantém o solver estável no
    conjunto (veja o aviso acima), mas não impede o caso **local** em que a
    soma das correções que chegam a um vértice o leva para o outro lado do seu
    próprio triângulo. A face vira do avesso, a normal inverte, e a restrição
    de dobra passa a defender a forma errada a partir dali.

    Medido no fixture do busto, 6 ciclos: 310 faces invertem durante os passos
    e 43 terminam invertidas em relação ao repouso; com 20 iterações de
    relaxação são 1910 e a menor área vai a 1,7e-07.

    A ideia de limitar a dobra por passo vem do
    `fit_cloth.py::fold_constraints` do cvELD ShellFitBrush (Land-Y,
    GPL-3.0-or-later). A forma aqui é deliberadamente mais simples: em vez de
    restrição de diedro entre faces vizinhas — que precisa da tabela de pares
    de faces e de um ângulo de folga — o passo é **verificado** depois do fato
    e desfeito onde inverteu. Ataca o sintoma, não precisa de tabela nenhuma, e
    só toca nos vértices culpados.
    """
    if tris is None or len(tris) == 0:
        return new

    n_prev = _face_normals(prev, tris)
    out = new

    for _ in range(_FOLD_PASSES):
        bad = np.einsum("ij,ij->i", n_prev, _face_normals(out, tris)) < 0.0
        if not bad.any():
            break
        if out is new:
            out = new.copy()
        touched = np.unique(tris[bad])
        out[touched] = 0.5 * (out[touched] + prev[touched])

    return out


def relax(
    positions: np.ndarray,
    rest: np.ndarray,
    edges: np.ndarray,
    topo: Topology,
    iterations: int,
    stretch_stiffness: float,
    bend_stiffness: float,
    pinned: np.ndarray | None = None,
    stretch_min: float = 1.0,
    stretch_max: float = 1.0,
    stretch_inner: float = 0.0,
    tris: np.ndarray | None = None,
    limit_fold: bool = False,
) -> np.ndarray:
    """Relaxa a malha mantendo sua forma original como referência.

    `pinned` (N,) em 0..1 indica o quanto cada vértice resiste a ser movido:
    1.0 é imóvel. Os vértices rígidos entram aqui, para a relaxação não
    desfazer o que a etapa de rigidez montou.

    `stretch_min`/`stretch_max` são a **banda admissível** do comprimento de
    cada aresta, em múltiplos do repouso, e `stretch_inner` a mola fraca que
    age dentro dela. A ideia vem do `fit_cloth.py::edge_project` do cvELD
    ShellFitBrush (Land-Y, GPL-3.0-or-later) — só a ideia; a formulação de
    Jacobi com `inv_count` abaixo é a daqui.

    Por que: puxar toda aresta para o comprimento exato de repouso, toda
    iteração, faz a mola brigar com a projeção justamente onde o tecido
    PRECISA esticar para subir num relevo. Dentro da banda o comprimento é
    livre; fora dela a correção é cheia, e é isso que dá um **teto duro** de
    estiramento que a mola fraca sozinha nunca deu.

    Com `stretch_min = stretch_max = 1.0` e `stretch_inner = 0.0` o alvo é o
    repouso exato e esta função reproduz a versão anterior — é assim que o
    `test_band.py` mede a configuração "mola dura" contra a banda.

    `limit_fold` (precisa de `tris`) impede que um passo inverta triângulo —
    veja `_unflip`. Desligado por padrão **nesta função** para não mudar o
    comportamento de quem a chama sem saber; o `pipeline` liga.
    """
    pos = positions.copy()
    if iterations <= 0 or len(edges) == 0:
        return pos

    # Mobilidade: o inverso da "massa" em PBD.
    if pinned is None:
        mobility = np.ones(len(pos))
    else:
        mobility = np.clip(1.0 - pinned, 0.0, 1.0)

    rest_len = np.linalg.norm(rest[edges[:, 1]] - rest[edges[:, 0]], axis=1)
    # Arestas degeneradas não impõem restrição.
    live = rest_len > 1e-9
    e0, e1 = edges[live, 0], edges[live, 1]
    rest_len = rest_len[live]

    w0 = mobility[e0]
    w1 = mobility[e1]
    wsum = w0 + w1
    movable = wsum > 1e-9

    # Curvatura local da forma original, para a restrição de dobra.
    rest_lap = rest - topo.neighbor_average(rest)

    # Quantas restrições tocam cada vértice. Numa relaxação de Jacobi as
    # correções de todas as arestas chegam ao mesmo tempo; somá-las sem
    # dividir faz um vértice de valência 6 receber 6x a correção necessária,
    # e o solver diverge. Dividir pela contagem é o que o torna estável.
    constraint_count = np.zeros(len(pos))
    np.add.at(constraint_count, e0, 1.0)
    np.add.at(constraint_count, e1, 1.0)
    inv_count = 1.0 / np.maximum(constraint_count, 1.0)

    share0 = (w0 / np.where(wsum > 1e-9, wsum, 1.0))[:, None]
    share1 = (w1 / np.where(wsum > 1e-9, wsum, 1.0))[:, None]

    # Banda admissível, já em metros por aresta. `np.clip` com mínimo acima do
    # máximo devolve o máximo sem avisar, então a ordem é garantida aqui — uma
    # banda invertida viraria um alvo mudo e difícil de rastrear.
    lo = float(min(stretch_min, stretch_max))
    hi = float(max(stretch_min, stretch_max))
    band_lo = rest_len * lo
    band_hi = rest_len * hi
    inner = float(np.clip(stretch_inner, 0.0, 1.0))
    degenerate = abs(hi - lo) < 1e-9 and abs(lo - 1.0) < 1e-9

    fold_guard = limit_fold and tris is not None and len(tris) > 0

    for _ in range(iterations):
        # A foto de antes do passo. Só é tirada quando há guarda de dobra: é
        # uma cópia de (N,3) por iteração, e não se paga o que não se usa.
        before = pos.copy() if fold_guard else None

        # ---- restrição de estiramento (comprimento das arestas) ----
        # A banda vale mesmo com a mola zerada: o teto de estiramento é dela,
        # não da mola. Só a banda degenerada depende de `stretch_stiffness`.
        if stretch_stiffness > 0.0 or not degenerate:
            delta = pos[e1] - pos[e0]
            length = np.linalg.norm(delta, axis=1)
            ok = length > 1e-9

            direction = np.zeros_like(delta)
            direction[ok] = delta[ok] / length[ok, None]

            # Alvo: o comprimento de hoje, se ele cabe na banda; a borda da
            # banda, se passou; e, nos dois casos, um empurrãozinho de volta
            # para o repouso. Sem a banda (lo = hi = 1) isto é exatamente
            # `rest_len`, e nada muda.
            if degenerate:
                target = rest_len
                stiff = stretch_stiffness
            else:
                target = np.clip(length, band_lo, band_hi)
                if inner > 0.0:
                    target = target + (rest_len - target) * inner
                # Autoridade por aresta: quem saiu da banda volta com força
                # TOTAL; quem está dentro sente só a mola fraca do usuário.
                # Medido: com a força do usuário (0,5) também no excesso, a
                # banda não limita nada — o 99º percentil do estiramento subiu
                # de 1,88x para 2,34x em vez de cair, porque dividir ainda pela
                # valência deixa a correção em ~8% do erro por iteração. É
                # essa distinção que transforma a banda num teto.
                outside = (length < band_lo) | (length > band_hi)
                stiff = np.where(outside, 1.0, stretch_stiffness)[:, None]

            error = (length - target)[:, None] * direction * stiff

            corr = np.zeros_like(pos)
            apply = ok & movable

            np.add.at(corr, e0[apply], (error * share0)[apply])
            np.add.at(corr, e1[apply], (-error * share1)[apply])

            # A força já entrou em `error`, por aresta. Aqui sobra a divisão
            # pela valência, que é o que mantém o Jacobi estável.
            pos += corr * inv_count[:, None]

        # ---- restrição de dobra (preserva a curvatura original) ----
        if bend_stiffness > 0.0:
            lap = pos - topo.neighbor_average(pos)
            corr = (rest_lap - lap) * bend_stiffness
            pos += corr * mobility[:, None]

        # ---- limite de dobra: o passo não pode virar triângulo do avesso ----
        # Depois das duas restrições, não entre elas: o que importa é o passo
        # inteiro. A dobra pode muito bem consertar o que o estiramento torceu,
        # e desfazer no meio do caminho seria cobrar por um defeito que não
        # chegou a existir.
        if fold_guard:
            pos = _unflip(before, pos, tris)

    return pos
