"""Stage 4, depenetration ("Auto Pull Out").

Equivalent to `ClothDepenetrator` / `SolvePenetration` / `DepenetrateDistance`.
After the projection and the relaxation there are always vertices left
*inside* the body, typically in armpits, the crotch and creases, where the
surface is concave and the ray goes through to the other side.

The "is inside" test uses the sign of the projection onto the body's normal at
the nearest point: if the vertex is on the opposite side to the one the normal
points at, it is inside.
"""

from __future__ import annotations

import numpy as np
from mathutils import Vector

from .project import face_backed


def depenetrate(
    positions: np.ndarray,
    bvh,
    margin,
    search_distance: float,
    strength: float = 1.0,
    require_face: bool = True,
) -> tuple[np.ndarray, int]:
    """Pushes out the vertices that got inside the body.

    `margin` may be a number or a per vertex array: a paired region, the bust,
    asks for more clearance than the rest of the piece, and the projection
    granting that clearance would be no use if here it were undone back to the
    base margin.

    `require_face` demands a real face in the direction of the correction, see
    `project.face_backed`. It matters even more here than in the projection:
    this stage runs last and it is the one that really teleports the vertex
    when the nearest point landed on an open border.

    Returns `(positions, how_many_were_corrected)`.
    """
    out = positions.copy()
    fixed = 0

    if len(out) == 0 or strength <= 0.0:
        return out, 0

    mg = np.broadcast_to(np.asarray(margin, dtype=np.float64), (len(out),))

    for i in range(len(out)):
        loc, nrm, _, dist = bvh.find_nearest(Vector(out[i]), search_distance)
        if loc is None:
            continue

        surface = np.array(loc)
        normal = np.array(nrm)

        # Signed distance along the surface normal.
        signed = float(np.dot(out[i] - surface, normal))

        if signed < mg[i]:
            if require_face and not face_backed(
                bvh, out[i], surface, normal, signed, search_distance
            ):
                continue
            target = surface + normal * mg[i]
            out[i] += (target - out[i]) * strength
            fixed += 1

    return out, fixed


def height_attenuation(
    positions: np.ndarray,
    axis: int = 2,
    lower_fade: float = 0.0,
    upper_fade: float = 0.0,
) -> np.ndarray:
    """Height attenuation, in 0..1.

    METATAILOR fades the depenetration out near the ankles and above the legs
    (`PullOutAttenuationAtAnkles`, `...AboveLegs`) so as not to deform cuffs
    and hems. Here that is generalised: the bands at the ends of the axis get
    less correction.
    """
    n = len(positions)
    att = np.ones(n)
    if n == 0 or (lower_fade <= 0.0 and upper_fade <= 0.0):
        return att

    coord = positions[:, axis]
    lo, hi = float(coord.min()), float(coord.max())
    span = hi - lo
    if span <= 1e-9:
        return att

    if lower_fade > 0.0:
        band = span * lower_fade
        t = np.clip((coord - lo) / max(band, 1e-9), 0.0, 1.0)
        att = np.minimum(att, t)

    if upper_fade > 0.0:
        band = span * upper_fade
        t = np.clip((hi - coord) / max(band, 1e-9), 0.0, 1.0)
        att = np.minimum(att, t)

    return att
