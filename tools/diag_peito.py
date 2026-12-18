"""Diagnóstico do clipping no peito. SOMENTE LEITURA — nada é alterado nem salvo.

Como usar, na sessão do Blender onde o problema aparece:

    Scripting > Abrir > este arquivo > Executar

Escolha Corpo e Roupa no painel Drapy antes. A saída sai na janela de
console (Janela > Alternar console do sistema) e também no Info.

Ele responde, em ordem, a única pergunta que importa: a roupa está penetrando
o peito *agora*, e se está, isso é falha do ajuste ou dos pesos?
"""

import numpy as np
import bpy
from mathutils import Vector, bvhtree


def ev(obj, dg):
    """Vértices e triângulos do objeto como ele aparece na tela, em mundo."""
    eo = obj.evaluated_get(dg)
    me = eo.to_mesh()
    mw = obj.matrix_world
    P = np.array([list(mw @ v.co) for v in me.vertices])
    me.calc_loop_triangles()
    T = [tuple(t.vertices) for t in me.loop_triangles]
    eo.to_mesh_clear()
    return P, T


def main():
    s = bpy.context.scene.drapy
    body, garment = s.body, s.garment
    if body is None or garment is None:
        print("### escolha Corpo e Roupa no painel Drapy primeiro")
        return

    dg = bpy.context.evaluated_depsgraph_get()
    BP, BT = ev(body, dg)
    GP, _ = ev(garment, dg)
    print("### corpo %s (%d v)   roupa %s (%d v)" % (body.name, len(BP), garment.name, len(GP)))

    bvh = bvhtree.BVHTree.FromPolygons([Vector(p) for p in BP], BT)

    # --- onde fica o peito, segundo os pesos do próprio corpo ---
    gi = {g.name: g.index for g in body.vertex_groups}
    bset = {i for n, i in gi.items() if "breast" in n.lower() or "peito" in n.lower()}
    if not bset:
        print("### o corpo não tem grupo de peito; usando o terço superior do tronco")
        zlo, zhi = BP[:, 2].min(), BP[:, 2].max()
        zlo, zhi = zlo + 0.76 * (zhi - zlo), zlo + 0.90 * (zhi - zlo)
    else:
        w = np.zeros(len(body.data.vertices))
        for vi, v in enumerate(body.data.vertices):
            w[vi] = sum(g.weight for g in v.groups if g.group in bset)
        chest = BP[: len(w)][w > 0.05]
        zlo, zhi = float(chest[:, 2].min()), float(chest[:, 2].max())
        print("### ossos de peito: %s" % sorted(n for n in gi if "breast" in n.lower()))
    print("### faixa do peito: z %.3f .. %.3f" % (zlo, zhi))

    # --- penetração atual, na pose que está na tela ---
    band = (GP[:, 2] >= zlo - 0.03) & (GP[:, 2] <= zhi + 0.03)
    sd = []
    for i in np.where(band)[0]:
        loc, nrm, _, _ = bvh.find_nearest(Vector(GP[i]), 0.3)
        if loc is None:
            continue
        sd.append(float(np.dot(GP[i] - np.array(loc), np.array(nrm))))
    sd = np.array(sd)
    if len(sd) == 0:
        print("### nenhum vértice da roupa na faixa do peito — peça errada?")
        return
    inside = sd < 0
    print("### %d vértices da roupa na faixa do peito" % len(sd))
    print("### PENETRANDO AGORA: %d (%.1f%%)" % (inside.sum(), 100 * inside.mean()))
    if inside.any():
        print("### pior penetração: %.1f mm   média dos que entram: %.1f mm"
              % (-sd.min() * 1000, -sd[inside].mean() * 1000))
    print("### folga dos que estão fora: mediana %.1f mm" %
          (np.median(sd[~inside]) * 1000 if (~inside).any() else 0.0))

    # --- a mesma medida com o esqueleto em DESCANSO ---
    arm = next((m.object for m in body.modifiers if m.type == "ARMATURE" and m.object), None)
    if arm is None:
        return
    print("### esqueleto: %s   pose_position=%s" % (arm.name, arm.data.pose_position))
    posed = [pb.name for pb in arm.pose.bones if pb.matrix_basis != pb.matrix_basis.Identity(4)]
    print("### ossos fora do descanso (%d): %s" % (len(posed), posed[:12]))
    breast_posed = [n for n in posed if "breast" in n.lower()]
    print("### ossos de PEITO posados: %s" % (breast_posed or "nenhum"))

    old = arm.data.pose_position
    try:
        arm.data.pose_position = "REST"
        dg2 = bpy.context.evaluated_depsgraph_get()
        dg2.update()
        BP2, BT2 = ev(body, dg2)
        GP2, _ = ev(garment, dg2)
        bvh2 = bvhtree.BVHTree.FromPolygons([Vector(p) for p in BP2], BT2)
        sd2 = []
        for i in np.where(band)[0]:
            loc, nrm, _, _ = bvh2.find_nearest(Vector(GP2[i]), 0.3)
            if loc is None:
                continue
            sd2.append(float(np.dot(GP2[i] - np.array(loc), np.array(nrm))))
        sd2 = np.array(sd2)
        ins2 = sd2 < 0
        print("### EM DESCANSO: penetrando %d (%.1f%%), pior %.1f mm"
              % (ins2.sum(), 100 * ins2.mean(), -sd2.min() * 1000 if len(sd2) else 0))
    finally:
        arm.data.pose_position = old
        bpy.context.evaluated_depsgraph_get().update()

    # --- veredito ---
    print("### ---------------- veredito ----------------")
    if inside.sum() == 0:
        print("### não há penetração: o que você vê é sombreado/espessura, não geometria.")
    elif ins2.sum() > 0.5 * inside.sum():
        print("### penetra TAMBÉM em descanso -> é o AJUSTE, e quase sempre é a")
        print("### CORRESPONDÊNCIA, não a distância: sobre a mama o ponto mais")
        print("### próximo do corpo é a costela debaixo dela. Abra o painel Busto,")
        print("### marque a taça da peça e clique em Ajustar de novo. Aumentar só a")
        print("### 'Folga mínima' não resolve, porque o alvo é que está errado.")
    else:
        print("### só penetra na pose -> são os PESOS: a roupa não acompanha o peito.")
        print("### Marque a taça no painel Busto e transfira os pesos de novo; os")
        print("### pesos passam a vir dos ossos de peito em vez dos do tronco.")

    # --- quanto peso de peito a roupa recebeu ---
    ggi = {g.name: g.index for g in garment.vertex_groups}
    gb = {i for n, i in ggi.items() if "breast" in n.lower()}
    if gb:
        tot = nv = 0.0
        for v in garment.data.vertices:
            x = sum(g.weight for g in v.groups if g.group in gb)
            tot += x
            nv += x > 0.01
        print("### roupa: %d vértices com peso de peito, soma %.1f" % (nv, tot))
    else:
        print("### a roupa NÃO tem nenhum grupo de peito -> transfira os pesos.")


main()
