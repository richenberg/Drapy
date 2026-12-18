"""Passo 2a: o ponto mais próximo tem de estar numa face de verdade.

O `find_nearest` de um BVH devolve o ponto mais próximo da superfície e a
normal do **triângulo** onde ele caiu. Quando esse ponto cai numa **borda
aberta** da malha do corpo, a normal dali não diz nada sobre "de que lado está
o corpo" — e o sinal sai errado por muito.

O fixture é o caso mínimo e nada artificial: um **tubo sem tampa**. Um vértice
da roupa logo acima da boca do tubo, sobre o eixo, tem como ponto mais próximo
o aro; a normal do aro é radial, e a conta `(vértice - aro) · normal` dá
**-30 cm** — o vértice é declarado 30 cm *dentro* do corpo e empurrado
radialmente para longe. Um teleporte, exatamente o tipo de erro que o
`project.py` já evita em outras frentes.

Corpos abertos são a regra e não a exceção: um torso cortado na cintura, uma
cabeça sem o corte do pescoço, uma peça usada como corpo. O remédio, lido do
`fit.py::face_contact` do cvELD ShellFitBrush (Land-Y, GPL-3.0-or-later) — só
a ideia: antes de empurrar, confirmar com um raio que existe face na direção
da normal. Em malha fechada esse raio sempre acerta, então nada muda; no aro
ele não acerta nada, e aí o vértice é deixado em paz.
"""

import sys

import numpy as np
from mathutils import Vector

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
from drapy.core import meshdata, pipeline, project  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  OK   " if ok else "  FALHA") + f" {name} {detail}")
    if not ok:
        FAILS.append(name)


R = 0.30
ZTOP = 0.50
SEG = 48


def open_tube():
    """Tubo aberto nas duas pontas, normais para fora.

    Feito à mão e não com `primitive_cylinder_add`: o cilindro do Blender vem
    com tampas, e é a ausência delas que o teste precisa.
    """
    ang = np.linspace(0.0, 2.0 * np.pi, SEG, endpoint=False)
    ring = np.stack([R * np.cos(ang), R * np.sin(ang)], axis=1)
    verts = np.concatenate([
        np.column_stack([ring, np.full(SEG, -ZTOP)]),
        np.column_stack([ring, np.full(SEG, ZTOP)]),
    ])
    tris = []
    for i in range(SEG):
        j = (i + 1) % SEG
        # Ordem escolhida para a normal sair radial para FORA. A primeira
        # tentativa saiu para dentro e o teste pegou: o sinal dava +299 mm em
        # vez de -300 mm, ou seja, o fixture mediu o oposto do caso.
        tris.append([i, j, SEG + i])
        tris.append([j, SEG + j, SEG + i])
    return verts, np.array(tris, dtype=np.int32)


def main():
    bverts, btris = open_tube()
    bvh = meshdata.build_bvh(bverts, btris)

    # Sanidade do fixture: a normal aponta para fora na lateral.
    loc, nrm, _, _ = bvh.find_nearest(Vector((R + 0.05, 0.0, 0.0)), 1.0)
    check("fixture: normal da lateral aponta para fora",
          loc is not None and float(nrm[0]) > 0.5, f"({tuple(round(x, 2) for x in nrm)})")

    # ---- o vértice problemático: acima da boca, sobre o eixo ----
    p = np.array([[0.0, 0.0, ZTOP + 0.10]])
    loc, nrm, _, _ = bvh.find_nearest(Vector(p[0]), 1.0)
    signed = float(np.dot(p[0] - np.array(loc), np.array(nrm)))
    check("o aro engana o sinal: o vértice parece estar dentro",
          signed < -0.2, f"(sinal {signed * 1000:.0f} mm, deveria ser positivo)")

    # Sem a validação, o vértice é teleportado para fora, radialmente.
    tgt_raw, val_raw = project.project_preserve(
        p.copy(), bvh, min_offset=0.004, max_distance=1.0, require_face=False
    )
    move_raw = float(np.linalg.norm(tgt_raw[0] - p[0]))
    check("sem a validação o vértice é teleportado",
          val_raw[0] > 0.5 and move_raw > 0.2,
          f"(moveu {move_raw * 1000:.0f} mm)")

    # Com ela, não há face na direção da normal e o vértice fica onde está.
    tgt_ok, val_ok = project.project_preserve(
        p.copy(), bvh, min_offset=0.004, max_distance=1.0, require_face=True
    )
    move_ok = float(np.linalg.norm(tgt_ok[0] - p[0]))
    check("com a validação o vértice fica parado",
          val_ok[0] < 0.5 and move_ok < 1e-9, f"(moveu {move_ok * 1000:.3f} mm)")

    # ---- e não pode mudar nada em malha fechada ----
    # Este é o risco real da mudança: um raio a mais que recusa contato bom.
    # Numa malha fechada a face sempre existe na direção da normal, então o
    # resultado tem de sair IGUAL, não "parecido".
    bpy_free = _closed_sphere()
    cverts, ctris = bpy_free
    cbvh = meshdata.build_bvh(cverts, ctris)
    gverts = cverts * 1.02   # casca por fora, perto o bastante para violar a folga
    gverts[: len(gverts) // 3] *= 0.97   # e um terço de propósito por dentro

    a, va = project.project_preserve(
        gverts.copy(), cbvh, min_offset=0.01, max_distance=1.0, require_face=False
    )
    b, vb = project.project_preserve(
        gverts.copy(), cbvh, min_offset=0.01, max_distance=1.0, require_face=True
    )
    check("em malha fechada nada muda",
          float(np.abs(a - b).max()) < 1e-15 and np.array_equal(va, vb),
          f"(maior diferença {float(np.abs(a - b).max()):.1e} m, "
          f"{int(va.sum())} contra {int(vb.sum())} movidos)")

    # ---- o padrão do addon tem de ser o seguro ----
    cfg = pipeline.FitSettings()
    check("a validação vem ligada por padrão", cfg.require_face is True,
          f"({cfg.require_face})")

    print()
    if FAILS:
        print("FALHAS:", ", ".join(FAILS))
        sys.exit(1)
    print("test_borda.py: tudo certo")


def _closed_sphere(rings=16, seg=24, radius=0.5):
    """Esfera UV fechada, à mão, para não depender de operador do Blender."""
    verts = [[0.0, 0.0, radius]]
    for r in range(1, rings):
        phi = np.pi * r / rings
        for sgm in range(seg):
            th = 2.0 * np.pi * sgm / seg
            verts.append([
                radius * np.sin(phi) * np.cos(th),
                radius * np.sin(phi) * np.sin(th),
                radius * np.cos(phi),
            ])
    verts.append([0.0, 0.0, -radius])
    last = len(verts) - 1
    tris = []

    def ring_idx(r, sgm):
        return 1 + (r - 1) * seg + (sgm % seg)

    for sgm in range(seg):
        tris.append([0, ring_idx(1, sgm + 1), ring_idx(1, sgm)])
    for r in range(1, rings - 1):
        for sgm in range(seg):
            a, b = ring_idx(r, sgm), ring_idx(r, sgm + 1)
            c, d = ring_idx(r + 1, sgm), ring_idx(r + 1, sgm + 1)
            tris.append([a, b, c])
            tris.append([b, d, c])
    for sgm in range(seg):
        tris.append([last, ring_idx(rings - 1, sgm), ring_idx(rings - 1, sgm + 1)])
    return np.array(verts, dtype=np.float64), np.array(tris, dtype=np.int32)


if __name__ == "__main__":
    main()
