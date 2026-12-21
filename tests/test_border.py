"""Stage 2a: the nearest point has to be on a real face.

A BVH's `find_nearest` returns the nearest point on the surface and the
normal of the **triangle** it landed on. When that point lands on an **open
border** of the body mesh, the normal there says nothing about which side
the body is on, and the sign comes out wrong by a mile.

The fixture is the minimal case, and not an artificial one: a **tube with no
caps**. A garment vertex just above the mouth of the tube, on its axis, has
the rim as its nearest point; the rim's normal is radial, and
`(vertex - rim) . normal` comes to **-30 cm**. The vertex is declared 30 cm
*inside* the body and pushed radially away. A teleport, exactly the kind of
error `project.py` already avoids elsewhere.

Open bodies are the rule, not the exception: a torso cut at the waist, a
head with no neck, a garment used as a body. The remedy was read from
`fit.py::face_contact` in cvELD ShellFitBrush (Land-Y, GPL-3.0-or-later),
the idea only: before pushing, confirm with a ray that there is a face in
the direction of the normal. On a closed mesh that ray always hits, so
nothing changes; at the rim it hits nothing, and the vertex is left alone.
"""

import sys

import numpy as np
from mathutils import Vector

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
from drapy.core import meshdata, pipeline, project  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  OK   " if ok else "  FAIL ") + f" {name} {detail}")
    if not ok:
        FAILS.append(name)


R = 0.30
ZTOP = 0.50
SEG = 48


def open_tube():
    """A tube open at both ends, normals pointing out.

    Built by hand rather than with `primitive_cylinder_add`: Blender's
    cylinder comes with caps, and their absence is the whole point here.
    """
    ang = np.linspace(0.0, 2.0 * np.pi, SEG, endpoint=False)
    ring = np.stack([R * np.cos(ang), R * np.sin(ang)], axis=1)
    verts = np.concatenate([
        np.column_stack([ring, np.full(SEG, -ZTOP)]),
        np.column_stack([ring, np.full(SEG, ZTOP)]),
    ])
    tris = []
    for i in range(SEG):
        j = (i + 1) % SEG
        # The order is chosen so the normal comes out radially OUTWARDS. The
        # first attempt had it pointing in and the test caught it: the sign
        # came to +299 mm instead of -300 mm, which is to say the fixture
        # measured the opposite of the case.
        tris.append([i, j, SEG + i])
        tris.append([j, SEG + j, SEG + i])
    return verts, np.array(tris, dtype=np.int32)


def main():
    bverts, btris = open_tube()
    bvh = meshdata.build_bvh(bverts, btris)

    # Fixture sanity: the normal points outwards on the side wall.
    loc, nrm, _, _ = bvh.find_nearest(Vector((R + 0.05, 0.0, 0.0)), 1.0)
    check("fixture: the side wall's normal points outwards",
          loc is not None and float(nrm[0]) > 0.5,
          f"({tuple(round(x, 2) for x in nrm)})")

    # ---- the awkward vertex: above the mouth, on the axis ----
    p = np.array([[0.0, 0.0, ZTOP + 0.10]])
    loc, nrm, _, _ = bvh.find_nearest(Vector(p[0]), 1.0)
    signed = float(np.dot(p[0] - np.array(loc), np.array(nrm)))
    check("the rim fools the sign: the vertex looks like it is inside",
          signed < -0.2,
          f"(sign {signed * 1000:.0f} mm, where it should be positive)")

    # Without the check, the vertex is teleported outwards, radially.
    tgt_raw, val_raw = project.project_preserve(
        p.copy(), bvh, min_offset=0.004, max_distance=1.0, require_face=False
    )
    move_raw = float(np.linalg.norm(tgt_raw[0] - p[0]))
    check("without the check the vertex is teleported",
          val_raw[0] > 0.5 and move_raw > 0.2,
          f"(moved {move_raw * 1000:.0f} mm)")

    # With it, there is no face along the normal and the vertex stays put.
    tgt_ok, val_ok = project.project_preserve(
        p.copy(), bvh, min_offset=0.004, max_distance=1.0, require_face=True
    )
    move_ok = float(np.linalg.norm(tgt_ok[0] - p[0]))
    check("with the check the vertex stays put",
          val_ok[0] < 0.5 and move_ok < 1e-9, f"(moved {move_ok * 1000:.3f} mm)")

    # ---- and it must change nothing on a closed mesh ----
    # This is the real risk the change carries: one more ray that refuses a
    # perfectly good contact. On a closed mesh the face along the normal
    # always exists, so the result has to come out IDENTICAL, not "close".
    bpy_free = _closed_sphere()
    cverts, ctris = bpy_free
    cbvh = meshdata.build_bvh(cverts, ctris)
    gverts = cverts * 1.02   # a shell outside, close enough to break the clearance
    gverts[: len(gverts) // 3] *= 0.97   # and a third of it inside, on purpose

    a, va = project.project_preserve(
        gverts.copy(), cbvh, min_offset=0.01, max_distance=1.0, require_face=False
    )
    b, vb = project.project_preserve(
        gverts.copy(), cbvh, min_offset=0.01, max_distance=1.0, require_face=True
    )
    check("on a closed mesh nothing changes",
          float(np.abs(a - b).max()) < 1e-15 and np.array_equal(va, vb),
          f"(largest difference {float(np.abs(a - b).max()):.1e} m, "
          f"{int(va.sum())} against {int(vb.sum())} moved)")

    # ---- the addon's default has to be the safe one ----
    cfg = pipeline.FitSettings()
    check("the check is on by default", cfg.require_face is True,
          f"({cfg.require_face})")

    print()
    if FAILS:
        print("FAILS:", ", ".join(FAILS))
        sys.exit(1)
    print("test_border.py: all good")


def _closed_sphere(rings=16, seg=24, radius=0.5):
    """A closed UV sphere, by hand, so as not to need a Blender operator."""
    verts = [[0.0, 0.0, radius]]
    for r in range(1, rings):
        phi = np.pi * r / rings
        for sgm in range(seg):
            th = 2.0 * np.pi * sgm / seg
            verts.append([
                radius * np.sin(phi) * np.cos(th),
                radius * np.sin(phi) * np.sin(th),
                radius * np.cos(phi),
            ])
    verts.append([0.0, 0.0, -radius])
    last = len(verts) - 1
    tris = []

    def ring_idx(r, sgm):
        return 1 + (r - 1) * seg + (sgm % seg)

    for sgm in range(seg):
        tris.append([0, ring_idx(1, sgm + 1), ring_idx(1, sgm)])
    for r in range(1, rings - 1):
        for sgm in range(seg):
            a, b = ring_idx(r, sgm), ring_idx(r, sgm + 1)
            c, d = ring_idx(r + 1, sgm), ring_idx(r + 1, sgm + 1)
            tris.append([a, b, c])
            tris.append([b, d, c])
    for sgm in range(seg):
        tris.append([last, ring_idx(rings - 1, sgm), ring_idx(rings - 1, sgm + 1)])
    return np.array(verts, dtype=np.float64), np.array(tris, dtype=np.int32)


if __name__ == "__main__":
    main()
