"""Regressão dura: casaco de frente aberta com mangas separadas.

Replica o caso real que quebrou duas vezes. O ponto crítico é que, numa peça
de frente aberta, o **ponto mais próximo** do corpo e o **raio para dentro**
atingem lugares completamente diferentes: o raio atravessa a abertura e bate
do outro lado do tronco. Usar uma consulta para medir a folga e outra para
aplicar a correção teletransportava o vértice.

Aqui o corpo também **interpenetra** a peça de início — como no casaco real,
onde o busto atravessava o tecido.
"""

import sys
import numpy as np
import bpy
import bmesh
from mathutils import Vector

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
import drapy  # noqa: E402
from drapy.core import meshdata, probes  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  OK   " if ok else "  FALHA") + f" {name} {detail}")
    if not ok:
        FAILS.append(name)


def build():
    """Corpo com busto saliente + casaco aberto na frente + mangas soltas."""
    bpy.ops.wm.read_factory_settings(use_empty=True)

    # ---- corpo: tronco com dois "seios" que vão furar o tecido ----
    bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24)
    body = bpy.context.active_object
    body.name = "Body"
    body.scale = (0.30, 0.18, 0.75)
    bpy.ops.object.transform_apply(scale=True)

    bm = bmesh.new()
    bm.from_mesh(body.data)
    for (sx, sz) in ((-0.13, 0.28), (0.13, 0.28)):
        bmesh.ops.create_uvsphere(
            bm, u_segments=16, v_segments=10, radius=0.11,
            matrix=__import__("mathutils").Matrix.Translation((sx, -0.16, sz)),
        )
    bm.to_mesh(body.data)
    bm.free()
    body.data.update()

    # ---- casaco: cilindro aberto na frente, mais largo que o tronco ----
    bm = bmesh.new()
    verts = {}
    rings_z = np.linspace(-0.55, 0.60, 14)
    # Ângulos cobrindo quase todo o círculo, deixando um VÃO na frente (-Y).
    angles = np.linspace(np.deg2rad(255), np.deg2rad(645), 26)
    for i, z in enumerate(rings_z):
        flare = 1.0 + 0.55 * max(0.0, (-z + 0.1) / 0.65)  # barra mais solta
        for j, a in enumerate(angles):
            x = np.cos(a) * 0.34 * flare
            y = np.sin(a) * 0.22 * flare
            verts[(i, j)] = bm.verts.new((x, y, z))
    bm.verts.ensure_lookup_table()
    for i in range(len(rings_z) - 1):
        for j in range(len(angles) - 1):
            bm.faces.new((verts[(i, j)], verts[(i, j + 1)],
                          verts[(i + 1, j + 1)], verts[(i + 1, j)]))

    # ---- mangas: dois tubos separados, longe do tronco ----
    for side in (-1, 1):
        ring_prev = None
        for k in range(8):
            t = k / 7.0
            ring = []
            for j in range(12):
                a = 2 * np.pi * j / 12
                ring.append(bm.verts.new((
                    side * (0.34 + t * 0.42),
                    np.sin(a) * 0.085,
                    0.42 + np.cos(a) * 0.085 - t * 0.06,
                )))
            if ring_prev is not None:
                for j in range(12):
                    k2 = (j + 1) % 12
                    bm.faces.new((ring_prev[j], ring_prev[k2], ring[k2], ring[j]))
            ring_prev = ring

    me = bpy.data.meshes.new("Garment")
    bm.to_mesh(me)
    bm.free()
    g = bpy.data.objects.new("Garment", me)
    bpy.context.collection.objects.link(g)
    return body, g


def body_bvh(body):
    m = meshdata.matrix_to_np(body.matrix_world)
    pos = meshdata.transform_points(meshdata.read_vertices(body.data), m)
    return meshdata.build_bvh(pos, meshdata.read_triangles(body.data))


def world(obj):
    m = meshdata.matrix_to_np(obj.matrix_world)
    return meshdata.transform_points(meshdata.read_vertices(obj.data), m)


def standoff(points, bvh):
    out = np.full(len(points), np.nan)
    for i, p in enumerate(points):
        loc, nrm, _, _ = bvh.find_nearest(Vector(p), 5.0)
        if loc is not None:
            out[i] = float(np.dot(p - np.array(loc), np.array(nrm)))
    return out


print("=== REGRESSÃO: CASACO ABERTO + MANGAS ===")
drapy.register()
body, g = build()
bvh = body_bvh(body)

p0 = world(g)
d0 = standoff(p0, bvh)
sleeve = np.abs(p0[:, 0]) > 0.36          # vértices das mangas
inside0 = int(np.sum(d0 < 0))
print(f"roupa {len(p0)} verts | mangas {int(sleeve.sum())} | "
      f"penetrando no início: {inside0}")
check("cenário realista: o corpo furava o tecido", inside0 > 0, f"({inside0} vértices)")

s = bpy.context.scene.drapy
s.body, s.garment = body, g
s.preserve_looseness = True
s.tighten = 0.0
s.offset = 0.005
s.max_distance = 0.25
s.iterations = 6
s.use_evaluated_body = False

res = bpy.ops.drapy.fit()
check("ajuste executou", res == {"FINISHED"}, f"({res})")

p1 = world(g)
d1 = standoff(p1, bvh)
moved = np.linalg.norm(p1 - p0, axis=1)

check("posições finitas", bool(np.all(np.isfinite(p1))))

# 1 — resolveu a penetração
inside1 = int(np.sum(d1 < -0.001))
check("penetração resolvida", inside1 == 0, f"({inside0} -> {inside1} vértices dentro)")

# 2 — as MANGAS não podem ter desabado (foi o sintoma do bug)
sleeve_move = float(moved[sleeve].max())
check("mangas ficaram no lugar", sleeve_move < 0.03,
      f"(deslocamento máx {sleeve_move*1000:.1f} mm)")

# 3 — a frente aberta não pode fechar
front = p0[:, 1] < -0.15
width0 = float(p0[front, 0].max() - p0[front, 0].min()) if front.any() else 0.0
width1 = float(p1[front, 0].max() - p1[front, 0].min()) if front.any() else 0.0
check("frente aberta não fechou", width1 > width0 * 0.9,
      f"(largura {width0:.3f} -> {width1:.3f} m)")

# 4 — a correção precisa ser LOCAL.
# Vizinhos de um vértice empurrado devem acompanhar (é a transição suave que
# evita um degrau no tecido); o que não pode é a perturbação viajar pela peça.
#
# "Onde está a penetração" não pode ser definido só pelos vértices que ficaram
# dentro do corpo. Era assim quando o solver só sabia olhar para vértice; com
# as sondas ele também corrige o corpo que passa no MEIO de uma face, e isso é
# penetração igual, mesmo sem encostar em vértice nenhum. No fixture são 38
# faces atravessadas de início, todas a menos de 6,8 cm de algum vértice de
# dentro, e sem as sondas 20 delas continuam atravessadas depois de 6
# iterações, para sempre.
gtris = meshdata.read_triangles(g.data)
seed = [p0[d0 < 0]]
cross = probes.crossing_faces(p0, gtris, bvh)
if len(cross):
    seed.append(p0[gtris[cross]].reshape(-1, 3))
pen_pts = np.vstack(seed)
if len(pen_pts):
    dist_to_pen = np.min(
        np.linalg.norm(p0[:, None, :] - pen_pts[None, :, :], axis=2), axis=1
    )
    far = dist_to_pen > 0.15
    far_move = float(moved[far].max()) if far.any() else 0.0
    near = dist_to_pen <= 0.15
    near_move = float(moved[near].max()) if near.any() else 0.0

    # O limite é uma RAZÃO, não um número de milímetros, porque o quanto a
    # peça anda perto da penetração depende de quão fundo o corpo entrou, e
    # com as sondas ele entra de verdade: o busto sai 76 mm contra 46 mm de
    # antes. O que o teste quer dizer é que a perturbação decai, não que ela
    # vale menos que 5 mm. Longe tem de ser uma fração pequena de perto.
    check("correção ficou local (a perturbação não viaja pela peça)",
          far_move < near_move * 0.25,
          f"({int(far.sum())} vértices a >15 cm andaram no máx "
          f"{far_move*1000:.1f} mm, contra {near_move*1000:.1f} mm perto)")

    print(f"       perfil: perto da penetração máx {near_move*1000:.1f} mm, "
          f"mediana {np.median(moved[near])*1000:.1f} mm")

# 4b — e o corpo não pode continuar atravessando o pano no fim
left = len(probes.crossing_faces(p1, gtris, bvh))
check("nenhuma face ficou com o corpo atravessando", left == 0,
      f"({len(cross)} faces atravessadas no início, {left} no fim)")

# 5 — a barra solta continua solta
hem = p0[:, 2] < -0.35
hem0 = float(np.nanmean(d0[hem]))
hem1 = float(np.nanmean(d1[hem]))
check("barra manteve o caimento", hem1 > hem0 * 0.8,
      f"({hem0:.3f} -> {hem1:.3f} m)")

print("\n=== RESULTADO ===")
print("FALHARAM: " + ", ".join(FAILS) if FAILS else "TODOS OS TESTES PASSARAM")
print("=== FIM ===")
