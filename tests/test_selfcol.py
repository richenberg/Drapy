"""Self collision: the garment against itself, and the sign that got it wrong.

Nothing else in the solver asks whether the garment passes through the garment.
A fitter produces exactly the situation where it does, because the projection
pulls two layers at the same patch of body and both of them arrive.

What is measured here:

* that a garment with nothing crossing is returned **bit for bit**, which is
  the common case and runs on every cycle of every fit;
* that detection finds nothing on a clean sphere and finds the crossings on a
  folded one, and that no pair it reports shares a vertex;
* that the crossings actually go away, with the count per pass written down;
* **that reading the side off the current positions makes it worse**, which is
  the mistake this stage was built on top of, reproduced here so nobody undoes
  the fix by tidying it;
* how far the answer moves when the whole garment is carried across the scene,
  which is **not** zero, and the reason is worth knowing;
* that off is exactly off, that pinned vertices do not move, and that a
  degenerate triangle is not a crash;
* that it runs inside the pipeline on the fixture that actually produces the
  artifact, two layers of cloth pulled onto one patch of body;
* **edge against edge**: that two ribbons crossing like the bars of a cross,
  with no corner of either inside the other, are detected and left untouched
  by the vertex test and cleared by the edge test, that a fold comes out of a
  run with the edge test on bit for bit as it came out with it off, and that
  the closest point routine beats a 401 by 401 sweep on 200 random pairs;
* what detection costs, which is the bulk of the stage.
"""

import sys
import pathlib
import time
import numpy as np

ADDON_PARENT = str(pathlib.Path(__file__).resolve().parent.parent)
sys.path.insert(0, ADDON_PARENT)

from drapy.core import meshdata, pipeline, selfcol  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  OK   " if ok else "  FAIL ") + f" {name} {detail}")
    if not ok:
        FAILS.append(name)


# ------------------------------------------------------------------ fixture


def ball(radius, rings=18, segs=24):
    """A UV sphere in numpy, so the test needs no scene."""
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


def fold(verts, drop=0.10):
    """The lower half brought up through the upper half.

    Crude on purpose. A gentle fold would be resolved by the first pass and
    would not show whether the stage can recover from a garment that is
    properly inside itself, which is what a fit actually hands it.
    """
    out = verts.copy()
    out[:, 2] = np.abs(out[:, 2]) - drop
    return out


def bars(half=0.5, width=0.06, quads=8, shift=0.0625):
    """Two thin ribbons crossing like the bars of a cross.

    One lies flat along x, the other stands upright along y, and they cross
    at the origin. Both are shifted by half a quad so that **no corner of
    either is inside the other**: the flat bar's corners sit well away from
    the upright one's plane, and the upright one's corners sit `width` above
    and below the flat one. That is the case the vertex against triangle
    test cannot see and the edge test exists for.

    Returns `(positions, rest, tris)`, with a rest shape in which the
    upright bar is lifted clear, so the stage has a side to read.
    """
    def ribbon(along, across, offset):
        verts, tris = [], []
        for k in range(quads + 1):
            u = -half + 2.0 * half * k / quads
            for side in (-1.0, 1.0):
                p = np.zeros(3)
                p[along] = u
                p[across] = side * width
                verts.append(p + np.asarray(offset))
        for k in range(quads):
            a, b, c, d = 2 * k, 2 * k + 1, 2 * k + 2, 2 * k + 3
            tris.append((a, b, d))
            tris.append((a, d, c))
        return np.array(verts), np.array(tris, dtype=np.int32)

    flat, flat_tris = ribbon(0, 1, (shift, 0.0, 0.0))
    upright, up_tris = ribbon(1, 2, (0.0, shift, 0.0))
    pos = np.concatenate([flat, upright])
    tris = np.concatenate([flat_tris, up_tris + len(flat)])
    rest = pos.copy()
    rest[len(flat):, 2] += 0.25
    return pos, rest, tris


def wrong_side(positions, rest, tris, thickness, iterations):
    """The stage as it was first written: the side read off the current mesh.

    Kept because the failure is not obvious from the code and the fix looks
    like an unnecessary extra argument. See `selfcol`'s module docstring.
    """
    pos = positions.copy()
    for _ in range(iterations):
        pairs = selfcol.find_pairs(pos, tris)
        if not len(pairs):
            break
        vert_tri = np.concatenate([pairs[:, 1], pairs[:, 0]])
        own_tri = np.concatenate([pairs[:, 0], pairs[:, 1]])
        face = np.repeat(vert_tri, 3)
        vert = tris[np.repeat(own_tri, 3), np.tile([0, 1, 2], len(vert_tri))]
        q0, q1, q2 = pos[tris[face, 0]], pos[tris[face, 1]], pos[tris[face, 2]]
        normal = np.cross(q1 - q0, q2 - q0)
        length = np.linalg.norm(normal, axis=1)
        normal = normal / np.maximum(length, 1e-18)[:, None]
        p = pos[vert]
        signed = np.sum((p - q0) * normal, axis=1)
        bary, usable = selfcol._barycentric(p, q0, q1, q2)
        hit = (usable & (length > 1e-18) & (bary >= -1e-9).all(axis=1)
               & (np.abs(signed) < thickness))
        if not hit.any():
            break
        side = np.where(signed[hit] >= 0.0, 1.0, -1.0)
        push = (0.5 * (thickness - np.abs(signed[hit])) * side)[:, None] \
            * normal[hit]
        acc = np.zeros_like(pos)
        count = np.zeros(len(pos))
        np.add.at(acc, vert[hit], push)
        np.add.at(count, vert[hit], 1.0)
        b = bary[hit]
        share = b / np.maximum(np.sum(b * b, axis=1), 1e-12)[:, None]
        for k in range(3):
            np.add.at(acc, tris[face[hit], k], -share[:, k, None] * push)
            np.add.at(count, tris[face[hit], k], 1.0)
        moving = count > 0
        pos[moving] += acc[moving] / count[moving, None]
    return pos


def main():
    verts, edges, tris = ball(0.40)
    n = len(verts)
    thickness = 0.004
    print(f"\nsphere: {n} vertices, {len(tris)} triangles")

    # 1. the common case: nothing crossing, nothing touched
    check("a clean garment reports no crossings",
          len(selfcol.find_pairs(verts, tris)) == 0)
    out, pairs, fixed = selfcol.resolve(verts, verts, tris,
                                        thickness=thickness)
    check("a clean garment is returned bit for bit",
          out is verts and pairs == 0 and fixed == 0)

    # 2. detection on a folded one
    folded = fold(verts)
    found = selfcol.find_pairs(folded, tris)
    check("a folded garment reports crossings", len(found) > 0,
          f"({len(found)} pairs)")
    shares = np.zeros(len(found), dtype=bool)
    for i in range(3):
        for j in range(3):
            shares |= tris[found[:, 0]][:, i] == tris[found[:, 1]][:, j]
    check("no reported pair shares a vertex", not bool(shares.any()),
          f"({int(shares.sum())} of {len(found)} adjacent)")

    # 3. the crossings go away
    counts = []
    cur = folded
    for _ in range(6):
        cur, pairs, _ = selfcol.resolve(cur, verts, tris,
                                        thickness=thickness, iterations=1)
        counts.append(pairs)
    check("the crossings are resolved", counts[-1] == 0,
          "(" + " then ".join(str(c) for c in counts) + " pairs)")
    shift = float(np.abs(cur - folded).max())
    check("and the cloth barely had to move", shift < 0.01,
          f"({shift * 1000:.2f} mm at the most)")
    check("nothing came out non finite", bool(np.isfinite(cur).all()))

    # 4. the mistake, reproduced
    wrong = wrong_side(folded, verts, tris, thickness, 6)
    left = len(selfcol.find_pairs(wrong, tris))
    check("reading the side off the current mesh makes it worse",
          left > counts[0],
          f"({len(found)} pairs become {left}, against {counts[-1]} "
          "with the rest shape)")

    # 5. carrying the garment across the scene: nearly, not exactly
    #
    # `BVHTree.overlap` decides in floating point whether two triangles touch,
    # and a pair grazing each other is reported in one position of the mesh
    # and not in another. So the answer is NOT invariant under a translation,
    # and asserting that it is would be asserting something false. What is
    # locked is the shape of the guarantee: the disagreement stays well inside
    # the thickness, and both runs end with the garment untangled.
    carried = np.array([1.0, -2.0, 0.5])
    moved, _, _ = selfcol.resolve(folded + carried, verts + carried, tris,
                                  thickness=thickness, iterations=3)
    here, _, _ = selfcol.resolve(folded, verts, tris,
                                 thickness=thickness, iterations=3)
    apart = float(np.abs((moved - carried) - here).max())
    check("carrying the garment across the scene changes the answer by less "
          "than the thickness", apart < thickness,
          f"({apart * 1000:.2f} mm against a {thickness * 1000:.0f} mm "
          "thickness)")
    check("and both come out untangled",
          len(selfcol.find_pairs(moved, tris)) == 0
          and len(selfcol.find_pairs(here, tris)) == 0)

    # 6. the control really turns it off
    for name, kwargs in (
        ("thickness 0 moves nothing", dict(thickness=0.0)),
        ("strength 0 moves nothing", dict(thickness=thickness, strength=0.0)),
        ("zero passes move nothing",
         dict(thickness=thickness, iterations=0)),
    ):
        out, _, _ = selfcol.resolve(folded, verts, tris, **kwargs)
        check(name, out is folded)

    pinned = np.zeros(n)
    pinned[: n // 2] = 1.0
    out, _, _ = selfcol.resolve(folded, verts, tris, thickness=thickness,
                                pinned=pinned, iterations=2)
    check("a pinned vertex stays exactly where it was",
          float(np.abs(out[: n // 2] - folded[: n // 2]).max()) == 0.0
          and float(np.abs(out[n // 2:] - folded[n // 2:]).max()) > 0.0)

    # 7. the degenerate inputs
    flat = folded.copy()
    flat[tris[0, 1]] = flat[tris[0, 0]]  # a triangle with no area at all
    out, _, _ = selfcol.resolve(flat, verts, tris, thickness=thickness,
                                iterations=2)
    check("a triangle with no area is not a crash",
          bool(np.isfinite(out).all()))
    empty = np.zeros((0, 3))
    out, pairs, _ = selfcol.resolve(empty, empty,
                                    np.zeros((0, 3), dtype=np.int32),
                                    thickness=thickness)
    check("an empty mesh is not an error", len(out) == 0 and pairs == 0)

    # 8. inside the pipeline, on the fixture that makes the artifact
    #
    # Two shells in one mesh, 5 mm and 15 mm out from a 400 mm body, with
    # Tighten at 1 so both are asked for the same clearance. The outer one
    # comes down onto the inner one and they end up inside each other, which is
    # what two layers of a real garment do: a facing behind a front, a collar
    # over a yoke. The fit CAUSES the crossing here, which matters, because the
    # rest shape is where the side is read from: a garment that arrives already
    # tangled has its tangle recorded as the way it is meant to be, and this
    # stage will not undo it.
    #
    # The clearances are small on purpose. Put the shells 60 and 100 mm out
    # and every vertex is past `max_distance`, the per vertex clearance falls
    # back to the global offset, and the fit drops both shells onto the body
    # from a great height: 130 mm of travel, and a tangle that owes more to the
    # fixture than to anything this stage is about.
    bverts, _, body_tris = ball(0.40)
    body = meshdata.build_bvh(bverts, body_tris)
    inner, inner_edges, inner_tris = ball(0.405)
    outer, outer_edges, outer_tris = ball(0.415)
    gverts = np.concatenate([inner, outer])
    gtris = np.concatenate([inner_tris, outer_tris + len(inner)])
    gedges = np.concatenate([inner_edges, outer_edges + len(inner)])
    check("the two layers start clear of each other",
          len(selfcol.find_pairs(gverts, gtris)) == 0)
    off_cfg = pipeline.FitSettings(iterations=2, tighten=1.0)
    on_cfg = pipeline.FitSettings(iterations=2, tighten=1.0,
                                  self_collide=True,
                                  self_thickness=thickness)
    off_pos, off_rep = pipeline.fit(gverts, gtris, gedges, body, off_cfg)
    on_pos, on_rep = pipeline.fit(gverts, gtris, gedges, body, on_cfg)
    check("the report is empty with the stage off",
          off_rep.self_pairs == 0 and off_rep.self_corrected == 0)
    check("the report counts what it found with the stage on",
          on_rep.self_pairs > 0,
          f"({on_rep.self_pairs} pairs, {on_rep.self_corrected} corrections)")
    check("the stage changed the result",
          float(np.abs(on_pos - off_pos).max()) > 1e-9,
          f"({np.abs(on_pos - off_pos).max() * 1000:.3f} mm apart)")
    check("the fit creates crossings when the stage is off",
          len(selfcol.find_pairs(off_pos, gtris)) > 0,
          f"({len(selfcol.find_pairs(off_pos, gtris))} pairs)")
    on_left = len(selfcol.find_pairs(on_pos, gtris))
    off_left = len(selfcol.find_pairs(off_pos, gtris))
    check("the garment is left with fewer crossings than without it",
          on_left < off_left, f"({on_left} against {off_left})")
    # It does not get to zero, and that is the ordering decision showing up in
    # a number: the projection and the depenetration run after this stage and
    # press the layers back together. Resolving after the whole fit instead
    # does reach zero and puts five more vertices inside the body, which is the
    # wrong way to spend it. The table is in algorithm.md.
    check("but it does not claim to get to zero", on_left > 0)
    check("and it costs no extra depenetration",
          on_rep.depenetrated <= off_rep.depenetrated,
          f"({on_rep.depenetrated} against {off_rep.depenetrated} vertices "
          "pushed out of the body)")
    check("and nothing came out non finite", bool(np.isfinite(on_pos).all()))

    # 9. edge against edge, the crossing with no corner inside anything
    #
    # The bars of a cross. `overlap` reports the pair, every corner of both
    # triangles is outside the other one, and until this test existed the
    # stage looked at the pair and had nothing to say.
    bpos, brest, btris = bars()
    found_bars = selfcol.find_pairs(bpos, btris)
    check("the crossed bars are detected", len(found_bars) > 0,
          f"({len(found_bars)} pairs)")
    check("and they are a real crossing, not a near miss",
          len(selfcol.find_pairs(brest, btris)) == 0,
          "(the rest shape has the upright bar lifted clear)")

    vertex_only, _, moved_none = selfcol.resolve(
        bpos, brest, btris, thickness=0.005, iterations=6, edges=False)
    check("the vertex test alone cannot touch them",
          moved_none == 0 and vertex_only is bpos,
          "(not one vertex moved in six passes)")

    both, _, moved_some = selfcol.resolve(
        bpos, brest, btris, thickness=0.005, iterations=6, edges=True)
    left_bars = len(selfcol.find_pairs(both, btris))
    check("the edge test clears them", left_bars == 0,
          f"({moved_some} vertices moved, {left_bars} pairs left)")
    check("and nothing came out non finite", bool(np.isfinite(both).all()))

    # The edge test is given only the pairs the vertex test said nothing
    # about, and on a fold that is almost none of them. So the fold has to
    # come out of a run with the edge test on exactly as it came out with it
    # off: not nearly, exactly. Running both on one pair overshoots, which
    # is written up in the module docstring, and this is what catches it.
    with_edges, _, _ = selfcol.resolve(folded, verts, tris,
                                       thickness=thickness, iterations=6,
                                       edges=True)
    without, _, _ = selfcol.resolve(folded, verts, tris,
                                    thickness=thickness, iterations=6,
                                    edges=False)
    check("the fold is untouched by the edge test",
          np.array_equal(with_edges, without),
          "(bit for bit over six passes)")

    # The closest point routine against brute force, since everything above
    # rests on it. 200 random segment pairs, each sampled on a 400 by 400
    # grid: the parametric answer may not beat the best sample, and may not
    # be further from the true minimum than the grid spacing allows.
    rng = np.random.default_rng(4)
    p0 = rng.normal(size=(200, 3))
    p1 = p0 + rng.normal(size=(200, 3))
    q0 = rng.normal(size=(200, 3))
    q1 = q0 + rng.normal(size=(200, 3))
    sp, tp, alive = selfcol._closest_segment_points(p0, p1, q0, q1)
    check("every random segment pair is usable", bool(alive.all()))
    check("the parameters stay inside the segments",
          bool(((sp >= 0.0) & (sp <= 1.0) & (tp >= 0.0) & (tp <= 1.0)).all()))
    got = np.linalg.norm((p0 + sp[:, None] * (p1 - p0))
                         - (q0 + tp[:, None] * (q1 - q0)), axis=1)
    grid = np.linspace(0.0, 1.0, 401)
    best = np.empty(len(p0))
    for k in range(len(p0)):
        a = p0[k] + grid[:, None] * (p1[k] - p0[k])
        b = q0[k] + grid[:, None] * (q1[k] - q0[k])
        best[k] = np.linalg.norm(a[:, None, :] - b[None, :, :],
                                 axis=2).min()
    worse = float((got - best).max())
    check("and it is at least as close as a 401 by 401 sweep",
          worse < 1e-9, f"({worse * 1e9:.3f} nm worse at the worst)")

    # Parallel edges have no single closest pair and no side to read. They
    # are dropped rather than guessed at, and the thing that must not happen
    # is a division by the zero cross product.
    par_pos = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.5, 0.0, 0.001],
                        [0.0, 0.0, 0.0005], [1.0, 0.0, 0.0005],
                        [0.5, 0.0, 0.0015]])
    par_tris = np.array([[0, 1, 2], [3, 4, 5]], dtype=np.int32)
    out, _, _ = selfcol.resolve(par_pos, par_pos, par_tris, thickness=0.002,
                                iterations=2, edges=True)
    check("two parallel sheets are not a division by zero",
          bool(np.isfinite(out).all()))

    # 10. what it costs, which is mostly the tree
    big, _, btris = ball(0.40, rings=90, segs=120)
    bfolded = fold(big)
    t = time.perf_counter()
    big_pairs = selfcol.find_pairs(bfolded, btris)
    detect_ms = (time.perf_counter() - t) * 1000.0
    t = time.perf_counter()
    selfcol.find_pairs(big, btris)
    clean_ms = (time.perf_counter() - t) * 1000.0
    t = time.perf_counter()
    selfcol.resolve(bfolded, big, btris, thickness=thickness, iterations=1)
    pass_ms = (time.perf_counter() - t) * 1000.0
    print(f"\ncost at {len(big)} vertices, {len(btris)} triangles: "
          f"{clean_ms:.1f} ms to find nothing, {detect_ms:.1f} ms to find "
          f"{len(big_pairs)} pairs, {pass_ms:.1f} ms for a whole pass")
    check("finding nothing is cheaper than finding crossings",
          clean_ms < detect_ms)

    print("\n=== RESULT ===")
    print("FAILED: " + ", ".join(FAILS) if FAILS else "ALL TESTS PASSED")
    print("=== END ===")


main()
