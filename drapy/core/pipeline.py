"""Orchestration of the fit stages.

The stages alternate instead of running once in sequence: the projection
pulls the garment onto the body, the relaxation redistributes the mesh, and
the depenetration corrects what got inside. Repeating the cycle in short
steps converges much better than jumping straight to the target, which is
exactly why the original solver is iterative too.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from . import (arap, depen, probes, project, relax, rigidity, selfcol,
               shapematch)
from .meshdata import Topology, TreeCache, normalize, vertex_normals


@dataclass
class FitSettings:
    """Fit parameters, mirroring the METATAILOR controls."""

    # Projection (shrinkwrap)
    offset: float = 0.004           # ShrinkwrapHeight: minimum clearance
    region_offset: float = 0.006    # extra clearance in the paired bust region
    preserve_looseness: bool = True  # keeps each vertex's original clearance
    tighten: float = 0.0            # 0 = keeps the clearance, 1 = tightens all
    max_distance: float = 0.25      # above this the hit is discarded
    normal_tolerance: float = 0.0   # minimum cosine between normals
    step: float = 0.6               # fraction of the way per iteration
    guided_rays: bool = True        # match along the normal, not the neighbour
    require_face: bool = True       # requires a real face along the correction

    # Outer iterations
    iterations: int = 6

    # Rigidity
    rigidity_threshold: float = 0.05
    rigidity_spread: int = 0

    # Overlapping shape matching. The rigidity stage above preserves the shape
    # of what was painted; this preserves the local shape of everything, and is
    # the only stage that objects to SHEAR. See `shapematch.py`.
    shape_match: bool = False
    shape_strength: float = 0.5
    shape_rings: int = 1
    shape_iterations: int = 1

    # Relaxation
    # Which relaxation runs: "springs", the PBD edge length band plus
    # curvature, or "arap", as rigid as possible. See `arap.py` for what
    # each one holds and what it gives up.
    relax_method: str = "springs"
    arap_strength: float = 1.0
    relax_iterations: int = 4
    stretch_stiffness: float = 0.5
    bend_stiffness: float = 0.15
    # Admissible band for edge length, in multiples of rest. Inside it the
    # length is free apart from the weak spring `stretch_inner`; outside it
    # the correction comes back at full strength. See `relax.relax`.
    #
    # The band is ASYMMETRIC, and that is measured, not aesthetic:
    #
    # - The CEILING is 1.6 and not the reference's 1.35. In the bust fixture
    #   1.35 covers no more breast than yesterday's stiff spring (836
    #   against 835 uncovered); 1.6 gets to 702, nearly all the gain of
    #   loosening the spring outright (678), with the 99th percentile of
    #   stretch at 1.74x against 2.60x. Above 1.6 coverage stopped improving
    #   and distortion grows.
    # - The FLOOR is 0.95, nearly shut. Loosening the floor buys no coverage
    #   (0.65 gives 694 against 702) and lets a triangle collapse: in the
    #   `test_fit.py` fixture an edge shrank to 0.10 of the original with the
    #   floor at 0.65, against 0.34 with 0.95 and 0.32 in yesterday's addon.
    #   What stretches needs freedom; what shrinks does not.
    #
    # See `test_band.py`.
    stretch_min: float = 0.95
    stretch_max: float = 1.6
    stretch_inner: float = 0.08
    # Keeps a relaxation step from turning a triangle inside out. See
    # `relax.unflip` and `test_fold.py`.
    limit_fold: bool = True
    # Divides the bend correction by valence, as the stretch correction
    # already is. Off by default. It is the middle answer to the area the
    # relaxation loses: see `relax.relax` for the measurement and
    # `tests/test_area.py` for the fixture.
    bend_by_valence: bool = False
    # Scatters the equal and opposite reaction of the bend correction over the
    # neighbours it read, so the constraint cannot shrink a patch for free. Off
    # by default. It is a different axis from `bend_by_valence` above: the
    # strength of the bend is untouched. See `relax.relax`.
    bend_mean_free: bool = False
    # How many times the stretch constraint runs per relaxation iteration, with
    # the bend applied once after them. 1 is the current behaviour. It is the
    # authority the band's floor gets against the bend, and the only remedy to
    # the area loss that does not weaken the bend where the cloth is not
    # compressed. See `relax.relax`.
    stretch_passes: int = 1

    # Self collision
    self_collide: bool = False
    self_thickness: float = 0.002
    self_strength: float = 1.0
    self_iterations: int = 1
    self_edges: bool = True

    # Depenetration
    depenetrate: bool = True
    depen_margin: float = 0.002
    depen_strength: float = 1.0
    depen_lower_fade: float = 0.0
    depen_upper_fade: float = 0.0
    # Probes inside the faces. They close the blind spot of the per vertex
    # test: a bone thinner than the face passes between two vertices with
    # neither of them reporting a thing. See `probes.py`.
    probe_faces: bool = True
    probe_levels: int = 3


@dataclass
class FitReport:
    """Summary of what happened, to show the user."""

    iterations: int = 0
    projected: int = 0
    unmatched: int = 0
    rigid_groups: int = 0
    rigid_verts: int = 0
    shape_regions: int = 0
    shape_fallbacks: int = 0
    arap_fallbacks: int = 0
    self_pairs: int = 0
    self_corrected: int = 0
    shape_move: float = 0.0
    depenetrated: int = 0
    probed_faces: int = 0
    probes_spent: int = 0
    region_verts: int = 0
    tree_builds: int = 0
    tree_reused: int = 0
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
    """Runs the full pipeline and returns the new world positions.

    `region_mask` + `region_bvh` pair a part of the garment with the
    matching part of the body. It serves the bust, which is where nearest
    point correspondence goes badly wrong: the nearest neighbour of a vertex
    on the breast is the rib just below it, and the vertex settles there,
    leaving the breast outside the fabric. With the pair made explicit, the
    target is the breast itself.
    """
    report = FitReport()
    n = len(garment_pos)
    if n == 0:
        report.notes.append("The garment has no vertices.")
        return garment_pos.copy(), report

    rest = garment_pos.copy()
    pos = garment_pos.copy()

    topo = Topology(n, garment_edges)

    # --- control weights ---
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

    # --- paired region: clearance per vertex ---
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

    # --- original clearance, for the report only ---
    standoff = project.measure_standoff(rest, bvh, settings.max_distance)
    report.mean_standoff = float(np.nanmean(standoff)) if np.any(~np.isnan(standoff)) else 0.0

    # --- rigid clusters (computed once; the topology does not change) ---
    groups = rigidity.find_groups(rigid, topo, settings.rigidity_threshold)
    report.rigid_groups = len(groups)
    report.rigid_verts = int(sum(len(g) for g in groups))

    # --- shape matching regions (built once, like the clusters above) ---
    regions = None
    if settings.shape_match and settings.shape_strength > 0.0:
        regions = shapematch.prepare(rest, topo, garment_tris,
                                     settings.shape_rings)
        report.shape_regions = int(len(regions.region))
        # Where rigidity was painted this stage stands down, so that a cluster
        # keeps whatever `apply_rigidity` decided for it.
        shape_weights = 1.0 - np.clip(rigid, 0.0, 1.0)
    shape_warm = None

    # --- ARAP, when it is the chosen relaxation (weights from rest, once) ---
    cotangents = None
    if settings.relax_method == "arap" and len(garment_tris):
        cotangents = arap.cotangent_weights(rest, garment_tris, garment_edges, n)
    arap_warm = None

    # One tree over the garment's own triangles, asked for by self collision
    # and then by the probes. It is rebuilt whenever the positions moved in
    # between, which depenetration usually makes them do, and handed over
    # when they did not.
    garment_tree = TreeCache()

    attenuation = depen.height_attenuation(
        rest, axis=2,
        lower_fade=settings.depen_lower_fade,
        upper_fade=settings.depen_upper_fade,
    )

    for it in range(settings.iterations):
        if progress is not None:
            progress(it / max(settings.iterations, 1))

        # 1. projection
        if settings.preserve_looseness:
            # Conservative: touches only what violates the minimum
            # clearance. The normals are recomputed every iteration: the
            # piece moves, and with it the direction the body it dresses
            # lies in.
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
            # Skin tight: brings everyone to the same clearance.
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
        # In conservative mode nearly every vertex stays put on purpose:
        # counting them as "unmatched" would fill the screen with false
        # warnings.
        report.unmatched = 0 if settings.preserve_looseness else n - report.projected

        proposed = project.blend_towards(pos, targets, valid, shrink, settings.step)

        # 2. rigidity: clusters move as a rigid body
        if groups:
            proposed = rigidity.apply_rigidity(rest, proposed, groups, rigid)

        # 2b. overlapping shape matching, before the relaxation so that the
        # springs get the last word on edge length. This stage answers for
        # shape and nothing else, and it has no opinion about clearance.
        if regions is not None:
            proposed, shape_warm, fell_back, moved = shapematch.match(
                regions, proposed, garment_tris,
                strength=settings.shape_strength,
                iterations=settings.shape_iterations,
                weights=shape_weights,
                warm=shape_warm,
            )
            report.shape_fallbacks += fell_back
            report.shape_move = max(report.shape_move, moved)

        # 3. relaxation, with the rigid vertices anchored
        if cotangents is not None:
            proposed, arap_warm, fell_back = arap.relax_arap(
                proposed, rest, garment_edges, topo, garment_tris,
                iterations=settings.relax_iterations,
                strength=settings.arap_strength,
                pinned=rigid,
                weights=cotangents,
                limit_fold=settings.limit_fold,
                warm=arap_warm,
            )
            report.arap_fallbacks += fell_back
        else:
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
                bend_by_valence=settings.bend_by_valence,
                bend_mean_free=settings.bend_mean_free,
                stretch_passes=settings.stretch_passes,
            )

        # 3b. self collision, before the body stages so the body wins
        if settings.self_collide:
            proposed, pairs, fixed = selfcol.resolve(
                proposed, rest, garment_tris,
                thickness=settings.self_thickness,
                strength=settings.self_strength,
                pinned=rigid,
                iterations=settings.self_iterations,
                edges=settings.self_edges,
                cache=garment_tree,
            )
            report.self_pairs = max(report.self_pairs, pairs)
            report.self_corrected += fixed

        # 4. depenetration
        if settings.depenetrate:
            proposed, fixed = depen.depenetrate(
                proposed, bvh,
                margin=margins,
                search_distance=settings.max_distance,
                strength=settings.depen_strength,
                require_face=settings.require_face,
            )
            report.depenetrated = fixed

            # 5. probes inside the faces, for what went between vertices
            if settings.probe_faces:
                proposed, faces, spent = probes.probe_faces(
                    proposed, garment_tris, bvh,
                    margin=margins,
                    search_distance=settings.max_distance,
                    strength=settings.depen_strength,
                    levels=settings.probe_levels,
                    require_face=settings.require_face,
                    cache=garment_tree,
                )
                report.probed_faces = faces
                report.probes_spent = spent

            if settings.depen_lower_fade > 0.0 or settings.depen_upper_fade > 0.0:
                # Blends back where the attenuation asks for less correction.
                a = attenuation[:, None]
                proposed = proposed * a + pos * (1.0 - a)

        pos = proposed
        report.iterations = it + 1

    report.tree_builds = garment_tree.builds
    report.tree_reused = garment_tree.hits

    report.max_move = float(np.linalg.norm(pos - rest, axis=1).max()) if n else 0.0

    if report.unmatched > 0:
        report.notes.append(
            f"{report.unmatched} vertices found no body nearby "
            f"(> {settings.max_distance:.3f} m) and were not moved."
        )

    return pos, report
