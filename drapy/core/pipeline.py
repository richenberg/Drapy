"""Orquestração das etapas de ajuste.

As etapas são alternadas em vez de executadas uma só vez em sequência: a
projeção puxa a roupa para o corpo, a relaxação redistribui a malha, e a
despenetração corrige o que entrou. Repetir o ciclo em passos curtos converge
bem melhor do que saltar direto para o alvo — exatamente por isso o solver
original também é iterativo.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from . import depen, probes, project, relax, rigidity
from .meshdata import Topology, normalize, vertex_normals


@dataclass
class FitSettings:
    """Parâmetros do ajuste, espelhando os controles do METATAILOR."""

    # Projeção (shrinkwrap)
    offset: float = 0.004           # ShrinkwrapHeight: folga mínima
    region_offset: float = 0.006    # folga extra na região pareada (o busto)
    preserve_looseness: bool = True  # mantém a folga original de cada vértice
    tighten: float = 0.0            # 0 = mantém a folga, 1 = aperta tudo
    max_distance: float = 0.25      # acima disso o acerto é descartado
    normal_tolerance: float = 0.0   # cosseno mínimo entre normais
    step: float = 0.6               # fração do caminho por iteração
    guided_rays: bool = True        # casa pela normal da roupa, não pelo vizinho
    require_face: bool = True       # exige face real na direção da correção

    # Iterações externas
    iterations: int = 6

    # Rigidez
    rigidity_threshold: float = 0.05
    rigidity_spread: int = 0

    # Relaxação
    relax_iterations: int = 4
    stretch_stiffness: float = 0.5
    bend_stiffness: float = 0.15
    # Banda admissível do comprimento das arestas, em múltiplos do repouso.
    # Dentro dela o comprimento é livre a menos da mola fraca `stretch_inner`;
    # fora dela a correção volta com força total. Veja `relax.relax`.
    #
    # A banda é ASSIMÉTRICA, e isso é medido, não estético:
    #
    # - O TETO é 1,6 e não o 1,35 da referência. No fixture do busto 1,35 não
    #   cobre mama nenhuma a mais que a mola dura de ontem (836 contra 835
    #   descobertos); 1,6 leva a 702 — quase todo o ganho de soltar a mola de
    #   vez (678), com o 99º percentil do estiramento em 1,74x contra 2,60x.
    #   Acima de 1,6 a cobertura não melhorou mais e a distorção cresce.
    # - O PISO é 0,95, quase fechado. Soltar o piso não compra cobertura
    #   (0,65 dá 694 contra 702) e deixa triângulo colapsar: no fixture do
    #   `test_fit.py` uma aresta encolheu a 0,10 do original com piso 0,65,
    #   contra 0,34 com 0,95 e 0,32 no addon de ontem. Quem esticar
    #   precisa de liberdade; quem encolher, não.
    #
    # Veja o `test_band.py`.
    stretch_min: float = 0.95
    stretch_max: float = 1.6
    stretch_inner: float = 0.08
    # Impede que um passo de relaxação vire triângulo do avesso. Veja
    # `relax._unflip` e o `test_dobra.py`.
    limit_fold: bool = True

    # Despenetração
    depenetrate: bool = True
    depen_margin: float = 0.002
    depen_strength: float = 1.0
    depen_lower_fade: float = 0.0
    depen_upper_fade: float = 0.0
    # Sondas dentro das faces. Fecham o ponto cego do teste por vértice: um
    # osso mais fino que a face passa entre dois vértices sem que nenhum dos
    # dois acuse nada. Veja `probes.py`.
    probe_faces: bool = True
    probe_levels: int = 3


@dataclass
class FitReport:
    """Resumo do que aconteceu, para mostrar ao usuário."""

    iterations: int = 0
    projected: int = 0
    unmatched: int = 0
    rigid_groups: int = 0
    rigid_verts: int = 0
    depenetrated: int = 0
    probed_faces: int = 0
    probes_spent: int = 0
    region_verts: int = 0
    max_move: float = 0.0
    mean_standoff: float = 0.0
    notes: list[str] = field(default_factory=list)


def fit(
    garment_pos: np.ndarray,
    garment_tris: np.ndarray,
    garment_edges: np.ndarray,
    bvh,
    settings: FitSettings,
    rigidity_weights: np.ndarray | None = None,
    shrink_weights: np.ndarray | None = None,
    region_mask: np.ndarray | None = None,
    region_bvh=None,
    progress=None,
) -> tuple[np.ndarray, FitReport]:
    """Executa o pipeline completo e devolve as novas posições em mundo.

    `region_mask` + `region_bvh` pareiam uma parte da roupa com a parte
    correspondente do corpo. Serve ao busto, que é onde a correspondência por
    ponto mais próximo erra feio: o vizinho mais perto de um vértice sobre o
    seio é a costela logo abaixo, e o vértice assenta ali, deixando a mama do
    lado de fora. Com o par explícito, o alvo é o próprio seio.
    """
    report = FitReport()
    n = len(garment_pos)
    if n == 0:
        report.notes.append("The garment has no vertices.")
        return garment_pos.copy(), report

    rest = garment_pos.copy()
    pos = garment_pos.copy()

    topo = Topology(n, garment_edges)

    # --- pesos de controle ---
    if rigidity_weights is None:
        rigid = np.zeros(n)
    else:
        rigid = np.clip(rigidity_weights, 0.0, 1.0)

    if settings.rigidity_spread > 0:
        rigid = topo.dilate(rigid, settings.rigidity_spread)

    if shrink_weights is None:
        shrink = np.ones(n)
    else:
        shrink = np.clip(shrink_weights, 0.0, 1.0)

    # --- região pareada: folga por vértice ---
    if region_mask is None:
        region = None
        min_offset = settings.offset
        margins = settings.depen_margin
    else:
        region = np.clip(region_mask, 0.0, 1.0)
        extra = settings.region_offset * region
        min_offset = settings.offset + extra
        margins = settings.depen_margin + extra
        report.region_verts = int((region > 0.5).sum())

    # --- folga original, só para relatório ---
    standoff = project.measure_standoff(rest, bvh, settings.max_distance)
    report.mean_standoff = float(np.nanmean(standoff)) if np.any(~np.isnan(standoff)) else 0.0

    # --- conglomerados rígidos (calculados uma vez; a topologia não muda) ---
    groups = rigidity.find_groups(rigid, topo, settings.rigidity_threshold)
    report.rigid_groups = len(groups)
    report.rigid_verts = int(sum(len(g) for g in groups))

    attenuation = depen.height_attenuation(
        rest, axis=2,
        lower_fade=settings.depen_lower_fade,
        upper_fade=settings.depen_upper_fade,
    )

    for it in range(settings.iterations):
        if progress is not None:
            progress(it / max(settings.iterations, 1))

        # 1 — projeção
        if settings.preserve_looseness:
            # Conservador: mexe só em quem viola a folga mínima.
            # As normais são recalculadas a cada iteração: a peça se move, e
            # com ela a direção em que o corpo que ela veste está.
            guides = (
                vertex_normals(pos, garment_tris) if settings.guided_rays else None
            )
            targets, valid = project.project_preserve(
                pos, bvh,
                min_offset=min_offset,
                max_distance=settings.max_distance,
                tighten=settings.tighten,
                region_bvh=region_bvh,
                region_mask=region,
                normals=guides,
                require_face=settings.require_face,
            )
        else:
            # Colado à pele: traz todo mundo para a mesma folga.
            normals = vertex_normals(pos, garment_tris)
            targets, valid = project.project_conform(
                pos, normals, bvh,
                offset=min_offset,
                max_distance=settings.max_distance,
                normal_tolerance=settings.normal_tolerance,
                region_bvh=region_bvh,
                region_mask=region,
            )
        report.projected = int(valid.sum())
        # No modo conservador quase todo vértice fica parado de propósito:
        # contá-los como "sem par" encheria a tela de avisos falsos.
        report.unmatched = 0 if settings.preserve_looseness else n - report.projected

        proposed = project.blend_towards(pos, targets, valid, shrink, settings.step)

        # 2 — rigidez: conglomerados se movem como corpo rígido
        if groups:
            proposed = rigidity.apply_rigidity(rest, proposed, groups, rigid)

        # 3 — relaxação, com os vértices rígidos ancorados
        proposed = relax.relax(
            proposed, rest, garment_edges, topo,
            iterations=settings.relax_iterations,
            stretch_stiffness=settings.stretch_stiffness,
            bend_stiffness=settings.bend_stiffness,
            pinned=rigid,
            stretch_min=settings.stretch_min,
            stretch_max=settings.stretch_max,
            stretch_inner=settings.stretch_inner,
            tris=garment_tris,
            limit_fold=settings.limit_fold,
        )

        # 4 — despenetração
        if settings.depenetrate:
            proposed, fixed = depen.depenetrate(
                proposed, bvh,
                margin=margins,
                search_distance=settings.max_distance,
                strength=settings.depen_strength,
                require_face=settings.require_face,
            )
            report.depenetrated = fixed

            # 5 — sondas dentro das faces, para o que passou entre vértices
            if settings.probe_faces:
                proposed, faces, spent = probes.probe_faces(
                    proposed, garment_tris, bvh,
                    margin=margins,
                    search_distance=settings.max_distance,
                    strength=settings.depen_strength,
                    levels=settings.probe_levels,
                    require_face=settings.require_face,
                )
                report.probed_faces = faces
                report.probes_spent = spent

            if settings.depen_lower_fade > 0.0 or settings.depen_upper_fade > 0.0:
                # Mistura de volta onde a atenuação pede menos correção.
                a = attenuation[:, None]
                proposed = proposed * a + pos * (1.0 - a)

        pos = proposed
        report.iterations = it + 1

    report.max_move = float(np.linalg.norm(pos - rest, axis=1).max()) if n else 0.0

    if report.unmatched > 0:
        report.notes.append(
            f"{report.unmatched} vertices found no body nearby "
            f"(> {settings.max_distance:.3f} m) and were not moved."
        )

    return pos, report
