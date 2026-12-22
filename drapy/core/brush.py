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

from . import arap, depen, project, relax
from .markers import smooth_falloff
from .meshdata import Topology, vertex_normals


@dataclass
class BrushSettings:
    """Solver parameters for one brush stroke.

    The defaults mirror `pipeline.FitSettings` so a stroke lands the cloth in
    the same place the full fit would, with two deliberate differences:
    `rings` exists at all, which the full fit has no use for, and
    `relax_iterations` is 3 rather than the full fit's count, because a
    stroke settles over several frames instead of converging in one.

    It was 1, and 1 was too few. A stroke sliding over a curved body builds
    up a fold that one Jacobi pass per event cannot keep ahead of, and the
    fold ends as cloth turned inside out: a patch of red in Blender's face
    orientation overlay, which is how the first user of the brush found it.
    Measured on the sphere fixture, counting faces whose normal ends up
    pointing back at the body:

    | Gesture | 1 | 2 | 3 | 4 |
    |---|---|---|---|---|
    | 40 events of 1.2 cm, diagonal | 4 | 2 | **0** | 0 |
    | 40 events of 1.2 cm, tangential | 2 | **0** | 0 | 0 |
    | 20 events of 4 cm, fast | 14 | 6 | 4 | 2 |

    Three costs 0.7 ms an event more than one, 6.1 ms against 6.8 ms on 8066
    vertices, which is nothing against the frame it has. Four buys almost
    nothing on top. Faster than the solver is still faster than the solver:
    the 4 cm row is what a hand flinging across the screen looks like, and
    what cleans that up is the fold guard in `stroke`, not more iterations.
    """

    radius: float = 0.06        # metres, the brush itself
    rings: int = 2              # topological rings added to the core
    # Projection
    offset: float = 0.004
    max_distance: float = 0.25
    step: float = 0.6
    guided_rays: bool = True
    require_face: bool = True
    # How hard the patch is pulled back onto the body. 0 leaves the cloth
    # wherever the hand left it, 1 takes it down to the minimum clearance.
    # During the drag it is 0, always: the cloth has to follow the cursor or
    # the gesture does not read as a drag. On release `settle` is called with
    # `settle_tighten` instead, which is what makes the stroke a fit and not
    # a free deformation.
    tighten: float = 0.0
    settle_tighten: float = 1.0
    # Relaxation. `relax_method` is the panel's own, not a brush control:
    # a stroke relaxed differently from the fit leaves two different
    # clearances in one piece and the seam between them shows. The cotangent
    # weights ARAP needs are rebuilt per stroke, because the patch is a
    # different sub mesh every time, and on a brush sized patch that is a
    # fraction of a millisecond.
    relax_method: str = "springs"
    arap_strength: float = 1.0
    relax_iterations: int = 3
    stretch_stiffness: float = 0.5
    bend_stiffness: float = 0.15
    stretch_min: float = 0.95
    stretch_max: float = 1.6
    stretch_inner: float = 0.08
    limit_fold: bool = True
    # These three mirror `pipeline.FitSettings` the way everything above them
    # does, and they are here so a stroke relaxes the way the fit does. They
    # are not panel controls and nothing sets them today: all three are the
    # value that turns them off. If one of them ever becomes a default of the
    # fit, it has to be changed in both places, or the brush goes on relaxing
    # the old way under the user's cursor and the seam shows.
    bend_by_valence: bool = False
    bend_mean_free: bool = False
    stretch_passes: int = 1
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


def mirror_matrix(matrix: np.ndarray) -> np.ndarray:
    """A world space reflection through the object's own local YZ plane.

    The plane has to be the garment's and not the world's: a character that
    was modelled off the origin, or parented at an angle, still has a left and
    a right, and they are its own. `matrix` is the garment's `matrix_world`.
    """
    flip = np.eye(4, dtype=np.float64)
    flip[0, 0] = -1.0
    m = np.asarray(matrix, dtype=np.float64)
    return m @ flip @ np.linalg.inv(m)


def mirror_stroke(mirror: np.ndarray, center, delta):
    """The mirrored twin of one stroke: `(center, delta)` through `mirror`.

    The centre is a point and takes the translation, the delta is a direction
    and does not. Getting that the wrong way round puts the mirrored brush at
    the far side of the scene, which is how this was first written.
    """
    m = np.asarray(mirror, dtype=np.float64)
    c = np.asarray(center, dtype=np.float64).reshape(3)
    d = np.asarray(delta, dtype=np.float64).reshape(3)
    c2 = m[:3, :3] @ c + m[:3, 3]
    d2 = m[:3, :3] @ d
    return c2, d2


def drag_steps(delta, radius: float, limit: int = 16) -> int:
    """How many pieces one mouse move has to be broken into.

    The falloff is a smoothstep over the radius, so the steepest part of it
    rises at `1.5 / radius`. Move the brush sideways by `d` in one go and the
    cloth there is sheared by `1.5 * d / radius`: at `d = radius / 1.5` the
    triangles under that part of the falloff are squashed flat, and past it
    they turn inside out. The first person to use the brush saw exactly that,
    as red patches in the face orientation overlay.

    Measured on the sphere fixture with a 6 cm radius, a single tangential
    drag: 3 cm flips nothing, 5 cm flips 2 triangles, 8 cm flips 8. The
    theoretical limit, 6 / 1.5 = 4 cm, sits where the measurement does.

    A hand moving fast past a frame or two of solver easily covers that, so
    the move is split instead of clamped: clamping would make the cloth stop
    following the cursor, and the whole point of the drag is that it follows.
    A quarter of the radius per piece leaves a wide margin.

    `limit` is there for the pathological jump: a cursor warped across the
    screen, or a stroke that started before a zoom. Sixteen pieces of a 6 cm
    radius is a 24 cm drag in one event, and nobody is owed more than that.
    """
    travel = float(np.linalg.norm(np.asarray(delta, dtype=np.float64)))
    if radius <= 0.0 or travel <= 0.0:
        return 1
    return int(min(limit, max(1, np.ceil(travel / (0.25 * radius)))))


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
    tighten: float | None = None,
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

    pull_in = settings.tighten if tighten is None else float(tighten)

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

    # ARAP's weights come from the rest shape of this patch, so they are
    # built once here and reused by every pass of this call. A patch of a few
    # hundred vertices makes that cheap; a stroke that walks onto new cloth
    # builds a new sub mesh and pays it again, which is where the cost is.
    cotangents = None
    arap_warm = None
    if settings.relax_method == "arap" and len(sub_tris):
        cotangents = arap.cotangent_weights(sub_rest, sub_tris, sub_edges,
                                            len(idx))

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
            tighten=pull_in,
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

        if cotangents is not None:
            proposed, arap_warm, _ = arap.relax_arap(
                proposed, sub_rest, sub_edges, sub_topo, sub_tris,
                iterations=settings.relax_iterations,
                strength=settings.arap_strength,
                pinned=pinned,
                weights=cotangents,
                limit_fold=settings.limit_fold,
                warm=arap_warm,
            )
        else:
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
                # Passed through so the brush relaxes the way the fit does.
                # These are all off, or 1, today; the point is that if one of
                # them ever becomes a default, the brush does not quietly keep
                # relaxing the old way under the user's cursor.
                bend_by_valence=settings.bend_by_valence,
                bend_mean_free=settings.bend_mean_free,
                stretch_passes=settings.stretch_passes,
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
    mirror: np.ndarray | None = None,
    tighten: float | None = None,
) -> tuple[np.ndarray, np.ndarray, int]:
    """One brush event: drag the patch, then settle it.

    Returns `(positions, core_mask, moved)`. A modal operator calls this once
    per mouse move with the drag delta, and once more on mouse release with a
    larger `iterations` so the cloth has a chance to come to rest.

    `mirror` is a world space reflection matrix from `mirror_matrix`, or
    `None`. With one, the stroke is applied on both sides at once and both
    patches settle in the same solve, so the seam between them is solved and
    not stitched together afterwards.

    The BVH, the topology and the rest positions are all built once in `invoke`
    and passed in. Rebuilding the body BVH per event is the expensive mistake
    available here.
    """
    strokes = [(np.asarray(center, dtype=np.float64).reshape(3),
                np.asarray(delta, dtype=np.float64).reshape(3))]
    if mirror is not None:
        strokes.append(mirror_stroke(mirror, center, delta))

    steps = drag_steps(delta, settings.radius)

    core = np.zeros(len(positions), dtype=bool)
    halo = np.zeros(len(positions), dtype=bool)
    pulled = positions.copy()

    # The brush travels with the hand rather than jumping to the end of the
    # move. Each piece of the move is small enough that the falloff cannot
    # fold a triangle, and the patch is the union of everything the brush
    # swept over, not just where it started.
    #
    # The two drags of a mirrored stroke add up rather than one winning. On
    # the centre line both brushes reach the same vertex and the mirrored x
    # components cancel, which is the whole point: a symmetric pull leaves
    # the seam on the seam.
    for _ in range(steps):
        for i, (c, d) in enumerate(strokes):
            sub = d / steps
            c_core, c_halo = patch(positions, topo, c, settings.radius,
                                   settings.rings)
            core |= c_core
            halo |= c_halo
            # The weight comes from where the cloth is NOW: fabric that has
            # already followed the brush this far has to keep following it.
            w = brush_weights(pulled, c, settings.radius)
            pulled = pulled + w[:, None] * sub
            strokes[i] = (c + sub, d)

    halo &= ~core
    if not core.any():
        return positions.copy(), core, 0

    # The guard against a single event that moves too far to be repaired.
    # Sub-stepping keeps the falloff from folding the cloth as it travels,
    # and more relaxation keeps a long stroke from building a fold, but a
    # cursor warped across the screen in one event still arrives as a jump,
    # and a jump can land a triangle on the far side of its own neighbours.
    # `relax.unflip` bisects that part of the step back.
    #
    # Only the triangles of the patch are checked, so the cost follows the
    # brush and not the mesh. Checked against the start of the whole event
    # and not against the last sub-step: each sub-step is innocent on its
    # own, which is exactly how the fold gets in.
    if len(tris):
        patch_tris = tris[core[tris].any(axis=1)]
        if len(patch_tris):
            pulled = relax.unflip(positions, pulled, patch_tris)

    # Only the core takes the drag. The halo is the pinned boundary, and the
    # smoothstep already goes to zero before the radius ends, so in practice
    # this clips nothing; it matters when rings is 0 and the radius reaches
    # straight into the halo.
    pulled = np.where(core[:, None], pulled, positions)

    settled, moved = settle(
        pulled, rest, tris, edges, topo, bvh, core, halo, settings,
        iterations=iterations, tighten=tighten,
    )
    return settled, core, moved
