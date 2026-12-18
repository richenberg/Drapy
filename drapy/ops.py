"""Operadores: a ponte entre o Blender e o núcleo numérico."""

from __future__ import annotations

import math
import time
from contextlib import contextmanager

import bpy
import gpu
import numpy as np
from bpy.types import Operator
from bpy_extras import view3d_utils
from gpu_extras.batch import batch_for_shader
from mathutils import Matrix, Vector

from .core import brush, markers, meshdata, pipeline, posewarp, weights as wmod
from .props import (
    BUST_GROUP,
    BUST_WORDS,
    LEGACY_GROUPS,
    RIGIDITY_GROUP,
    SHRINK_GROUP,
)


# --------------------------------------------------------------- utilidades


def find_armature(obj):
    """Esqueleto que deforma este objeto — por modificador ou por parentesco."""
    if obj is None:
        return None
    for m in obj.modifiers:
        if m.type == "ARMATURE" and m.object is not None:
            return m.object
    if obj.parent is not None and obj.parent.type == "ARMATURE":
        return obj.parent
    return None


def is_posed(armature) -> bool:
    """O esqueleto está numa pose diferente da de descanso?"""
    if armature is None or armature.data.pose_position == "REST":
        return False
    identity = Matrix.Identity(4)
    return any(bone.matrix_basis != identity for bone in armature.pose.bones)


@contextmanager
def rest_pose(context, armature, enabled: bool):
    """Põe o esqueleto em descanso durante o trabalho e devolve a pose no fim.

    Uma roupa modelada em T-pose não encosta num corpo em A-pose: a manga
    fica a dezenas de centímetros do braço, e o ponto mais próximo passa a
    ser o **tronco**. Ajustar e transferir pesos na pose de descanso resolve
    isso de raiz — depois o próprio modificador Armature leva a roupa para a
    pose atual.
    """
    if armature is None or not enabled or armature.data.pose_position == "REST":
        yield False
        return

    previous = armature.data.pose_position
    armature.data.pose_position = "REST"
    context.view_layer.update()
    try:
        yield True
    finally:
        armature.data.pose_position = previous
        context.view_layer.update()


def bone_matrices(armature):
    """`(nomes, pose, descanso)` — as matrizes dos ossos no espaço do esqueleto."""
    names = [pb.name for pb in armature.pose.bones]
    pose = np.stack([meshdata.matrix_to_np(pb.matrix) for pb in armature.pose.bones])
    rest = np.stack(
        [meshdata.matrix_to_np(armature.data.bones[n].matrix_local) for n in names]
    )
    return names, pose, rest


def garment_weight_matrix(garment, mesh, names) -> np.ndarray:
    """Pesos da roupa como matriz (N, n_ossos), na ordem de `names`."""
    col = {}
    for vg in garment.vertex_groups:
        if vg.name in names:
            col[vg.index] = names.index(vg.name)

    w = np.zeros((len(mesh.vertices), len(names)), dtype=np.float64)
    if not col:
        return w
    for vi, v in enumerate(mesh.vertices):
        for g in v.groups:
            j = col.get(g.group)
            if j is not None:
                w[vi, j] = g.weight
    return w


def pose_snapshot(armature) -> str:
    """Serializa a pose atual, para poder devolvê-la exatamente como estava."""
    import json

    return json.dumps(
        {pb.name: [c for row in pb.matrix_basis for c in row]
         for pb in armature.pose.bones}
    )


def pose_restore(armature, blob: str) -> int:
    """Devolve a pose guardada por `pose_snapshot`. Retorna quantos ossos mexeu."""
    import json

    try:
        data = json.loads(blob)
    except (ValueError, TypeError):
        return 0

    n = 0
    for name, flat in data.items():
        pb = armature.pose.bones.get(name)
        if pb is None:
            continue
        m = Matrix([flat[0:4], flat[4:8], flat[8:12], flat[12:16]])
        if pb.matrix_basis != m:
            pb.matrix_basis = m
            n += 1
    return n


def lateral_axis(body) -> int:
    """Qual eixo horizontal é o da largura do corpo: 0 (X) ou 1 (Y)."""
    pts = np.array([list(body.matrix_world @ Vector(c)) for c in body.bound_box])
    size = pts.max(axis=0) - pts.min(axis=0)
    return 0 if size[0] >= size[1] else 1


# Pistas de nome. São desempate, não regra: um rig pode vir em qualquer
# idioma, ou sem nome nenhum que ajude.
_ARM_WORDS = ("arm", "braco", "braço", "shoulder", "ombro", "humerus",
              "upperarm", "clavicle", "clavicula", "clavícula")
_NOT_ARM_WORDS = ("leg", "perna", "thigh", "coxa", "femur", "fêmur", "shin",
                  "canela", "calf", "panturrilha", "foot", "pe", "pé", "toe",
                  "dedo", "finger", "thumb", "polegar", "knee", "joelho",
                  "ankle", "tornozelo", "hip", "quadril", "pelvis", "pelve")


def is_control_rig(armature) -> bool:
    """Rig de controle (Auto-Rig Pro, Rigify): a maioria dos ossos não deforma.

    Num rig desses não existe osso certo para posar automaticamente: os que
    deformam são dirigidos por constraints vindas dos controladores, e girá-los
    direto não faz nada. Quem posa é o controlador, à mão.
    """
    bones = armature.data.bones
    if len(bones) < 40:
        return False
    deform = sum(1 for b in bones if b.use_deform)
    return deform < 0.6 * len(bones)


def _poseable(pb, body_groups) -> bool:
    """Girar este osso realmente move a malha?

    Exige deformar o corpo e **não** ter constraint: um osso com constraint é
    dirigido por outro, e o que se escrever na pose dele é sobrescrito.
    """
    return (
        pb.bone.use_deform
        and pb.name in body_groups
        and len(pb.constraints) == 0
    )


def detect_arm_bones(armature, body):
    """Acha os ossos de braço: o mais comprido de cada lado, apontando de lado.

    Duas armadilhas reais, as duas vistas no rig de uma usuária:

    * A **coxa** ganhava o desempate. Numa personagem estilizada o quadril
      fica a 65% da altura, acima do corte de ombro, as pernas abrem o
      bastante para parecerem laterais, e a coxa é mais comprida que o braço.
      Daí nomes de perna serem descartados de saída.
    * Num rig de controle sobravam ossos de **IK** (`forearm_ik`), que não
      deformam nada. Daí só entrarem ossos que deformam o corpo e não têm
      constraint.

    Devolve `([], eixo)` quando não há candidato legítimo — é melhor recusar
    do que girar um osso qualquer.
    """
    ax = lateral_axis(body)

    # Num rig de controle não existe resposta certa e os candidatos que
    # sobram são enganosos: no rig testado, depois de descartar IK e ossos
    # com constraint, ainda restava `c_arm_twist_offset` — que torce o braço
    # em vez de levantá-lo. Melhor recusar e mandar usar os controladores.
    if is_control_rig(armature):
        return [], ax

    pts = np.array([list(body.matrix_world @ Vector(c)) for c in body.bound_box])
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    height = max(hi[2] - lo[2], 1e-6)
    shoulder_z = lo[2] + 0.62 * height
    centre = (lo[ax] + hi[ax]) * 0.5
    half = max((hi[ax] - lo[ax]) * 0.5, 1e-6)
    depth = 1 - ax
    body_groups = {g.name for g in body.vertex_groups}

    best = {}
    for pb in armature.pose.bones:
        if not _poseable(pb, body_groups):
            continue

        low = pb.name.lower()
        if any(w in low for w in _NOT_ARM_WORDS) and not any(
            w in low for w in _ARM_WORDS
        ):
            continue

        head = armature.matrix_world @ pb.bone.head_local
        tail = armature.matrix_world @ pb.bone.tail_local
        d = tail - head
        if d.length < 1e-6:
            continue
        length = d.length
        d = d / length

        if head.z < shoulder_z:                  # braço nasce na altura do ombro
            continue
        if abs(d[ax]) < 0.35 or abs(d[ax]) <= abs(d[depth]):
            continue                             # não aponta para o lado
        side_off = (head[ax] - centre) / half
        if abs(side_off) < 0.05:                 # está na linha do meio: coluna
            continue

        # Um braço se afasta do corpo: a ponta fica mais para fora que a raiz.
        if abs(tail[ax] - centre) <= abs(head[ax] - centre):
            continue

        side = 1 if side_off > 0 else -1
        score = length + (0.5 * height if any(w in low for w in _ARM_WORDS) else 0.0)
        if side not in best or score > best[side][1]:
            best[side] = (pb, score)

    return [pb for pb, _ in best.values()], ax


def _ancestor_posed(pb) -> bool:
    identity = Matrix.Identity(4)
    p = pb.parent
    while p is not None:
        if p.matrix_basis != identity:
            return True
        p = p.parent
    return False


def _eval_mesh(obj, context, use_evaluated: bool):
    """Devolve `(mesh, matrix_world, owner)`.

    `owner` precisa ser liberado com `to_mesh_clear()` quando vier de uma
    avaliação com modificadores.
    """
    if use_evaluated:
        depsgraph = context.evaluated_depsgraph_get()
        eval_obj = obj.evaluated_get(depsgraph)
        return eval_obj.to_mesh(), obj.matrix_world.copy(), eval_obj
    return obj.data, obj.matrix_world.copy(), None


def _find_group(obj, name: str):
    """O grupo pedido, ou o grupo antigo de mesmo papel, ou None."""
    vg = obj.vertex_groups.get(name)
    if vg is not None:
        return vg
    legacy = LEGACY_GROUPS.get(name)
    return obj.vertex_groups.get(legacy) if legacy else None


def _group_weights(obj, mesh, name: str) -> np.ndarray | None:
    """Pesos de um grupo de vértices como array (N,), ou None se não existir."""
    vg = _find_group(obj, name)
    if vg is None:
        return None

    n = len(mesh.vertices)
    out = np.zeros(n, dtype=np.float64)
    idx = vg.index
    for vi, v in enumerate(mesh.vertices):
        for g in v.groups:
            if g.group == idx:
                out[vi] = g.weight
                break
    return out


def body_bust_groups(body) -> list[str]:
    """Grupos de vértice do corpo que marcam o busto.

    O caminho normal são os **ossos de peito** do rig, que quase todo
    personagem já traz prontos.

    Um `Drapy_Bust` pintado no corpo ainda tem prioridade, mas o addon não
    pede mais que ninguém pinte isso e o painel não oferece o pincel — marcar
    o busto virou trabalho de marcador. A leitura continua aqui só para não
    quebrar quem pintou antes, pela mesma regra dos grupos com prefixo `MT_`:
    **lidos, nunca mais escritos.** Quem não tem osso de peito nem pintura
    aponta o bico com um Empty, em *Marcador no corpo*.
    """
    painted = _find_group(body, BUST_GROUP)
    if painted is not None:
        return [painted.name]
    names = [g.name for g in body.vertex_groups]
    return [n for n in names if any(w in n.lower() for w in BUST_WORDS)]


def body_bust_mask(body, mesh, threshold: float = 0.05) -> np.ndarray:
    """Máscara booleana (n_vértices_do_corpo,) da região do busto."""
    n = len(mesh.vertices)
    names = body_bust_groups(body)
    if not names:
        return np.zeros(n, dtype=bool)

    want = {body.vertex_groups[x].index for x in names}
    out = np.zeros(n, dtype=np.float64)
    for vi, v in enumerate(mesh.vertices):
        out[vi] = sum(g.weight for g in v.groups if g.group in want)
    return out > threshold


#: Devolvido como nota quando há marcador na roupa mas o addon não achou o
#: peito no corpo. O operador transforma isso num aviso, não num resumo.
BUST_NO_BODY = "sem busto no corpo"


def bust_marker_points(settings, body_pos) -> np.ndarray:
    """Posições dos marcadores da roupa, em mundo, já com o espelho.

    Devolve `(0,3)` quando não há marcador. O espelho é no eixo do **corpo**,
    não no `x = 0` da cena: um personagem modelado fora da origem teria o
    segundo marcador jogado para o outro lado do mundo.
    """
    first = settings.bust_marker
    if first is None:
        return np.zeros((0, 3), dtype=np.float64)

    pts = [np.array(first.matrix_world.translation, dtype=np.float64)]

    if settings.bust_mirror:
        axis_x = float(body_pos[:, 0].mean()) if len(body_pos) else 0.0
        pts.append(markers.mirror_x(pts[0], axis_x))
    elif settings.bust_marker_r is not None:
        pts.append(np.array(settings.bust_marker_r.matrix_world.translation,
                            dtype=np.float64))

    return np.vstack(pts)


def bust_body_points(settings, body_pos) -> np.ndarray:
    """Marcadores opcionais no corpo, em mundo, já com o espelho."""
    first = settings.bust_body_marker
    if first is None:
        return np.zeros((0, 3), dtype=np.float64)

    pts = [np.array(first.matrix_world.translation, dtype=np.float64)]
    if settings.bust_mirror:
        axis_x = float(body_pos[:, 0].mean()) if len(body_pos) else 0.0
        pts.append(markers.mirror_x(pts[0], axis_x))
    return np.vstack(pts)


def _nearest_body_vertex(body_pos, point) -> int:
    """Vértice do corpo mais perto de um ponto. Serve ao marcador no corpo."""
    return int(np.argmin(np.linalg.norm(body_pos - point, axis=1)))


def _bust_pairing(
    context, settings, body_pos, body_tris, body_normals, body_mesh,
    garment, gmesh, garment_pos,
):
    """`(posições_puxadas, máscara, bvh_da_região, triângulos, nota)`.

    Faz as duas coisas que o marcador promete, nesta ordem:

    1. **Puxa** a área em volta do marcador até o bico do peito. É isto que
       conserta a blusinha com a taça alta demais, e é o passo que não existia
       antes: o pareamento de região sozinho só troca o alvo da consulta, e um
       vértice de taça 10 cm acima do peito mede folga positiva contra o seio,
       conclui que está confortável e **fica onde está**.
    2. **Pareia** essa mesma área com a região do busto no corpo, para o resto
       do ajuste mirar o seio em vez da costela.

    Sem marcador, devolve tudo como estava e o ajuste segue exatamente como
    antes. O peso da queda suave vira a máscara de região, então a distância é
    calculada uma vez só e serve aos dois usos.
    """
    unchanged = (garment_pos, None, None, None, "")
    if not settings.use_bust:
        return unchanged

    centers = bust_marker_points(settings, body_pos)
    if len(centers) == 0:
        return unchanged

    body_mask = body_bust_mask(settings.body, body_mesh)
    manual = bust_body_points(settings, body_pos)

    if len(manual) > 0:
        # O rig não tem osso de peito: o usuário apontou o bico à mão. Uma
        # casquinha de vértices em volta de cada ponto faz as vezes da região.
        picked = np.zeros(len(body_pos), dtype=bool)
        for p in manual:
            picked |= np.linalg.norm(body_pos - p, axis=1) < settings.bust_radius
        if picked.any():
            body_mask = picked

    if not body_mask.any():
        return (*unchanged[:4], BUST_NO_BODY)

    axis_xy = body_pos.mean(axis=0)
    clearance = settings.offset + settings.bust_offset

    deltas = []
    keep = []
    for c in centers:
        found = markers.bust_delta(
            body_pos, body_normals, body_mask, axis_xy, c, clearance
        )
        if found is None:
            continue
        deltas.append(found[0])
        keep.append(c)

    if not deltas:
        return (*unchanged[:4], BUST_NO_BODY)

    pulled, mask = markers.pull(
        garment_pos, np.vstack(keep), np.vstack(deltas), settings.bust_radius
    )

    # A nota é montada ANTES do BVH e vale mesmo sem ele: o puxão já
    # aconteceu, e esconder isso do resumo faria o usuário achar que o
    # marcador foi ignorado quando a peça acabou de andar 10 cm.
    worst = float(max(np.linalg.norm(d) for d in deltas))
    nota = (
        f"busto: puxão de {worst * 100:.1f} cm em "
        f"{int((mask > 0.5).sum())} vértices"
    )

    bvh, tri_idx = meshdata.build_region_bvh(body_pos, body_tris, body_mask)
    if bvh is None:
        return pulled, mask, None, None, nota
    return pulled, mask, bvh, tri_idx, nota


def _bust_region(
    context, settings, body_pos, body_tris, body_normals, body_mesh, garment_pos
):
    """`(máscara, bvh_da_região, triângulos)` para a transferência de pesos.

    Aqui a área **não** é medida em volta do marcador, e sim em volta do bico
    do peito. O motivo: a transferência roda depois do ajuste, quando a taça
    já desceu — mas o *Empty* não desceu junto, porque ele é um objeto do
    usuário e o addon não mexe nos objetos dele. Procurar a taça onde o
    marcador está encontraria o ombro.

    Depois do ajuste a taça está, por construção, em cima do bico do peito.
    Então é de lá que a busca sai.
    """
    if not settings.use_bust:
        return None, None, None
    if settings.bust_marker is None:
        return None, None, None

    body_mask = body_bust_mask(settings.body, body_mesh)
    manual = bust_body_points(settings, body_pos)
    if len(manual) > 0:
        picked = np.zeros(len(body_pos), dtype=bool)
        for p in manual:
            picked |= np.linalg.norm(body_pos - p, axis=1) < settings.bust_radius
        if picked.any():
            body_mask = picked
    if not body_mask.any():
        return None, None, None

    axis_xy = body_pos.mean(axis=0)
    clearance = settings.offset + settings.bust_offset

    centers = []
    for c in bust_marker_points(settings, body_pos):
        found = markers.bust_delta(
            body_pos, body_normals, body_mask, axis_xy, c, clearance
        )
        if found is not None:
            apex_i = found[1]
            centers.append(body_pos[apex_i] + body_normals[apex_i] * clearance)
    if not centers:
        return None, None, None

    mask = markers.region_weights(
        garment_pos, np.vstack(centers), settings.bust_radius
    )
    if not (mask > 0.5).any():
        return None, None, None

    bvh, tri_idx = meshdata.build_region_bvh(body_pos, body_tris, body_mask)
    if bvh is None:
        return None, None, None
    return mask, bvh, tri_idx


def _body_bvh(context, settings):
    """Constrói o BVH do corpo em espaço de mundo.

    Devolve `(bvh, body_pos, body_tris, body_normals, mesh, owner)`.
    """
    body = settings.body
    mesh, matrix, owner = _eval_mesh(body, context, settings.use_evaluated_body)

    pos_local = meshdata.read_vertices(mesh)
    tris = meshdata.read_triangles(mesh)
    m = meshdata.matrix_to_np(matrix)
    pos = meshdata.transform_points(pos_local, m)
    normals = meshdata.vertex_normals(pos, tris)

    bvh = meshdata.build_bvh(pos, tris)
    return bvh, pos, tris, normals, mesh, owner


def _release(owner):
    if owner is not None:
        owner.to_mesh_clear()


def _validate(settings) -> str | None:
    if settings.body is None:
        return "Escolha a malha do corpo."
    if settings.garment is None:
        return "Escolha a malha da roupa."
    if settings.body is settings.garment:
        return "Corpo e roupa não podem ser o mesmo objeto."
    if settings.body.type != "MESH" or settings.garment.type != "MESH":
        return "Corpo e roupa precisam ser malhas."
    if len(settings.garment.data.vertices) == 0:
        return "A roupa não tem vértices."
    if len(settings.body.data.vertices) == 0:
        return "O corpo não tem vértices."
    # Em modo de edição o bmesh segura os dados: gravar em `mesh.vertices`
    # não teria efeito e o resultado seria descartado em silêncio.
    if settings.garment.mode != "OBJECT":
        return "Saia do modo de edição/pintura antes de ajustar."
    return None


# ------------------------------------------------------------------ ajustar


class DR_OT_fit(Operator):
    bl_idname = "drapy.fit"
    bl_label = "Ajustar ao corpo"
    bl_description = (
        "Molda a roupa ao corpo: projeção, rigidez, relaxação e despenetração"
    )
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        s = context.scene.drapy
        return s.body is not None and s.garment is not None

    def execute(self, context):
        s = context.scene.drapy

        problem = _validate(s)
        if problem:
            self.report({"ERROR"}, problem)
            return {"CANCELLED"}

        start = time.perf_counter()
        armature = find_armature(s.body)
        bust_note = ""

        with rest_pose(context, armature, s.use_rest_pose) as rested:
            bvh, body_pos, body_tris, body_normals, body_mesh, owner = _body_bvh(
                context, s
            )
            try:
                garment = s.garment
                gmesh = garment.data

                gm = meshdata.matrix_to_np(garment.matrix_world)
                pos_local = meshdata.read_vertices(gmesh)
                pos_world = meshdata.transform_points(pos_local, gm)
                tris = meshdata.read_triangles(gmesh)
                edges = meshdata.read_edges(gmesh)

                rigid = _group_weights(garment, gmesh, RIGIDITY_GROUP) if s.use_rigidity else None
                shrink = _group_weights(garment, gmesh, SHRINK_GROUP)
                pos_world, bust_mask, bust_bvh, _, bust_note = _bust_pairing(
                    context, s, body_pos, body_tris, body_normals, body_mesh,
                    garment, gmesh, pos_world,
                )

                cfg = pipeline.FitSettings(
                    offset=s.offset,
                    region_offset=s.bust_offset,
                    preserve_looseness=s.preserve_looseness,
                    tighten=s.tighten,
                    max_distance=s.max_distance,
                    normal_tolerance=s.normal_tolerance,
                    guided_rays=s.guided_rays,
                    require_face=s.require_face,
                    step=s.step,
                    iterations=s.iterations,
                    rigidity_threshold=s.rigidity_threshold,
                    rigidity_spread=s.rigidity_spread,
                    relax_iterations=s.relax_iterations,
                    stretch_stiffness=s.stretch_stiffness,
                    bend_stiffness=s.bend_stiffness,
                    stretch_min=s.stretch_min,
                    stretch_max=s.stretch_max,
                    stretch_inner=s.stretch_inner,
                    limit_fold=s.limit_fold,
                    depenetrate=s.depenetrate,
                    depen_margin=s.depen_margin,
                    depen_strength=s.depen_strength,
                    depen_lower_fade=s.depen_lower_fade,
                    depen_upper_fade=s.depen_upper_fade,
                )

                wm = context.window_manager
                wm.progress_begin(0.0, 1.0)
                try:
                    new_world, report = pipeline.fit(
                        pos_world, tris, edges, bvh, cfg,
                        rigidity_weights=rigid,
                        shrink_weights=shrink,
                        region_mask=bust_mask,
                        region_bvh=bust_bvh,
                        progress=wm.progress_update,
                    )
                finally:
                    wm.progress_end()

                # De volta ao espaço local da roupa.
                inv = np.linalg.inv(gm)
                new_local = meshdata.transform_points(new_world, inv)

                gmesh.vertices.foreach_set("co", new_local.astype(np.float32).ravel())
                gmesh.update()
            finally:
                _release(owner)

        elapsed = time.perf_counter() - start
        msg = (
            f"Ajustado em {elapsed:.1f}s — {report.projected} vértice(s) corrigido(s), "
            f"{report.rigid_groups} grupo(s) rígido(s), "
            f"{report.depenetrated} despenetrado(s)"
            + (f", {bust_note}" if bust_note and bust_note != BUST_NO_BODY else "")
            + (" — na pose de descanso" if rested else "")
        )
        self.report({"INFO"}, msg)
        if bust_note == BUST_NO_BODY:
            self.report(
                {"WARNING"},
                "Você pôs o marcador na roupa, mas não achei o peito no corpo: "
                "o rig não tem osso de peito. Ponha um Empty no bico do peito "
                "do corpo e escolha em Marcador no corpo. O busto não foi "
                "puxado.",
            )
        for note in report.notes:
            self.report({"WARNING"}, note)
        return {"FINISHED"}


# ----------------------------------------------------------------- pesos


class DR_OT_transfer_weights(Operator):
    bl_idname = "drapy.transfer_weights"
    bl_label = "Transferir pesos"
    bl_description = (
        "A roupa herda o esqueleto e os pesos do corpo, "
        "suavizando só onde a transferência é duvidosa"
    )
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        s = context.scene.drapy
        return s.body is not None and s.garment is not None

    def execute(self, context):
        s = context.scene.drapy

        problem = _validate(s)
        if problem:
            self.report({"ERROR"}, problem)
            return {"CANCELLED"}

        body, garment = s.body, s.garment
        group_names = [vg.name for vg in body.vertex_groups]
        if not group_names:
            self.report({"ERROR"}, "O corpo não tem grupos de vértices (pesos) para transferir.")
            return {"CANCELLED"}

        start = time.perf_counter()
        armature = find_armature(body)

        # A pose importa MUITO aqui: com a roupa em T-pose e o corpo em
        # A-pose, a manga fica longe do braço e o ponto mais próximo vira o
        # tronco — a manga herdaria pesos do peito.
        with rest_pose(context, armature, s.use_rest_pose) as rested:
            bvh, body_pos, body_tris, body_normals, body_mesh, owner = _body_bvh(context, s)
            try:
                # Os pesos vêm sempre da malha base: a malha avaliada pode ter
                # topologia diferente (subdivisão, espelho) e perder os grupos.
                base_mesh = body.data
                src_mesh = body_mesh
                if len(base_mesh.vertices) != len(body_mesh.vertices):
                    self.report(
                        {"WARNING"},
                        "O corpo avaliado tem topologia diferente da base; "
                        "usando a malha base para os pesos.",
                    )
                    _release(owner)
                    owner = None
                    bm = meshdata.matrix_to_np(body.matrix_world)
                    body_pos = meshdata.transform_points(meshdata.read_vertices(base_mesh), bm)
                    body_tris = meshdata.read_triangles(base_mesh)
                    body_normals = meshdata.vertex_normals(body_pos, body_tris)
                    bvh = meshdata.build_bvh(body_pos, body_tris)
                    src_mesh = base_mesh

                bw = wmod.body_weight_matrix(base_mesh, len(group_names))

                gmesh = garment.data
                gm = meshdata.matrix_to_np(garment.matrix_world)
                gpos = meshdata.transform_points(meshdata.read_vertices(gmesh), gm)
                gtris = meshdata.read_triangles(gmesh)
                gedges = meshdata.read_edges(gmesh)
                gnormals = meshdata.vertex_normals(gpos, gtris)
                topo = meshdata.Topology(len(gpos), gedges)

                bust_mask, bust_bvh, bust_tris = _bust_region(
                    context, s, body_pos, body_tris, body_normals, src_mesh,
                    gpos,
                )

                wm = context.window_manager
                wm.progress_begin(0.0, 1.0)
                try:
                    w = wmod.transfer(
                        gpos, gnormals,
                        body_pos, body_tris, body_normals, bw,
                        bvh, topo,
                        search_distance=s.weight_search,
                        smooth_iterations=s.weight_smooth,
                        uncertainty_threshold=s.weight_uncertainty,
                        region_mask=bust_mask,
                        region_bvh=bust_bvh,
                        region_tris=bust_tris,
                    )
                finally:
                    wm.progress_end()

                w = wmod.prune(w, s.max_influences)

            finally:
                _release(owner)

        # --- grava nos grupos de vértices ---
        for name in group_names:
            if name in garment.vertex_groups:
                garment.vertex_groups.remove(garment.vertex_groups[name])

        created = [garment.vertex_groups.new(name=n) for n in group_names]

        assigned = 0
        for col, vg in enumerate(created):
            nz = np.nonzero(w[:, col] > 1e-5)[0]
            for vi in nz:
                vg.add([int(vi)], float(w[vi, col]), "REPLACE")
            assigned += len(nz)

        # --- modificador Armature ---
        if s.add_armature:
            if armature is None:
                self.report({"WARNING"}, "Não achei o esqueleto do corpo; modificador não criado.")
            else:
                mod = next((m for m in garment.modifiers if m.type == "ARMATURE"), None)
                if mod is None:
                    mod = garment.modifiers.new(name="Armature", type="ARMATURE")
                mod.object = armature

        elapsed = time.perf_counter() - start
        msg = (
            f"Pesos transferidos em {elapsed:.1f}s — {len(group_names)} grupos, "
            f"{assigned} atribuições"
        )
        if rested:
            msg += " — na pose de descanso; a roupa agora segue o esqueleto"
        self.report({"INFO"}, msg)
        return {"FINISHED"}


# ------------------------------------------------------- grupos auxiliares


def _activate(context, obj) -> None:
    """Torna `obj` o objeto ativo e único selecionado."""
    if context.object is not None and context.object.mode != "OBJECT":
        try:
            bpy.ops.object.mode_set(mode="OBJECT")
        except RuntimeError:
            pass
    for o in context.selected_objects:
        o.select_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj


def _ensure_group(obj, name):
    vg = obj.vertex_groups.get(name)
    if vg is None:
        vg = obj.vertex_groups.new(name=name)
    obj.vertex_groups.active_index = vg.index
    return vg


class DR_OT_make_group(Operator):
    bl_idname = "drapy.make_group"
    bl_label = "Pintar rigidez"
    bl_description = "Cria o grupo de vértices e entra no modo de pintura de pesos"
    bl_options = {"REGISTER", "UNDO"}

    group: bpy.props.StringProperty(default=RIGIDITY_GROUP)  # type: ignore[valid-type]

    def execute(self, context):
        garment = context.scene.drapy.garment
        if garment is None:
            self.report({"ERROR"}, "Escolha a roupa primeiro.")
            return {"CANCELLED"}

        _activate(context, garment)
        _ensure_group(garment, self.group)

        try:
            bpy.ops.object.mode_set(mode="WEIGHT_PAINT")
        except RuntimeError as e:
            self.report({"ERROR"}, f"Não consegui entrar na pintura: {e}")
            return {"CANCELLED"}

        self.report({"INFO"}, f"Pintando '{self.group}'. Use o painel para sair.")
        return {"FINISHED"}


class DR_OT_set_mode(Operator):
    """Troca de modo sem obrigar o usuário a caçar o seletor da viewport."""

    bl_idname = "drapy.set_mode"
    bl_label = "Mudar de modo"
    bl_options = {"REGISTER"}

    mode: bpy.props.StringProperty(default="OBJECT")  # type: ignore[valid-type]

    @classmethod
    def description(cls, context, props):
        return {
            "OBJECT": "Volta para o modo objeto",
            "EDIT": "Entra no modo de edição para selecionar partes (L seleciona a peça inteira sob o cursor)",
            "WEIGHT_PAINT": "Volta para a pintura de pesos",
        }.get(props.mode, "Muda o modo")

    def execute(self, context):
        garment = context.scene.drapy.garment
        if garment is None:
            self.report({"ERROR"}, "Escolha a roupa primeiro.")
            return {"CANCELLED"}

        if context.view_layer.objects.active is not garment:
            _activate(context, garment)

        try:
            bpy.ops.object.mode_set(mode=self.mode)
        except RuntimeError as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        return {"FINISHED"}


class DR_OT_assign_selection(Operator):
    """Marca a seleção do modo de edição como rígida.

    É o caminho prático para peças duras: no modo de edição, com o cursor
    sobre um botão ou bolso, **L** seleciona a ilha inteira; depois é só
    marcar. Bem mais rápido e exato do que pintar à mão.
    """

    bl_idname = "drapy.assign_selection"
    bl_label = "Marcar seleção"
    bl_options = {"REGISTER", "UNDO"}

    clear: bpy.props.BoolProperty(default=False)  # type: ignore[valid-type]
    group: bpy.props.StringProperty(default=RIGIDITY_GROUP)  # type: ignore[valid-type]

    @classmethod
    def description(cls, context, props):
        if props.clear:
            return "Remove a rigidez dos vértices selecionados"
        return (
            "Marca os vértices selecionados como rígidos. "
            "Dica: no modo de edição, passe o cursor sobre um botão ou bolso "
            "e aperte L para selecionar a peça inteira"
        )

    @classmethod
    def poll(cls, context):
        obj = context.object
        return obj is not None and obj.type == "MESH" and obj.mode == "EDIT"

    def execute(self, context):
        garment = context.scene.drapy.garment
        obj = context.object

        if garment is not None and obj is not garment:
            self.report({"ERROR"}, "O objeto em edição não é a roupa escolhida.")
            return {"CANCELLED"}

        target = garment or obj
        _ensure_group(target, self.group)
        what = "Rigidez"

        # `vertex_group_assign` opera sobre a seleção do modo de edição, e
        # sobre o grupo ativo — que `_ensure_group` acabou de deixar ativo.
        if self.clear:
            bpy.ops.object.vertex_group_remove_from()
            self.report({"INFO"}, f"{what}: seleção removida.")
        else:
            context.scene.tool_settings.vertex_group_weight = 1.0
            bpy.ops.object.vertex_group_assign()
            self.report({"INFO"}, f"{what}: seleção marcada.")
        return {"FINISHED"}


class DR_OT_clear_rigidity(Operator):
    """Zera a pintura de um grupo, sem apagar o grupo.

    Duas armadilhas da pintura de pesos, as duas vistas em uso real:

    * **Remover o grupo deixa o pincel sem alvo.** A versão anterior fazia
      `vertex_groups.remove()`; o usuário continuava no modo de pintura, mas
      sem grupo ativo nenhum, e a pincelada seguinte não tinha onde cair.
    * **O modo de pintura tem pilha de desfazer própria.** Ela guarda os
      pesos de quando o modo foi aberto e **não enxerga** o que um script
      mexeu nos grupos. Apagar por script e pintar em seguida restaurava
      aquele estado: a pintura apagada reaparecia. Sair para o modo objeto e
      voltar reconstrói esse cache a partir da malha de verdade.
    """

    bl_idname = "drapy.clear_rigidity"
    bl_label = "Limpar pintura"
    bl_description = "Zera toda a pintura deste grupo na roupa, mantendo o grupo"
    bl_options = {"REGISTER", "UNDO"}

    group: bpy.props.StringProperty(default=RIGIDITY_GROUP)  # type: ignore[valid-type]

    def execute(self, context):
        garment = context.scene.drapy.garment
        if garment is None:
            self.report({"ERROR"}, "Escolha a roupa primeiro.")
            return {"CANCELLED"}

        vg = _find_group(garment, self.group)
        if vg is None:
            self.report({"INFO"}, f"Não havia o grupo '{self.group}'.")
            return {"CANCELLED"}

        name = vg.name
        active = context.view_layer.objects.active is garment
        previous = garment.mode if active else "OBJECT"

        if active and previous != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        try:
            vg.remove([v.index for v in garment.data.vertices])
            garment.vertex_groups.active_index = vg.index
        finally:
            if active and previous != "OBJECT":
                bpy.ops.object.mode_set(mode=previous)

        self.report({"INFO"}, f"'{name}' zerado — pode pintar do zero.")
        return {"FINISHED"}


class DR_OT_bust_report(Operator):
    """Diz o que o addon enxerga como busto, antes de ajustar.

    Descobrir depois do clique que a região do corpo não foi achada é o tipo
    de surpresa que custa caro: o ajuste roda, parece certo, e só na pose o
    peito atravessa.
    """

    bl_idname = "drapy.bust_report"
    bl_label = "Conferir busto"
    bl_description = (
        "Mostra que área da roupa o marcador pegou, onde está o peito do "
        "corpo e de quanto vai ser o puxão — antes de ajustar"
    )
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        s = context.scene.drapy
        return s.body is not None and s.garment is not None

    def execute(self, context):
        s = context.scene.drapy

        if s.bust_marker is None:
            self.report(
                {"ERROR"},
                "Sem marcador: ponha um Empty no bico da taça da roupa e "
                "escolha ele em Marcador.",
            )
            return {"CANCELLED"}

        bvh, body_pos, body_tris, body_normals, body_mesh, owner = _body_bvh(
            context, s
        )
        try:
            centers = bust_marker_points(s, body_pos)

            # O marcador está mesmo encostado no tecido? Posto no ar, a conta
            # do puxão sai errada e a taça passa do peito — vale avisar antes
            # de o usuário clicar em Vestir e achar que o addon é que errou.
            gm = meshdata.matrix_to_np(s.garment.matrix_world)
            gpos = meshdata.transform_points(
                meshdata.read_vertices(s.garment.data), gm
            )
            solto = float(np.min(np.linalg.norm(gpos - centers[0], axis=1)))

            mask = markers.region_weights(gpos, centers, s.bust_radius)
            n_garment = int((mask > 0.5).sum())

            names = body_bust_groups(s.body)
            manual = bust_body_points(s, body_pos)

            if not names and len(manual) == 0:
                self.report(
                    {"ERROR"},
                    "Não achei o peito no corpo: o rig não tem osso de peito. "
                    "Ponha um Empty no bico do peito do CORPO e escolha ele em "
                    "Marcador no corpo.",
                )
                return {"CANCELLED"}

            if len(manual) > 0:
                origem = "marcador no corpo"
                picked = np.zeros(len(body_pos), dtype=bool)
                for p in manual:
                    picked |= np.linalg.norm(body_pos - p, axis=1) < s.bust_radius
                body_mask = picked
            else:
                origem = "ossos de peito"
                body_mask = body_bust_mask(s.body, body_mesh)

            if not body_mask.any():
                self.report({"ERROR"}, f"O peito do corpo ({origem}) saiu vazio.")
                return {"CANCELLED"}

            axis_xy = body_pos.mean(axis=0)
            clearance = s.offset + s.bust_offset
            quedas = []
            for c in centers:
                found = markers.bust_delta(
                    body_pos, body_normals, body_mask, axis_xy, c, clearance
                )
                if found is not None:
                    quedas.append(float(np.linalg.norm(found[0])))

            # O marcador no ar vem primeiro: é a causa mais provável de o
            # raio não ter pegado nada, e dizer só "suba o Raio" mandaria o
            # usuário piorar o problema em vez de resolvê-lo.
            if solto > 0.02:
                self.report(
                    {"WARNING"},
                    f"ATENÇÃO: o marcador está a {solto * 100:.1f} cm do tecido "
                    "mais próximo. Encoste ele na taça — no ar, o puxão passa "
                    "do peito por essa mesma distância.",
                )

            if n_garment == 0:
                self.report(
                    {"WARNING"},
                    f"O raio de {s.bust_radius * 100:.0f} cm não pegou nenhum "
                    "vértice da roupa. Confira se o marcador está na peça certa, "
                    "ou suba o Raio.",
                )
                return {"FINISHED"}

            msg = (
                f"{len(centers)} marcador(es) · {n_garment} vértices da roupa · "
                f"peito do corpo: {int(body_mask.sum())} ({origem}) · "
                f"puxão de {max(quedas) * 100:.1f} cm"
            )
            self.report({"INFO"}, msg)
            return {"FINISHED"}
        finally:
            _release(owner)


# ------------------------------------------------------------- pose warp


class DR_OT_pose_arms(Operator):
    """Posa temporariamente os braços do corpo na pose da roupa.

    Serve para o caso em que a pose de **descanso** do rig já é a A-pose e a
    roupa veio em T-pose: não adianta ir para o descanso, porque é lá que o
    corpo já está. O jeito é levar o corpo até a roupa, ajustar, e depois
    gravar o resultado de volta no descanso.
    """

    bl_idname = "drapy.pose_arms"
    bl_label = "Pose temporária dos braços"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def description(cls, context, props):
        return (
            "Gira os ossos do braço até o ângulo escolhido (0° = T-pose), para "
            "o corpo encostar na roupa. A pose anterior é guardada e devolvida "
            "depois de vestir. Selecione ossos no modo de pose para escolher à "
            "mão quais mexer"
        )

    @classmethod
    def poll(cls, context):
        s = context.scene.drapy
        return s.body is not None

    def execute(self, context):
        s = context.scene.drapy
        armature = find_armature(s.body)
        if armature is None:
            self.report({"ERROR"}, "O corpo não tem esqueleto.")
            return {"CANCELLED"}
        if armature.data.pose_position == "REST":
            self.report(
                {"ERROR"},
                "O esqueleto está em modo Descanso; mude para Pose para poder posar.",
            )
            return {"CANCELLED"}

        # No Blender 5 a seleção vive em `PoseBone.select`, não mais em
        # `Bone.select`; `PoseBone.select` também existe no 4.x.
        selected = [pb for pb in armature.pose.bones if pb.select]
        if selected:
            bones, ax = selected, lateral_axis(s.body)
            source = "seleção"
        else:
            bones, ax = detect_arm_bones(armature, s.body)
            source = "detecção automática"

        if not bones:
            if is_control_rig(armature):
                self.report(
                    {"ERROR"},
                    f"'{armature.name}' é um rig de controle: os ossos que "
                    "deformam são dirigidos por constraints e não dá para "
                    "posá-los direto. Pose os braços com os controladores do "
                    "próprio rig e depois clique em Vestir.",
                )
            else:
                self.report(
                    {"ERROR"},
                    "Não achei os ossos do braço. Selecione-os no modo de pose "
                    "e tente de novo.",
                )
            return {"CANCELLED"}

        # Um osso com constraint é dirigido por outro: o que escrevermos na
        # pose dele é sobrescrito, e o usuário vê "não aconteceu nada".
        driven = [pb.name for pb in bones if len(pb.constraints) > 0]
        if driven:
            self.report(
                {"WARNING"},
                f"{', '.join(driven)} tem constraint; a pose pode ser "
                "sobrescrita pelo controlador.",
            )

        # Guarda a pose de antes, para devolvê-la exatamente como estava.
        if not s.temp_pose:
            s.temp_pose = pose_snapshot(armature)
            s.temp_pose_armature = armature.name

        angle = np.deg2rad(s.pose_angle)
        up = Vector((0, 0, 1))
        warned = False
        moved = []

        for pb in bones:
            if _ancestor_posed(pb) and not warned:
                self.report(
                    {"WARNING"},
                    f"'{pb.name}' tem um pai já posado; o alvo pode sair torto.",
                )
                warned = True

            head = armature.matrix_world @ pb.bone.head_local
            tail = armature.matrix_world @ pb.bone.tail_local
            d = tail - head
            if d.length < 1e-6:
                continue
            d.normalize()

            side = 1.0 if d[ax] > 0 else -1.0
            target = Vector((0, 0, 0))
            target[ax] = side * np.cos(angle)
            target -= up * np.sin(angle)
            target.normalize()

            # A rotação é montada no mundo e convertida para a base do osso:
            # girar no eixo Y local de um osso que aponta para o lado seria uma
            # torção ao longo do próprio braço, e nada subiria.
            rot = d.rotation_difference(target).to_matrix()
            rest = pb.bone.matrix_local.to_3x3()
            pb.rotation_mode = "QUATERNION"
            pb.rotation_quaternion = (
                rest.inverted() @ rot @ rest
            ).to_quaternion()
            moved.append(pb.name)

        context.view_layer.update()
        self.report(
            {"INFO"},
            f"{len(moved)} osso(s) posado(s) a {s.pose_angle:.0f}° "
            f"({source}): {', '.join(moved)}",
        )
        return {"FINISHED"}


class DR_OT_clear_temp_pose(Operator):
    bl_idname = "drapy.clear_temp_pose"
    bl_label = "Desfazer pose temporária"
    bl_description = (
        "Devolve o esqueleto à pose que ele tinha antes da pose temporária. "
        "Sem nada guardado, zera a pose (equivale a Alt+R / Alt+G)"
    )
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.scene.drapy.body is not None

    def execute(self, context):
        s = context.scene.drapy
        armature = find_armature(s.body)
        if armature is None:
            self.report({"ERROR"}, "O corpo não tem esqueleto.")
            return {"CANCELLED"}

        if s.temp_pose:
            n = pose_restore(armature, s.temp_pose)
            s.temp_pose = ""
            s.temp_pose_armature = ""
            msg = f"Pose anterior devolvida ({n} osso(s))."
        else:
            identity = Matrix.Identity(4)
            n = 0
            for pb in armature.pose.bones:
                if pb.matrix_basis != identity:
                    pb.matrix_basis = identity
                    n += 1
            msg = f"Pose zerada ({n} osso(s))."

        context.view_layer.update()
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class DR_OT_bake_rest_shape(Operator):
    """Grava a roupa já ajustada de volta na pose de descanso.

    É o passo que falta num quick rig feito à mão: sem ele a malha guardada
    continua na pose temporária, e a roupa abre os braços de novo assim que o
    esqueleto volta ao descanso.
    """

    bl_idname = "drapy.bake_rest_shape"
    bl_label = "Gravar na pose de descanso"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def description(cls, context, props):
        return (
            "Desfaz na malha a deformação que o esqueleto aplica na pose atual, "
            "para que a malha guardada seja a da pose de descanso. Exige os "
            "pesos já transferidos"
        )

    @classmethod
    def poll(cls, context):
        s = context.scene.drapy
        return s.garment is not None and s.body is not None

    def execute(self, context):
        s = context.scene.drapy
        garment, body = s.garment, s.body

        if garment.mode != "OBJECT":
            self.report({"ERROR"}, "Saia do modo de edição/pintura antes de gravar.")
            return {"CANCELLED"}

        armature = find_armature(garment) or find_armature(body)
        if armature is None:
            self.report({"ERROR"}, "Não achei o esqueleto; transfira os pesos antes.")
            return {"CANCELLED"}
        if armature.data.pose_position == "REST":
            self.report(
                {"INFO"},
                "O esqueleto está em Descanso: a malha já é a de descanso, nada a gravar.",
            )
            return {"CANCELLED"}

        names, pose_mats, rest_mats = bone_matrices(armature)
        mesh = garment.data
        w = garment_weight_matrix(garment, mesh, names)
        if not w.any():
            self.report(
                {"ERROR"},
                "A roupa não tem pesos dos ossos deste esqueleto. "
                "Clique em 'Transferir pesos' antes.",
            )
            return {"CANCELLED"}

        if not is_posed(armature):
            self.report({"INFO"}, "O esqueleto está na pose de descanso; nada a gravar.")
            return {"CANCELLED"}

        # Do espaço do esqueleto para o espaço local da roupa.
        a = meshdata.matrix_to_np(armature.matrix_world)
        g = meshdata.matrix_to_np(garment.matrix_world)
        a_inv = np.linalg.inv(a)
        g_inv = np.linalg.inv(g)

        mats = posewarp.skin_matrices(pose_mats, rest_mats)
        mats = posewarp.change_space(mats, pre=a_inv @ g, post=g_inv @ a)

        verts = meshdata.read_vertices(mesh)
        blended, valid = posewarp.blend(w, mats)
        new_verts, skipped = posewarp.unskin(verts, blended, valid)

        moved = float(np.abs(new_verts - verts).max())
        mesh.vertices.foreach_set("co", new_verts.ravel())
        mesh.update()

        msg = f"Gravado na pose de descanso — maior correção {moved*100:.1f} cm"
        if skipped:
            msg += f"; {skipped} vértice(s) sem peso ficaram parados"
        self.report({"WARNING"} if skipped else {"INFO"}, msg)
        return {"FINISHED"}


class DR_OT_dress(Operator):
    """Vestir: ajusta, transfere pesos e grava na pose de descanso.

    A sequência inteira para o caso roupa em T-pose / rig com descanso em
    A-pose, sem deixar o usuário errar a ordem — que aqui importa muito.
    """

    bl_idname = "drapy.dress"
    bl_label = "Vestir"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def description(cls, context, props):
        return (
            "Faz tudo na ordem certa com o corpo na pose temporária: ajusta ao "
            "corpo, transfere os pesos, grava a malha na pose de descanso e "
            "devolve a pose anterior do esqueleto"
        )

    @classmethod
    def poll(cls, context):
        s = context.scene.drapy
        return s.body is not None and s.garment is not None

    def execute(self, context):
        s = context.scene.drapy
        armature = find_armature(s.body)
        if armature is None:
            self.report({"ERROR"}, "O corpo não tem esqueleto.")
            return {"CANCELLED"}
        if not is_posed(armature):
            self.report(
                {"ERROR"},
                "O corpo não está na pose temporária. Use 'Pose temporária dos "
                "braços' primeiro, ou pose o esqueleto à mão.",
            )
            return {"CANCELLED"}

        # Aqui o trabalho é na pose atual de propósito: é ela que casa com a
        # roupa. Ir para o descanso faria exatamente o contrário do pedido.
        previous = s.use_rest_pose
        s.use_rest_pose = False
        try:
            if bpy.ops.drapy.fit() != {"FINISHED"}:
                return {"CANCELLED"}
            if bpy.ops.drapy.transfer_weights() != {"FINISHED"}:
                return {"CANCELLED"}
            if bpy.ops.drapy.bake_rest_shape() != {"FINISHED"}:
                self.report({"ERROR"}, "A gravação na pose de descanso falhou.")
                return {"CANCELLED"}
        finally:
            s.use_rest_pose = previous

        if s.temp_pose:
            bpy.ops.drapy.clear_temp_pose()

        self.report(
            {"INFO"},
            "Vestida: ajustada na pose temporária, pesos transferidos e malha "
            "gravada no descanso. O esqueleto voltou à pose anterior.",
        )
        return {"FINISHED"}


# ------------------------------------------------------------------ pincel


def _brush_settings(s) -> brush.BrushSettings:
    """Monta as opções do pincel a partir do painel.

    O pincel lê os mesmos parâmetros do ajuste automático de propósito: uma
    pincelada tem de deixar o pano onde o ajuste deixaria, senão a peça fica
    com duas folgas diferentes e a emenda aparece.
    """
    return brush.BrushSettings(
        radius=s.brush_radius,
        rings=s.brush_rings,
        offset=s.offset,
        max_distance=s.max_distance,
        step=s.step,
        guided_rays=s.guided_rays,
        require_face=s.require_face,
        relax_iterations=1,
        stretch_stiffness=s.stretch_stiffness,
        bend_stiffness=s.bend_stiffness,
        stretch_min=s.stretch_min,
        stretch_max=s.stretch_max,
        stretch_inner=s.stretch_inner,
        limit_fold=s.limit_fold,
        depenetrate=s.depenetrate,
        depen_margin=s.depen_margin,
        depen_strength=s.depen_strength,
    )


def _draw_brush_cursor(op):
    """Círculo do raio do pincel, desenhado em pixels na região.

    Em pixels, e não em 3D, porque o círculo só serve para dizer o que a
    próxima pincelada vai pegar: ele não precisa acompanhar a superfície, e
    acompanhando ficaria escondido dentro do corpo metade do tempo.

    O contexto vem de `bpy.context` e não de um capturado no `invoke`: o
    desenho roda uma vez por região de viewport, e é só comparando a área
    desenhada com a do pincel que o círculo deixa de aparecer nas outras.
    """
    context = bpy.context
    region = context.region
    rv3d = context.region_data
    if region is None or rv3d is None or op.mouse is None:
        return
    if context.area is not op.area:
        return

    center = op.pivot if op.pivot is not None else None
    radius_px = op.radius_px(context, center)
    if radius_px is None:
        return

    steps = 48
    ring = []
    for i in range(steps):
        a0 = 2.0 * math.pi * i / steps
        a1 = 2.0 * math.pi * (i + 1) / steps
        ring.append((op.mouse[0] + math.cos(a0) * radius_px,
                     op.mouse[1] + math.sin(a0) * radius_px))
        ring.append((op.mouse[0] + math.cos(a1) * radius_px,
                     op.mouse[1] + math.sin(a1) * radius_px))

    shader = gpu.shader.from_builtin("UNIFORM_COLOR")
    batch = batch_for_shader(shader, "LINES", {"pos": ring})
    gpu.state.blend_set("ALPHA")
    shader.bind()
    shader.uniform_float("color", (1.0, 0.6, 0.1, 0.9) if op.dragging
                         else (1.0, 1.0, 1.0, 0.6))
    batch.draw(shader)
    gpu.state.blend_set("NONE")


class DR_OT_brush(Operator):
    """Puxa o pano com o mouse, resolvendo só o pedaço pincelado."""

    bl_idname = "drapy.brush"
    bl_label = "Pincel de puxar"
    bl_description = (
        "Arrasta um pedaço da roupa com o mouse. O solver roda só na área do "
        "pincel: o resto da peça não se mexe. Roda o mouse para mudar o raio, "
        "Esc ou botão direito para sair"
    )
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        s = context.scene.drapy
        return (
            context.area is not None
            and context.area.type == "VIEW_3D"
            and s.body is not None
            and s.garment is not None
            and s.body is not s.garment
        )

    # ------------------------------------------------------------- estado

    def radius_px(self, context, center):
        """Raio do pincel em pixels, medido no ponto onde ele está."""
        region = context.region
        rv3d = context.region_data
        if center is None:
            # Sem ponto de apoio, mede no que estiver sob o cursor, na
            # profundidade do pivô da vista.
            center = view3d_utils.region_2d_to_location_3d(
                region, rv3d, self.mouse, rv3d.view_location
            )
        center = Vector(center)
        right = rv3d.view_matrix.inverted().to_3x3() @ Vector((1.0, 0.0, 0.0))
        a = view3d_utils.location_3d_to_region_2d(region, rv3d, center)
        b = view3d_utils.location_3d_to_region_2d(
            region, rv3d, center + right * self.settings.radius
        )
        if a is None or b is None:
            return None
        return (b - a).length

    def ray(self, context):
        """Origem e direção do raio do cursor, em espaço de mundo."""
        region = context.region
        rv3d = context.region_data
        origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, self.mouse)
        direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, self.mouse)
        return origin, direction

    def pick(self, context):
        """Ponto da roupa sob o cursor, ou `None` se o cursor está no vazio."""
        origin, direction = self.ray(context)
        hit = self.garment_bvh.ray_cast(origin, direction)
        return None if hit[0] is None else np.array(hit[0], dtype=np.float64)

    def plane_point(self, context):
        """Onde o cursor está, na profundidade do ponto que ele agarrou.

        O arrasto acontece no plano da câmera que passa pelo ponto agarrado.
        É o que o usuário espera de um arrasto 2D e é o que evita que a peça
        salte para longe quando o cursor sai de cima da malha.
        """
        return np.array(
            view3d_utils.region_2d_to_location_3d(
                context.region, context.region_data, self.mouse,
                Vector(self.pivot),
            ),
            dtype=np.float64,
        )

    # -------------------------------------------------------------- malha

    def read_garment(self, context):
        g = context.scene.drapy.garment
        self.gmesh = g.data
        self.matrix = meshdata.matrix_to_np(g.matrix_world)
        self.inv_matrix = np.linalg.inv(self.matrix)
        local = meshdata.read_vertices(self.gmesh)
        self.pos = meshdata.transform_points(local, self.matrix)
        self.original = self.pos.copy()
        self.rest = self.pos.copy()
        self.tris = meshdata.read_triangles(self.gmesh)
        self.edges = meshdata.read_edges(self.gmesh)
        self.topo = meshdata.Topology(len(self.pos), self.edges)
        self.garment_bvh = meshdata.build_bvh(self.pos, self.tris)

    def write_garment(self):
        local = meshdata.transform_points(self.pos, self.inv_matrix)
        self.gmesh.vertices.foreach_set("co", local.astype(np.float32).ravel())
        self.gmesh.update()

    # ------------------------------------------------------------ eventos

    def invoke(self, context, event):
        s = context.scene.drapy
        problem = _validate(s)
        if problem:
            self.report({"ERROR"}, problem)
            return {"CANCELLED"}

        self.settings = _brush_settings(s)
        self.area = context.area
        self.mouse = (event.mouse_region_x, event.mouse_region_y)
        self.pivot = None
        self.dragging = False
        self.strokes = 0

        self.bvh, _, _, _, _, self.owner = _body_bvh(context, s)
        self.read_garment(context)

        self.handler = bpy.types.SpaceView3D.draw_handler_add(
            _draw_brush_cursor, (self,), "WINDOW", "POST_PIXEL"
        )
        context.window_manager.modal_handler_add(self)
        context.workspace.status_text_set(
            "Arraste para puxar o pano · roda do mouse: raio · "
            "Esc: sair · Ctrl+Z depois de sair: desfazer"
        )
        context.area.tag_redraw()
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        if event.type in {"MOUSEMOVE", "INBETWEEN_MOUSEMOVE"}:
            self.mouse = (event.mouse_region_x, event.mouse_region_y)
            if self.dragging:
                self.pull(context)
            context.area.tag_redraw()
            return {"RUNNING_MODAL"}

        if event.type == "LEFTMOUSE" and event.value == "PRESS":
            self.mouse = (event.mouse_region_x, event.mouse_region_y)
            grabbed = self.pick(context)
            if grabbed is None:
                # Clicar no vazio não é um erro: é como se gira a vista.
                return {"PASS_THROUGH"}
            self.pivot = grabbed
            self.dragging = True
            context.area.tag_redraw()
            return {"RUNNING_MODAL"}

        if event.type == "LEFTMOUSE" and event.value == "RELEASE":
            if self.dragging:
                self.release(context)
            return {"RUNNING_MODAL"}

        if event.type in {"WHEELUPMOUSE", "WHEELDOWNMOUSE"} and not self.dragging:
            factor = 1.1 if event.type == "WHEELUPMOUSE" else 1.0 / 1.1
            s = context.scene.drapy
            s.brush_radius = max(0.002, min(0.5, s.brush_radius * factor))
            self.settings.radius = s.brush_radius
            context.area.tag_redraw()
            return {"RUNNING_MODAL"}

        if event.type in {"RIGHTMOUSE", "ESC"} and event.value == "PRESS":
            return self.finish(context)

        # Girar e dar zoom continuam valendo: ajustar de um ângulo só não
        # serve para nada numa peça fechada.
        if event.type in {"MIDDLEMOUSE", "TRACKPADPAN", "TRACKPADZOOM"}:
            return {"PASS_THROUGH"}
        if event.type in {"WHEELUPMOUSE", "WHEELDOWNMOUSE"}:
            return {"PASS_THROUGH"}

        return {"RUNNING_MODAL"}

    # ------------------------------------------------------------ trabalho

    def pull(self, context):
        """Uma pincelada: o que o mouse andou desde o último evento."""
        target = self.plane_point(context)
        delta = target - self.pivot
        if float(np.linalg.norm(delta)) < 1e-6:
            return

        self.pos, _, moved = brush.stroke(
            self.pos, self.rest, self.tris, self.edges, self.topo, self.bvh,
            self.pivot, delta, self.settings,
        )
        # O pivô segue o mouse, não o pano: o pano fica para trás do cursor
        # por causa do solver, e seguir o pano faria o arrasto arrastar-se.
        self.pivot = target
        self.strokes += 1
        if moved:
            self.write_garment()

    def release(self, context):
        """Solta o botão: deixa o pedaço assentar antes de parar."""
        self.dragging = False
        self.pos, _ = brush.settle(
            self.pos, self.rest, self.tris, self.edges, self.topo, self.bvh,
            *brush.patch(self.pos, self.topo, self.pivot,
                         self.settings.radius, self.settings.rings),
            self.settings,
            iterations=context.scene.drapy.brush_settle,
        )
        self.write_garment()
        # A malha mudou de forma: o BVH da roupa que escolhe o ponto agarrado
        # tem de acompanhar, senão a próxima pincelada mira onde o pano
        # estava.
        self.garment_bvh = meshdata.build_bvh(self.pos, self.tris)
        context.area.tag_redraw()

    def finish(self, context):
        self.cleanup(context)
        if self.strokes:
            moved = int(
                (np.linalg.norm(self.pos - self.original, axis=1) > 1e-9).sum()
            )
            self.report({"INFO"}, f"Pincel: {moved} vértice(s) movido(s)")
        return {"FINISHED"}

    def cleanup(self, context):
        if getattr(self, "handler", None) is not None:
            bpy.types.SpaceView3D.draw_handler_remove(self.handler, "WINDOW")
            self.handler = None
        _release(getattr(self, "owner", None))
        self.owner = None
        context.workspace.status_text_set(None)
        if context.area is not None:
            context.area.tag_redraw()

    def cancel(self, context):
        self.cleanup(context)


CLASSES = (
    DR_OT_fit,
    DR_OT_transfer_weights,
    DR_OT_pose_arms,
    DR_OT_clear_temp_pose,
    DR_OT_bake_rest_shape,
    DR_OT_dress,
    DR_OT_make_group,
    DR_OT_set_mode,
    DR_OT_assign_selection,
    DR_OT_clear_rigidity,
    DR_OT_bust_report,
    DR_OT_brush,
)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
