"""Why self collision costs extra depenetration, measured rather than argued.

`tests/test_selfcol.py` locks one thing about the stage that is easy to lose:
turning it on must not push more vertices into the body. At the defaults it
holds, 63 against 63. Under the candidate relaxation, `bend_stiffness=0.0` with
`relax_iterations=12`, it stops holding: 74 against 63. That was written down
as a genuine interaction nobody had looked at. This looks at it.

    blender --background --factory-startup --python tools/diag_selfcol.py

Read only, changes nothing, saves nothing. It rebuilds the fixture from
`test_selfcol.py` section 8, two shells 5 mm and 15 mm out from a 400 mm ball,
and instruments the two stages that are accused of each other: it wraps
`selfcol.resolve` and `depen.depenetrate` to catch the positions on the way in
and on the way out of each call.

Inside the body is measured with the BVH, along the body's normal, the same
way the fixtures measure it. The ball is centred on the origin, so the
*direction* towards the body needs no normals, and the radius is used for that
and only that. It is not used for the surface: the body is a sphere of 18 rings
and 24 segments, its faces sit up to 6 mm inside the radius its vertices are
built at, and the first version of this script took the radius for the surface
and reported 816 vertices inside the body at the defaults with the stage off.
Trap 18 wearing a different hat.
"""

from __future__ import annotations

import pathlib
import sys

import numpy as np
from mathutils import Vector

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from drapy.core import depen, meshdata, pipeline, selfcol  # noqa: E402

BODY_R = 0.40


def ball(radius, rings=18, segs=24):
    """The same sphere `test_selfcol.py` builds, kept in step with it."""
    verts = [(0.0, 0.0, radius)]
    for r in range(1, rings):
        phi = np.pi * r / rings
        for s in range(segs):
            th = 2.0 * np.pi * s / segs
            verts.append((radius * np.sin(phi) * np.cos(th),
                          radius * np.sin(phi) * np.sin(th),
                          radius * np.cos(phi)))
    verts.append((0.0, 0.0, -radius))
    verts = np.array(verts)
    bottom = len(verts) - 1
    tris, edges = [], set()

    def ring(r, s):
        return 1 + (r - 1) * segs + (s % segs)

    for s in range(segs):
        tris.append((0, ring(1, s), ring(1, s + 1)))
    for r in range(1, rings - 1):
        for s in range(segs):
            a, b = ring(r, s), ring(r, s + 1)
            c, d = ring(r + 1, s + 1), ring(r + 1, s)
            tris.append((a, b, c))
            tris.append((a, c, d))
    for s in range(segs):
        tris.append((bottom, ring(rings - 1, s + 1), ring(rings - 1, s)))
    for t in tris:
        for i in range(3):
            edges.add(tuple(sorted((t[i], t[(i + 1) % 3]))))
    return (verts, np.array(sorted(edges), dtype=np.int32),
            np.array(tris, dtype=np.int32))


def radius(pos):
    return np.linalg.norm(pos, axis=1)


def clearance(pos, bvh):
    """Signed distance to the body along the body's normal, the same measure
    the fixtures use.

    Not the radius. The body here is a sphere of 18 rings and 24 segments, so
    its faces sit up to 6 mm inside the 400 mm the vertices are built at, and
    cloth resting on a face reads as 6 mm "inside the body" if the radius is
    taken for the surface. Which it was, in the first version of this script:
    it reported 816 vertices inside the body at the defaults with the stage
    off, and that number was the tessellation, not the fit. Trap 18 again, and
    the same shape: a measure pointed at a quantity next to the one in
    question.
    """
    out = np.empty(len(pos))
    for i, pt in enumerate(pos):
        loc, nrm, _, _ = bvh.find_nearest(Vector(pt), 1.0)
        if loc is None:
            out[i] = np.inf
        else:
            out[i] = float(np.dot(pt - np.array(loc), np.array(nrm)))
    return out


def fixture():
    bverts, _, body_tris = ball(BODY_R)
    bvh = meshdata.build_bvh(bverts, body_tris)
    inner, inner_edges, inner_tris = ball(0.405)
    outer, outer_edges, outer_tris = ball(0.415)
    pos = np.concatenate([inner, outer])
    tris = np.concatenate([inner_tris, outer_tris + len(inner)])
    edges = np.concatenate([inner_edges, outer_edges + len(inner)])
    return pos, tris, edges, bvh, len(inner)


class Spy:
    """Wraps the two stages and keeps what each call did."""

    def __init__(self):
        self.self_calls = []
        self.depen_calls = []
        self._selfcol = selfcol.resolve
        self._depen = depen.depenetrate

    def __enter__(self):
        def resolve(pos, *a, **kw):
            out = self._selfcol(pos, *a, **kw)
            self.self_calls.append((pos.copy(), out[0].copy(), out[1], out[2]))
            return out

        def depenetrate(pos, *a, **kw):
            out = self._depen(pos, *a, **kw)
            self.depen_calls.append((pos.copy(), out[0].copy(), out[1]))
            return out

        selfcol.resolve = resolve
        depen.depenetrate = depenetrate
        return self

    def __exit__(self, *exc):
        selfcol.resolve = self._selfcol
        depen.depenetrate = self._depen
        return False


def run(label, self_collide, **defaults):
    pos, tris, edges, bvh, n_inner = fixture()
    cfg = pipeline.FitSettings(iterations=2, tighten=1.0,
                               self_collide=self_collide,
                               self_thickness=0.004, **defaults)
    with Spy() as spy:
        out, rep = pipeline.fit(pos.copy(), tris, edges, bvh, cfg)

    print(f"\n--- {label}")
    print(f"    report: self_pairs {rep.self_pairs}, "
          f"self_corrected {rep.self_corrected}, "
          f"depenetrated {rep.depenetrated} (last cycle only)")

    for i, (before, after, pairs, fixed) in enumerate(spy.self_calls, 1):
        moved = np.linalg.norm(after - before, axis=1) > 1e-12
        dr = radius(after) - radius(before)
        inward = moved & (dr < 0.0)
        cl_before, cl_after = clearance(before, bvh), clearance(after, bvh)
        sank = moved & (cl_before >= 0.0) & (cl_after < 0.0)
        print(f"    selfcol cycle {i}: {pairs} pairs, {fixed} corrected, "
              f"{moved.sum()} vertices moved, {inward.sum()} of them towards "
              f"the body (the furthest {dr.min() * 1000:.2f} mm), "
              f"{sank.sum()} pushed through the surface here "
              f"({(sank & (np.arange(len(after)) < n_inner)).sum()} of them "
              f"on the inner layer)")

    for i, (before, after, fixed) in enumerate(spy.depen_calls, 1):
        cl = clearance(before, bvh)
        print(f"    depen cycle {i}: arrived with {(cl < 0.0).sum()} vertices "
              f"inside the body (deepest {-min(0.0, cl.min()) * 1000:.2f} mm), "
              f"pushed {fixed}")

    # What the user is left with, which is not what the test reads. After the
    # depenetration and the probes have run, how much cloth is still inside the
    # body, and how deep.
    cl = clearance(out, bvh)
    print(f"    AFTER THE WHOLE FIT: {(cl < 0.0).sum()} vertices inside the "
          f"body (deepest {-min(0.0, cl.min()) * 1000:.3f} mm), "
          f"{len(selfcol.find_pairs(out, tris))} crossings left")

    return rep, spy, out


print("Two shells, 5 mm and 15 mm out from a 400 mm ball, Tighten at 1.")
print("Towards the body means towards the centre of the ball. Inside the body")
print("is a BVH query along the body's normal, not a radius: the ball is")
print("faceted and its faces are up to 6 mm under the radius.")

for label, kw in (("defaults", {}),
                  ("candidate: bend 0, 12 iterations",
                   dict(bend_stiffness=0.0, relax_iterations=12))):
    off_rep, off_spy, _ = run(f"{label}, stage OFF", False, **kw)
    on_rep, on_spy, _ = run(f"{label}, stage ON", True, **kw)
    delta = on_rep.depenetrated - off_rep.depenetrated
    print(f"\n    => the stage costs {delta:+d} depenetrated vertices "
          f"({on_rep.depenetrated} against {off_rep.depenetrated})")
