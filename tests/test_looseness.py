"""Regressão: uma peça FOLGADA não pode virar collant.

Este é o bug que destruiu o casaco do usuário. O teste monta uma peça com
folga variável — justa no peito, bem solta na barra, como um casaco aberto —
e verifica que o ajuste preserva esse caimento.
"""

import sys
import numpy as np
import bpy
from mathutils import Vector

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
import drapy  # noqa: E402
from drapy.core import meshdata  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  OK   " if ok else "  FALHA") + f" {name} {detail}")
    if not ok:
        FAILS.append(name)


def build():
    bpy.ops.wm.read_factory_settings(use_empty=True)

    # Corpo: elipsoide.
    bpy.ops.mesh.primitive_uv_sphere_add(segments=64, ring_count=32)
    body = bpy.context.active_object
    body.name = "Body"
    body.scale = (0.6, 0.4, 1.0)
    bpy.ops.object.transform_apply(scale=True)

    # Peça: justa em cima, MUITO solta embaixo (saia/barra de casaco).
    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24)
    g = bpy.context.active_object
    g.name = "Garment"
    g.scale = (0.6, 0.4, 1.0)
    bpy.ops.object.transform_apply(scale=True)

    for v in g.data.vertices:
        t = min(max((0.4 - v.co.z) / 1.0, 0.0), 1.0)   # 0 no topo, 1 na base
        flare = 1.0 + 0.9 * t                           # até +90% de folga
        v.co.x *= flare
        v.co.y *= flare
        # Afasta levemente tudo, para não começar penetrando.
        v.co.z *= 1.01
    g.data.update()
    return body, g


def standoff(obj, bvh):
    m = meshdata.matrix_to_np(obj.matrix_world)
    pts = meshdata.transform_points(meshdata.read_vertices(obj.data), m)
    out = np.full(len(pts), np.nan)
    for i, p in enumerate(pts):
        loc, nrm, _, _ = bvh.find_nearest(Vector(p), 5.0)
        if loc is not None:
            out[i] = float(np.dot(p - np.array(loc), np.array(nrm)))
    return out, pts


def body_bvh(body):
    m = meshdata.matrix_to_np(body.matrix_world)
    pos = meshdata.transform_points(meshdata.read_vertices(body.data), m)
    return meshdata.build_bvh(pos, meshdata.read_triangles(body.data))


print("=== REGRESSÃO: PRESERVAR FOLGA ===")
drapy.register()

# ---------------------------------------------------------- modo preservar
body, g = build()
bvh = body_bvh(body)
d_before, p_before = standoff(g, bvh)
hem_before = float(np.nanmean(d_before[p_before[:, 2] < -0.3]))
print(f"antes: folga média {np.nanmean(d_before):.4f} m | barra {hem_before:.4f} m")

s = bpy.context.scene.drapy
s.body, s.garment = body, g
s.offset = 0.005
s.preserve_looseness = True
s.tighten = 0.0
s.max_distance = 1.0
s.iterations = 6
s.use_evaluated_body = False

res = bpy.ops.drapy.fit()
check("ajuste executou", res == {"FINISHED"}, f"({res})")

d_after, p_after = standoff(g, bvh)
hem_after = float(np.nanmean(d_after[p_after[:, 2] < -0.3]))
print(f"depois: folga média {np.nanmean(d_after):.4f} m | barra {hem_after:.4f} m")

# A barra solta TEM de continuar solta.
kept = hem_after / max(hem_before, 1e-9)
check("barra folgada manteve o caimento", kept > 0.75,
      f"(manteve {kept*100:.0f}% da folga: {hem_before:.3f} -> {hem_after:.3f} m)")

check("nenhum vértice entrou no corpo",
      int(np.sum(d_after < -0.001)) == 0,
      f"({int(np.sum(d_after < -0.001))} dentro)")

# A silhueta da peça não pode encolher.
width_before = float(np.abs(p_before[:, 0]).max())
width_after = float(np.abs(p_after[:, 0]).max())
check("silhueta preservada", width_after > width_before * 0.85,
      f"(largura {width_before:.3f} -> {width_after:.3f} m)")

# ----------------------------------------------------------- modo apertar
body2, g2 = build()
bvh2 = body_bvh(body2)
d2_before, _ = standoff(g2, bvh2)

s = bpy.context.scene.drapy
s.body, s.garment = body2, g2
s.offset = 0.005
s.preserve_looseness = False     # explicitamente colado à pele
s.max_distance = 1.0
s.iterations = 8
s.use_evaluated_body = False
bpy.ops.drapy.fit()

d2_after, _ = standoff(g2, bvh2)
print(f"modo colado: folga {np.nanmean(d2_before):.4f} -> {np.nanmean(d2_after):.4f} m")
check("modo colado realmente aperta",
      float(np.nanmean(d2_after)) < float(np.nanmean(d2_before)) * 0.4,
      f"(média {np.nanmean(d2_before):.3f} -> {np.nanmean(d2_after):.3f} m)")

print("\n=== RESULTADO ===")
print("FALHARAM: " + ", ".join(FAILS) if FAILS else "TODOS OS TESTES PASSARAM")
print("=== FIM ===")
