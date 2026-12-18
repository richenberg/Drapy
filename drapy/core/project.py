"""Etapa 1 — projeção tipo *shrinkwrap*.

Reproduz o esquema do METATAILOR: constrói raios para **dentro e para fora**
(`ConstructRaysForShrinkwrappingInward/Outward`), converte acertos em
deslocamentos (`ShrinkwrapHitsToOffsets...`) e descarta acertos ruins
(`InvalidateHits`). Um `find_nearest` serve de rede de segurança.

**Ponto central: a folga é por vértice, não global.**
A folga de um casaco *é* o desenho dele — a barra solta, a frente aberta, a
manga larga. Puxar todo vértice para uma mesma distância da pele transforma
qualquer peça num collant. Por isso a folga original de cada vértice é medida
antes de tudo e usada como alvo.
"""

from __future__ import annotations

import numpy as np
from mathutils import Vector


def measure_standoff(verts: np.ndarray, bvh, search_distance: float) -> np.ndarray:
    """Distância com sinal de cada vértice à pele (negativa = dentro).

    `NaN` onde não há corpo ao alcance. Medida uma única vez, sobre a malha
    original, para servir de referência de folga.
    """
    n = len(verts)
    out = np.full(n, np.nan)

    for i in range(n):
        loc, nrm, _, _ = bvh.find_nearest(Vector(verts[i]), search_distance)
        if loc is None:
            continue
        out[i] = float(np.dot(verts[i] - np.array(loc), np.array(nrm)))

    return out


#: Cosseno mínimo entre a normal do corpo e o raio. Abaixo disso o acerto é
#: rasante — a superfície está quase paralela ao raio e a normal ali não diz
#: nada confiável sobre "de que lado está o corpo".
_MIN_ALIGN = 0.25

#: Quantas faces rasantes ou de costas o raio pode atravessar antes de
#: desistir. Numa axila ou num vinco o raio raspa várias antes de achar a
#: face que realmente olha para o vértice.
_MAX_PASS = 8


def _ray_contact(bvh, origin, direction, reach, min_align=_MIN_ALIGN):
    """Primeiro acerto ao longo de `direction` que de fato olha para a origem.

    Descarta dois tipos de acerto ruim e, em vez de desistir, **avança a
    origem e tenta de novo**:

    * *de costas* — a face aponta para o mesmo lado do raio (`nrm · dir > 0`);
      é a parede de trás do corpo, vista por dentro;
    * *rasante* — a face é quase paralela ao raio; a normal ali é ambígua.

    Devolve `(loc, nrm, dist_total)` ou `None`.
    """
    o = Vector(origin)
    d = Vector(direction)
    travelled = 0.0
    remaining = reach

    for _ in range(_MAX_PASS):
        if remaining <= 0.0:
            return None
        loc, nrm, _, dist = bvh.ray_cast(o, d, remaining)
        if loc is None:
            return None
        if nrm.dot(d) <= -min_align:
            return loc, nrm, travelled + dist
        # Acerto ruim: passa por ele e continua. O épsilon evita reacertar a
        # mesma face por erro de arredondamento.
        step = dist + 1e-6
        o = o + d * step
        travelled += step
        remaining -= step

    return None


def face_backed(bvh, point, surface, normal, signed, reach):
    """Existe face de verdade na direção em que este contato manda empurrar?

    O `find_nearest` devolve o ponto mais próximo da superfície e a normal do
    **triângulo** onde ele caiu. Quando esse ponto cai numa **borda aberta**
    da malha do corpo, a normal dali não diz nada sobre de que lado o corpo
    está, e o sinal sai errado por muito.

    O caso mínimo é um tubo sem tampa. Para um vértice logo acima da boca,
    sobre o eixo, o ponto mais próximo é o aro e a normal do aro é radial:
    `(vértice - aro) · normal` dá **-300 mm**, o vértice é declarado 30 cm
    dentro do corpo, e a correção o teleporta radialmente para longe. Corpos
    abertos são a regra — torso cortado na cintura, cabeça sem pescoço, uma
    peça servindo de corpo.

    O remédio é um raio na direção da correção: se há face ali, o contato é
    real; se não há nada, o ponto mais próximo era borda e é melhor não tocar
    no vértice. **Em malha fechada esse raio sempre acerta**, e por isso a
    verificação não muda resultado nenhum nos fixtures fechados — isso está
    medido no `test_borda.py`, diferença 0,0 m.

    Ideia lida do `fit.py::face_contact` do cvELD ShellFitBrush (Land-Y,
    GPL-3.0-or-later); o código é daqui.
    """
    dist = float(np.linalg.norm(point - surface))
    if dist < 1e-8:
        # Encostado na superfície: não há direção confiável, e também não há
        # teleporte possível. Aceita.
        return True
    # De fora, o corpo está contra a normal; de dentro, a favor dela.
    direction = -normal if signed >= 0.0 else normal
    span = max(dist * 2.0, reach) + 1e-8
    return bvh.ray_cast(Vector(point), Vector(direction), span)[0] is not None


def _nearest(verts, i, bvh, region_bvh, region_mask, max_distance):
    """Ponto do corpo correspondente a este vértice.

    Quando o vértice pertence a uma região pareada (o busto, por exemplo), a
    consulta vai primeiro à **sub-malha daquela região**. Sem isso, o ponto
    mais próximo de um vértice sobre o seio costuma ser a costela logo abaixo
    dele: o vértice assenta ali e a própria mama fica para fora do tecido.
    O corpo inteiro continua valendo como rede de segurança.
    """
    if region_bvh is not None and region_mask is not None and region_mask[i] > 0.5:
        loc, nrm, idx, dist = region_bvh.find_nearest(Vector(verts[i]), max_distance)
        if loc is not None:
            return loc, nrm, idx, dist
    return bvh.find_nearest(Vector(verts[i]), max_distance)


def project_preserve(
    verts: np.ndarray,
    bvh,
    min_offset,
    max_distance: float,
    tighten: float = 0.0,
    region_bvh=None,
    region_mask: np.ndarray | None = None,
    normals: np.ndarray | None = None,
    require_face: bool = True,
):
    """Modo conservador: corrige **só quem viola a folga mínima**.

    Com a peça já posicionada no corpo, "ajustar" não deve reprojetar tudo —
    deve resolver a interpenetração e deixar o resto onde está. Um vértice
    que já está confortável não é tocado.

    Tudo aqui usa **uma única consulta** (`find_nearest`): medir a folga com
    uma consulta e aplicar a correção usando outra foi o erro que colapsou
    casacos — a folga medida no peito acabava aplicada num ponto do corpo a
    15 cm de distância, teletransportando o vértice.

    `tighten` (0..1) aperta também os vértices folgados, em direção à folga
    mínima, para quando o usuário quiser uma peça mais justa.

    **A correção é só ao longo da normal, nunca de lado.** O alvo não é o
    ponto `superfície + normal × folga`, e sim a *desigualdade* contra o plano
    tangente: `normal · ponto ≥ normal · superfície + folga`. A diferença
    entre as duas formas é exatamente a componente tangencial — e é ela que
    pregava o vértice.

    Com o alvo pontual, um vértice sobre a mama tem como vizinho mais próximo
    a costela logo abaixo, e era arrastado para cima dela: deslizava para
    baixo, para dentro do vinco, e ali ficava, porque de lá a costela continua
    sendo o vizinho mais próximo. Descartando a componente tangencial, o
    vértice só é empurrado para fora; de lado ele fica **livre para deslizar**
    pela pele, levado pela relaxação, até achar onde o tecido de fato cabe.

    Medido no torso redondo do `test_bust.py`, essa troca sozinha **não mudou
    nada** (10,1 → 10,2 mm de folga; 835 → 835 vértices de mama furando o
    pano). Num corpo convexo o ponto mais próximo já fica quase na direção da
    normal, e a componente tangencial é desprezível. Ela só aparece onde o
    corpo é côncavo — vinco sob a mama, axila, vão do pescoço. Está aqui por
    ser a formulação correta de um shrinkwrap, não por um ganho medido.

    `normals` (as normais da roupa) liga a **correspondência por raio
    guiado** — veja `_ray_contact`. É ela que resolve a axila; sem normais o
    comportamento é o antigo, só por ponto mais próximo.

    `require_face` exige que exista face de verdade na direção da correção —
    veja `face_backed`. Protege contra borda aberta na malha do corpo, onde o
    sinal sai invertido e o vértice é teleportado. Em malha fechada não muda
    nada.
    """
    n = len(verts)
    targets = verts.copy()
    valid = np.zeros(n, dtype=np.float64)

    # A folga mínima é por vértice: uma região pareada (o busto) pede mais.
    mo = np.broadcast_to(np.asarray(min_offset, dtype=np.float64), (n,))

    # Numa região pareada o usuário já disse com que parte do corpo casar; o
    # raio não tem o direito de desmentir a marcação dele.
    paired = region_bvh is not None and region_mask is not None
    use_rays = normals is not None

    for i in range(n):
        loc, nrm, _, _ = _nearest(verts, i, bvh, region_bvh, region_mask, max_distance)
        if loc is None:
            continue  # corpo longe demais: não é problema nosso

        surface = np.array(loc)
        normal = np.array(nrm)
        signed = float(np.dot(verts[i] - surface, normal))
        want = float(mo[i])

        # O raio guiado custa caro — é o dobro de consultas ao BVH, e mais a
        # cada face rasante atravessada. Mas ele só pode mudar a resposta de
        # quem está violando a folga: `find_nearest` devolve o mínimo global,
        # então se o vizinho mais próximo já está a `want` de distância,
        # nenhuma outra superfície do corpo está mais perto que isso, e o
        # vértice ficaria parado de qualquer jeito. A guarda é otimização
        # pura: o resultado sai bit a bit igual (diferença 0,0 m medida).
        # Medido no mesmo processo, melhor de 3, em 24 k vértices: 4,70 s sem
        # raio nenhum, 5,15 s com raio e guarda, 6,53 s sem a guarda.
        if use_rays and (signed < want or tighten > 0.0):
            if not (paired and region_mask[i] > 0.5):
                nvec = Vector(normals[i])
                if nvec.length_squared > 1e-18:
                    # A roupa veste o corpo que está do lado de DENTRO dela, ou
                    # seja, na direção oposta à sua normal. Esse raio responde
                    # "que parte do corpo está sob este vértice" — na axila, o
                    # braço, e não o tronco que por acaso está mais perto.
                    guided = _ray_contact(bvh, verts[i], -nvec, max_distance)
                    if guided is not None:
                        g_surface = np.array(guided[0])
                        g_normal = np.array(guided[1])
                        g_signed = float(np.dot(verts[i] - g_surface, g_normal))
                        # O ponto mais próximo ainda tem a última palavra quando
                        # acusa penetração de verdade: a guia pode estar olhando
                        # para o outro lado enquanto um osso fino já furou o pano
                        # por aqui.
                        if signed >= min(0.0, g_signed):
                            surface, normal, signed = g_surface, g_normal, g_signed

        if require_face and (signed < want or tighten > 0.0):
            # O raio só vale a pena para quem vai mesmo ser movido; para quem
            # já está confortável e sem `tighten` a função sai abaixo de
            # qualquer jeito. Mesma guarda do raio guiado, pelo mesmo motivo.
            if not face_backed(bvh, verts[i], surface, normal, signed, max_distance):
                continue

        if signed < want:
            # Dentro do corpo, ou perto demais: empurra para a folga mínima.
            desired = want
        elif tighten > 0.0:
            # Confortável, mas o usuário pediu para apertar.
            desired = signed * (1.0 - tighten) + want * tighten
        else:
            continue  # já está bem: não encosta

        # Só a componente normal. `verts[i] + normal * (desired - signed)` é o
        # mesmo que `surface + tangencial + normal * desired`.
        targets[i] = verts[i] + normal * (desired - signed)
        valid[i] = 1.0

    return targets, valid


def project_conform(
    verts: np.ndarray,
    normals: np.ndarray,
    bvh,
    offset,
    max_distance: float,
    normal_tolerance: float = 0.0,
    region_bvh=None,
    region_mask: np.ndarray | None = None,
):
    """Modo colado à pele: traz **todo** vértice para a mesma folga.

    Só serve para peças justas (segunda pele, meias, luvas). Num casaco isto
    fecha a frente aberta e colapsa as mangas — por isso não é o padrão.

    Posição alvo de cada vértice da roupa sobre o corpo.

    Retorna `(targets, valid)`:
      * `targets` (N,3) — posição desejada, já afastada pela folga do vértice
      * `valid`   (N,)  — 1.0 onde há um acerto confiável, 0.0 onde não há

    A ordem de busca importa: o raio **para dentro** tem prioridade porque
    responde "que parte do corpo está sob este vértice". O ponto mais próximo
    só entra como último recurso — perto da axila, por exemplo, ele agarraria
    o tronco em vez do braço, e a manga desabaria sobre o peito.
    """
    n = len(verts)
    targets = verts.copy()
    valid = np.zeros(n, dtype=np.float64)

    if n == 0:
        return targets, valid

    off = np.broadcast_to(np.asarray(offset, dtype=np.float64), (n,))

    for i in range(n):
        origin = Vector(verts[i])
        nvec = Vector(normals[i])
        has_normal = nvec.length_squared > 0.0

        point = None
        normal = None

        # 0 — região pareada: o alvo tem de estar na mesma parte do corpo.
        if region_bvh is not None and region_mask is not None and region_mask[i] > 0.5:
            near = region_bvh.find_nearest(origin, max_distance)
            if near[0] is not None:
                point, normal = near[0], near[1]

        # 1 — raio para dentro: o corpo logo abaixo deste vértice.
        if point is None and has_normal:
            hit = bvh.ray_cast(origin, -nvec, max_distance)
            if hit[0] is not None and _agrees(nvec, hit[1], normal_tolerance):
                point, normal = hit[0], hit[1]

            # 2 — raio para fora: o vértice ficou dentro do corpo.
            if point is None:
                hit = bvh.ray_cast(origin, nvec, max_distance)
                if hit[0] is not None and _agrees(nvec, hit[1], normal_tolerance):
                    point, normal = hit[0], hit[1]

        # 3 — rede de segurança.
        if point is None:
            near = bvh.find_nearest(origin, max_distance)
            if near[0] is not None and (
                not has_normal or _agrees(nvec, near[1], normal_tolerance)
            ):
                point, normal = near[0], near[1]

        if point is None:
            continue  # longe demais ou sem acerto confiável: `InvalidateHits`

        targets[i] = np.array(point) + np.array(normal) * off[i]
        valid[i] = 1.0

    return targets, valid


def _agrees(garment_normal, body_normal, tolerance: float) -> bool:
    """Rejeita acertos em faces viradas ao contrário."""
    if tolerance <= -1.0:
        return True
    return garment_normal.dot(body_normal) >= tolerance


def blend_towards(
    current: np.ndarray,
    targets: np.ndarray,
    valid: np.ndarray,
    weight: np.ndarray,
    step: float,
) -> np.ndarray:
    """Move os vértices parcialmente em direção ao alvo.

    Avançar por passos (em vez de saltar de uma vez) deixa a relaxação
    acompanhar e evita que a malha se dobre sobre si mesma.
    """
    amount = (valid * weight * step)[:, None]
    return current + (targets - current) * amount
