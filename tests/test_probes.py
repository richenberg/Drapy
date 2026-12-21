"""Sondas dentro das faces: o que passa entre dois vértices.

O teste por vértice tem um ponto cego de verdade. Uma face da roupa é um pano
esticado entre três vértices, e nada impede o corpo de atravessar o meio desse
pano com os três cantos do lado de fora. Qualquer coisa mais fina que a face
passa sem ser vista, e nenhuma iteração a mais encontra: o solver nunca é
mandado olhar.

Aqui se monta exatamente esse caso — a ponta arredondada de um osso, mais
estreita que a face, subindo pelo meio de um lençol de quadriláteros — e se
mede:

* que o teste por vértice realmente não vê nada;
* que `crossing_faces` acha as faces furadas, e só elas;
* que `probe_faces` tira o pano de cima do osso, e quantos níveis isso custa;
* que a poda por raio da célula não perde um furo perto de um canto, que é
  justo onde a sonda do centroide erra;
* que um furo **em cima de uma aresta** é pego, que é o ponto que nenhum
  centroide de célula alcança, em profundidade nenhuma;
* que numa peça limpa o estágio não encosta em vértice nenhum.

**A ponta é arredondada de propósito, e isso não é detalhe de fixture.** A
correção empurra ao longo da normal do corpo, como todo o resto do addon. Numa
agulha comprida essa normal é quase horizontal, e empurrar o pano de lado não
o desenfia da agulha: furo fundo não tem desfazer por movimento pequeno. O que
este estágio resolve é a penetração **rasa**, e é a rasa que o solver produz —
a peça encolhe por passos sobre o corpo, então todo furo é pego no ciclo em que
nasce, quando ainda tem um ou dois milímetros.
"""

import sys
import pathlib
import numpy as np
from mathutils import Vector

ADDON_PARENT = str(pathlib.Path(__file__).resolve().parent.parent)
sys.path.insert(0, ADDON_PARENT)

from drapy.core import meshdata, depen, pipeline, probes  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  OK   " if ok else "  FALHA") + f" {name} {detail}")
    if not ok:
        FAILS.append(name)


# ----------------------------------------------------------------- geometria


def sheet(n=11, size=1.0, height=0.1):
    """Lençol plano de quadriláteros em z = `height`, cada um partido em dois.

    A diagonal de cada quadrilátero vai do canto de menor x e y ao de maior,
    o que importa para saber em qual dos dois triângulos um ponto cai.
    """
    xs = np.linspace(0.0, size, n)
    verts = np.array([(xs[i], xs[j], height) for j in range(n) for i in range(n)])
    tris = []
    for j in range(n - 1):
        for i in range(n - 1):
            a, b = j * n + i, j * n + i + 1
            c, d = (j + 1) * n + i + 1, (j + 1) * n + i
            tris.append((a, b, c))
            tris.append((a, c, d))
    return verts, np.array(tris, dtype=np.int32), xs


def knuckle(cx, cy, top, radius=0.02, segs=20, rings=10):
    """Ponta de osso: uma esfera com o topo em `top`.

    Com 40 mm de diâmetro contra faces de 100 mm, ela cabe folgada entre dois
    vértices da roupa.
    """
    cz = top - radius
    verts = [(cx, cy, cz + radius)]
    for r in range(1, rings):
        phi = np.pi * r / rings
        z = cz + radius * np.cos(phi)
        rr = radius * np.sin(phi)
        for k in range(segs):
            a = 2.0 * np.pi * k / segs
            verts.append((cx + rr * np.cos(a), cy + rr * np.sin(a), z))
    verts.append((cx, cy, cz - radius))
    bottom = len(verts) - 1

    tris = []
    for k in range(segs):
        tris.append((0, 1 + k, 1 + (k + 1) % segs))
    for r in range(rings - 2):
        base, nxt = 1 + r * segs, 1 + (r + 1) * segs
        for k in range(segs):
            k2 = (k + 1) % segs
            tris.append((base + k, nxt + k, nxt + k2))
            tris.append((base + k, nxt + k2, base + k2))
    last = 1 + (rings - 2) * segs
    for k in range(segs):
        tris.append((bottom, last + (k + 1) % segs, last + k))

    return np.array(verts, dtype=np.float64), np.array(tris, dtype=np.int32)


def signed_at(points, bvh, search=5.0):
    out = np.full(len(points), np.nan)
    for i, p in enumerate(points):
        loc, nrm, _, _ = bvh.find_nearest(Vector(p), search)
        if loc is not None:
            out[i] = float(np.dot(np.asarray(p) - np.array(loc), np.array(nrm)))
    return out


def edges_of(tris):
    e = set()
    for t in tris:
        for a, b in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])):
            e.add((min(a, b), max(a, b)))
    return np.array(sorted(e), dtype=np.int32)


def main():
    print("=== TESTE SONDAS NAS FACES ===")

    gv, gt, xs = sheet()
    cell = xs[1] - xs[0]
    # Dentro de uma face, longe da diagonal: o caso comum. A diagonal vai de
    # (xs[5], xs[5]) a (xs[6], xs[6]), então x bem maior que y cai no miolo do
    # triângulo de baixo.
    cx, cy = xs[5] + cell * 0.65, xs[5] + cell * 0.30
    bv, bt = knuckle(cx, cy, top=0.115)
    bvh = meshdata.build_bvh(bv, bt)

    # 1 — o ponto cego existe mesmo
    d = signed_at(gv, bvh)
    inside = int(np.nansum(d < 0.0))
    check("nenhum vértice acusa o osso (o ponto cego é real)",
          inside == 0, f"({inside} dentro, folga mínima {np.nanmin(d):+.4f} m)")

    out_depen, fixed = depen.depenetrate(
        gv, bvh, margin=0.002, search_distance=1.0, require_face=False
    )
    check("despenetração por vértice não corrige nada",
          fixed == 0 and np.array_equal(out_depen, gv), f"({fixed} corrigidos)")

    # 2 — as faces furadas, e só elas
    flagged = probes.crossing_faces(gv, gt, bvh)
    centres = gv[gt[flagged]].mean(axis=1) if len(flagged) else np.zeros((0, 3))
    near = all(abs(c[0] - cx) < cell and abs(c[1] - cy) < cell for c in centres)
    check("crossing_faces achou a face furada, e só ela",
          len(flagged) == 1 and near,
          f"({len(flagged)} faces, {sorted(flagged.tolist())})")

    # 3 — e o pano sai de cima do osso. Quantos níveis isso custa é a
    # medida que interessa: as sondas do nível L ficam a cerca de uma largura
    # de face sobre 2^L umas das outras, então achar um osso de 20 mm numa
    # face de 100 mm pede uns log2(100/20) ≈ 2,3 níveis, e na prática 4 para
    # resolver de uma passada só. O osso aqui está 15 mm acima do pano e a
    # margem é de 2 mm, então o alvo é levantar 17 mm.
    sweep = {}
    for level in range(6):
        m, c, n = probes.probe_faces(
            gv, gt, bvh, margin=0.002, search_distance=1.0,
            levels=level, require_face=False,
        )
        sweep[level] = (float(np.abs(m - gv).max()), c, n,
                        len(probes.crossing_faces(m, gt, bvh)))
        print(f"        nível {level}: {n:3d} sondas, levantou "
              f"{sweep[level][0]*1000:5.1f} mm, furando {sweep[level][3]}")

    check("o osso é achado em qualquer nível",
          all(v[1] == 1 for v in sweep.values()),
          f"({[v[1] for v in sweep.values()]} faces corrigidas)")
    check("cada nível alcança mais fundo, até o alvo",
          sweep[0][0] <= sweep[3][0] < sweep[4][0] and sweep[4][0] > 0.017,
          f"(0 -> {sweep[0][0]*1000:.1f} mm, 4 -> {sweep[4][0]*1000:.1f} mm)")
    check("no nível 4 o pano já saiu de cima do osso numa passada",
          sweep[4][3] == 0 and sweep[2][3] > 0,
          f"(furando: nível 2 -> {sweep[2][3]}, nível 4 -> {sweep[4][3]})")

    moved, corrected, spent = probes.probe_faces(
        gv, gt, bvh, margin=0.002, search_distance=1.0, levels=4, require_face=False
    )
    lifted = float(np.abs(moved - gv).max())
    touched = int((np.linalg.norm(moved - gv, axis=1) > 1e-12).sum())
    check("mexeu só nos cantos da face furada", touched == 3,
          f"({touched} vértices movidos)")

    # 4 — furo perto de um canto: é onde a sonda do centroide erra sozinha
    qx, qy = xs[5] + cell * 0.88, xs[5] + cell * 0.06
    bv2, bt2 = knuckle(qx, qy, top=0.115, radius=0.012)
    bvh2 = meshdata.build_bvh(bv2, bt2)
    flat, c0, s0 = probes.probe_faces(
        gv, gt, bvh2, margin=0.002, search_distance=1.0, levels=0, require_face=False
    )
    deep, c2, s2 = probes.probe_faces(
        gv, gt, bvh2, margin=0.002, search_distance=1.0, levels=4, require_face=False
    )
    check("sem subdivisão o furo no canto escapa", c0 == 0,
          f"({c0} faces corrigidas com {s0} sondas)")
    check("com subdivisão o furo no canto é pego", c2 > 0,
          f"({c2} faces corrigidas com {s2} sondas)")

    # 5 — furo em cima de uma aresta: nenhum centroide de célula chega lá
    mx = my = 0.5 * (xs[5] + xs[6])   # o meio exato da diagonal
    bv3, bt3 = knuckle(mx, my, top=0.115, radius=0.012)
    bvh3 = meshdata.build_bvh(bv3, bt3)
    on_edge, c3, s3 = probes.probe_faces(
        gv, gt, bvh3, margin=0.002, search_distance=1.0, levels=0, require_face=False
    )
    check("furo em cima da aresta é pego já no nível 0", c3 == 2,
          f"({c3} faces corrigidas com {s3} sondas)")

    # 6 — peça limpa: o estágio não pode custar nem mexer em nada
    high = gv.copy()
    high[:, 2] = 0.5
    clean, cc, cs = probes.probe_faces(
        high, gt, bvh, margin=0.002, search_distance=1.0, levels=4
    )
    check("peça limpa sai intocada e sem gastar sonda",
          cc == 0 and cs == 0 and np.array_equal(clean, high),
          f"({cc} faces, {cs} sondas)")

    # 7 — margem por vértice é respeitada
    margins = np.full(len(gv), 0.002)
    margins[gt[flagged].ravel()] = 0.05
    wide, _, _ = probes.probe_faces(
        gv, gt, bvh, margin=margins, search_distance=1.0, levels=4, require_face=False
    )
    lift_wide = float(np.abs(wide - gv).max())
    # Com 50 mm de margem os próprios cantos da face passam a violá-la, então
    # a face deixa de ser ponto cego e vira trabalho que o teste por vértice
    # enxerga — o estágio sonda raso de propósito. Levanta menos do que os
    # 65 mm da refinação cheia, e ainda assim bem mais que com 2 mm.
    check("margem por vértice levanta mais o pano",
          lift_wide > lifted * 2.0,
          f"(2 mm -> {lifted*1000:.1f} mm, 50 mm -> {lift_wide*1000:.1f} mm)")

    # 8 — dentro do pipeline inteiro, com e sem o estágio
    ge = edges_of(gt)
    base = dict(
        offset=0.002, preserve_looseness=True, max_distance=1.0, iterations=6,
        relax_iterations=2, depenetrate=True, depen_margin=0.002,
        require_face=False, guided_rays=False,
    )
    off, rep_off = pipeline.fit(
        gv, gt, ge, bvh, pipeline.FitSettings(probe_faces=False, **base)
    )
    on, rep_on = pipeline.fit(
        gv, gt, ge, bvh, pipeline.FitSettings(probe_faces=True, **base)
    )  # probe_levels fica no padrão, que é 3
    n_off = len(probes.crossing_faces(off, gt, bvh))
    n_on = len(probes.crossing_faces(on, gt, bvh))
    check("o pipeline sem sondas deixa o osso passando", n_off > 0,
          f"({n_off} faces ainda furadas)")
    check("o pipeline com sondas não deixa",
          n_on == 0 and rep_on.probed_faces > 0,
          f"({n_on} faces furadas, {rep_on.probed_faces} relatadas, "
          f"{rep_on.probes_spent} sondas na última iteração)")
    check("o relatório fica zerado quando o estágio está desligado",
          rep_off.probed_faces == 0 and rep_off.probes_spent == 0)

    # 9 — a malha não foi maltratada para conseguir isso
    ratio = (np.linalg.norm(on[ge[:, 1]] - on[ge[:, 0]], axis=1)
             / np.linalg.norm(gv[ge[:, 1]] - gv[ge[:, 0]], axis=1))
    check("as arestas sobreviveram",
          bool(np.all(np.isfinite(on))) and 0.5 < ratio.min() and ratio.max() < 2.0,
          f"(razão {ratio.min():.2f}..{ratio.max():.2f})")

    print("\n=== RESULTADO ===")
    print("FALHARAM: " + ", ".join(FAILS) if FAILS else "TODOS OS TESTES PASSARAM")
    print("=== FIM ===")


main()
