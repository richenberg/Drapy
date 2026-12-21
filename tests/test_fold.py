"""Stage 2b: no triangle may invert in a relaxation pass.

The relaxation is constraint projection in Jacobi form: the corrections from
every edge arrive at the same time and are summed. Dividing by the valence
keeps the solver stable, see the warning in `relax.py`, but it does not
prevent the local case where the sum of the corrections takes a vertex to
the **other side** of its own triangle. The triangle turns inside out, its
normal flips, and from there the fold constraint defends the wrong shape.

Measured on the bust fixture, before this change:

| configuration | flipped during the passes | flipped at the end | smallest area |
|---|---|---|---|
| band (the default) | 310 | 43 | 1.8e-06 |
| stiff spring | 341 | 32 | 7.0e-06 |
| 20 relaxation iterations | 1910 | 24 | 1.7e-07 |

So: it always happens, it gets worse with more iterations, and stage 1's
band makes the smallest area slightly worse. Not an imaginary problem.

The remedy follows the idea of `fit_cloth.py::fold_constraints` in cvELD
ShellFitBrush (Land-Y, GPL-3.0-or-later): limit the fold per pass. The form
here is simpler than theirs. Instead of a dihedral constraint between
neighbouring faces, each relaxation pass is **checked**: the faces that
inverted have their vertices bisected back until they are the right way
round again. It is cheaper, it needs no table of face pairs, and it goes
straight at the symptom.

**Where the guard wins, and where it does not.** Measured:

| configuration | flipped at the end | smallest area |
|---|---|---|
| default (4 relax iterations), loose | 43 | 1.81e-06 |
| default, limited | 37 | 1.75e-06 |
| 20 relax iterations, loose | 24 | **1.66e-07** |
| 20 relax iterations, limited | 18 | **2.20e-06** |

In the default configuration it is near enough a tie: the inversions that
are left **are not born in the relaxation** but in the projection and the
depenetration, which run after it in the same cycle. The real gain is where
the problem is large: with many relaxation iterations the smallest area
improves **thirteenfold**. And that is exactly the configuration the README
tells people to use when a piece will not cover a relief ("raise Clearance
and Iterations"), so the guard protects the recommended lever.

**One variant was tried and dropped:** extending the guard to the end of
each cycle rather than to every relaxation pass, so as to catch what the
projection and the depenetration twist as well. Measured result: the
smallest area improves (6.1e-06), but **137 vertices start penetrating the
body**, up from none. Obvious in hindsight: un-inverting pulls a vertex back
halfway, and halfway back from the depenetration is back inside. That is why
the test below also checks that penetration stays at zero.
"""

import sys

import numpy as np
from mathutils import Vector

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))
from drapy.core import meshdata, pipeline  # noqa: E402

import test_bust  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("  OK   " if ok else "  FAIL ") + f" {name} {detail}")
    if not ok:
        FAILS.append(name)


def penetrating(pos, bvh, tol=0.0005):
    """How many garment vertices are inside the body, with numerical slack."""
    cnt = 0
    for p in pos:
        loc, nrm, _, _ = bvh.find_nearest(Vector(p), 1.0)
        if loc is None:
            continue
        if float(np.dot(p - np.array(loc), np.array(nrm))) < -tol:
            cnt += 1
    return cnt


def face_normals(pos, tris):
    """(unit normals, twice the area) of each triangle."""
    n = np.cross(pos[tris[:, 1]] - pos[tris[:, 0]], pos[tris[:, 2]] - pos[tris[:, 0]])
    area2 = np.linalg.norm(n, axis=1)
    return n / np.maximum(area2, 1e-30)[:, None], area2


def main():
    if "limit_fold" not in pipeline.FitSettings.__dataclass_fields__:
        check("the fold limit exists in FitSettings", False,
              "(no limit_fold: stage 2b is not implemented)")
        print("\nFAILS:", ", ".join(FAILS))
        sys.exit(1)

    body, garment = test_bust.build()
    bpos, btris, _ = test_bust.arrays(body)
    bvh = meshdata.build_bvh(bpos, btris)
    bn = meshdata.vertex_normals(bpos, btris)
    gpos, gtris, gedges = test_bust.arrays(garment)
    mask = test_bust.bust_mask_body(body, body.data)

    n_rest, area_rest = face_normals(gpos, gtris)

    def measure(label, **kw):
        pos, _ = pipeline.fit(
            gpos.copy(), gtris, gedges, bvh,
            pipeline.FitSettings(iterations=6, **kw),
        )
        n_end, area_end = face_normals(pos, gtris)
        flipped = int((np.einsum("ij,ij->i", n_rest, n_end) < 0.0).sum())
        miss, total = test_bust.uncovered(pos, gtris, bpos, bn, mask)
        inside = penetrating(pos, bvh)
        print(f"  {label:<26}: flipped {flipped:>4} | smallest area "
              f"{area_end.min():.2e} | uncovered {miss}/{total} | "
              f"penetrating {inside}")
        return dict(flipped=flipped, area=float(area_end.min()), miss=miss,
                    total=total, inside=inside)

    # Without the probes inside the faces: that is the ground this guard was
    # measured and justified on, and it still holds there.
    blind = {t: measure(f"no probes, 20 iter, {t}", relax_iterations=20,
                        probe_faces=False, limit_fold=(t == "limited"))
             for t in ("loose", "limited")}
    base = {t: measure(f"default, {t}", limit_fold=(t == "limited"))
            for t in ("loose", "limited")}
    heavy = {t: measure(f"20 relax iter, {t}", relax_iterations=20,
                        limit_fold=(t == "limited"))
             for t in ("loose", "limited")}
    total = base["loose"]["total"]

    # --- 1. the gain, which lives where the problem is large ---
    # With 20 relaxation iterations and no probes, the smallest area went to
    # 1.7e-07 with no guard against 2.2e-06 with it. That is the
    # configuration the README tells people to use when a piece will not
    # cover a relief, so it is exactly the one that needed protecting, and
    # it is where the guard pays for itself.
    check(
        "with no probes and many iterations, the guard saves the area",
        blind["limited"]["area"] >= blind["loose"]["area"] * 5.0,
        f"({blind['limited']['area']:.1e} against {blind['loose']['area']:.1e}, "
        f"{blind['limited']['area'] / blind['loose']['area']:.0f}x)",
    )
    check(
        "and it leaves no more triangles flipped than going without it",
        blind["limited"]["flipped"] <= blind["loose"]["flipped"],
        f"({blind['limited']['flipped']} against {blind['loose']['flipped']})",
    )

    # --- 1b. with the probes on the gain is gone, and for a good reason ---
    # The guard was there for a relaxation stretching cloth over a relief it
    # could not cover: that was where the triangle folded. With the probes
    # the piece covers the relief (0 uncovered out of 2065), the relaxation
    # is no longer asked to do the impossible, and there is no fold left for
    # the guard to save. The test locks the fact, not the hope: with NO
    # guard at all, the probes already leave the smallest area better than
    # the guard managed on its own.
    check(
        "with the probes, even with no guard the mesh is better than before",
        heavy["loose"]["area"] >= blind["limited"]["area"],
        f"({heavy['loose']['area']:.1e} with no guard and probes on, against "
        f"{blind['limited']['area']:.1e} with the guard and no probes)",
    )

    # --- 2. in the default, the honest part: it is near a tie, and it must
    # not get worse ---
    # The inversions that are left are born in the projection and the
    # depenetration, after the relaxation. The guard does not reach them,
    # and saying it does would be a lie.
    check(
        "in the default the guard does not make inversion worse",
        base["limited"]["flipped"] <= base["loose"]["flipped"] * 1.10,
        f"({base['limited']['flipped']} against {base['loose']['flipped']}, "
        f"near enough a tie, and expected)",
    )

    # --- 3. the price: neither coverage nor penetration ---
    # Pulling vertices back is undoing part of the correction. If the price
    # were the piece no longer covering the breast, the feature would not be
    # worth it: an inversion is a mesh defect, a breast sticking out is the
    # user's bug.
    for tag, got in (("default", base), ("20 iter", heavy)):
        # The absolute floor is there because coverage now reaches zero:
        # without it, a single vertex out of 2065 against none would fail
        # the guard.
        check(
            f"{tag}: the guard does not spoil the coverage",
            got["limited"]["miss"] <= max(got["loose"]["miss"] * 1.05,
                                          total * 0.005),
            f"(limited {got['limited']['miss']}, loose "
            f"{got['loose']['miss']}, out of {total})",
        )
    # This is the regression of the variant that was dropped: a guard at the
    # end of the CYCLE takes 137 vertices into the body. The per pass guard
    # has to keep that at zero.
    check(
        "the guard puts nobody back inside the body",
        base["limited"]["inside"] <= base["loose"]["inside"]
        and heavy["limited"]["inside"] <= heavy["loose"]["inside"],
        f"(default {base['limited']['inside']} against "
        f"{base['loose']['inside']}; 20 iter {heavy['limited']['inside']} "
        f"against {heavy['loose']['inside']})",
    )

    # --- 4. on by default ---
    check("the guard is on by default",
          pipeline.FitSettings().limit_fold is True,
          f"({pipeline.FitSettings().limit_fold})")

    print()
    if FAILS:
        print("FAILS:", ", ".join(FAILS))
        sys.exit(1)
    print("test_fold.py: all good")


if __name__ == "__main__":
    main()
