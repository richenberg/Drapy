"""Regression: the armpit, choosing the right surface out of two facing ones.

In the armpit and at the neckline a garment vertex sits **between two body
surfaces that face each other**: the sleeve is between the arm and the
torso. The sleeve vertex belongs to the arm, but if the torso is nearer the
nearest point query returns the torso, and the correction then pushes the
vertex *away from the torso*, which is to say **into the arm**. The more the
solver "corrects", the deeper the vertex goes.

The garment's own normal is what knows the answer: it points out of the
piece, so the body the piece is worn on is on the other side. A ray in that
direction finds the arm, not the torso.

The fixture is built by hand, with no Blender primitives: two parallel slabs
facing each other, the torso and the arm, and a patch of sleeve in the gap,
nearer the torso. The slabs are closed and manifold so that "inside or
outside" has an answer, which is the lesson from the bust fixture.
"""

import sys

import bpy  # noqa: F401
import numpy as np
from mathutils import Vector

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
import drapy  # noqa: E402,F401
from drapy.core import meshdata, pipeline, project  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  OK   " if ok else "  FAIL ") + f" {name} {detail}")
    if not ok:
        FAILS.append(name)


# ------------------------------------------------------------------ fixture

#: The armpit gap runs from x = -GAP to x = +GAP: 30 mm, like a real armpit.
GAP = 0.015
#: The sleeve patch sits at this x: nearer the TORSO (-GAP).
SLEEVE_X = -0.005
THICK = 0.12
#: The clearance asked for. Larger than half the gap on purpose: in a tight
#: armpit the two clearances do not both fit, and the test is about WHICH of
#: them the solver honours.
OFFSET = 0.025


def box(cx, half_x):
    """A closed box centred on (cx, 0, 0), as (verts, tris)."""
    hx, hy, hz = half_x, 0.20, 0.20
    v = np.array(
        [
            [cx - hx, -hy, -hz], [cx + hx, -hy, -hz],
            [cx + hx, hy, -hz], [cx - hx, hy, -hz],
            [cx - hx, -hy, hz], [cx + hx, -hy, hz],
            [cx + hx, hy, hz], [cx - hx, hy, hz],
        ],
        dtype=np.float64,
    )
    t = np.array(
        [
            [0, 2, 1], [0, 3, 2],   # bottom
            [4, 5, 6], [4, 6, 7],   # top
            [0, 1, 5], [0, 5, 4],   # -y
            [2, 3, 7], [2, 7, 6],   # +y
            [1, 2, 6], [1, 6, 5],   # +x
            [3, 0, 4], [3, 4, 7],   # -x
        ],
        dtype=np.int32,
    )
    return v, t


def build_body():
    """Torso to the left of the gap, arm to the right. Normals point out."""
    # torso: occupies x in [-GAP-THICK, -GAP]
    tv, tt = box(-GAP - THICK / 2.0, THICK / 2.0)
    # arm: occupies x in [+GAP, +GAP+THICK]
    av, at = box(GAP + THICK / 2.0, THICK / 2.0)
    verts = np.vstack([tv, av])
    tris = np.vstack([tt, at + len(tv)])
    return verts, tris


def build_sleeve(nx=7, nz=7):
    """A flat patch at x = SLEEVE_X, with its normal pointing along -x.

    The sleeve is worn on the arm, so its outside faces the torso. That is
    exactly the arrangement that fools the nearest point query.
    """
    ys = np.linspace(-0.09, 0.09, nx)
    zs = np.linspace(-0.09, 0.09, nz)
    verts = np.array([[SLEEVE_X, y, z] for z in zs for y in ys], dtype=np.float64)

    tris = []
    edges = []
    for j in range(nz):
        for i in range(nx):
            k = j * nx + i
            if i + 1 < nx:
                edges.append([k, k + 1])
            if j + 1 < nz:
                edges.append([k, k + nx])
            if i + 1 < nx and j + 1 < nz:
                # wound so that the normal points along -x
                tris.append([k, k + nx, k + 1])
                tris.append([k + 1, k + nx, k + nx + 1])
    return verts, np.array(tris, dtype=np.int32), np.array(edges, dtype=np.int32)


def to_arm(pos):
    """Signed distance from each vertex to the ARM's face (x = +GAP).

    Positive means still in the gap; negative means it went into the arm.
    """
    return GAP - pos[:, 0]


def to_torso(pos):
    """Signed distance to the TORSO's face (x = -GAP)."""
    return pos[:, 0] - (-GAP)


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)

    bpos, btris = build_body()
    bvh = meshdata.build_bvh(bpos, btris)

    gpos, gtris, gedges = build_sleeve()

    normals = meshdata.vertex_normals(gpos, gtris)
    check(
        "the sleeve faces the torso (-x)",
        float(normals[:, 0].mean()) < -0.9,
        f"(mean normal x {normals[:, 0].mean():.2f})",
    )

    d_arm0 = to_arm(gpos).min()
    d_torso0 = to_torso(gpos).min()
    check(
        "the sleeve starts in the gap, nearer the TORSO",
        d_arm0 > 0.0 and d_torso0 > 0.0 and d_torso0 < d_arm0,
        f"(torso {d_torso0 * 1000:.0f} mm, arm {d_arm0 * 1000:.0f} mm)",
    )

    # --------------------------------------------------- the bare matching
    # Which surface does the nearest point match? The wrong one.
    near_x = []
    for p in gpos:
        loc, _, _, _ = bvh.find_nearest(Vector(p), 0.25)
        near_x.append(loc.x if loc is not None else np.nan)
    near_x = np.array(near_x)
    check(
        "the nearest point matches the TORSO, the wrong surface",
        bool(np.all(near_x < 0.0)),
        f"({int((near_x < 0).sum())}/{len(near_x)} on the torso)",
    )

    # ----------------------------------------------------------- the fit
    # The sleeve is 10 mm from the torso and 20 mm from the arm, and asks for
    # 25 mm of clearance. It does not fit on both sides: the solver has to
    # choose. The right side is the arm, which is what the sleeve is worn on.
    # By nearest point it chooses the torso and pushes the sleeve onto the
    # arm.
    cfg = pipeline.FitSettings(
        offset=OFFSET,
        iterations=6,
        depen_margin=0.001,
        stretch_stiffness=0.5,
        bend_stiffness=0.15,
    )
    out, rep = pipeline.fit(gpos.copy(), gtris, gedges, bvh, cfg)

    check("the positions are finite", bool(np.all(np.isfinite(out))))

    d_arm = to_arm(out)
    d_torso = to_torso(out)

    check(
        "the sleeve did NOT go into the arm",
        float(d_arm.min()) > 0.0,
        f"(worst vertex {d_arm.min() * 1000:.1f} mm from the arm's face)",
    )
    check(
        "the sleeve keeps the clearance it asked for from the arm",
        float(d_arm.min()) >= cfg.offset * 0.8,
        f"({d_arm.min() * 1000:.1f} mm, asked for {cfg.offset * 1000:.0f} mm)",
    )
    check(
        "the sleeve is still outside the torso",
        float(d_torso.min()) > 0.0,
        f"({d_torso.min() * 1000:.1f} mm)",
    )
    check(
        "the sleeve moved away from the ARM, not from the torso",
        float(d_arm.mean()) > d_arm0,
        f"(arm {d_arm0 * 1000:.0f} -> {d_arm.mean() * 1000:.0f} mm)",
    )

    # ------------------------------------------------- the guided matching
    # Straight at the function, without the rest of the pipeline: with the
    # guide, the target is the arm.
    targets, valid = project.project_preserve(
        gpos.copy(), bvh,
        min_offset=OFFSET,
        max_distance=0.25,
        normals=normals,
    )
    moved = valid > 0.5
    check("the guided projection corrected the whole sleeve",
          int(moved.sum()) == len(gpos), f"({int(moved.sum())}/{len(gpos)})")
    if moved.any():
        dx = (targets[moved] - gpos[moved])[:, 0]
        check(
            "the guided projection pushes along -x, away from the arm",
            float(dx.max()) < 0.0,
            f"(x travel from {dx.min() * 1000:.0f} to {dx.max() * 1000:.0f} mm)",
        )

    print()
    if FAILS:
        print("FAILS:", ", ".join(FAILS))
        sys.exit(1)
    print("test_armpit.py: all good")


main()
