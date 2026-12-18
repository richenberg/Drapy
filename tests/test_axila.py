"""Regressão: a axila — escolher a superfície certa entre duas opostas.

Na axila e no colo um vértice da roupa fica **entre duas superfícies de
corpo viradas uma para a outra**: a manga fica entre o braço e o tronco. O
vértice da manga pertence ao braço, mas se o tronco estiver mais perto, a
consulta por ponto mais próximo devolve o tronco — e então a correção empurra
o vértice *para longe do tronco*, ou seja, **para dentro do braço**. Quanto
mais o solver "corrige", mais fundo o vértice entra.

A normal da própria roupa é quem sabe a resposta: ela aponta para fora da
peça, logo o corpo que a peça veste está do lado oposto. Um raio nessa
direção acha o braço, não o tronco.

O fixture é feito à mão, sem primitivas do Blender: duas placas paralelas
viradas uma para a outra (tronco e braço) e um retalho de manga na fresta,
mais perto do tronco. Placas fechadas e manifold, para que "dentro ou fora"
tenha resposta — a lição do fixture de busto.
"""

import sys

import bpy  # noqa: F401
import numpy as np
from mathutils import Vector

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
import drapy  # noqa: E402,F401
from drapy.core import meshdata, pipeline, project  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  OK   " if ok else "  FALHA") + f" {name} {detail}")
    if not ok:
        FAILS.append(name)


# ------------------------------------------------------------------ fixture

#: A fresta da axila vai de x = -GAP a x = +GAP: 30 mm, como uma axila real.
GAP = 0.015
#: O retalho de manga fica nesta altura em x: mais perto do TRONCO (-GAP).
SLEEVE_X = -0.005
THICK = 0.12
#: Folga pedida. Maior que a meia-fresta de propósito: numa axila apertada as
#: duas folgas não cabem, e o teste é sobre QUAL delas o solver respeita.
OFFSET = 0.025


def box(cx, half_x):
    """Caixa fechada centrada em (cx, 0, 0), (verts, tris)."""
    hx, hy, hz = half_x, 0.20, 0.20
    v = np.array(
        [
            [cx - hx, -hy, -hz], [cx + hx, -hy, -hz],
            [cx + hx, hy, -hz], [cx - hx, hy, -hz],
            [cx - hx, -hy, hz], [cx + hx, -hy, hz],
            [cx + hx, hy, hz], [cx - hx, hy, hz],
        ],
        dtype=np.float64,
    )
    t = np.array(
        [
            [0, 2, 1], [0, 3, 2],   # base
            [4, 5, 6], [4, 6, 7],   # topo
            [0, 1, 5], [0, 5, 4],   # -y
            [2, 3, 7], [2, 7, 6],   # +y
            [1, 2, 6], [1, 6, 5],   # +x
            [3, 0, 4], [3, 4, 7],   # -x
        ],
        dtype=np.int32,
    )
    return v, t


def build_body():
    """Tronco à esquerda da fresta, braço à direita. Normais para fora."""
    # tronco: ocupa x em [-GAP-THICK, -GAP]
    tv, tt = box(-GAP - THICK / 2.0, THICK / 2.0)
    # braço: ocupa x em [+GAP, +GAP+THICK]
    av, at = box(GAP + THICK / 2.0, THICK / 2.0)
    verts = np.vstack([tv, av])
    tris = np.vstack([tt, at + len(tv)])
    return verts, tris


def build_sleeve(nx=7, nz=7):
    """Retalho plano em x = SLEEVE_X, com a normal apontando para -x.

    A manga veste o braço: o lado de fora dela olha para o tronco. Essa é
    justamente a configuração que engana o ponto mais próximo.
    """
    ys = np.linspace(-0.09, 0.09, nx)
    zs = np.linspace(-0.09, 0.09, nz)
    verts = np.array([[SLEEVE_X, y, z] for z in zs for y in ys], dtype=np.float64)

    tris = []
    edges = []
    for j in range(nz):
        for i in range(nx):
            k = j * nx + i
            if i + 1 < nx:
                edges.append([k, k + 1])
            if j + 1 < nz:
                edges.append([k, k + nx])
            if i + 1 < nx and j + 1 < nz:
                # enrolamento tal que a normal aponte para -x
                tris.append([k, k + nx, k + 1])
                tris.append([k + 1, k + nx, k + nx + 1])
    return verts, np.array(tris, dtype=np.int32), np.array(edges, dtype=np.int32)


def to_arm(pos):
    """Distância com sinal de cada vértice à face do BRAÇO (x = +GAP).

    Positivo = ainda na fresta; negativo = entrou no braço.
    """
    return GAP - pos[:, 0]


def to_torso(pos):
    """Distância com sinal à face do TRONCO (x = -GAP)."""
    return pos[:, 0] - (-GAP)


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)

    bpos, btris = build_body()
    bvh = meshdata.build_bvh(bpos, btris)

    gpos, gtris, gedges = build_sleeve()

    normals = meshdata.vertex_normals(gpos, gtris)
    check(
        "a manga olha para o tronco (-x)",
        float(normals[:, 0].mean()) < -0.9,
        f"(normal média x {normals[:, 0].mean():.2f})",
    )

    d_arm0 = to_arm(gpos).min()
    d_torso0 = to_torso(gpos).min()
    check(
        "a manga começa na fresta, mais perto do TRONCO",
        d_arm0 > 0.0 and d_torso0 > 0.0 and d_torso0 < d_arm0,
        f"(tronco {d_torso0 * 1000:.0f} mm, braço {d_arm0 * 1000:.0f} mm)",
    )

    # ------------------------------------------------ a correspondência crua
    # Com que superfície o ponto mais próximo casa? Com a errada.
    near_x = []
    for p in gpos:
        loc, _, _, _ = bvh.find_nearest(Vector(p), 0.25)
        near_x.append(loc.x if loc is not None else np.nan)
    near_x = np.array(near_x)
    check(
        "o ponto mais próximo casa com o TRONCO (a superfície errada)",
        bool(np.all(near_x < 0.0)),
        f"({int((near_x < 0).sum())}/{len(near_x)} no tronco)",
    )

    # ------------------------------------------------------------- o ajuste
    # A manga está a 10 mm do tronco e a 20 mm do braço, e pede 25 mm de
    # folga. Não cabe dos dois lados: o solver tem de escolher. O lado certo
    # é o braço, que é o que a manga veste. Pelo ponto mais próximo ele
    # escolhe o tronco e empurra a manga para cima do braço.
    cfg = pipeline.FitSettings(
        offset=OFFSET,
        iterations=6,
        depen_margin=0.001,
        stretch_stiffness=0.5,
        bend_stiffness=0.15,
    )
    out, rep = pipeline.fit(gpos.copy(), gtris, gedges, bvh, cfg)

    check("posições finitas", bool(np.all(np.isfinite(out))))

    d_arm = to_arm(out)
    d_torso = to_torso(out)

    check(
        "a manga NÃO entrou no braço",
        float(d_arm.min()) > 0.0,
        f"(pior vértice {d_arm.min() * 1000:.1f} mm da face do braço)",
    )
    check(
        "a manga guarda a folga pedida do braço",
        float(d_arm.min()) >= cfg.offset * 0.8,
        f"({d_arm.min() * 1000:.1f} mm, pedido {cfg.offset * 1000:.0f} mm)",
    )
    check(
        "a manga continua fora do tronco",
        float(d_torso.min()) > 0.0,
        f"({d_torso.min() * 1000:.1f} mm)",
    )
    check(
        "a manga se afastou do BRAÇO, não do tronco",
        float(d_arm.mean()) > d_arm0,
        f"(braço {d_arm0 * 1000:.0f} -> {d_arm.mean() * 1000:.0f} mm)",
    )

    # -------------------------------------------- a correspondência guiada
    # Direto na função, sem o resto do pipeline: com a guia, o alvo é o braço.
    targets, valid = project.project_preserve(
        gpos.copy(), bvh,
        min_offset=OFFSET,
        max_distance=0.25,
        normals=normals,
    )
    moved = valid > 0.5
    check("a projeção guiada corrigiu a manga inteira",
          int(moved.sum()) == len(gpos), f"({int(moved.sum())}/{len(gpos)})")
    if moved.any():
        dx = (targets[moved] - gpos[moved])[:, 0]
        check(
            "a projeção guiada empurra para -x (longe do braço)",
            float(dx.max()) < 0.0,
            f"(deslocamento x de {dx.min() * 1000:.0f} a {dx.max() * 1000:.0f} mm)",
        )

    print()
    if FAILS:
        print("FALHAS:", ", ".join(FAILS))
        sys.exit(1)
    print("test_axila.py: tudo certo")


main()
