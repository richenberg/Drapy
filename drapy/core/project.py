"""Stage 1: *shrinkwrap* style projection.

Reproduces the scheme of METATAILOR: it builds rays **inward and outward**
(`ConstructRaysForShrinkwrappingInward/Outward`), turns hits into offsets
(`ShrinkwrapHitsToOffsets...`) and discards bad hits (`InvalidateHits`). A
`find_nearest` serves as a safety net.

**The central point: the clearance is per vertex, not global.**
The clearance of a coat *is* its design: the loose hem, the open front, the
wide sleeve. Pulling every vertex to the same distance from the skin turns
any piece into a catsuit. So each vertex's original clearance is measured
before anything else and used as the target.
"""

from __future__ import annotations

import numpy as np
from mathutils import Vector


def measure_standoff(verts: np.ndarray, bvh, search_distance: float) -> np.ndarray:
    """Signed distance from each vertex to the skin (negative = inside).

    `NaN` where there is no body within range. Measured once only, on the
    original mesh, to serve as the clearance reference.
    """
    n = len(verts)
    out = np.full(n, np.nan)

    for i in range(n):
        loc, nrm, _, _ = bvh.find_nearest(Vector(verts[i]), search_distance)
        if loc is None:
            continue
        out[i] = float(np.dot(verts[i] - np.array(loc), np.array(nrm)))

    return out


#: Minimum cosine between the body normal and the ray. Below that the hit is
#: grazing: the surface is nearly parallel to the ray and the normal there
#: says nothing reliable about "which side the body is on".
_MIN_ALIGN = 0.25

#: How many grazing or backfacing faces the ray may pass through before
#: giving up. In an armpit or a crease the ray scrapes several of them before
#: finding the face that really faces the vertex.
_MAX_PASS = 8


def _ray_contact(bvh, origin, direction, reach, min_align=_MIN_ALIGN):
    """First hit along `direction` that actually faces the origin.

    It discards two kinds of bad hit and, instead of giving up, **advances
    the origin and tries again**:

    * *backfacing*, the face points the same way as the ray
      (`nrm · dir > 0`); it is the far wall of the body, seen from inside;
    * *grazing*, the face is nearly parallel to the ray; the normal there is
      ambiguous.

    Returns `(loc, nrm, dist_total)` or `None`.
    """
    o = Vector(origin)
    d = Vector(direction)
    travelled = 0.0
    remaining = reach

    for _ in range(_MAX_PASS):
        if remaining <= 0.0:
            return None
        loc, nrm, _, dist = bvh.ray_cast(o, d, remaining)
        if loc is None:
            return None
        if nrm.dot(d) <= -min_align:
            return loc, nrm, travelled + dist
        # Bad hit: pass through it and carry on. The epsilon avoids hitting
        # the same face again through rounding error.
        step = dist + 1e-6
        o = o + d * step
        travelled += step
        remaining -= step

    return None


def face_backed(bvh, point, surface, normal, signed, reach):
    """Is there a real face in the direction this contact wants to push?

    `find_nearest` returns the closest point on the surface and the normal of
    the **triangle** it landed on. When that point lands on an **open border**
    of the body mesh, the normal there says nothing about which side the body
    is on, and the sign comes out wrong by a lot.

    The minimal case is a tube with no cap. For a vertex just above the
    mouth, on the axis, the closest point is the rim and the rim's normal is
    radial: `(vertex - rim) · normal` gives **-300 mm**, the vertex is
    declared 30 cm inside the body, and the correction teleports it radially
    away. Open bodies are the rule: a torso cut at the waist, a head with no
    neck, a prop standing in for a body.

    The cure is a ray along the direction of the correction: if there is a
    face there, the contact is real; if there is nothing, the closest point
    was a border and it is better not to touch the vertex. **On a closed mesh
    that ray always hits**, which is why the check changes no result at all
    on the closed fixtures: that is measured in `test_border.py`, difference
    0.0 m.

    Idea read from `fit.py::face_contact` of cvELD ShellFitBrush (Land-Y,
    GPL-3.0-or-later); the code is local.
    """
    dist = float(np.linalg.norm(point - surface))
    if dist < 1e-8:
        # Right against the surface: there is no reliable direction, and no
        # possible teleport either. Accept it.
        return True
    # From outside, the body lies against the normal; from inside, along it.
    direction = -normal if signed >= 0.0 else normal
    span = max(dist * 2.0, reach) + 1e-8
    return bvh.ray_cast(Vector(point), Vector(direction), span)[0] is not None


def _nearest(verts, i, bvh, region_bvh, region_mask, max_distance):
    """Body point matching this vertex.

    When the vertex belongs to a paired region (the bust, for example), the
    query goes first to the **sub mesh of that region**. Without it, the
    closest point to a vertex on the breast is usually the rib just below it:
    the vertex settles there and the breast itself ends up outside the
    fabric. The whole body still counts as a safety net.
    """
    if region_bvh is not None and region_mask is not None and region_mask[i] > 0.5:
        loc, nrm, idx, dist = region_bvh.find_nearest(Vector(verts[i]), max_distance)
        if loc is not None:
            return loc, nrm, idx, dist
    return bvh.find_nearest(Vector(verts[i]), max_distance)


def project_preserve(
    verts: np.ndarray,
    bvh,
    min_offset,
    max_distance: float,
    tighten: float = 0.0,
    region_bvh=None,
    region_mask: np.ndarray | None = None,
    normals: np.ndarray | None = None,
    require_face: bool = True,
):
    """Conservative mode: corrects **only what violates minimum clearance**.

    With the piece already placed on the body, "fitting" should not reproject
    everything: it should resolve the interpenetration and leave the rest
    where it is. A vertex that is already comfortable is not touched.

    Everything here uses **a single query** (`find_nearest`): measuring the
    clearance with one query and applying the correction with another was the
    mistake that collapsed coats, because the clearance measured at the chest
    ended up applied at a body point 15 cm away, teleporting the vertex.

    `tighten` (0..1) also tightens the loose vertices, towards the minimum
    clearance, for when the user wants a closer fitting piece.

    **The correction runs along the normal only, never sideways.** The target
    is not the point `surface + normal × clearance`, it is the *inequality*
    against the tangent plane: `normal · point ≥ normal · surface + clearance`.
    The difference between the two forms is exactly the tangential component,
    and that component is what pinned the vertex down.

    With the point target, a vertex on the breast has the rib just below it
    as its closest neighbour, and it was dragged on top of that rib: it slid
    down, into the crease, and stayed there, because from there the rib is
    still the closest neighbour. Dropping the tangential component, the vertex
    is only pushed outwards; sideways it is **free to slide** along the skin,
    carried by the relaxation, until it finds where the fabric actually fits.

    Measured on the round torso of `test_bust.py`, that swap on its own
    **changed nothing** (10.1 → 10.2 mm of clearance; 835 → 835 breast
    vertices coming through the cloth). On a convex body the closest point
    already sits nearly along the normal, and the tangential component is
    negligible. It only shows up where the body is concave: the crease under
    the breast, the armpit, the hollow of the neck. It is here because it is
    the correct formulation of a shrinkwrap, not because of a measured gain.

    `normals` (the garment normals) turns on **guided ray correspondence**,
    see `_ray_contact`. That is what resolves the armpit; with no normals the
    behaviour is the old one, nearest point only.

    `require_face` demands a real face in the direction of the correction,
    see `face_backed`. It protects against an open border in the body mesh,
    where the sign comes out inverted and the vertex is teleported. On a
    closed mesh it changes nothing.
    """
    n = len(verts)
    targets = verts.copy()
    valid = np.zeros(n, dtype=np.float64)

    # Minimum clearance is per vertex: a paired region (the bust) wants more.
    mo = np.broadcast_to(np.asarray(min_offset, dtype=np.float64), (n,))

    # In a paired region the user has already said which part of the body to
    # match; the ray has no right to contradict their painting.
    paired = region_bvh is not None and region_mask is not None
    use_rays = normals is not None

    for i in range(n):
        loc, nrm, _, _ = _nearest(verts, i, bvh, region_bvh, region_mask, max_distance)
        if loc is None:
            continue  # body too far away: not our problem

        surface = np.array(loc)
        normal = np.array(nrm)
        signed = float(np.dot(verts[i] - surface, normal))
        want = float(mo[i])

        # The guided ray is expensive: it doubles the BVH queries, and more
        # for every grazing face crossed. But it can only change the answer
        # for a vertex violating its clearance: `find_nearest` returns the
        # global minimum, so if the closest neighbour is already `want` away,
        # no other body surface is nearer than that, and the vertex would
        # have stayed put anyway. The guard is pure optimisation: the result
        # comes out bit for bit identical (difference 0.0 m, measured).
        # Measured in one process, best of 3, on 24 k vertices: 4.70 s with
        # no ray at all, 5.15 s with ray and guard, 6.53 s without the guard.
        if use_rays and (signed < want or tighten > 0.0):
            if not (paired and region_mask[i] > 0.5):
                nvec = Vector(normals[i])
                if nvec.length_squared > 1e-18:
                    # The garment dresses the body on its INSIDE, that is, in
                    # the direction opposite to its normal. This ray answers
                    # "what part of the body is under this vertex": in the
                    # armpit, the arm, and not the torso that happens to be
                    # nearer.
                    guided = _ray_contact(bvh, verts[i], -nvec, max_distance)
                    if guided is not None:
                        g_surface = np.array(guided[0])
                        g_normal = np.array(guided[1])
                        g_signed = float(np.dot(verts[i] - g_surface, g_normal))
                        # The closest point still gets the last word when it
                        # reports real penetration: the guide may be looking
                        # the other way while a thin bone has already pierced
                        # the cloth here.
                        if signed >= min(0.0, g_signed):
                            surface, normal, signed = g_surface, g_normal, g_signed

        if require_face and (signed < want or tighten > 0.0):
            # The ray is only worth it for a vertex that will really be
            # moved; one that is already comfortable and with no `tighten`
            # leaves the function below anyway. Same guard as the guided ray,
            # for the same reason.
            if not face_backed(bvh, verts[i], surface, normal, signed, max_distance):
                continue

        if signed < want:
            # Inside the body, or too close: push out to minimum clearance.
            desired = want
        elif tighten > 0.0:
            # Comfortable, but the user asked to tighten.
            desired = signed * (1.0 - tighten) + want * tighten
        else:
            continue  # already fine: do not touch it

        # The normal component only. `verts[i] + normal * (desired - signed)`
        # is the same as `surface + tangential + normal * desired`.
        targets[i] = verts[i] + normal * (desired - signed)
        valid[i] = 1.0

    return targets, valid


def project_conform(
    verts: np.ndarray,
    normals: np.ndarray,
    bvh,
    offset,
    max_distance: float,
    normal_tolerance: float = 0.0,
    region_bvh=None,
    region_mask: np.ndarray | None = None,
):
    """Skin tight mode: brings **every** vertex to the same clearance.

    Only good for close fitting pieces (second skin, socks, gloves). On a
    coat it closes the open front and collapses the sleeves, which is why it
    is not the default.

    Target position of each garment vertex on the body.

    Returns `(targets, valid)`:
      * `targets` (N,3): desired position, already offset by the vertex's
        own clearance
      * `valid`   (N,) : 1.0 where there is a reliable hit, 0.0 where not

    The search order matters: the **inward** ray has priority because it
    answers "what part of the body is under this vertex". Nearest point only
    comes in as a last resort: near the armpit, for example, it would grab
    the torso instead of the arm, and the sleeve would collapse onto the
    chest.
    """
    n = len(verts)
    targets = verts.copy()
    valid = np.zeros(n, dtype=np.float64)

    if n == 0:
        return targets, valid

    off = np.broadcast_to(np.asarray(offset, dtype=np.float64), (n,))

    for i in range(n):
        origin = Vector(verts[i])
        nvec = Vector(normals[i])
        has_normal = nvec.length_squared > 0.0

        point = None
        normal = None

        # 0: paired region, the target has to be on the same part of the body.
        if region_bvh is not None and region_mask is not None and region_mask[i] > 0.5:
            near = region_bvh.find_nearest(origin, max_distance)
            if near[0] is not None:
                point, normal = near[0], near[1]

        # 1: inward ray, the body just below this vertex.
        if point is None and has_normal:
            hit = bvh.ray_cast(origin, -nvec, max_distance)
            if hit[0] is not None and _agrees(nvec, hit[1], normal_tolerance):
                point, normal = hit[0], hit[1]

            # 2: outward ray, the vertex ended up inside the body.
            if point is None:
                hit = bvh.ray_cast(origin, nvec, max_distance)
                if hit[0] is not None and _agrees(nvec, hit[1], normal_tolerance):
                    point, normal = hit[0], hit[1]

        # 3: safety net.
        if point is None:
            near = bvh.find_nearest(origin, max_distance)
            if near[0] is not None and (
                not has_normal or _agrees(nvec, near[1], normal_tolerance)
            ):
                point, normal = near[0], near[1]

        if point is None:
            continue  # too far, or no reliable hit: `InvalidateHits`

        targets[i] = np.array(point) + np.array(normal) * off[i]
        valid[i] = 1.0

    return targets, valid


def _agrees(garment_normal, body_normal, tolerance: float) -> bool:
    """Rejects hits on faces turned the other way."""
    if tolerance <= -1.0:
        return True
    return garment_normal.dot(body_normal) >= tolerance


def blend_towards(
    current: np.ndarray,
    targets: np.ndarray,
    valid: np.ndarray,
    weight: np.ndarray,
    step: float,
) -> np.ndarray:
    """Moves the vertices part of the way towards the target.

    Advancing in steps (instead of jumping all at once) lets the relaxation
    keep up and keeps the mesh from folding over on itself.
    """
    amount = (valid * weight * step)[:, None]
    return current + (targets - current) * amount
