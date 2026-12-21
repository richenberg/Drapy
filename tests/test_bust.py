"""Regressão: a região pareada do busto.

O bug real: a roupa clipa no peito. A causa não é o solver não conseguir
empurrar o tecido — ele consegue — e sim a **correspondência**. O ponto do
corpo mais próximo de um vértice que está sobre a mama costuma ser a costela
logo abaixo dela: o vértice assenta ali, confortável segundo a medida, e a
mama fica para fora do tecido. Pelo mesmo motivo a roupa herda os pesos do
tronco em vez dos ossos de peito, e aí o seio se mexe e o pano não acompanha.

O teste constrói um torso com duas mamas bem salientes, com ossos próprios, e
uma peça lisa por cima — a peça desenhada para um peito menor. Depois compara
o ajuste e a transferência **sem** e **com** o par explícito.
"""

import sys

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
import drapy  # noqa: E402,F401
from drapy.core import meshdata, pipeline, weights as wmod  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  OK   " if ok else "  FALHA") + f" {name} {detail}")
    if not ok:
        FAILS.append(name)


# ------------------------------------------------------------------ fixture


#: Centros das duas mamas, sobre a superfície do torso.
BREAST_C = {"l": Vector((0.13, -0.270, 0.18)), "r": Vector((-0.13, -0.270, 0.18))}
BULGE = 0.13   # o quanto a mama se projeta
SIGMA = 0.105  # largura da protuberância
R_TORSO = 0.30


def build():
    """Torso cilíndrico com duas mamas e um tubo liso por fora.

    As mamas são uma **protuberância** da própria parede do torso, não
    esferas unidas a ele. Uma primeira versão deste fixture juntava esferas
    ao cilindro com `join`, e o resultado era auto-interseccionante: no colo
    e na lateral sobravam faces internas, onde "dentro ou fora" não tem
    resposta — o teste acusava 7 vértices penetrando que eram só o fixture
    confundindo a consulta. Protuberância é manifold e mede o algoritmo.
    """
    bpy.ops.wm.read_factory_settings(use_empty=True)

    bpy.ops.mesh.primitive_cylinder_add(vertices=64, radius=R_TORSO, depth=1.0)
    body = bpy.context.active_object
    body.name = "Body"

    # Anéis intermediários: um cilindro do Blender só tem os das pontas, e
    # sem eles não há onde a protuberância acontecer.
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

        best = None
        for side, c in BREAST_C.items():
            d = (v.co - c).length
            amount = BULGE * np.exp(-(d * d) / (2.0 * SIGMA * SIGMA))
            if best is None or amount > best[1]:
                best = (side, amount)

        side, amount = best
        v.co += radial * amount
        # O osso de peito manda onde a mama de fato se projeta.
        if amount > 0.02:
            g_breast[side].add([v.index], 1.0, "REPLACE")
        else:
            g_spine.add([v.index], 1.0, "REPLACE")

    body.data.update()

    # Peça: tubo liso, sem espaço nenhum para a mama. É o "top de peito
    # menor" — o caso em que o tecido tem mesmo de subir por cima do seio.
    bpy.ops.mesh.primitive_cylinder_add(vertices=64, radius=0.325, depth=0.9)
    garment = bpy.context.active_object
    garment.name = "Garment"
    mod = garment.modifiers.new(name="Simple", type="SUBSURF")
    mod.subdivision_type = "SIMPLE"
    mod.levels = 4
    bpy.ops.object.modifier_apply(modifier=mod.name)

    return body, garment


def arrays(obj):
    m = meshdata.matrix_to_np(obj.matrix_world)
    pos = meshdata.transform_points(meshdata.read_vertices(obj.data), m)
    tris = meshdata.read_triangles(obj.data)
    edges = meshdata.read_edges(obj.data)
    return pos, tris, edges


def bust_mask_body(body, mesh):
    """Máscara do busto no corpo, pelos grupos de peito."""
    want = {body.vertex_groups[n].index for n in ("breast.l", "breast.r")}
    out = np.zeros(len(mesh.vertices), dtype=bool)
    for vi, v in enumerate(mesh.vertices):
        out[vi] = sum(g.weight for g in v.groups if g.group in want) > 0.05
    return out


def uncovered(gpos, gtris, bpos, bnormals, body_mask):
    """Quantos vértices de MAMA do corpo ficaram fora do tecido.

    Esta é a medida honesta, e ela olha pelo lado do corpo. A folga de um
    vértice da roupa até o ponto do corpo mais próximo **não enxerga o bug**:
    o vértice encaixado no vinco sob a mama mede +10 mm e parece confortável
    enquanto a mama inteira está do lado de fora do pano.

    Para cada vértice de mama, lança um raio ao longo da normal dele e procura
    a roupa. Sem acerto = a mama furou o tecido.
    """
    gbvh = meshdata.build_bvh(gpos, gtris)
    miss = 0
    total = 0
    for vi in np.nonzero(body_mask)[0]:
        d = Vector(bnormals[vi])
        if d.length_squared < 1e-12:
            continue
        total += 1
        if gbvh.ray_cast(Vector(bpos[vi]), d, 0.5)[0] is None:
            miss += 1
    return miss, total


def penetration(pos, bvh):
    """(quantos entraram, pior penetração em mm)."""
    worst = 0.0
    cnt = 0
    for p in pos:
        loc, nrm, _, _ = bvh.find_nearest(Vector(p), 1.0)
        if loc is None:
            continue
        s = float(np.dot(p - np.array(loc), np.array(nrm)))
        if s < 0.0:
            cnt += 1
            worst = max(worst, -s)
    return cnt, worst * 1000.0


def main():
    body, garment = build()

    bpos, btris, _ = arrays(body)
    bvh = meshdata.build_bvh(bpos, btris)
    bnormals = meshdata.vertex_normals(bpos, btris)

    gpos, gtris, gedges = arrays(garment)

    body_mask = bust_mask_body(body, body.data)
    check("corpo: mamas marcadas", body_mask.sum() > 50, f"({int(body_mask.sum())} vértices)")

    region_bvh, region_tris = meshdata.build_region_bvh(bpos, btris, body_mask)
    check("sub-BVH do busto construído", region_bvh is not None,
          f"({len(region_tris)} triângulos)" if region_tris is not None else "")

    # A região da roupa: os vértices na frente, na altura das mamas.
    gmask = ((gpos[:, 1] < -0.05) & (np.abs(gpos[:, 2] - 0.18) < 0.22)).astype(np.float64)
    check("roupa: taça marcada", gmask.sum() > 50, f"({int(gmask.sum())} vértices)")

    before, worst_before = penetration(gpos, bvh)
    check("a peça começa penetrando o busto", before > 0, f"({before} v, {worst_before:.0f} mm)")

    # ------------------------------------------------------------- ajuste
    cfg = pipeline.FitSettings(iterations=6)

    plain, _ = pipeline.fit(gpos.copy(), gtris, gedges, bvh, cfg)
    paired, rep = pipeline.fit(
        gpos.copy(), gtris, gedges, bvh, cfg,
        region_mask=gmask, region_bvh=region_bvh,
    )

    check("o relatório conta a região", rep.region_verts == int(gmask.sum()),
          f"({rep.region_verts})")

    # A folga sobre a mama é o que interessa: com o par, o alvo é o próprio
    # seio e a peça sobe por cima dele.
    sel = gmask > 0.5
    gap_plain = []
    gap_paired = []
    for arr, acc in ((plain, gap_plain), (paired, gap_paired)):
        for p in arr[sel]:
            loc, nrm, _, _ = bvh.find_nearest(Vector(p), 1.0)
            if loc is not None:
                acc.append(float(np.dot(p - np.array(loc), np.array(nrm))))
    gap_plain = np.array(gap_plain)
    gap_paired = np.array(gap_paired)

    check(
        "pareado dá mais folga sobre a mama",
        gap_paired.mean() > gap_plain.mean(),
        f"(pareado {gap_paired.mean() * 1000:.1f} mm vs {gap_plain.mean() * 1000:.1f} mm)",
    )
    check(
        "nenhum vértice da taça fica dentro",
        (gap_paired < 0).sum() == 0,
        f"({int((gap_paired < 0).sum())} dentro)",
    )

    # ------------------------------------------------------ cobertura real
    # A medida acima é a do vértice da roupa, e ela sozinha engana: um vértice
    # encaixado no vinco sob a mama mede folga positiva com a mama inteira do
    # lado de fora. Esta olha pelo lado do corpo, e é ela que conta.
    miss_0, total = uncovered(gpos, gtris, bpos, bnormals, body_mask)
    miss_plain, _ = uncovered(plain, gtris, bpos, bnormals, body_mask)
    miss_paired, _ = uncovered(paired, gtris, bpos, bnormals, body_mask)
    # Esta medida comparava o quanto o PAREAMENTO cobria a mais que a
    # projeção solta: 835 descobertos contra 129, quando o corpo atravessava o
    # pano entre dois vértices e nenhum estágio via. As sondas dentro das
    # faces fecharam esse buraco para os dois lados, 1 e 0 de 2065, e não
    # sobrou diferença para medir aqui. O que o pareamento ganha sozinho está
    # medido logo acima, na folga sobre a mama, e logo abaixo, nos pesos.
    check(
        "a mama fica coberta, com pareamento ou sem",
        miss_paired <= miss_plain and miss_paired < total * 0.01,
        f"(mamas furando o pano: início {miss_0}, solto {miss_plain}, "
        f"pareado {miss_paired}, de {total})",
    )
    check(
        "o pareamento cobre quase tudo",
        miss_paired < total * 0.10,
        f"({miss_paired / total * 100:.0f}% descoberto)",
    )

    # -------------------------------------------------------------- pesos
    names = [g.name for g in body.vertex_groups]
    bw = wmod.body_weight_matrix(body.data, len(names))
    topo = meshdata.Topology(len(gpos), gedges)
    gnormals = meshdata.vertex_normals(paired, gtris)
    col = {n: i for i, n in enumerate(names)}
    breast_cols = [col["breast.l"], col["breast.r"]]

    w_plain = wmod.transfer(
        paired, gnormals, bpos, btris, bnormals, bw, bvh, topo,
        search_distance=0.5,
    )
    w_paired = wmod.transfer(
        paired, gnormals, bpos, btris, bnormals, bw, bvh, topo,
        search_distance=0.5,
        region_mask=gmask, region_bvh=region_bvh, region_tris=region_tris,
    )

    share_plain = w_plain[sel][:, breast_cols].sum(axis=1).mean()
    share_paired = w_paired[sel][:, breast_cols].sum(axis=1).mean()
    check(
        "pareado manda os pesos para os ossos de peito",
        share_paired > share_plain + 0.10,
        f"(pareado {share_paired * 100:.0f}% vs {share_plain * 100:.0f}%)",
    )
    check("peso de peito majoritário na taça", share_paired > 0.5,
          f"({share_paired * 100:.0f}%)")

    # Fora da taça nada muda: o pareamento não pode vazar para o resto.
    out = ~sel
    diff = float(np.abs(w_paired[out] - w_plain[out]).max())
    check("fora da taça os pesos não mudam", diff < 1e-9, f"(maior diferença {diff:.1e})")

    # Sem região, o resultado tem de ser idêntico ao de antes.
    w_none = wmod.transfer(
        paired, gnormals, bpos, btris, bnormals, bw, bvh, topo, search_distance=0.5
    )
    check("sem região, nada muda", float(np.abs(w_none - w_plain).max()) < 1e-12)

    print()
    if FAILS:
        print("FALHAS:", ", ".join(FAILS))
        sys.exit(1)
    print("test_bust.py: tudo certo")


# Só roda sozinho. O `test_band.py` importa este módulo para reaproveitar o
# fixture do busto e a medida `uncovered` — sem esta guarda, importar
# dispararia a suíte inteira de novo.
if __name__ == "__main__":
    main()
