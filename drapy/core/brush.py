"""The pull brush: drag part of a garment by hand, solved locally.

The gesture is simple. Grab a patch of cloth, drag it, and let the solver
settle only that patch so the rest of the garment stays exactly where it is.
Running the whole pipeline on every mouse move is not an option: the relaxation
alone is numpy over every edge in the mesh, around 30 ms per iteration on 24
thousand vertices, which eats the frame budget before the projection has even
started.

So everything here works on a **sub mesh**, and the sub mesh is built in two
layers:

- the **core**, which is what the brush radius catches plus a few topological
  rings, and which is what the solver is allowed to move;
- the **halo**, one more ring around the core, which is included in the sub
  mesh but pinned.

The halo is not decoration. Without it the patch boundary has an incomplete
triangle fan, so its vertex normals point the wrong way, and with guided rays on
that is exactly the input that decides which body surface a vertex belongs to.
Pinning the halo also keeps the patch edge from sliding away from the untouched
mesh and leaving a seam.

Everything in this module is pure numpy plus a BVH query, so it is testable with
no modal operator and no interface. A modal operator cannot run under
`--background`; this can.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from . import depen, project, relax
from .markers import smooth_falloff
from .meshdata import Topology, vertex_normals


@dataclass
class BrushSettings:
    """Solver parameters for one brush stroke.

    The defaults mirror `pipeline.FitSettings` so a stroke lands the cloth in
    the same place the full fit would, with two deliberate differences:
    `relax_iterations` is 1, because a stroke runs once per frame and settles
    over several frames rather than converging in one, and `rings` exists at
    all, which the full fit has no use for.
    """

    radius: float = 0.06        # metres, the brush itself
    rings: int = 2              # topological rings added to the core
    # Projection
    offset: float = 0.004
    max_distance: float = 0.25
    step: float = 0.6
    guided_rays: bool = True
    require_face: bool = True
    # Relaxation
    relax_iterations: int = 1
    stretch_stiffness: float = 0.5
    bend_stiffness: float = 0.15
    stretch_min: float = 0.95
    stretch_max: float = 1.6
    stretch_inner: float = 0.08
    limit_fold: bool = True
    # Depenetration
    depenetrate: bool = True
    depen_margin: float = 0.002
    depen_strength: float = 1.0


def brush_weights(positions: np.ndarray, center, radius: float) -> np.ndarray:
    """Per vertex influence of a brush centred at `center`.

    Same smoothstep falloff as the bust marker, for the same reason: a linear
    falloff leaves a visible crease at the edge of the radius.
    """
    if len(positions) == 0:
        return np.zeros(0, dtype=np.float64)
    c = np.asarray(center, dtype=np.float64).reshape(3)
    d = np.linalg.norm(positions - c, axis=1)
    return smooth_falloff(d, radius)


def drag(positions: np.ndarray, center, radius: float, delta) -> np.ndarray:
    """Move the brushed area by `delta`, with falloff. No solving.

    This is the part the user feels. It is one distance computation and one
    add, so it is instant at any mesh size, and it is what should happen on
    every single mouse move even if the solver has to skip frames.
    """
    w = brush_weights(positions, center, radius)
    d = np.asarray(delta, dtype=np.float64).reshape(3)
    return positions + w[:, None] * d


def grow(mask: np.ndarray, topo: Topology, steps: int) -> np.ndarray:
    """Expand a boolean vertex mask by `steps` edge rings.

    `Topology.dilate` is not what this wants. That one carries a weight and
    fades it as it travels, which is right for rigidity painting and wrong
    here: past two steps the weight has faded to zero and the region stops
    growing, so asking for four rings would quietly give three. A ring count
    is a count, so this counts.
    """
    out = mask.copy()
    if steps <= 0 or len(topo.neighbors) == 0:
        return out

    src = np.repeat(np.arange(topo.n_verts), np.diff(topo.offsets))
    for _ in range(steps):
        # A vertex joins the ring when any neighbour is already in the mask.
        reached = np.zeros(topo.n_verts, dtype=bool)
        np.logical_or.at(reached, src, out[topo.neighbors])
        out = out | reached
    return out


def patch(
    positions: np.ndarray,
    topo: Topology,
    center,
    radius: float,
    rings: int = 2,
) -> tuple[np.ndarray, np.ndarray]:
    """Pick the sub mesh for one stroke.

    Returns `(core, halo)`, both boolean masks over the full vertex array.
    `core` is what the solver may move, `halo` is the pinned ring around it.
    The two never overlap.

    `rings` is counted outward from whatever the radius caught, so a dense mesh
    gets a thin ring in metres and a coarse one gets a wide one. That is the
    right behaviour here: what matters is having enough edges between the moved
    cloth and the pinned boundary for the relaxation to distribute the stretch,
    and that is a count of edges, not a distance.
    """
    n = len(positions)
    if n == 0:
        empty = np.zeros(0, dtype=bool)
        return empty, empty

    seed = brush_weights(positions, center, radius) > 0.0
    if not seed.any():
        empty = np.zeros(n, dtype=bool)
        return empty, empty

    core = grow(seed, topo, rings)
    halo = grow(core, topo, 1) & ~core
    return core, halo


def settle(
    positions: np.ndarray,
    rest: np.ndarray,
    tris: np.ndarray,
    edges: np.ndarray,
    topo: Topology,
    bvh,
    core: np.ndarray,
    halo: np.ndarray,
    settings: BrushSettings,
    iterations: int = 1,
) -> tuple[np.ndarray, int]:
    """Run projection, relaxation and depenetration over the patch only.

    Returns `(positions, moved)`, where `moved` counts core vertices the solver
    actually displaced. Vertices outside `core` are guaranteed untouched, which
    is what the test checks, and what makes the stroke safe to run on a garment
    the user has already fitted everywhere else.
    """
    out = positions.copy()
    if len(out) == 0 or not core.any():
        return out, 0

    keep = core | halo
    idx = np.flatnonzero(keep)
    remap = np.full(len(out), -1, dtype=np.int64)
    remap[idx] = np.arange(len(idx))

    sub_pos = out[idx]
    sub_rest = rest[idx]

    # A face or an edge only joins the sub mesh if all of its vertices are in
    # it. A triangle with one vertex outside would need that vertex's position
    # to be meaningful, and it is not in this array.
    if len(tris):
        tri_keep = keep[tris].all(axis=1)
        sub_tris = remap[tris[tri_keep]]
    else:
        sub_tris = np.zeros((0, 3), dtype=np.int64)

    if len(edges):
        edge_keep = keep[edges].all(axis=1)
        sub_edges = remap[edges[edge_keep]]
    else:
        sub_edges = np.zeros((0, 2), dtype=np.int64)

    sub_topo = Topology(len(idx), sub_edges)
    pinned = halo[idx].astype(np.float64)
    free = pinned < 0.5
    free_f = free.astype(np.float64)

    for _ in range(max(iterations, 1)):
        guides = (
            vertex_normals(sub_pos, sub_tris)
            if settings.guided_rays and len(sub_tris)
            else None
        )
        targets, valid = project.project_preserve(
            sub_pos, bvh,
            min_offset=settings.offset,
            max_distance=settings.max_distance,
            tighten=0.0,
            normals=guides,
            require_face=settings.require_face,
        )
        # Pinned vertices do not take the projection either. Letting them move
        # here and then snapping them back would feed the relaxation a step it
        # has to undo, which shows up as the patch edge buzzing.
        valid = valid * free_f
        shrink = free_f
        proposed = project.blend_towards(
            sub_pos, targets, valid, shrink, settings.step
        )

        proposed = relax.relax(
            proposed, sub_rest, sub_edges, sub_topo,
            iterations=settings.relax_iterations,
            stretch_stiffness=settings.stretch_stiffness,
            bend_stiffness=settings.bend_stiffness,
            pinned=pinned,
            stretch_min=settings.stretch_min,
            stretch_max=settings.stretch_max,
            stretch_inner=settings.stretch_inner,
            tris=sub_tris if len(sub_tris) else None,
            limit_fold=settings.limit_fold,
        )

        if settings.depenetrate:
            pushed, _ = depen.depenetrate(
                proposed, bvh,
                margin=settings.depen_margin,
                search_distance=settings.max_distance,
                strength=settings.depen_strength,
                require_face=settings.require_face,
            )
            # Same reason as above: the halo is pinned through every stage, not
            # just the relaxation.
            proposed = np.where(free[:, None], pushed, proposed)

        sub_pos = proposed

    before = out[idx]
    moved = int((np.linalg.norm(sub_pos - before, axis=1) > 1e-9).sum())
    out[idx] = sub_pos
    # Belt and braces: the halo is pinned stage by stage above, so this should
    # be a no-op. It is here because a single stage forgetting the mask would
    # otherwise show up as a garment quietly drifting outside the brush.
    out[halo] = positions[halo]
    return out, moved


def stroke(
    positions: np.ndarray,
    rest: np.ndarray,
    tris: np.ndarray,
    edges: np.ndarray,
    topo: Topology,
    bvh,
    center,
    delta,
    settings: BrushSettings,
    iterations: int = 1,
) -> tuple[np.ndarray, np.ndarray, int]:
    """One brush event: drag the patch, then settle it.

    Returns `(positions, core_mask, moved)`. A modal operator calls this once
    per mouse move with the drag delta, and once more on mouse release with a
    larger `iterations` so the cloth has a chance to come to rest.

    The BVH, the topology and the rest positions are all built once in `invoke`
    and passed in. Rebuilding the body BVH per event is the expensive mistake
    available here.
    """
    core, halo = patch(positions, topo, center, settings.radius, settings.rings)
    if not core.any():
        return positions.copy(), core, 0

    pulled = drag(positions, center, settings.radius, delta)
    # Only the core takes the drag. The halo is the pinned boundary, and the
    # smoothstep already goes to zero before the radius ends, so in practice
    # this clips nothing; it matters when rings is 0 and the radius reaches
    # straight into the halo.
    pulled = np.where(core[:, None], pulled, positions)

    settled, moved = settle(
        pulled, rest, tris, edges, topo, bvh, core, halo, settings,
        iterations=iterations,
    )
    return settled, core, moved
