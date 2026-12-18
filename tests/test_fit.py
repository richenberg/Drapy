"""Teste headless do addon Drapy.

Monta um corpo elipsoide com esqueleto e pesos, uma "roupa" folgada em volta
com uma placa rígida, roda o pipeline e mede o resultado.
"""

import sys
import pathlib
import numpy as np
import bpy
from mathutils import Vector

ADDON_PARENT = str(pathlib.Path(__file__).resolve().parent.parent)
sys.path.insert(0, ADDON_PARENT)

import drapy  # noqa: E402
from drapy.core import meshdata  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  OK   " if ok else "  FALHA") + f" {name} {detail}")
    if not ok:
        FAILS.append(name)


def clear():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def make_body():
    """Elipsoide tipo torso, com 2 grupos de pesos e um esqueleto."""
    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=1.0)
    body = bpy.context.active_object
    body.name = "Body"
    body.scale = (0.6, 0.4, 1.0)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)

    # Pesos determinísticos: mistura linear por altura entre dois ossos.
    vg_low = body.vertex_groups.new(name="Bone_Low")
    vg_high = body.vertex_groups.new(name="Bone_High")
    for v in body.data.vertices:
        t = (v.co.z + 1.0) * 0.5  # 0 embaixo, 1 em cima
        t = min(max(t, 0.0), 1.0)
        vg_low.add([v.index], 1.0 - t, "REPLACE")
        vg_high.add([v.index], t, "REPLACE")

    # Esqueleto com os mesmos nomes de osso.
    arm_data = bpy.data.armatures.new("Arm")
    arm = bpy.data.objects.new("Arm", arm_data)
    bpy.context.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    b1 = arm_data.edit_bones.new("Bone_Low")
    b1.head, b1.tail = (0, 0, -1), (0, 0, 0)
    b2 = arm_data.edit_bones.new("Bone_High")
    b2.head, b2.tail = (0, 0, 0), (0, 0, 1)
    bpy.ops.object.mode_set(mode="OBJECT")

    mod = body.modifiers.new(name="Armature", type="ARMATURE")
    mod.object = arm
    return body, arm


def make_garment():
    """Esfera maior em volta do corpo, com uma faixa marcada como rígida."""
    bpy.ops.mesh.primitive_uv_sphere_add(segments=40, ring_count=20, radius=1.0)
    g = bpy.context.active_object
    g.name = "Garment"
    # Bem folgada e deslocada, para o ajuste ter trabalho de verdade.
    g.scale = (1.15, 1.0, 0.85)
    g.location = (0.07, 0.0, 0.05)
    bpy.ops.object.transform_apply(location=True, rotation=False, scale=True)

    # Placa rígida: faixa frontal no meio da altura.
    vg = g.vertex_groups.new(name="Drapy_Rigidity")
    rigid_idx = []
    for v in g.data.vertices:
        if v.co.y < -0.45 and -0.25 < v.co.z < 0.25:
            rigid_idx.append(v.index)
            vg.add([v.index], 1.0, "REPLACE")
    return g, rigid_idx


def world_positions(obj):
    m = meshdata.matrix_to_np(obj.matrix_world)
    return meshdata.transform_points(meshdata.read_vertices(obj.data), m)


def body_bvh(body):
    m = meshdata.matrix_to_np(body.matrix_world)
    pos = meshdata.transform_points(meshdata.read_vertices(body.data), m)
    tris = meshdata.read_triangles(body.data)
    return meshdata.build_bvh(pos, tris)


def signed_distances(points, bvh, search=5.0):
    """Distância com sinal à superfície (negativa = dentro)."""
    out = np.zeros(len(points))
    for i, p in enumerate(points):
        loc, nrm, _, _ = bvh.find_nearest(Vector(p), search)
        if loc is None:
            out[i] = np.nan
            continue
        out[i] = float(np.dot(np.array(p) - np.array(loc), np.array(nrm)))
    return out


def pairwise_spread(points):
    """Distâncias ao centroide — assinatura de forma de um grupo rígido."""
    c = points.mean(axis=0)
    return np.linalg.norm(points - c, axis=1)


def main():
    print("=== TESTE DRAPY ===")
    clear()
    drapy.register()

    body, arm = make_body()
    garment, rigid_idx = make_garment()
    print(f"corpo: {len(body.data.vertices)} verts | "
          f"roupa: {len(garment.data.vertices)} verts | "
          f"rígidos: {len(rigid_idx)}")

    s = bpy.context.scene.drapy
    s.body = body
    s.garment = garment
    s.offset = 0.02
    # Este teste cobre o caminho "colado à pele"; a folga preservada tem
    # teste próprio em test_looseness.py.
    s.preserve_looseness = False
    s.max_distance = 1.0
    s.iterations = 8
    s.use_rigidity = True
    s.depenetrate = True
    s.depen_margin = 0.01
    s.use_evaluated_body = False

    bvh = body_bvh(body)
    before = world_positions(garment)
    d_before = signed_distances(before, bvh)
    rigid_before = pairwise_spread(before[rigid_idx])

    print(f"antes: distância média {np.nanmean(d_before):+.4f} m, "
          f"mín {np.nanmin(d_before):+.4f}, máx {np.nanmax(d_before):+.4f}")

    import time
    t0 = time.perf_counter()
    res = bpy.ops.drapy.fit()
    dt = time.perf_counter() - t0
    check("operador de ajuste executou", res == {"FINISHED"}, f"({res}, {dt:.1f}s)")

    after = world_positions(garment)

    # Antes de qualquer média: valores não finitos ou absurdos indicam que o
    # solver divergiu. Sem este teste, vértices que voam para longe viram NaN
    # em find_nearest e somem dos cálculos com nanmean.
    finite = bool(np.all(np.isfinite(after)))
    extent = float(np.abs(after).max()) if finite else float("inf")
    check("posições finitas e em escala sã (solver estável)",
          finite and extent < 100.0,
          f"(|coord| máx {extent:.3g})")
    if not finite or extent >= 100.0:
        print("\n=== RESULTADO ===")
        print("FALHARAM:", ", ".join(FAILS))
        print("=== FIM ===")
        return

    d_after = signed_distances(after, bvh)
    print(f"depois: distância média {np.nanmean(d_after):+.4f} m, "
          f"mín {np.nanmin(d_after):+.4f}, máx {np.nanmax(d_after):+.4f}")

    # 1 — a roupa deve estar MUITO mais perto do corpo
    spread_before = float(np.nanmax(d_before) - np.nanmin(d_before))
    spread_after = float(np.nanmax(d_after) - np.nanmin(d_after))
    check("ajuste aproximou a roupa do corpo",
          spread_after < spread_before * 0.6,
          f"(variação {spread_before:.3f} -> {spread_after:.3f} m)")

    # 2 — sem penetração: nada abaixo da margem (com folga numérica)
    tol = s.depen_margin * 0.5
    penetrating = int(np.sum(d_after < -tol))
    check("nenhum vértice ficou dentro do corpo",
          penetrating == 0,
          f"({penetrating} vértices abaixo de {-tol:+.4f} m)")

    # 3 — a placa rígida preservou a forma
    rigid_after = pairwise_spread(after[rigid_idx])
    rel = float(np.abs(rigid_after - rigid_before).max() / max(rigid_before.max(), 1e-9))
    check("placa rígida manteve a forma", rel < 0.08,
          f"(deformação máx {rel*100:.1f}%)")

    # 4 — a malha não explodiu: comprimento das arestas preservado
    edges = meshdata.read_edges(garment.data)
    len_before = np.linalg.norm(before[edges[:, 1]] - before[edges[:, 0]], axis=1)
    len_after = np.linalg.norm(after[edges[:, 1]] - after[edges[:, 0]], axis=1)
    ratio = len_after / np.maximum(len_before, 1e-9)
    check("arestas sem estiramento extremo",
          float(ratio.max()) < 3.0 and float(ratio.min()) > 0.2,
          f"(razão {ratio.min():.2f}..{ratio.max():.2f}, média {ratio.mean():.2f})")

    # --- transferência de pesos ---
    s.weight_search = 0.5
    s.max_influences = 4
    t0 = time.perf_counter()
    res = bpy.ops.drapy.transfer_weights()
    dt = time.perf_counter() - t0
    check("operador de pesos executou", res == {"FINISHED"}, f"({res}, {dt:.1f}s)")

    names = [vg.name for vg in garment.vertex_groups if vg.name.startswith("Bone_")]
    check("grupos de osso criados na roupa", set(names) == {"Bone_Low", "Bone_High"},
          f"({names})")

    totals = np.zeros(len(garment.data.vertices))
    idx = {vg.name: vg.index for vg in garment.vertex_groups}
    bone_idx = {idx[n] for n in names}
    for v in garment.data.vertices:
        totals[v.index] = sum(g.weight for g in v.groups if g.group in bone_idx)
    check("pesos normalizados (soma 1)",
          bool(np.all(np.abs(totals - 1.0) < 0.02)),
          f"(min {totals.min():.3f}, max {totals.max():.3f})")

    # Coerência: em cima deve pesar para Bone_High, embaixo para Bone_Low
    high_i = idx["Bone_High"]
    w_high = np.zeros(len(garment.data.vertices))
    for v in garment.data.vertices:
        for g in v.groups:
            if g.group == high_i:
                w_high[v.index] = g.weight
    z = after[:, 2]
    top = w_high[z > z.max() * 0.6].mean()
    bottom = w_high[z < z.min() * 0.6].mean()
    check("pesos seguem a anatomia do corpo", top > 0.75 and bottom < 0.25,
          f"(topo {top:.2f} vs base {bottom:.2f})")

    mod = next((m for m in garment.modifiers if m.type == "ARMATURE"), None)
    check("modificador Armature criado",
          mod is not None and mod.object is arm,
          f"({mod.object.name if mod and mod.object else None})")

    print("\n=== RESULTADO ===")
    if FAILS:
        print("FALHARAM:", ", ".join(FAILS))
    else:
        print("TODOS OS TESTES PASSARAM")
    print("=== FIM ===")


main()
