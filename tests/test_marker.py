"""Regressão: o marcador de busto puxa a taça alta demais para o peito.

O caso do usuário: uma blusinha cujo peito "fica muito alto". Ele põe um
marcador no bico da taça, liga o espelho e roda a ferramenta; a área em volta
do marcador desce até o peito da personagem.

Por que isso precisou de código novo: o pareamento de região que já existia
**não move nada**. Ele troca o alvo da consulta — faz o vértice da taça medir
distância até o seio em vez de até a costela — e um vértice 10 cm acima do
peito mede folga positiva contra o seio, conclui que está confortável e fica
onde está. O teste mede exatamente isso: com pareamento só, a taça não desce.
"""

import sys

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
import drapy  # noqa: E402,F401
from drapy.core import markers, meshdata, pipeline  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  OK   " if ok else "  FALHA") + f" {name} {detail}")
    if not ok:
        FAILS.append(name)


# ------------------------------------------------------------------ fixture

R_TORSO = 0.30
BULGE = 0.13
SIGMA = 0.105
#: Altura do bico do peito no CORPO.
BUST_Z = 0.18
#: Altura da taça na BLUSINHA: 12 cm acima, o defeito que o usuário descreve.
CUP_Z = BUST_Z + 0.12

BREAST_C = {
    "l": Vector((0.13, -0.270, BUST_Z)),
    "r": Vector((-0.13, -0.270, BUST_Z)),
}


def build():
    """Torso com duas mamas e uma blusinha cuja taça está alta demais.

    A taça da peça é uma protuberância do tubo, igual à do corpo mas 12 cm
    mais acima: é o molde de um peito que não está ali.
    """
    bpy.ops.wm.read_factory_settings(use_empty=True)

    # ------------------------------------------------------------- corpo
    bpy.ops.mesh.primitive_cylinder_add(vertices=64, radius=R_TORSO, depth=1.2)
    body = bpy.context.active_object
    body.name = "Body"
    mod = body.modifiers.new(name="Simple", type="SUBSURF")
    mod.subdivision_type = "SIMPLE"
    mod.levels = 4
    bpy.ops.object.modifier_apply(modifier=mod.name)

    g_breast = {s: body.vertex_groups.new(name=f"breast.{s}") for s in BREAST_C}
    g_spine = body.vertex_groups.new(name="spine_02.x")

    for v in body.data.vertices:
        radial = Vector((v.co.x, v.co.y, 0.0))
        if radial.length < 1e-6:
            g_spine.add([v.index], 1.0, "REPLACE")
            continue
        radial.normalize()
        best = max(
            (
                (s, BULGE * np.exp(-((v.co - c).length ** 2) / (2.0 * SIGMA**2)))
                for s, c in BREAST_C.items()
            ),
            key=lambda t: t[1],
        )
        side, amount = best
        v.co += radial * amount
        if amount > 0.02:
            g_breast[side].add([v.index], 1.0, "REPLACE")
        else:
            g_spine.add([v.index], 1.0, "REPLACE")
    body.data.update()

    # --------------------------------------------------------- blusinha
    bpy.ops.mesh.primitive_cylinder_add(vertices=64, radius=0.325, depth=1.0)
    garment = bpy.context.active_object
    garment.name = "Blusinha"
    mod = garment.modifiers.new(name="Simple", type="SUBSURF")
    mod.subdivision_type = "SIMPLE"
    mod.levels = 4
    bpy.ops.object.modifier_apply(modifier=mod.name)

    high = {s: Vector((c.x, c.y, CUP_Z)) for s, c in BREAST_C.items()}
    for v in garment.data.vertices:
        radial = Vector((v.co.x, v.co.y, 0.0))
        if radial.length < 1e-6:
            continue
        radial.normalize()
        amount = max(
            BULGE * np.exp(-((v.co - c).length ** 2) / (2.0 * SIGMA**2))
            for c in high.values()
        )
        v.co += radial * amount
    garment.data.update()

    return body, garment


def arrays(obj):
    m = meshdata.matrix_to_np(obj.matrix_world)
    pos = meshdata.transform_points(meshdata.read_vertices(obj.data), m)
    return pos, meshdata.read_triangles(obj.data), meshdata.read_edges(obj.data)


def body_bust_mask(body, mesh):
    want = {body.vertex_groups[n].index for n in ("breast.l", "breast.r")}
    out = np.zeros(len(mesh.vertices), dtype=bool)
    for vi, v in enumerate(mesh.vertices):
        out[vi] = sum(g.weight for g in v.groups if g.group in want) > 0.05
    return out


def uncovered(gpos, gtris, bpos, bnormals, body_mask):
    """Quantos vértices de mama do corpo ficaram fora do tecido."""
    gbvh = meshdata.build_bvh(gpos, gtris)
    miss = total = 0
    for vi in np.nonzero(body_mask)[0]:
        d = Vector(bnormals[vi])
        if d.length_squared < 1e-12:
            continue
        total += 1
        if gbvh.ray_cast(Vector(bpos[vi]), d, 0.5)[0] is None:
            miss += 1
    return miss, total


def main():
    body, garment = build()

    bpos, btris, _ = arrays(body)
    bvh = meshdata.build_bvh(bpos, btris)
    bnormals = meshdata.vertex_normals(bpos, btris)
    gpos, gtris, gedges = arrays(garment)

    body_mask = body_bust_mask(body, body.data)
    region_bvh, _ = meshdata.build_region_bvh(bpos, btris, body_mask)

    # ------------------------------------------------- o marcador e o espelho
    # O usuário põe UM marcador, no bico da taça do lado esquerdo — e ele põe
    # **em cima da peça**, que é onde dá para clicar. Pôr o marcador no ar,
    # alguns centímetros fora do tecido, estraga a conta: a folga medida sai
    # inflada e o puxão passa do peito. Aqui o marcador é o próprio vértice de
    # bico da taça, como se ele tivesse encaixado com snap.
    axis_xy = bpos.mean(axis=0)
    cup_hint = (
        (np.abs(gpos[:, 2] - CUP_Z) < 0.03)
        & (gpos[:, 1] < -0.05)
        & (gpos[:, 0] > axis_xy[0])
    )
    marker = gpos[markers.bust_apex(gpos, cup_hint, axis_xy, +1.0)]
    check(
        "o marcador está na taça da peça, não no ar",
        abs(marker[2] - CUP_Z) < 0.03,
        f"(z {marker[2]:.3f}, taça em {CUP_Z:.2f})",
    )
    mirrored = markers.mirror_x(marker, axis_xy[0])

    check(
        "o espelho reflete no eixo do corpo, não no x=0 do mundo",
        abs(mirrored[0] - (2 * axis_xy[0] - marker[0])) < 1e-12
        and abs(mirrored[1] - marker[1]) < 1e-12
        and abs(mirrored[2] - marker[2]) < 1e-12,
        f"({marker[0]:+.3f} -> {mirrored[0]:+.3f}, eixo {axis_xy[0]:+.3f})",
    )

    centers = np.vstack([marker, mirrored])

    # ------------------------------------------------- achar o peito do corpo
    deltas = []
    apexes = []
    for c in centers:
        d, ai = markers.bust_delta(bpos, bnormals, body_mask, axis_xy, c, 0.010)
        deltas.append(d)
        apexes.append(ai)
    deltas = np.array(deltas)

    # Quanto a taça tem de descer, pela geometria do fixture: o bico da taça
    # está num anel da malha, o do peito em outro, então a conta não dá os
    # 12 cm de desenho na bala.
    queda = marker[2] - bpos[apexes[0]][2]

    check("achou um bico de peito de cada lado", len(set(apexes)) == 2,
          f"(z {bpos[apexes[0]][2]:.3f} e {bpos[apexes[1]][2]:.3f})")
    check(
        "o bico achado está na altura do peito do CORPO",
        all(abs(bpos[a][2] - BUST_Z) < 0.05 for a in apexes),
        f"(z {bpos[apexes[0]][2]:.3f}, esperado {BUST_Z:.2f})",
    )
    check(
        "o puxão é para BAIXO, do tamanho da diferença de altura",
        bool(np.all(deltas[:, 2] < -0.05))
        and abs(deltas[0][2] + queda) < 0.02,
        f"(dz {deltas[0][2] * 100:.1f} cm, diferença de altura "
        f"{-queda * 100:.1f} cm)",
    )
    check(
        "o puxão é quase só vertical: não enterra a taça no corpo",
        float(np.linalg.norm(deltas[0][:2])) < abs(deltas[0][2]) * 0.3,
        f"(lateral {np.linalg.norm(deltas[0][:2]) * 1000:.0f} mm contra "
        f"{abs(deltas[0][2]) * 1000:.0f} mm de queda)",
    )

    # ----------------------------------------------------------- a queda
    w = markers.region_weights(gpos, centers, 0.08)
    check("a queda nunca passa de 1 nem fica negativa",
          bool(w.min() >= 0.0 and w.max() <= 1.0),
          f"({w.min():.2f}..{w.max():.2f})")
    # A peça do fixture é um tubo grande; duas taças de 8 cm de raio são uma
    # fatia pequena dela. O que importa é serem um punhado de vértices de
    # verdade e ficarem localizadas, não a fração.
    check("a área marcada tem vértices de sobra",
          int((w > 0.5).sum()) > 50,
          f"({int((w > 0.5).sum())} no miolo, {int((w > 0).sum())} com algum peso)")
    check("a área marcada é local, não a peça inteira",
          (w > 0).mean() < 0.35,
          f"({(w > 0).mean() * 100:.1f}% da peça tocada)")
    check("a barra da blusa fica de fora", w[gpos[:, 2] < -0.3].max() < 1e-9)

    # --------------------------------------------- pareamento sozinho NÃO move
    cfg = pipeline.FitSettings(iterations=6)
    gmask_painted = (w > 0.5).astype(np.float64)
    só_pareado, _ = pipeline.fit(
        gpos.copy(), gtris, gedges, bvh, cfg,
        region_mask=gmask_painted, region_bvh=region_bvh,
    )
    cup = w > 0.5
    desceu_pareado = float((gpos[cup][:, 2] - só_pareado[cup][:, 2]).mean())
    check(
        "só o pareamento NÃO desce a taça (é o bug do usuário)",
        desceu_pareado < 0.02,
        f"(desceu {desceu_pareado * 100:.1f} cm)",
    )

    # ------------------------------------------------------ com o marcador
    puxado, peso = markers.pull(gpos.copy(), centers, deltas, 0.08)
    check("o peso devolvido pelo puxão bate com a queda",
          float(np.abs(peso - w).max()) < 1e-12)

    desceu = float((gpos[cup][:, 2] - puxado[cup][:, 2]).mean())
    check(
        "o marcador desce a taça até o peito",
        abs(desceu - queda) < 0.03,
        f"(desceu {desceu * 100:.1f} cm, contra {desceu_pareado * 100:.1f} cm "
        f"só com pareamento)",
    )
    check(
        "fora do raio a peça não se mexe",
        float(np.abs(puxado[w < 1e-9] - gpos[w < 1e-9]).max()) < 1e-12,
        f"({int((w < 1e-9).sum())} vértices intocados)",
    )

    com_marcador, rep = pipeline.fit(
        puxado, gtris, gedges, bvh, cfg,
        region_mask=peso, region_bvh=region_bvh,
    )
    check("o ajuste roda por cima do puxão", bool(np.all(np.isfinite(com_marcador))))

    # ------------------------------------------------------------ cobertura
    miss_0, total = uncovered(gpos, gtris, bpos, bnormals, body_mask)
    miss_par, _ = uncovered(só_pareado, gtris, bpos, bnormals, body_mask)
    miss_mark, _ = uncovered(com_marcador, gtris, bpos, bnormals, body_mask)


    # O que o marcador promete é **posição**, e isso já está verificado acima:
    # a taça desce até a altura do peito. Cobrir o bico do peito é outro
    # problema, e medido não melhora com o marcador — os descobertos que
    # sobram estão todos no anel mais saliente da mama, onde o limite é folga
    # e iterações, não para onde o tecido está mirando. Afirmar aqui que o
    # marcador melhora cobertura seria prometer o que ele não faz; o que ele
    # não pode é PIORAR.
    check(
        "o marcador não piora a cobertura",
        miss_mark <= miss_par,
        f"(mamas furando o pano: início {miss_0}, pareado {miss_par}, "
        f"marcador {miss_mark}, de {total})",
    )

    # A segunda alavanca, para registro: folga e iterações, por cima do
    # marcador. É o que resolve o anel do bico.
    folgado, _ = pipeline.fit(
        puxado.copy(), gtris, gedges, bvh,
        pipeline.FitSettings(iterations=20, offset=0.020),
        region_mask=peso, region_bvh=region_bvh,
    )
    miss_folgado, _ = uncovered(folgado, gtris, bpos, bnormals, body_mask)
    # Era a segunda alavanca contra o anel do bico, e valia: cobertura caía
    # pela metade. Hoje as sondas dentro das faces já entregam o peito inteiro
    # coberto nos padrões, então não há o que esta alavanca melhore — só o que
    # ela possa estragar, e é isso que fica travado aqui.
    check(
        "folga maior e mais iterações não estragam a cobertura",
        miss_folgado <= miss_mark and miss_folgado < total * 0.01,
        f"({miss_folgado} descobertos, contra {miss_mark} nos padrões, "
        f"de {total})",
    )
    check(
        "e a taça continua na altura do peito depois disso",
        abs(float(folgado[cup][:, 2].mean()) - float(com_marcador[cup][:, 2].mean())) < 0.03,
        f"(z {folgado[cup][:, 2].mean():.3f})",
    )

    print()
    if FAILS:
        print("FALHAS:", ", ".join(FAILS))
        sys.exit(1)
    print("test_marker.py: tudo certo")


main()
