"""Bust markers: say where the cup is without painting anything.

Painting a vertex group works, but it is laborious and easy to get wrong: the
brush catches the back of the piece, the mask leaks onto the belly, and
correcting it is more painting. An *Empty* at the tip of the chest says the
same thing in two clicks, and the mirror gives the other side for free.

**The marker is not only a mask.** Region pairing (see `project.py`) swaps the
query target, and nothing else: a cup vertex 10 cm above the chest measures
"I am comfortable" against the breast and stays exactly where it is. That is
why a top whose cup sits too high stays high after a fit. The marker solves a
different problem: it **moves** the marked area down to the chest, and only
then does the ordinary fit run over it and settle.
"""

from __future__ import annotations

import numpy as np


def smooth_falloff(dist: np.ndarray, radius: float) -> np.ndarray:
    """Weight 1 at the centre, 0 at the edge, with no step in between.

    `smoothstep` (`3t² − 2t³`) has zero derivative at both ends, so the
    pulled area meets the rest of the piece without leaving a crease at the
    edge of the radius. A linear falloff leaves a visible mark; that was the
    first design and it was no good.
    """
    if radius <= 0.0:
        return np.zeros_like(dist)
    t = np.clip(1.0 - dist / radius, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def region_weights(verts: np.ndarray, centers: np.ndarray, radius: float) -> np.ndarray:
    """Weight (N,) of each garment vertex with respect to the markers.

    The **largest** weight among the markers counts, not the sum: where the
    two cups meet, in the middle of the chest, summing would go past 1 and the
    fabric there would be pulled twice as hard.
    """
    n = len(verts)
    out = np.zeros(n, dtype=np.float64)
    if n == 0 or len(centers) == 0:
        return out

    for c in np.asarray(centers, dtype=np.float64).reshape(-1, 3):
        d = np.linalg.norm(verts - c, axis=1)
        out = np.maximum(out, smooth_falloff(d, radius))
    return out


def mirror_x(point: np.ndarray, plane_x: float) -> np.ndarray:
    """Reflect a point in the plane `x = plane_x`.

    The mirror is in the **body's** plane, not the world's x=0: a character
    away from the origin would have its marker mirrored to the other side of
    the scene.
    """
    out = np.array(point, dtype=np.float64).copy()
    out[0] = 2.0 * plane_x - out[0]
    return out


def bust_apex(
    body_pos: np.ndarray,
    body_mask: np.ndarray,
    axis_xy: np.ndarray,
    side_sign: float,
    up: int = 2,
) -> int | None:
    """Index of the **tip of the chest** vertex, on one side of the body.

    Among the vertices marked as bust on that side, the tip is the one that
    sits furthest from the character's vertical axis. It is not the average of
    the region: the average falls inside the breast and the target would end
    up buried in the skin.

    `axis_xy` is the body's vertical axis in the horizontal plane, which in
    practice is the centre of the mesh. `side_sign` is +1 or −1 in x, relative
    to that axis.
    """
    sel = np.asarray(body_mask, dtype=bool)
    if not sel.any():
        return None

    rel = body_pos[:, 0] - axis_xy[0]
    sel = sel & ((rel * side_sign) > 0.0)
    if not sel.any():
        return None

    flat = [i for i in range(3) if i != up]
    radial = np.linalg.norm(body_pos[:, flat] - axis_xy[flat], axis=1)
    radial = np.where(sel, radial, -np.inf)
    return int(np.argmax(radial))


def bust_delta(
    body_pos: np.ndarray,
    body_normals: np.ndarray,
    body_mask: np.ndarray,
    axis_xy: np.ndarray,
    marker: np.ndarray,
    clearance: float,
    up: int = 2,
) -> tuple[np.ndarray, int] | None:
    """Where this marker has to go: `(displacement, tip_index)`.

    The target is the tip of the chest pushed out by the **fit clearance**, a
    few millimetres, and not by the clearance the marker has today. Preserving
    the current clearance is the right instinct in nearly all the rest of the
    addon, and here it is exactly the bug: the cup of a top that sits too high
    is 15 cm from the body because at that height **there is no chest at
    all**, only air. Measuring that distance and repeating it throws the cup
    18 cm down instead of 16.

    The shape of the cup already carries the volume of the breast; what is
    missing is for it to be in the right place. So the tip of the cup goes to
    the tip of the chest, flush.
    """
    side = np.sign(float(marker[0]) - float(axis_xy[0])) or 1.0
    apex_i = bust_apex(body_pos, body_mask, axis_xy, side, up=up)
    if apex_i is None:
        return None

    target = body_pos[apex_i] + body_normals[apex_i] * clearance
    return target - np.asarray(marker, dtype=np.float64), apex_i


def pull(
    verts: np.ndarray,
    centers: np.ndarray,
    deltas: np.ndarray,
    radius: float,
) -> tuple[np.ndarray, np.ndarray]:
    """Move each marker's area by that marker's displacement.

    Returns `(new_positions, total_weight)`. The weight serves afterwards as
    the region mask for the fit, so a single distance computation covers both
    uses.

    Where two markers overlap the **average** of the displacements counts, not
    the sum: summing would move the fabric in the middle of the chest by twice
    the distance.
    """
    n = len(verts)
    out = verts.copy()
    total = np.zeros(n, dtype=np.float64)
    if n == 0:
        return out, total

    centers = np.asarray(centers, dtype=np.float64).reshape(-1, 3)
    deltas = np.asarray(deltas, dtype=np.float64).reshape(-1, 3)
    if len(centers) == 0:
        return out, total

    acc = np.zeros((n, 3), dtype=np.float64)
    for c, d in zip(centers, deltas):
        w = smooth_falloff(np.linalg.norm(verts - c, axis=1), radius)
        acc += w[:, None] * d
        total += w

    # The divisor never drops below 1: that way a single marker applies
    # `w × delta` (the smooth falloff the user asked for) and two
    # overlapping ones apply the average.
    out = verts + acc / np.maximum(total, 1.0)[:, None]
    return out, np.clip(total, 0.0, 1.0)
